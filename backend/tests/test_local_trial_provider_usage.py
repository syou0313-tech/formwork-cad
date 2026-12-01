"""Documented provider usage metadata must not discard or double-bill a response."""
from copy import deepcopy
from decimal import Decimal
import logging

import httpx
import pytest

from src.services.ai_usage_budget import RateManifest, rated_cost
from src.services.local_trial_workflow import TrialWorkflowError, response_usage, send_trial_http


def response(model="claude-fable-5-1"):
    return {"model": model, "usage": {
        "input_tokens": 100, "output_tokens": 200,
        "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
        "inference_geo": "global", "service_tier": "standard",
        "cache_creation": {"ephemeral_1h_input_tokens": 0, "ephemeral_5m_input_tokens": 0},
        "server_tool_use": {"web_fetch_requests": 0, "web_search_requests": 0},
        "speed": "standard", "output_tokens_details": {"thinking_tokens": 150},
    }}


@pytest.mark.parametrize("model,input_rate,output_rate,expected", [
    ("claude-fable-5-1", "10", "50", "0.011"),
    ("claude-fable-5-2", "8", "40", "0.0088"),
    ("claude-sonnet-5-5", "2", "10", "0.0022"),
])
def test_documented_standard_usage_counts_thinking_once(model, input_rate, output_rate, expected):
    observed = response(model)
    before = deepcopy(observed)
    usage = response_usage(observed, {"model": model})
    rate = RateManifest(version="synthetic", model=model,
        input_usd_per_million=Decimal(input_rate), output_usd_per_million=Decimal(output_rate))
    assert usage.input_tokens == 100 and usage.output_tokens == 200
    assert rated_cost(usage, rate) == Decimal(expected)
    assert observed == before


@pytest.mark.parametrize("thinking_tokens", [0, 200])
def test_thinking_breakdown_accepts_zero_and_total_output(thinking_tokens):
    observed = response()
    observed["usage"]["output_tokens_details"] = {"thinking_tokens": thinking_tokens}
    assert response_usage(observed, {"model": observed["model"]}).output_tokens == 200


@pytest.mark.parametrize("details", [None, "absent"])
def test_optional_breakdown_does_not_replace_total_tokens(details):
    observed = response()
    if details == "absent":
        observed["usage"].pop("output_tokens_details")
    else:
        observed["usage"]["output_tokens_details"] = details
    observed["usage"].pop("speed")
    assert response_usage(observed, {"model": observed["model"]}).output_tokens == 200


@pytest.mark.parametrize("speed", ["fast", "other", None, 0, False, [], {}])
def test_nonstandard_or_unknown_speed_stops_without_a_standard_cost(speed):
    observed = response()
    observed["usage"]["speed"] = speed
    with pytest.raises(TrialWorkflowError, match="unsupported_usage_category"):
        response_usage(observed, {"model": observed["model"]})


@pytest.mark.parametrize("details", [
    {}, [], 0, "150", {"other_tokens": 150}, {"thinking_tokens": 150, "other_tokens": 0},
    {"thinking_tokens": True}, {"thinking_tokens": False}, {"thinking_tokens": "150"},
    {"thinking_tokens": 150.0}, {"thinking_tokens": -1}, {"thinking_tokens": 201},
])
def test_invalid_or_unknown_output_breakdown_is_rejected(details):
    observed = response()
    observed["usage"]["output_tokens_details"] = details
    with pytest.raises(TrialWorkflowError, match="unsupported_usage_category"):
        response_usage(observed, {"model": observed["model"]})


@pytest.mark.parametrize("field,value", [
    ("input_tokens", None), ("output_tokens", None), ("output_tokens", True),
    ("output_tokens", "200"), ("output_tokens", -1),
    ("cache_creation_input_tokens", 1), ("cache_read_input_tokens", 1),
    ("service_tier", "priority"), ("inference_geo", "us"),
    ("server_tool_use", {"web_search_requests": 1}),
    ("cache_creation", {"ephemeral_1h_input_tokens": 1}),
    ("unrecognized_billing", 0),
])
def test_metadata_compatibility_does_not_weaken_other_billing_checks(field, value):
    observed = response()
    observed["usage"][field] = value
    with pytest.raises(ValueError):
        response_usage(observed, {"model": observed["model"]})


def test_response_model_must_still_match_approved_model():
    with pytest.raises(TrialWorkflowError, match="unknown_usage_or_model"):
        response_usage(response(), {"model": "claude-sonnet-5-5"})


@pytest.mark.parametrize("status,request_id,logged_id", [
    (200, "req_safe-123_ABC", "req_safe-123_ABC"),
    (400, "req_badrequest_123", "req_badrequest_123"),
    (401, "req_noauth_123", "req_noauth_123"),
    (429, "req_limit_123", "req_limit_123"),
    (500, "req_error_123", "req_error_123"),
    (302, "req_redirect_123", "req_redirect_123"),
    (200, None, "-"),
    (200, "req_", "-"),
    (200, "req_" + "x" * 125, "-"),
    (200, "synthetic-secret-header", "-"),
    (200, "req_test\nsynthetic-secret-header", "-"),
    (400, "req_test\r\nsynthetic-secret-header", "-"),
    (400, "req_test;synthetic-secret-header", "-"),
])
async def test_http_response_logs_only_status_and_bounded_request_id(
    monkeypatch, caplog, status, request_id, logged_id,
):
    requests = []
    transport_settings = []
    payload = {"model": "claude-fable-5-1", "text": "synthetic-secret-payload"}
    api_key = "synthetic-secret-key"
    body = {"private_result": "synthetic-secret-body"}

    def handle(request):
        requests.append(request)
        headers = {"x-private-header": "synthetic-secret-header", "location": "https://example.invalid/"}
        if request_id is not None:
            headers["request-id"] = request_id
        return httpx.Response(status, json=body, headers=headers)

    def transport(**kwargs):
        transport_settings.append(kwargs)
        return httpx.MockTransport(handle)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", transport)
    caplog.set_level(logging.INFO, logger="src.services.local_trial_workflow")
    if status == 200:
        assert await send_trial_http(payload, api_key) == body
    else:
        with pytest.raises(TrialWorkflowError, match="^provider_outcome_unknown$"):
            await send_trial_http(payload, api_key)
    assert transport_settings == [{"retries": 0}]
    assert len(requests) == 1
    assert requests[0].url == "https://api.anthropic.com/v1/messages"
    assert requests[0].headers["x-api-key"] == api_key
    messages = [record.getMessage() for record in caplog.records
                if record.name == "src.services.local_trial_workflow"]
    assert messages == [f"local_trial_provider_response status={status} request_id={logged_id}"]
    assert "synthetic-secret" not in caplog.text


async def test_transport_exception_is_not_logged_or_retried(monkeypatch, caplog):
    requests = []

    def handle(request):
        requests.append(request)
        raise httpx.ReadTimeout("synthetic-secret-exception", request=request)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kwargs: httpx.MockTransport(handle))
    caplog.set_level(logging.INFO, logger="src.services.local_trial_workflow")
    with pytest.raises(httpx.ReadTimeout):
        await send_trial_http({"model": "claude-fable-5-1"}, "synthetic-secret-key")
    assert len(requests) == 1
    assert "synthetic-secret" not in caplog.text
    assert not [record for record in caplog.records if record.name == "src.services.local_trial_workflow"]
