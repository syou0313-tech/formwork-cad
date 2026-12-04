"""案内のチャット（製品の使い方を答える窓）。答えは text/event-stream で届いた順に返す。

受け渡しの形は docs/verification/2026-12-04-support-chat/SPEC.md。データは変えない。会話の本文は記録しない。
"""
import json
import logging
import time
from contextlib import aclosing
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.config import settings
from src.db.models import User
from src.services.settings_service import SettingsService
from src.services.support_chat import service

logger = logging.getLogger(__name__)

router = APIRouter()


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class ChatContext(BaseModel):
    """画面が添える状態。信用しない入力なので、長さや形は検査で断らず、AI へ渡す時に切る・落とす。"""
    path: str | None = None
    project_id: str | None = None
    screen: str | None = None
    note: str | None = None


class ChatRequest(BaseModel):
    messages: list[ChatMessage]
    context: ChatContext | None = None

    @model_validator(mode="after")
    def last_message_is_a_question(self) -> "ChatRequest":
        if not self.messages or self.messages[-1].role != "user" or not self.messages[-1].content.strip():
            raise ValueError("最後は利用者の発言にしてください")
        return self


def require_enabled() -> None:
    if not settings.SUPPORT_CHAT_ENABLED:
        raise HTTPException(status_code=404, detail="案内のチャットは使えません")


# 切ってある時は、認証や中身の検査より先に 404 を返す（画面はこれを見てボタンを出さない）
@router.post("/support/chat", dependencies=[Depends(require_enabled)])
async def support_chat(
    body: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    api_key = None
    if settings.AI_PROVIDER == "anthropic":
        api_key = await SettingsService.get_ai_api_key(db, org_id) or settings.ANTHROPIC_API_KEY
    payload = service.build_payload(
        [message.model_dump() for message in body.messages],
        body.context.model_dump() if body.context else None,
    )

    async def events():
        started = time.monotonic()
        outcome, usage, output_chars = "cancelled", {}, 0

        def sse(event: str, data: dict) -> dict:
            nonlocal outcome, usage, output_chars
            if event == "delta":
                output_chars += len(data["text"])
            else:
                outcome, usage = data.get("code", event), data.get("usage", usage)
            return {"event": event, "data": json.dumps(data)}

        try:
            if not api_key:
                yield sse(*service.error(
                    "not_configured", "案内のチャットは、まだ使える設定になっていません（AI の鍵が未登録です）。管理者に連絡してください。"))
            elif not service.take_daily_slot(org_id):
                yield sse(*service.error(
                    "limit", f"今日の質問の回数が上限（{settings.SUPPORT_CHAT_DAILY_LIMIT} 回）に達しました。明日また使えます。"))
            else:
                # 画面が「止める」で接続を切った時に、提供元への接続もすぐ閉じる
                async with aclosing(service.reply_events(api_key, payload)) as replies:
                    async for event, data in replies:
                        yield sse(event, data)
        finally:
            # 記録は 1 行。会話の本文と画面の状態は書かない
            logger.info("support_chat", extra={
                "organization_id": str(org_id),
                "user_id": str(current_user.id),
                "outcome": outcome,
                "input_chars": sum(len(message["content"]) for message in payload["messages"]),
                "output_chars": output_chars,
                "usage": usage,
                "elapsed_seconds": round(time.monotonic() - started, 2),
            })

    # 行の区切りは \n（fetch で読む画面が \n\n で区切れるように）
    return EventSourceResponse(events(), sep="\n")

