"""
AI エージェント API
2段階フロー + スナップショット + 履歴管理

安全機構:
1. preview API でAI解析結果を表示（実行はしない）
2. execute API は confirmation_token 必須（プログラム強制）
3. 実行前にスナップショット自動作成
"""
import hashlib
import json
import secrets
from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, get_db
from src.db.models import User
from src.services.ai_agent import AIAgentService, ActionPlan, ActionType

router = APIRouter()

# 確認トークンのキャッシュ（本番はRedis推奨）
_pending_actions: dict[str, dict] = {}


class PreviewRequest(BaseModel):
    """プレビューリクエスト"""
    instruction: str


class PreviewResponse(BaseModel):
    """プレビューレスポンス"""
    success: bool
    confirmation_token: Optional[str] = None
    action_type: Optional[str] = None
    target_name: Optional[str] = None
    field: Optional[str] = None
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    description: str
    expires_at: Optional[str] = None


class ExecuteRequest(BaseModel):
    """実行リクエスト"""
    confirmation_token: str


class ExecuteResponse(BaseModel):
    """実行レスポンス"""
    success: bool
    message: str
    snapshot_id: Optional[str] = None


@router.post("/ai-agent/preview", response_model=PreviewResponse)
async def preview_action(
    project_id: UUID,
    request: PreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    AI指示を解析してプレビューを生成（実行はしない）
    確認トークンを発行し、5分間有効
    """
    # AI解析
    plan = await AIAgentService.parse_instruction(
        db, project_id, request.instruction
    )

    if not plan:
        return PreviewResponse(
            success=False,
            description="指示を理解できませんでした。例: 「C1の高さを3mに変更して」",
        )

    # 確認トークン生成（プログラムで強制）
    token = secrets.token_urlsafe(32)
    expires_at = datetime.utcnow() + timedelta(minutes=5)

    # キャッシュに保存
    _pending_actions[token] = {
        "plan": plan,
        "project_id": str(project_id),
        "user_id": str(current_user.id),
        "instruction": request.instruction,
        "expires_at": expires_at,
    }

    return PreviewResponse(
        success=True,
        confirmation_token=token,
        action_type=plan.action_type.value,
        target_name=plan.target_name,
        field=plan.field,
        old_value=plan.old_value,
        new_value=plan.new_value,
        description=plan.description,
        expires_at=expires_at.isoformat(),
    )


@router.post("/ai-agent/execute", response_model=ExecuteResponse)
async def execute_action(
    request: ExecuteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    確認トークン付きで実行（プログラム強制）
    1. トークン検証
    2. スナップショット作成
    3. 実行
    4. 履歴記録
    """
    token = request.confirmation_token

    # トークン検証
    if token not in _pending_actions:
        raise HTTPException(status_code=400, detail="無効または期限切れのトークンです")

    pending = _pending_actions[token]

    # 有効期限チェック
    if datetime.utcnow() > pending["expires_at"]:
        del _pending_actions[token]
        raise HTTPException(status_code=400, detail="確認トークンの有効期限が切れました")

    # ユーザー一致チェック
    if str(current_user.id) != pending["user_id"]:
        raise HTTPException(status_code=403, detail="トークンの所有者と一致しません")

    plan: ActionPlan = pending["plan"]
    project_id = UUID(pending["project_id"])

    # トークン消費（1回限り）
    del _pending_actions[token]

    # スナップショット作成
    snapshot_id = None
    if plan.action_type == ActionType.UPDATE and plan.target_id:
        snapshot_id = await create_snapshot(
            db, plan.target_id, current_user.id, project_id
        )

    # 実行
    result = await AIAgentService.execute_action(
        db, current_user.id, project_id, plan
    )

    return ExecuteResponse(
        success=result.get("success", False),
        message=result.get("message", ""),
        snapshot_id=str(snapshot_id) if snapshot_id else None,
    )


@router.post("/ai-agent/restore/{snapshot_id}")
async def restore_from_snapshot(
    snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """スナップショットから復元"""
    # スナップショット取得
    sql = text("""
        SELECT member_id, snapshot_data
        FROM member_snapshots
        WHERE id = :snapshot_id
    """)
    result = await db.execute(sql, {"snapshot_id": snapshot_id})
    row = result.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="スナップショットが見つかりません")

    data = row.snapshot_data

    # 復元実行
    update_sql = text("""
        UPDATE members SET
            name = :name,
            type = :type,
            height = :height,
            width = :width,
            depth = :depth,
            pos_x = :pos_x,
            pos_y = :pos_y,
            pos_z = :pos_z
        WHERE id = :member_id
    """)
    await db.execute(update_sql, {
        "member_id": row.member_id,
        "name": data.get("name"),
        "type": data.get("type"),
        "height": data.get("height"),
        "width": data.get("width"),
        "depth": data.get("depth"),
        "pos_x": data.get("pos_x"),
        "pos_y": data.get("pos_y"),
        "pos_z": data.get("pos_z"),
    })
    await db.commit()

    return {"success": True, "message": "スナップショットから復元しました"}


async def create_snapshot(
    db: AsyncSession,
    member_id: UUID,
    user_id: UUID,
    project_id: UUID,
) -> UUID:
    """操作前スナップショットを作成"""
    # テーブル作成
    create_table = text("""
        CREATE TABLE IF NOT EXISTS member_snapshots (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            member_id UUID NOT NULL,
            user_id UUID NOT NULL,
            project_id UUID NOT NULL,
            snapshot_data JSONB NOT NULL,
            created_at TIMESTAMP DEFAULT NOW()
        );
    """)
    await db.execute(create_table)

    # 現在の状態を取得
    select_sql = text("""
        SELECT name, type, height, width, depth, pos_x, pos_y, pos_z
        FROM members WHERE id = :member_id
    """)
    result = await db.execute(select_sql, {"member_id": member_id})
    row = result.fetchone()

    if not row:
        return None

    snapshot_data = {
        "name": row.name,
        "type": row.type,
        "height": float(row.height) if row.height else None,
        "width": float(row.width) if row.width else None,
        "depth": float(row.depth) if row.depth else None,
        "pos_x": float(row.pos_x) if row.pos_x else None,
        "pos_y": float(row.pos_y) if row.pos_y else None,
        "pos_z": float(row.pos_z) if row.pos_z else None,
    }

    # スナップショット保存
    insert_sql = text("""
        INSERT INTO member_snapshots (member_id, user_id, project_id, snapshot_data)
        VALUES (:member_id, :user_id, :project_id, :snapshot_data)
        RETURNING id
    """)
    result = await db.execute(insert_sql, {
        "member_id": member_id,
        "user_id": user_id,
        "project_id": project_id,
        "snapshot_data": json.dumps(snapshot_data),
    })
    snapshot_id = result.scalar()
    await db.commit()

    return snapshot_id
