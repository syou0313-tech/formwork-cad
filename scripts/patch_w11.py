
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

async def patch_w11():
    print(f"Connecting to DB: {DB_URL}")
    engine = create_async_engine(DB_URL, echo=True)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as session:
        # W11を検索
        result = await session.execute(select(Member).where(Member.name == "W11"))
        members = result.scalars().all()
        
        if not members:
            print("W11 not found in DB.")
            return

        print(f"Found {len(members)} 'W11' members.")

        for member in members:
            print(f"Patching W11 (ID: {member.id})...")
            # 現在の値を表示
            print(f"  Before: Width={member.width}, Depth={member.depth}")

            # 値をスワップ (Width=0.1, Depth=1.8に固定)
            # 向きを修正: 壁厚(Width)=0.1, 長さ(Depth)=1.8 (Y方向)
            member.width = 0.1
            member.depth = 1.8
            
            # Geometry更新 (正しいロジック: pos_x, pos_y を使用)
            width = member.width
            depth = member.depth
            minx = member.pos_x - width / 2
            maxx = member.pos_x + width / 2
            miny = member.pos_y - depth / 2
            maxy = member.pos_y + depth / 2
            
            polygon = box(minx, miny, maxx, maxy)
            member.geometry = WKTElement(polygon.wkt, srid=0)
        
        await session.commit()
        print("Patch complete.")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(patch_w11())
