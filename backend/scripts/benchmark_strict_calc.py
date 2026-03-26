"""
厳密積算ベンチマークスクリプト
計算時間を計測し、最適化効果を検証する
"""
import asyncio
import time
import sys
import os

# Add backend to path for imports
backend_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)
os.chdir(backend_path)

from sqlalchemy import text
from src.db.session import async_session_maker
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

async def run_benchmark():
    print("=" * 70)
    print("🚀 厳密積算ベンチマーク - 翔理論 Performance Test")
    print("=" * 70)
    
    async with async_session_maker() as db:
        # Get project ID
        result = await db.execute(text("""
            SELECT id, name FROM projects ORDER BY created_at DESC LIMIT 1
        """))
        project = result.fetchone()
        
        if not project:
            print("❌ No project found. Please seed the database first.")
            return
        
        project_id = project.id
        project_name = project.name
        
        # Count members
        member_count_result = await db.execute(text("""
            SELECT COUNT(*) FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid AND m.is_deleted = FALSE
        """), {"pid": project_id})
        member_count = member_count_result.scalar()
        
        print(f"\n📋 プロジェクト: {project_name}")
        print(f"📊 部材数: {member_count}")
        print("-" * 70)
        
        # Benchmark: Full Pipeline
        print("\n[1] Full Pipeline (厳密積算)")
        start_time = time.time()
        
        try:
            result = await SpatialCalculationServiceV2.run_full_pipeline(db, project_id)
            elapsed = time.time() - start_time
            
            print(f"    ⏱️  処理時間: {elapsed:.2f}秒")
            print(f"    📐 ポリゴン生成: {result.get('polygons_generated', 0)}件")
            print(f"    📦 ソリッド生成: {result.get('solids_generated', 0)}件")
            print(f"    🔧 Net Geometry: {result.get('net_geometries_calculated', 0)}件")
            print(f"    📏 型枠面積: {result.get('formwork_areas_calculated', 0)}件")
            
            verification = result.get('verification', {})
            print(f"    ✅ 検証結果: {'PASS' if verification.get('is_valid') else 'FAIL'}")
            
        except Exception as e:
            elapsed = time.time() - start_time
            print(f"    ❌ エラー発生: {e}")
            print(f"    ⏱️  経過時間: {elapsed:.2f}秒")
        
        # Get final formwork area
        area_result = await db.execute(text("""
            SELECT SUM(formwork_area) as total_area
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid AND m.is_deleted = FALSE
        """), {"pid": project_id})
        total_area = area_result.scalar() or 0
        
        print("-" * 70)
        print(f"\n📊 最終結果:")
        print(f"    型枠総面積: {total_area:.2f} m²")
        print(f"    部材当たり処理時間: {(elapsed / member_count * 1000):.2f} ms/部材")
        print(f"    目標達成: {'✅ 10秒以内' if elapsed <= 10 else '❌ 10秒超過'}")
        
        print("\n" + "=" * 70)
        print("ベンチマーク完了")
        print("=" * 70)
        
        return {
            "project_name": project_name,
            "member_count": member_count,
            "elapsed_seconds": elapsed,
            "total_area": float(total_area),
            "ms_per_member": elapsed / member_count * 1000
        }

if __name__ == "__main__":
    asyncio.run(run_benchmark())
