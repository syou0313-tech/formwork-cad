"""組織の利用者が読める AI の状態。"""
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_db
from src.config import settings
from src.services.ai_status import evaluate_ai_status
from src.services.settings_service import SettingsService

router = APIRouter()


class AiStatusResponse(BaseModel):
    available: bool
    reason: str  # valid | not_configured | expired | invalid_expiry
    message: str
    source: str  # organization | environment | none
    expires_at: str | None = None
    expires_soon: bool = False


def environment_ai_key() -> str:
    # The shared Anthropic credential is not available to drawing operations.
    return "" if settings.AI_PROVIDER == "anthropic" else settings.GEMINI_API_KEY


@router.get("/ai/status", response_model=AiStatusResponse)
async def get_ai_status(
    db: AsyncSession = Depends(get_db),
    org_id: UUID = Depends(get_current_org_id),
):
    org_key = await SettingsService.get_ai_api_key(db, org_id)
    return evaluate_ai_status(
        provider=settings.AI_PROVIDER,
        org_key_set=bool((org_key or "").strip()),
        env_key_set=bool(environment_ai_key()),
        expires_at_raw=settings.ANTHROPIC_API_KEY_EXPIRES_AT,
    )
