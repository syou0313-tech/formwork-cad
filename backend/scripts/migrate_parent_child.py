"""
翔理論: 親子関係フィールドをMemberテーブルに追加するマイグレーション
- parent_member_id: 親部材のID（NULLなら独立部材）
- offset_from_parent_x/y/z: 親を基準とした相対座標
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import text
from src.db.session import async_session_maker


async def migrate():
    print("=== Migrating: Adding parent-child relationship fields ===")
    
    async with async_session_maker() as db:
        try:
            # Check if columns already exist
            check_sql = """
                SELECT column_name 
                FROM information_schema.columns 
                WHERE table_name = 'members' AND column_name = 'parent_member_id'
            """
            result = await db.execute(text(check_sql))
            if result.scalar():
                print("✅ Columns already exist. Skipping migration.")
                return

            # Add new columns
            alter_statements = [
                """
                ALTER TABLE members 
                ADD COLUMN IF NOT EXISTS parent_member_id UUID 
                REFERENCES members(id) ON DELETE SET NULL
                """,
                """
                ALTER TABLE members 
                ADD COLUMN IF NOT EXISTS offset_from_parent_x FLOAT
                """,
                """
                ALTER TABLE members 
                ADD COLUMN IF NOT EXISTS offset_from_parent_y FLOAT
                """,
                """
                ALTER TABLE members 
                ADD COLUMN IF NOT EXISTS offset_from_parent_z FLOAT
                """,
            ]
            
            for stmt in alter_statements:
                await db.execute(text(stmt))
                print(f"  ✓ Executed: {stmt.strip()[:60]}...")
            
            await db.commit()
            print("✅ Migration complete!")
            
        except Exception as e:
            await db.rollback()
            print(f"❌ Migration failed: {e}")
            raise


if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(migrate())
