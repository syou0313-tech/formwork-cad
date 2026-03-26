"""
翔理論 - 実装検証スクリプト
SpatialCalculationServiceV2 の run_full_pipeline を実行し、
新しい「2D Snap + Extrude」ロジックが正常に動作するか確認する。
"""

import asyncio
import sys
import os
import time

sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

LOG_FILE = "scripts/verification_result.txt"

def log(msg):
    print(msg)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(msg + "\n")

async def verify():
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        f.write("")
        
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    log("=" * 70)
    log("翔理論 - 実装検証 (Service V2 Pipeline)")
    log("=" * 70)
    
    async with async_session() as db:
        # Get latest project
        res = await db.execute(text("SELECT id, name FROM projects ORDER BY created_at DESC LIMIT 1"))
        proj = res.fetchone()
        pid = proj.id
        
        log(f"Project: {proj.name}")
        log(f"ID: {pid}")
        
        # Run Pipeline
        log("\n【パイプライン実行開始】")
        try:
            result = await SpatialCalculationServiceV2.run_full_pipeline(db, pid)
            
            log(f"\n完了時間: {result['elapsed_seconds']:.2f} 秒")
            log(f"生成ポリゴン: {result['polygons_generated']}")
            log(f"生成ソリッド: {result['solids_generated']}")
            log(f"計算対象更新: {result['net_geometries_calculated']}")
            
            v = result['verification']
            log("\n【検証結果】")
            log(f"判定: {'PASSED' if v['is_valid'] else 'FAILED'}")
            log(f"Solid体積: {v['volume_solid']:.4f}")
            log(f"Net体積:   {v['volume_net']:.4f}")
            log(f"減算量:    {v['volume_difference']:.4f}")
            log(f"不正形状:  {v['invalid_geometry_count']}")
            
            for msg in v['messages']:
                log(f"  {msg}")
                
        except Exception as e:
            log(f"\nエラー発生: {e}")
            import traceback
            log(traceback.format_exc())

    log("\n検証終了。")

if __name__ == "__main__":
    asyncio.run(verify())
