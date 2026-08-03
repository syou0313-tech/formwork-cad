"""
操作ログ記録サービス

API 層から切り出した純粋なサービス関数。
ai_agent.py / operation_log API の両方から参照する。
"""
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession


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

    # old_value / new_value は JSONB。型を明示しないと asyncpg に dict がそのまま渡り
    #   asyncpg.exceptions.DataError: 'dict' object has no attribute 'encode'
    # で **記録そのものが失敗する**（2026-08-03 実測。text() は列の型を知らないため、
    # SQLAlchemy が dict → JSON 文字列へ変換する経路が働いていなかった）。
    # 変更前後の値を渡す呼び出し（ai_agent の UPDATE・補助項目の上書き）は
    # これに当たって監査ログを1件も残せていなかった。bindparam で型を与えて是正する
    insert_sql = text("""
        INSERT INTO operation_logs
        (user_id, project_id, action_type, target_table, target_id,
         target_name, old_value, new_value, ai_instruction)
        VALUES
        (:user_id, :project_id, :action_type, :target_table, :target_id,
         :target_name, :old_value, :new_value, :ai_instruction)
    """).bindparams(
        bindparam("old_value", type_=JSONB),
        bindparam("new_value", type_=JSONB),
    )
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
