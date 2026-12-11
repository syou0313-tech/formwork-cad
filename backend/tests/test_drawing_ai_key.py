from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from src.config import settings
from src.core.error_codes import DrawingAIKeyMissing, classify_exception
from src.services.settings_service import SettingsService


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [None, "", "   "])
async def test_anthropic_drawing_rejects_missing_or_unreadable_key_even_with_shared_key(
    monkeypatch, stored,
):
    monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "shared-test-key")
    lookup = AsyncMock(return_value=stored)
    monkeypatch.setattr(SettingsService, "get_ai_api_key", lookup)
    db, org = Mock(), uuid4()
    with pytest.raises(DrawingAIKeyMissing) as err:
        await SettingsService.get_drawing_ai_api_key(db, org)
    assert classify_exception(err.value) == "E_AI_ORG_KEY_MISSING"
    assert "shared-test-key" not in str(err.value)
    lookup.assert_awaited_once_with(db, org)


@pytest.mark.asyncio
async def test_anthropic_drawing_uses_the_requested_organization_only(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "shared-test-key")
    lookup = AsyncMock(return_value="  org-test-key  ")
    monkeypatch.setattr(SettingsService, "get_ai_api_key", lookup)
    db, org = Mock(), uuid4()
    with pytest.raises(DrawingAIKeyMissing):
        await SettingsService.get_drawing_ai_api_key(db, None)
    lookup.assert_not_awaited()
    assert await SettingsService.get_drawing_ai_api_key(db, org) == "org-test-key"
    lookup.assert_awaited_once_with(db, org)


@pytest.mark.asyncio
async def test_gemini_can_keep_its_existing_environment_fallback(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(SettingsService, "get_ai_api_key", AsyncMock(return_value=None))
    assert await SettingsService.get_drawing_ai_api_key(Mock(), uuid4()) is None
