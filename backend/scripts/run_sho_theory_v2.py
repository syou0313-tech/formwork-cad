"""
翔理論 v2.0 空間計算パイプラインテスト

このスクリプトは新しい最適化済み空間計算サービスをテストします。
"""

import asyncio
import sys
import os
import time
import json

sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

async def run_test():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        # Get latest project
        res = await db.execute(text("SELECT id, name FROM projects ORDER BY created_at DESC LIMIT 1"))
        proj = res.fetchone()
        
        if not proj:
            print("No project found!")
            return
        
        print(f"=" * 60)
        print(f"翔理論 v2.0 空間計算パイプライン")
        print(f"=" * 60)
        print(f"Project: {proj.name}")
        print(f"ID: {proj.id}")
        print(f"=" * 60)
        
        # Run the full pipeline
        start = time.time()
        result = await SpatialCalculationServiceV2.run_full_pipeline(db, proj.id)
        elapsed = time.time() - start
        
        print(f"\n" + "=" * 60)
        print(f"結果サマリー")
        print(f"=" * 60)
        print(f"Session ID: {result['session_id']}")
        print(f"2Dポリゴン生成: {result['polygons_generated']}")
        print(f"3Dソリッド生成: {result['solids_generated']}")
        print(f"Net Geometry計算: {result['net_geometries_calculated']}")
        print(f"")
        print(f"【検証結果】")
        v = result['verification']
        print(f"  状態: {'✓ PASSED' if v['is_valid'] else '✗ FAILED'}")
        print(f"  Solid総体積: {v['volume_solid']:.4f} m³")
        print(f"  Net総体積:   {v['volume_net']:.4f} m³")
        print(f"  減算量:      {v['volume_difference']:.4f} m³")
        print(f"  無効形状:    {v['invalid_geometry_count']}")
        print(f"")
        for msg in v['messages']:
            print(f"  {msg}")
        print(f"")
        print(f"総実行時間: {elapsed:.2f} 秒")
        print(f"=" * 60)
        
        # Save result to JSON
        with open("scripts/sho_theory_result.json", "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"結果を scripts/sho_theory_result.json に保存しました。")

if __name__ == "__main__":
    asyncio.run(run_test())
