
import asyncio
import sys
import os
import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# パス設定
sys.path.append(os.getcwd())
try:
    from src.config import settings
except ImportError:
    sys.path.append(os.path.join(os.getcwd(), "backend"))
    from src.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("VerifyAccuracy")

async def verify():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        # プロジェクト取得
        res = await db.execute(text("SELECT id, name FROM projects ORDER BY created_at DESC LIMIT 1"))
        proj = res.fetchone()
        if not proj:
            print("No project found.")
            return

        print(f"Verifying Project: {proj.name}")
        
        # 部材ごとの面積取得
        sql = text("""
            SELECT 
                m.type,
                m.name,
                m.width,
                m.depth,
                m.height,
                ST_Area(m.solid_geometry) as total_surface,
                ST_Area(m.net_geometry) as net_surface,
                m.formwork_area
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
            ORDER BY m.type, m.name
        """)
        
        res = await db.execute(sql, {"pid": proj.id})
        rows = res.fetchall()
        
        print("\n--- Member Accuracy Report ---")
        print(f"{'Type':<5} {'Name':<10} {'Size(WxDxH)':<15} {'Total(m2)':<10} {'Net(m2)':<10} {'Formwork(m2)':<12} {'Reduced(m2)':<12}")
        print("-" * 80)
        
        counts = {}
        total_fw = 0.0
        
        for r in rows:
            size_str = f"{r.width}x{r.depth}x{r.height}"
            total = float(r.total_surface) if r.total_surface else 0.0
            net = float(r.net_surface) if r.net_surface else 0.0
            fw = float(r.formwork_area) if r.formwork_area else 0.0 # もしNULLなら0
            
            # Formwork AreaがNULLの場合、net_surfaceやtotalから推測（ロジックによる）
            # ここでは単純にDBの値を見る
            
            reduced = total - net
            
            print(f"{r.type:<5} {r.name:<10} {size_str:<15} {total:<10.2f} {net:<10.2f} {fw:<12.2f} {reduced:<12.2f}")
            
            counts[r.type] = counts.get(r.type, 0) + 1
            total_fw += fw
            
        print("-" * 80)
        print(f"Total Formwork Area: {total_fw:.2f} m2")
        print(f"Member Counts: {counts}")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify())
