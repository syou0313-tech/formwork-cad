
import asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings
from src.db.models import Member
from geoalchemy2 import WKTElement
from shapely.geometry import box

# DB接続設定
DB_URL = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")

TARGETS = ["D1", "D2", "W13", "W7", "W8", "W9", "W12"]

async def patch_orientations():
    print(f"Connecting to DB: {DB_URL}")
    engine = create_async_engine(DB_URL, echo=True)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as session:
        # ターゲット部材を検索 (全ての階で検索)
        for name in TARGETS:
            result = await session.execute(select(Member).where(Member.name == name))
            members = result.scalars().all()
            
            if not members:
                print(f"Member '{name}' not found.")
                continue

            for member in members:
                if member.width > member.depth:
                    print(f"Patching {member.name} (ID: {member.id})...")
                    print(f"  Before: Width={member.width}, Depth={member.depth}")

                    # Swap
                    member.width, member.depth = member.depth, member.width
                    
                    # Geometry Update (Using Correct Field: pos_y for Y)
                    width = member.width
                    depth = member.depth
                    minx = member.pos_x - width / 2
                    maxx = member.pos_x + width / 2
                    miny = member.pos_y - depth / 2
                    maxy = member.pos_y + depth / 2
                    
                    polygon = box(minx, miny, maxx, maxy)
                    member.geometry = WKTElement(polygon.wkt, srid=0)
                else:
                    print(f"Skipping {member.name} (Already correct: {member.width} x {member.depth})")
        
        await session.commit()
        print("Bulk patch complete.")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(patch_orientations())
