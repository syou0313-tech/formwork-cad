"""AI の状態の判定。期待値は手で決めた日時から。外部 AI は呼ばない。"""
from datetime import datetime, timezone

import pytest

from src.services.ai_status import evaluate_ai_status

NOW = datetime(2026, 11, 6, 3, 0, tzinfo=timezone.utc)


def status(**kwargs):
    base = dict(provider="anthropic", org_key_set=False, env_key_set=True, expires_at_raw="", now=NOW)
    return evaluate_ai_status(**{**base, **kwargs})


def test_not_configured():
    state = status(env_key_set=False)
    assert (state["available"], state["reason"], state["source"]) == (False, "not_configured", "none")


def test_expired_environment_key():
    state = status(expires_at_raw="2026-10-30T15:43:00+09:00")
    assert (state["available"], state["reason"]) == (False, "expired")
    assert state["expires_at"] == "2026-10-30T15:43:00+09:00"


def test_expiry_moment_itself_is_expired():
    """AnthropicService は now >= 期限で止める。同じ境界にする"""
    assert status(expires_at_raw="2026-11-06T03:00:00+00:00")["reason"] == "expired"


def test_valid_far_from_expiry_does_not_warn():
    state = status(expires_at_raw="2026-11-20T03:00:01+00:00")  # 14 日と 1 秒後
    assert (state["available"], state["reason"], state["expires_soon"]) == (True, "valid", False)


def test_valid_within_14_days_warns():
    state = status(expires_at_raw="2026-11-20T03:00:00+00:00")  # ちょうど 14 日後
    assert (state["available"], state["reason"], state["expires_soon"]) == (True, "valid", True)


@pytest.mark.parametrize("raw", ["2026-12-01T00:00:00", "来月"])
def test_unreadable_expiry_is_not_treated_as_valid(raw):
    """取込側は同じ値で失敗する。使えると言わない"""
    state = status(expires_at_raw=raw)
    assert (state["available"], state["reason"]) == (False, "invalid_expiry")


def test_organization_key_is_not_bound_by_the_environment_expiry():
    state = status(org_key_set=True, expires_at_raw="2026-10-30T15:43:00+09:00")
    assert (state["available"], state["reason"], state["source"]) == (True, "valid", "organization")
    assert state["expires_at"] is None


def test_gemini_has_no_expiry():
    state = status(provider="gemini", expires_at_raw="2026-10-30T15:43:00+09:00")
    assert (state["available"], state["reason"]) == (True, "valid")


async def test_api_is_readable_by_a_member_and_returns_no_key(client, auth_cookies, monkeypatch):
    from src.config import settings
    secret = "sk-ant-test-value-that-must-not-leak-0000"
    monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", secret)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY_EXPIRES_AT", "2026-10-30T15:43:00+09:00")
    response = await client.get("/api/ai/status", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    assert response.json()["reason"] == "not_configured"
    assert response.json()["source"] == "none"
    assert secret not in response.text and secret[:8] not in response.text and secret[-4:] not in response.text


async def test_admin_config_hides_the_environment_key(client, auth_cookies, monkeypatch):
    from src.config import settings
    monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "sk-ant-test-value-that-must-not-leak-0000")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY_EXPIRES_AT", "2026-10-30T15:43:00+09:00")
    response = await client.get("/api/admin/ai-config", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "not_configured"
    assert response.json()["source"] == "none"


async def test_api_requires_login(client):
    assert (await client.get("/api/ai/status")).status_code == 401


async def test_admin_anthropic_connection_test_never_uses_shared_key(client, auth_cookies, monkeypatch):
    import httpx
    from src.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "shared-test-key")

    async def unexpected(*args, **kwargs):
        pytest.fail("missing organization key must not send an HTTP request")

    monkeypatch.setattr(httpx.AsyncClient, "get", unexpected)
    result = await client.post("/api/admin/ai-config/test", cookies=auth_cookies)
    assert result.status_code == 200
    assert result.json()["success"] is False
    assert "専用APIキー" in result.json()["message"]
