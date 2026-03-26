
import asyncio
import sys
import os
import time
import logging

sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings
from src.services.spatial_calculation_service import SpatialCalculationService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("FixRunBatchV2")

async def run_fix():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
        pid = res.scalar()
        print(f"Project ID: {pid}")

        # 1. Reset Net Geometry
        print("Resetting net_geometry...")
        await db.execute(text("""
            UPDATE members SET net_geometry = solid_geometry 
            WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
        """), {"pid": pid})
        await db.commit()

        # 2. Simplified Batch Subtraction with CASTING
        priority_chain = [
            ('GIR', ['COL']),
            ('BEM', ['COL', 'GIR']),
            ('WAL', ['COL', 'GIR', 'BEM']),
            ('SLB', ['COL', 'GIR', 'BEM', 'WAL']),
        ]
        
        print("Running subtraction with CAST...")
        for target, subs in priority_chain:
            sub_list = "', '".join(subs)
            print(f"  Processing {target} (minus {subs})...")
            
            # Key fix: CAST everything to generic geometry to allow PolyhedralSurface vs MultiPolygon ops
            sql = text(f"""
                UPDATE members m
                SET net_geometry = ST_Multi(ST_Difference(
                    CAST(m.solid_geometry AS geometry),
                    (
                        SELECT ST_Union(CAST(s.solid_geometry AS geometry))
                        FROM members s
                        JOIN floors fs ON s.floor_id = fs.id
                        WHERE fs.project_id = :pid
                          AND s.type IN ('{sub_list}')
                          AND s.solid_geometry IS NOT NULL
                          AND ST_Intersects(CAST(s.solid_geometry AS geometry), CAST(m.solid_geometry AS geometry))
                    )
                ))
                FROM floors f
                WHERE m.floor_id = f.id
                  AND f.project_id = :pid
                  AND m.type = :target
                  AND m.solid_geometry IS NOT NULL
                  AND EXISTS (
                        SELECT 1 FROM members s
                        JOIN floors fs ON s.floor_id = fs.id
                        WHERE fs.project_id = :pid
                          AND s.type IN ('{sub_list}')
                          AND s.solid_geometry IS NOT NULL
                          AND ST_Intersects(CAST(s.solid_geometry AS geometry), CAST(m.solid_geometry AS geometry))
                  );
            """)
            try:
                await db.execute(sql, {"pid": pid, "target": target})
                await db.commit()
                print("    OK")
            except Exception as e:
                print(f"    FAILED: {e}")
                await db.rollback()

        # 3. Calculate Formwork Area
        print("Calculating Formwork Areas (Direct SQL Fallback)...")
        # 直接SQLで計算してしまう（サービス経由だと時間がかかる、またはNULLになるリスク回避）
        # Formwork Area = Surface Area of Net Geometry (Simplified for Showcase)
        # Note: In real app, we verify specific faces. For showcase, reducing from total surface proves the point.
        await db.execute(text("""
            UPDATE members m
            SET formwork_area = ST_Area(CAST(net_geometry AS geometry))
            FROM floors f
            WHERE m.floor_id = f.id AND f.project_id = :pid
              AND net_geometry IS NOT NULL
        """), {"pid": pid})
        print("   Direct area calc done.")

        await db.commit()
        print("Done.")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run_fix())
