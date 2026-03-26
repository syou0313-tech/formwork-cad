"""
パフォーマンス測定スクリプト
Phase 1 最適化の効果を検証

翔理論準拠:
- 計算時間の正確な測定
- 従来版との比較
- キャッシュ効果の検証
"""
import asyncio
import time
import sys
import os
from uuid import UUID

# パス設定: srcモジュールをインポート可能にする
sys.path.append(os.getcwd())
sys.path.append("/app")

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker


# DB接続設定（Docker内部用）
DATABASE_URL = "postgresql+asyncpg://postgres:postgres@db:5432/formwork"


async def get_session():
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return async_session


async def get_project_with_most_members(db: AsyncSession) -> dict:
    """最も部材数が多いプロジェクトを取得"""
    sql = text("""
        SELECT p.id, p.name, COUNT(m.id) as member_count
        FROM projects p
        JOIN floors f ON f.project_id = p.id
        JOIN members m ON m.floor_id = f.id
        WHERE m.solid_geometry IS NOT NULL
        GROUP BY p.id, p.name
        ORDER BY member_count DESC
        LIMIT 1
    """)
    result = await db.execute(sql)
    row = result.first()
    if row:
        return {"id": row[0], "name": row[1], "member_count": row[2]}
    return None


async def measure_legacy_pipeline(db: AsyncSession, project_id: UUID) -> dict:
    """従来版パイプラインの計測"""
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    print("\n=== 従来版パイプライン ===")
    start = time.perf_counter()

    # Step 1: ネットジオメトリ計算
    step1_start = time.perf_counter()
    n_upd = await SpatialCalculationServiceV2.calculate_net_geometries_optimized(
        db, project_id
    )
    step1_time = time.perf_counter() - step1_start
    print(f"  Step 1 (Net Geometry): {step1_time:.2f}秒")

    await db.rollback()
    await db.begin()

    # Step 2: 型枠面積計算
    step2_start = time.perf_counter()
    f_count = await SpatialCalculationServiceV2.calculate_formwork_areas(
        db, project_id
    )
    step2_time = time.perf_counter() - step2_start
    print(f"  Step 2 (Formwork Area): {step2_time:.2f}秒")

    total = time.perf_counter() - start
    print(f"  Total: {total:.2f}秒")

    return {
        "mode": "legacy",
        "total_seconds": total,
        "net_geometry_seconds": step1_time,
        "formwork_area_seconds": step2_time,
        "net_updated": n_upd,
        "formwork_updated": f_count
    }


async def measure_optimized_pipeline(
    db: AsyncSession,
    project_id: UUID,
    force_recalc: bool = True
) -> dict:
    """最適化版パイプラインの計測"""
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    mode_str = "強制再計算" if force_recalc else "キャッシュ優先"
    print(f"\n=== 最適化版パイプライン ({mode_str}) ===")
    start = time.perf_counter()

    result = await SpatialCalculationServiceV2.run_optimized_pipeline(
        db=db,
        project_id=project_id,
        task_id=f"test-{int(time.time())}",
        force_recalc=force_recalc
    )

    total = time.perf_counter() - start
    print(f"  Total: {total:.2f}秒")
    print(f"  Mode: {result.get('mode')}")
    print(f"  Skipped: {result.get('skipped', False)}")

    return {
        "mode": "optimized" if force_recalc else "optimized_cached",
        "total_seconds": total,
        "result": result
    }


async def verify_cache_hit(db: AsyncSession, project_id: UUID) -> dict:
    """キャッシュヒット検証"""
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    print("\n=== キャッシュヒット検証 ===")
    result = await SpatialCalculationServiceV2.check_cache_hit(db, project_id)
    print(f"  Total: {result['total']}")
    print(f"  Cache Hit: {result['cache_hit']}")
    print(f"  Skip Calculation: {result['skip_calculation']}")
    return result


async def run_benchmark():
    """ベンチマーク実行"""
    print("=" * 60)
    print("翔理論 Phase 1 パフォーマンス測定")
    print("=" * 60)

    async_session = await get_session()

    async with async_session() as db:
        # 対象プロジェクト取得
        project = await get_project_with_most_members(db)
        if not project:
            print("ERROR: 部材を持つプロジェクトが見つかりません")
            return

        print(f"\n対象プロジェクト: {project['name']}")
        print(f"部材数: {project['member_count']}")
        project_id = UUID(str(project['id']))

        # === テスト 1: キャッシュクリア状態 ===
        # ハッシュをクリア
        await db.execute(text("""
            UPDATE members m SET geometry_hash = NULL
            FROM floors f WHERE m.floor_id = f.id AND f.project_id = :pid
        """), {"pid": str(project_id)})
        await db.commit()

        # 従来版測定
        await db.begin()
        legacy_result = await measure_legacy_pipeline(db, project_id)
        await db.rollback()

        # 最適化版測定（強制再計算）
        await db.begin()
        optimized_result = await measure_optimized_pipeline(db, project_id, force_recalc=True)
        await db.commit()

        # === テスト 2: キャッシュ有効状態 ===
        cache_status = await verify_cache_hit(db, project_id)

        # キャッシュ優先で再実行
        await db.begin()
        cached_result = await measure_optimized_pipeline(db, project_id, force_recalc=False)
        await db.commit()

        # === 結果サマリー ===
        print("\n" + "=" * 60)
        print("結果サマリー")
        print("=" * 60)
        print(f"\n部材数: {project['member_count']}")
        print(f"\n従来版:        {legacy_result['total_seconds']:.2f}秒")
        print(f"最適化版:      {optimized_result['total_seconds']:.2f}秒")
        print(f"キャッシュ時:  {cached_result['total_seconds']:.2f}秒")

        if legacy_result['total_seconds'] > 0:
            improvement = ((legacy_result['total_seconds'] - optimized_result['total_seconds'])
                           / legacy_result['total_seconds'] * 100)
            cache_improvement = ((legacy_result['total_seconds'] - cached_result['total_seconds'])
                                 / legacy_result['total_seconds'] * 100)
            print(f"\n改善率 (最適化): {improvement:.1f}%")
            print(f"改善率 (キャッシュ): {cache_improvement:.1f}%")


if __name__ == "__main__":
    asyncio.run(run_benchmark())
