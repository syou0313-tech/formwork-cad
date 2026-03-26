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

from src.api.deps import get_current_user, get_db
from src.db.models import User

router = APIRouter()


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
):
    """操作履歴を取得"""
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
):
    """直前の操作を元に戻す"""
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


async def log_operation(
    db: AsyncSession,
    user_id: UUID,
    project_id: UUID,
    action_type: str,
    target_table: str,
    target_id: UUID,
    target_name: str = None,
    old_value: dict = None,
    new_value: dict = None,
    ai_instruction: str = None,
):
    """操作をログに記録"""
    # テーブル作成（存在しない場合）
    create_table = text("""
        CREATE TABLE IF NOT EXISTS operation_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL,
            project_id UUID NOT NULL,
            action_type VARCHAR(50),
            target_table VARCHAR(50),
            target_id UUID,
            target_name VARCHAR(255),
            old_value JSONB,
            new_value JSONB,
            ai_instruction TEXT,
            created_at TIMESTAMP DEFAULT NOW()
        );
    """)
    await db.execute(create_table)

    # ログを挿入
    insert_sql = text("""
        INSERT INTO operation_logs 
        (user_id, project_id, action_type, target_table, target_id, 
         target_name, old_value, new_value, ai_instruction)
        VALUES 
        (:user_id, :project_id, :action_type, :target_table, :target_id,
         :target_name, :old_value, :new_value, :ai_instruction)
    """)
    await db.execute(insert_sql, {
        "user_id": user_id,
        "project_id": project_id,
        "action_type": action_type,
        "target_table": target_table,
        "target_id": target_id,
        "target_name": target_name,
        "old_value": old_value,
        "new_value": new_value,
        "ai_instruction": ai_instruction,
    })
    await db.commit()
