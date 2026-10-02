"""Claude応答の境界・安全停止・提供元隔離を検証（外部API不使用）。"""
import json
import io

import httpx
import pytest
from PIL import Image

from src.config import settings
from src.services.anthropic_service import AnthropicService, normalize_schema, validate_response
from src.services.settings_service import SettingsService

buf = io.BytesIO()
Image.new("RGB", (20, 20), "white").save(buf, format="PNG")
IMAGE = buf.getvalue()


def stream_response(text='{"members": []}', reason="end_turn", complete=True):
    events = [
        {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "not output"}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}},
        {"type": "message_delta", "delta": {"stop_reason": reason}},
    ]
    if complete:
        events.append({"type": "message_stop"})
    return httpx.Response(200, text="".join("data: " + json.dumps(e) + "\n\n" for e in events))


@pytest.fixture
def transport(monkeypatch):
    original = httpx.AsyncClient
    requests = []
    responses = []

    def handle(request):
        requests.append(request)
        return responses.pop(0)

    monkeypatch.setattr("src.services.anthropic_service.httpx.AsyncClient",
                        lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    return requests, responses


@pytest.mark.asyncio
@pytest.mark.parametrize("use_pro", [True, False])
async def test_model_routing_and_schema(transport, use_pro):
    requests, responses = transport
    responses.append(stream_response())
    svc = AnthropicService(api_key="test-secret", model_pro="claude-fable-5-1", model_flash="claude-sonnet-5-5")
    result = await svc.analyze_with_prompt(IMAGE, "system", "user", use_pro=use_pro,
        response_schema={"type": "OBJECT", "properties": {"members": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"width": {"type": "NUMBER", "nullable": True}}}}}})
    body = json.loads(requests[0].content)
    expected = "claude-fable-5-1" if use_pro else "claude-sonnet-5-5"
    assert result["success"] is True and result["model_used"] == expected
    assert body["model"] == expected and body["stream"] is True
    assert body["output_config"]["effort"] == ("high" if use_pro else "medium")
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    import base64
    assert body["messages"][0]["content"][0]["source"]["data"] == base64.b64encode(IMAGE).decode()


@pytest.mark.asyncio
@pytest.mark.parametrize("response,code", [
    (stream_response(reason="max_tokens"), "E_AI_TRUNCATED"),
    (stream_response(complete=False), "E_AI_BLOCKED"),
    (stream_response(reason="refusal"), "E_AI_BLOCKED"),
    (stream_response("invalid"), "E_AI_PARSE"),
    (stream_response("42"), "E_AI_PARSE"),
    (httpx.Response(401, text="test-secret"), "E_AI_AUTH"),
    (httpx.Response(404, text="test-secret"), "E_AI_PARSE"),
])
async def test_fail_closed_without_secret(transport, response, code):
    requests, responses = transport
    responses.append(response)
    result = await AnthropicService(api_key="test-secret").analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is False and result["error_code"] == code
    assert result["members"] == [] and "test-secret" not in json.dumps(result)
    assert len(requests) == 1  # 利用不可でも別モデルへ勝手に精度を下げない。


@pytest.mark.asyncio
async def test_retry_and_notify(transport, monkeypatch):
    requests, responses = transport
    responses.extend([httpx.Response(429), stream_response()])
    notes = []
    async def notify(message):
        notes.append(message)
    async def sleep(seconds):
        assert seconds == 15
    monkeypatch.setattr("src.services.anthropic_service.asyncio.sleep", sleep)
    result = await AnthropicService(api_key="test-secret", on_status=notify).analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is True and len(requests) == 2
    assert notes[-1] is None


@pytest.mark.asyncio
async def test_expired_environment_key(transport, monkeypatch):
    requests, _ = transport
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-secret")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY_EXPIRES_AT", "2020-01-01T00:00:00+09:00")
    result = await AnthropicService().analyze_with_prompt(IMAGE, "s", "u")
    assert result["error_code"] == "E_AI_AUTH" and requests == []


def test_provider_isolation(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")
    assert SettingsService.ai_setting_keys() == ("anthropic_api_key", "anthropic_model_pro", "anthropic_model_flash")
    from src.services.ai_vision_service import AIVisionService
    assert isinstance(AIVisionService().gemini, AnthropicService)


def test_nullable_nested_schema():
    converted = normalize_schema({"type": "ARRAY", "items": {"type": "NUMBER", "nullable": True}})
    assert converted == {"type": "array", "items": {"type": ["number", "null"]}}


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, 11])
def test_invalid_numbers_rejected(value):
    assert not validate_response(value, {"type": "number", "minimum": 0, "maximum": 10})


@pytest.mark.asyncio
async def test_complex_schema_uses_prompt_and_validates_locally(transport):
    requests, responses = transport
    responses.extend([stream_response('{"value": 4}'), stream_response('{"value": "wrong"}')])
    properties = {f"optional_{i}": {"type": "NUMBER", "nullable": True} for i in range(25)}
    properties["value"] = {"type": "NUMBER"}
    schema = {"type": "OBJECT", "properties": properties, "required": ["value"]}
    svc = AnthropicService(api_key="test-secret")
    valid = await svc.analyze_with_prompt(IMAGE, "s", "u", response_schema=schema)
    invalid = await svc.analyze_with_prompt(IMAGE, "s", "u", response_schema=schema)
    assert valid["success"] is True and invalid["success"] is False
    assert "format" not in json.loads(requests[0].content)["output_config"]
    assert "JSON Schema" in json.loads(requests[0].content)["messages"][0]["content"][-1]["text"]


@pytest.mark.asyncio
async def test_large_image_resized_with_same_aspect(transport):
    import base64
    requests, responses = transport
    responses.append(stream_response())
    buf = io.BytesIO()
    Image.new("RGB", (8192, 4096), "white").save(buf, format="PNG")
    result = await AnthropicService(api_key="test-secret").analyze_with_prompt(buf.getvalue(), "s", "u")
    source = json.loads(requests[0].content)["messages"][0]["content"][0]["source"]
    with Image.open(io.BytesIO(base64.b64decode(source["data"]))) as image:
        assert image.size == (8000, 4000)
    assert result["success"] is True


@pytest.mark.asyncio
async def test_model_metadata_cannot_be_overridden(transport):
    _, responses = transport
    responses.append(stream_response('{"model_used": "fake", "success": false}'))
    result = await AnthropicService(api_key="test-secret", model_pro="claude-fable-5-1").analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is True and result["model_used"] == "claude-fable-5-1"


@pytest.mark.asyncio
@pytest.mark.parametrize("event", [
    [], None, {"type": "content_block_delta", "delta": []},
    {"type": "message_delta", "delta": None},
    {"type": "content_block_delta", "delta": {"type": "text_delta", "text": 123}},
])
async def test_malformed_stream_event_fails_closed(transport, event):
    _, responses = transport
    responses.append(httpx.Response(200, text="data: " + json.dumps(event) + "\n\n"))
    result = await AnthropicService(api_key="test-secret").analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is False and result["error_code"] == "E_AI_PARSE"
    assert result["members"] == [] and "test-secret" not in json.dumps(result)


@pytest.mark.asyncio
async def test_connection_interruption_does_not_accept_partial_result(transport):
    _, responses = transport
    responses.append(httpx.Response(200, text='data: {"type": "content_block_delta", '
        '"delta": {"type": "text_delta", "text": "{\\"members\\": []}"}}\n\n'))
    result = await AnthropicService(api_key="test-secret").analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is False and result["error_code"] == "E_AI_BLOCKED"
    assert result["members"] == []
