"""
操作ログ API
Undo機能と操作履歴の管理
"""
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.db.models import Project, User

router = APIRouter()


async def verify_project_access(
    db: AsyncSession,
    project_id: UUID,
    org_id: UUID
) -> Project:
    """プロジェクトへのアクセス権限を検証 (IDOR対策)

    他組織のプロジェクトIDでも 404 を返す。「権限がない」(403) だと
    プロジェクトの存在自体が漏れるため、既存API（export/readiness/members）と
    同じく存在しないものとして扱う。
    """
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    return project


class OperationLog(BaseModel):
    """操作ログ"""
    id: str
    action_type: str  # UPDATE, INSERT, DELETE
    target_table: str  # members, openings
    target_id: str
    target_name: Optional[str] = None
    old_value: Optional[dict] = None
    new_value: Optional[dict] = None
    ai_instruction: Optional[str] = None
    user_email: str
    created_at: datetime


class UndoResult(BaseModel):
    """Undo結果"""
    success: bool
    message: str
    restored_value: Optional[dict] = None


@router.get("/operation-logs", response_model=list[OperationLog])
async def get_operation_logs(
    project_id: UUID,
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """操作履歴を取得"""
    await verify_project_access(db, project_id, org_id)

    # テーブルが存在しない場合は空リストを返す
    check_table = text("""
        SELECT EXISTS (
            SELECT FROM information_schema.tables 
            WHERE table_name = 'operation_logs'
        );
    """)
    result = await db.execute(check_table)
    if not result.scalar():
        return []

    sql = text("""
        SELECT 
            ol.id,
            ol.action_type,
            ol.target_table,
            ol.target_id,
            ol.target_name,
            ol.old_value,
            ol.new_value,
            ol.ai_instruction,
            u.email as user_email,
            ol.created_at
        FROM operation_logs ol
        JOIN users u ON ol.user_id = u.id
        WHERE ol.project_id = :project_id
        ORDER BY ol.created_at DESC
        LIMIT :limit
    """)

    result = await db.execute(sql, {"project_id": project_id, "limit": limit})
    rows = result.fetchall()

    return [
        OperationLog(
            id=str(row.id),
            action_type=row.action_type,
            target_table=row.target_table,
            target_id=str(row.target_id),
            target_name=row.target_name,
            old_value=row.old_value,
            new_value=row.new_value,
            ai_instruction=row.ai_instruction,
            user_email=row.user_email,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post("/operation-logs/undo", response_model=UndoResult)
async def undo_last_operation(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """直前の操作を元に戻す"""
    # 他組織のプロジェクトを起点にした部材書き換えを遮断する（DB更新の前に検証する）
    await verify_project_access(db, project_id, org_id)

    # テーブル存在チェック
    check_table = text("""
        SELECT EXISTS (
            SELECT FROM information_schema.tables 
            WHERE table_name = 'operation_logs'
        );
    """)
    result = await db.execute(check_table)
    if not result.scalar():
        return UndoResult(success=False, message="操作履歴がありません")

    # 直前の操作を取得
    sql = text("""
        SELECT id, action_type, target_table, target_id, old_value, new_value
        FROM operation_logs
        WHERE project_id = :project_id
        ORDER BY created_at DESC
        LIMIT 1
    """)
    result = await db.execute(sql, {"project_id": project_id})
    row = result.fetchone()

    if not row:
        return UndoResult(success=False, message="元に戻す操作がありません")

    # Undo実行
    try:
        if row.action_type == "UPDATE" and row.old_value:
            # 更新を元に戻す
            if row.target_table == "members":
                # old_valueからカラムを復元
                old = row.old_value
                update_sql = text("""
                    UPDATE members SET
                        height = COALESCE(:height, height),
                        width = COALESCE(:width, width),
                        depth = COALESCE(:depth, depth),
                        pos_x = COALESCE(:pos_x, pos_x),
                        pos_y = COALESCE(:pos_y, pos_y),
                        pos_z = COALESCE(:pos_z, pos_z),
                        name = COALESCE(:name, name)
                    WHERE id = :id
                """)
                await db.execute(update_sql, {
                    "id": row.target_id,
                    "height": old.get("height"),
                    "width": old.get("width"),
                    "depth": old.get("depth"),
                    "pos_x": old.get("pos_x"),
                    "pos_y": old.get("pos_y"),
                    "pos_z": old.get("pos_z"),
                    "name": old.get("name"),
                })
                await db.commit()

                # 操作ログを削除
                delete_sql = text("DELETE FROM operation_logs WHERE id = :id")
                await db.execute(delete_sql, {"id": row.id})
                await db.commit()

                return UndoResult(
                    success=True,
                    message="変更を元に戻しました",
                    restored_value=old
                )

        elif row.action_type == "INSERT":
            # 挿入を元に戻す（削除）
            _ALLOWED_TABLES = {"members", "openings"}
            if row.target_table not in _ALLOWED_TABLES:
                raise HTTPException(status_code=400, detail="無効なテーブル名です")
            delete_sql = text(f"DELETE FROM {row.target_table} WHERE id = :id")
            await db.execute(delete_sql, {"id": row.target_id})
            await db.commit()

            # 操作ログを削除
            delete_log = text("DELETE FROM operation_logs WHERE id = :id")
            await db.execute(delete_log, {"id": row.id})
            await db.commit()

            return UndoResult(success=True, message="追加を取り消しました")

        elif row.action_type == "DELETE" and row.old_value:
            # 削除を元に戻す（復元）
            # TODO: 復元ロジックを実装
            return UndoResult(success=False, message="削除の取り消しは未実装です")

        return UndoResult(success=False, message="この操作は元に戻せません")

    except Exception as e:
        await db.rollback()
        return UndoResult(success=False, message=f"エラー: {str(e)}")


from src.services.operation_log_service import log_operation  # noqa: F401
