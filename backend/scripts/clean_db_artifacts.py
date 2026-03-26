
import asyncio
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DB_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork")

async def clean():
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn: # Use begin() for transaction
        print("Dropping artifacts...")
        try:
            await conn.execute(text("DROP TABLE IF EXISTS members CASCADE"))
            print("Dropped members table")
        except Exception as e:
            print(f"Error dropping members: {e}")

        try:
            await conn.execute(text("DROP INDEX IF EXISTS idx_members_geometry"))
            print("Dropped idx_members_geometry")
        except Exception as e:
            print(f"Error dropping idx_members_geometry: {e}")
            
        try:
            await conn.execute(text("DROP INDEX IF EXISTS idx_members_net_geometry"))
            print("Dropped idx_members_net_geometry")
        except Exception as e:
            print(f"Error dropping idx_members_net_geometry: {e}")

        try:
            await conn.execute(text("DROP INDEX IF EXISTS idx_members_solid_geometry"))
            print("Dropped idx_members_solid_geometry")
        except Exception as e:
            print(f"Error dropping idx_members_solid_geometry: {e}")
            
        # Also drop other tables created by migration if they exist partially
        tables = ['background_tasks', 'organizations', 'users', 'invitations', 'projects', 'refresh_tokens', 'calculation_histories', 'floors', 'snapshots']
        for t in tables:
             await conn.execute(text(f"DROP TABLE IF EXISTS {t} CASCADE"))
             print(f"Dropped {t}")

        # Drop alembic version to force restart
        await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
        print("Dropped alembic_version")

    await engine.dispose()

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(clean())
