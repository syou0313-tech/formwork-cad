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
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    assert_project_editable,
    get_current_org_id,
    get_current_user,
    get_db,
    mark_project_editable_guard,
    require_member_snapshot_project_editable,
)
from src.core.permissions import Role, has_permission
from src.db.models import Member, User
from src.services.member_evidence_review import invalidate_source_input
from src.services.ai_agent import AIAgentService, ActionPlan, ActionType

router = APIRouter()

# 確認トークンのキャッシュ（本番はRedis推奨）
_pending_actions: dict[str, dict] = {}


def _require_member_role(current_user: User) -> None:
    """部材書込系の役割チェック（members API と同一基準・2026-06-11 敵対レビュー指摘）

    AI エージェント経由（preview→execute / restore）は members を UPDATE するため、
    閲覧専用ロール（viewer）に許すと通常 members API では 403 の操作が通る
    書込権限昇格の抜け道になる
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=403,
            detail="AI エージェントで部材を変更する権限がありません",
        )


async def _verify_project_org(db: AsyncSession, project_id: UUID, org_id: UUID) -> None:
    """プロジェクトが自組織所属であることを検証（2026-06-11 セキュリティ第2弾）

    旧実装は project_id を無検証で受けており、認証済みであれば
    他組織のプロジェクトに対して AI 操作（preview→execute）を起点化できた
    """
    row = (await db.execute(
        text("SELECT 1 FROM projects WHERE id = :pid AND organization_id = :oid"),
        {"pid": str(project_id), "oid": str(org_id)},
    )).first()
    if not row:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")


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


@mark_project_editable_guard
async def require_pending_action_project_editable(
    request: ExecuteRequest,
    db: AsyncSession = Depends(get_db),
    org_id: UUID = Depends(get_current_org_id),
) -> Optional[UUID]:
    """確認トークンの中の project_id で編集可否を判定する（2026-08-03 段階4 是正）

    ## なぜ依存にしたか
    旧実装はこのルートだけ走査テストの EXEMPT に「project_id がボディの中にあり
    パス／クエリから解決できないため共通依存を付けられない」と書いて除外していた。
    実測では **承認（確定）済みの案件でも部材の寸法が書き換えられ**、
    人手ロック（is_locked）まで無視された。「共通依存を付けられない」は
    Depends の形の話であって、ガードを外してよい理由にならない。
    ボディを受け取る依存であれば同じ判定関数（deps.assert_project_editable）を通せる。

    トークンが無効・期限切れの場合はここでは判定せず None を返す
    （その診断はルート本体が 400 で返す。依存側で 404 にすると理由がすり替わる）。
    """
    pending = _pending_actions.get(request.confirmation_token)
    if not pending:
        return None
    project_id = UUID(pending["project_id"])
    await assert_project_editable(db, project_id, org_id)
    return project_id


@router.post("/ai-agent/preview", response_model=PreviewResponse)
async def preview_action(
    project_id: UUID,
    request: PreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    AI指示を解析してプレビューを生成（実行はしない）
    確認トークンを発行し、5分間有効
    """
    # 書込系の役割チェック＋自組織のプロジェクトであることを検証
    _require_member_role(current_user)
    await _verify_project_org(db, project_id, org_id)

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
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_pending_action_project_editable),
):
    """
    確認トークン付きで実行（プログラム強制）
    1. トークン検証
    2. 承認済みなら 409（require_pending_action_project_editable）
    3. スナップショット作成
    4. 実行（ロック済み部材は書き換えない）
    5. 履歴記録
    """
    _require_member_role(current_user)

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

    # 自組織のプロジェクトであることを再検証（多層防御）
    await _verify_project_org(db, project_id, org_id)

    # トークン消費（1回限り）
    del _pending_actions[token]

    # スナップショット作成
    snapshot_id = None
    if plan.action_type == ActionType.UPDATE and plan.target_id:
        snapshot_id = await create_snapshot(
            db, plan.target_id, current_user.id, project_id
        )

    # Keep indirect edits in the same transaction as invalidation. A later
    # edit back to the previous numeric value must not resurrect old proof.
    if plan.action_type == ActionType.UPDATE and plan.target_id and plan.field:
        member = (await db.execute(select(Member).where(Member.id == plan.target_id))).scalar_one_or_none()
        if member is not None and not member.is_locked and not member.is_locked_by_approval:
            invalidate_source_input(member)
            await db.flush()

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
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_member_snapshot_project_editable),
):
    """スナップショットから復元

    2026-06-11 セキュリティ第2弾:
    旧実装は認証のみで組織スコープがなく、他組織のスナップショットIDを
    指定すると他組織の部材を書き換えられた（クロステナント書込）。
    自組織のスナップショットに限定し、ロック済み（人間確定）部材は
    409 で拒否する（黙って確定値の根拠寸法を変えない）。
    """
    _require_member_role(current_user)

    # スナップショット取得（自組織のプロジェクトのものに限定）
    sql = text("""
        SELECT ms.member_id, ms.snapshot_data
        FROM member_snapshots ms
        JOIN projects p ON p.id = ms.project_id
        WHERE ms.id = :snapshot_id
          AND p.organization_id = :org_id
    """)
    result = await db.execute(sql, {"snapshot_id": snapshot_id, "org_id": str(org_id)})
    row = result.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="スナップショットが見つかりません")

    # 対象部材の存在・ロック状態を確認
    member_row = (await db.execute(
        text("SELECT COALESCE(is_locked, false) AS is_locked FROM members WHERE id = :mid"),
        {"mid": row.member_id},
    )).fetchone()
    if not member_row:
        raise HTTPException(status_code=404, detail="復元対象の部材が存在しません")
    if member_row.is_locked:
        raise HTTPException(
            status_code=409,
            detail="ロック済み（人間確定）の部材は復元できません。先にロックを解除してください",
        )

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
          AND COALESCE(is_locked, false) = false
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
    restored = (await db.execute(select(Member).where(Member.id == row.member_id)
                .execution_options(populate_existing=True))).scalar_one_or_none()
    if restored is not None:
        invalidate_source_input(restored)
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

    # 旧実装の falsy 判定（`if row.pos_x else None`）は 0.0 を None に潰し、
    # 原点付近の部材を復元すると NOT NULL 違反になっていた → is not None 判定へ是正
    def _f(v):
        return float(v) if v is not None else None

    snapshot_data = {
        "name": row.name,
        "type": row.type,
        "height": _f(row.height),
        "width": _f(row.width),
        "depth": _f(row.depth),
        "pos_x": _f(row.pos_x),
        "pos_y": _f(row.pos_y),
        "pos_z": _f(row.pos_z),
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
