import asyncio
from sqlalchemy import text
from app.db.database import async_session_maker

async def reset_data():
    async with async_session_maker() as session:
        async with session.begin():
            # Truncate tables to remove old data
            # Using CASCADE to handle foreign keys if necessary, primarily for MemberMaster linking
            # However, spatial_tables have FK to member_master. 
            # If we want to clean everything clean, we should delete spatial tables first.
            
            print("Cleaning spatial tables...")
            await session.execute(text("TRUNCATE TABLE spatial_columns RESTART IDENTITY CASCADE"))
            await session.execute(text("TRUNCATE TABLE spatial_beams RESTART IDENTITY CASCADE"))
            await session.execute(text("TRUNCATE TABLE spatial_walls RESTART IDENTITY CASCADE"))
            await session.execute(text("TRUNCATE TABLE spatial_slabs RESTART IDENTITY CASCADE"))
            
            # Optionally clean member_master if we want a full reset, but user said "old data".
            # If we keep member_master, we might have orphans if we just delete spatial.
            # But verify_ai_pipeline creates NEW MemberMaster.
            # So let's clean MemberMaster too to avoid confusion.
            print("Cleaning member_master...")
            await session.execute(text("TRUNCATE TABLE member_master RESTART IDENTITY CASCADE"))
            
        print("Reset complete.")

if __name__ == "__main__":
    asyncio.run(reset_data())
