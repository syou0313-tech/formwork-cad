"""AI の読み取りが今使えるかを判定する。外部へは問い合わせず、キーの値も返さない。

解決の順序は取込と同じ（組織のキー → 環境のキー）。期限は環境の Anthropic キーにだけ効く
（AnthropicService._expires_at と同じ規則）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

EXPIRY_WARNING_DAYS = 14

REASON_MESSAGES = {
    "valid": "AI の読み取りを使えます",
    "not_configured": "AI のキーが設定されていません",
    "expired": "AI のキーの有効期限が切れています",
    "invalid_expiry": "AI のキーの有効期限の設定が正しくありません",
}


def evaluate_ai_status(
    *, provider: str, org_key_set: bool, env_key_set: bool, expires_at_raw: str | None,
    now: datetime | None = None,
) -> dict:
    current = now or datetime.now(timezone.utc)
    source = "organization" if org_key_set else "environment" if env_key_set else "none"
    reason = "valid" if source != "none" else "not_configured"
    expires_at = None
    expires_soon = False
    if source == "environment" and provider == "anthropic" and expires_at_raw:
        try:
            expiry = datetime.fromisoformat(expires_at_raw)
            if expiry.tzinfo is None:
                raise ValueError("Timezone required")
        except ValueError:
            reason = "invalid_expiry"
        else:
            expires_at = expiry.isoformat()
            if current >= expiry:
                reason = "expired"
            elif expiry - current <= timedelta(days=EXPIRY_WARNING_DAYS):
                expires_soon = True
    return {
        "available": reason == "valid",
        "reason": reason,
        "message": REASON_MESSAGES[reason],
        "source": source,
        "expires_at": expires_at,
        "expires_soon": expires_soon,
    }
