"""
翔理論検証: 「面 vs 立体」減算テスト
Solid-Solid ではなく Surface-Solid で安定した計算が可能か検証
"""
import asyncio
import sys
import os
import time

current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, '..'))
sys.path.insert(0, project_root)

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings


async def test_surface_vs_solid():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    print("=" * 70)
    print("翔理論検証: 「面 vs 立体」減算テスト")
    print("=" * 70)

    async with async_session() as db:
        # =====================================================
        # TEST 1: 基本テスト - 面から立体を引く
        # =====================================================
        print("\n[TEST 1] 基本: 面 (Polygon) vs 立体 (Solid)")
        print("-" * 50)
        
        # 2x2の正方形面 (Z=1の平面上)
        # 1x1の立方体 (0.5,0.5,0 ~ 1.5,1.5,2) が交差
        
        sql = text("""
            WITH 
            target_surface AS (
                -- 2x2 の正方形面 (Z=1)
                SELECT ST_GeomFromText('POLYGON((0 0 1, 2 0 1, 2 2 1, 0 2 1, 0 0 1))') as geom
            ),
            subtractor_solid AS (
                -- 1x1x2 の直方体 (0.5,0.5,0 ~ 1.5,1.5,2)
                SELECT ST_MakeSolid(ST_Extrude(
                    ST_GeomFromText('POLYGON((0.5 0.5, 1.5 0.5, 1.5 1.5, 0.5 1.5, 0.5 0.5))'),
                    0, 0, 2
                )) as geom
            )
            SELECT 
                'Input Info' as step,
                ST_Area(ts.geom) as surface_area,
                ST_IsSolid(ss.geom) as solid_is_valid,
                ST_3DIntersects(ts.geom, ss.geom) as intersects
            FROM target_surface ts, subtractor_solid ss
        """)
        
        try:
            res = await db.execute(sql)
            info = res.fetchone()
            print(f"  ターゲット面積: {info.surface_area}")
            print(f"  サブトラクタ IsSolid: {info.solid_is_valid}")
            print(f"  交差判定: {info.intersects}")
        except Exception as e:
            print(f"  [ERROR] {e}")
            await db.rollback()
            return

        # 実際の減算テスト
        print("\n  → CG_3DDifference(面, 立体) 実行...")
        
        sql_diff = text("""
            WITH 
            target_surface AS (
                SELECT ST_GeomFromText('POLYGON((0 0 1, 2 0 1, 2 2 1, 0 2 1, 0 0 1))') as geom
            ),
            subtractor_solid AS (
                SELECT ST_MakeSolid(ST_Extrude(
                    ST_GeomFromText('POLYGON((0.5 0.5, 1.5 0.5, 1.5 1.5, 0.5 1.5, 0.5 0.5))'),
                    0, 0, 2
                )) as geom
            )
            SELECT 
                ST_GeometryType(CG_3DDifference(ts.geom, ss.geom)) as result_type,
                ST_Area(CG_3DDifference(ts.geom, ss.geom)) as result_area,
                ST_NPoints(CG_3DDifference(ts.geom, ss.geom)) as num_points
            FROM target_surface ts, subtractor_solid ss
        """)
        
        try:
            start = time.time()
            res = await db.execute(sql_diff)
            elapsed = time.time() - start
            diff_info = res.fetchone()
            print(f"  結果タイプ: {diff_info.result_type}")
            print(f"  結果面積: {diff_info.result_area} (期待値: 4.0 - 1.0 = 3.0)")
            print(f"  頂点数: {diff_info.num_points}")
            print(f"  実行時間: {elapsed:.3f} 秒")
            print("  [SUCCESS] 面から立体を引く演算が成功！")
        except Exception as e:
            print(f"  [ERROR] CG_3DDifference(面, 立体) 失敗: {e}")
            await db.rollback()
            
            # Fallback: ST_Difference (2D) を試す
            print("\n  → Fallback: ST_Difference(3D) を試行...")
            
            sql_fallback = text("""
                WITH 
                target_surface AS (
                    SELECT ST_GeomFromText('POLYGON((0 0 1, 2 0 1, 2 2 1, 0 2 1, 0 0 1))') as geom
                ),
                subtractor_solid AS (
                    SELECT ST_MakeSolid(ST_Extrude(
                        ST_GeomFromText('POLYGON((0.5 0.5, 1.5 0.5, 1.5 1.5, 0.5 1.5, 0.5 0.5))'),
                        0, 0, 2
                    )) as geom
                )
                SELECT 
                    ST_GeometryType(ST_3DDifference(ts.geom, ss.geom)) as result_type
                FROM target_surface ts, subtractor_solid ss
            """)
            try:
                res = await db.execute(sql_fallback)
                fi = res.fetchone()
                print(f"  ST_3DDifference 結果: {fi.result_type}")
            except Exception as e2:
                print(f"  [ERROR] ST_3DDifference も失敗: {e2}")
                await db.rollback()

        # =====================================================
        # TEST 2: 柱の側面から梁のソリッドを引く
        # =====================================================
        print("\n[TEST 2] 実用: 柱側面 vs 梁ソリッド")
        print("-" * 50)
        
        sql_practical = text("""
            WITH 
            -- 柱: 0.8m x 0.8m, 高さ3m, 底面Z=0
            col_base AS (
                SELECT ST_ReducePrecision(
                    ST_GeomFromText('POLYGON((0 0, 0.8 0, 0.8 0.8, 0 0.8, 0 0))'),
                    0.0001
                ) as geom
            ),
            col_side_x1 AS (
                -- X=0 の側面 (0,0,0) -> (0,0.8,0) -> (0,0.8,3) -> (0,0,3)
                SELECT ST_GeomFromText('POLYGON((0 0 0, 0 0.8 0, 0 0.8 3, 0 0 3, 0 0 0))') as geom
            ),
            -- 梁: 0.4m x 2m, 高さ0.6m, 底面Z=2.4 (柱の上部に接続)
            beam_solid AS (
                SELECT ST_MakeSolid(ST_Extrude(
                    ST_ReducePrecision(
                        ST_GeomFromText('POLYGON((-0.5 0.2, 1.5 0.2, 1.5 0.6, -0.5 0.6, -0.5 0.2))'),
                        0.0001
                    ),
                    0, 0, 0.6
                )) as geom,
                ST_Translate(
                    ST_MakeSolid(ST_Extrude(
                        ST_ReducePrecision(
                            ST_GeomFromText('POLYGON((-0.5 0.2, 1.5 0.2, 1.5 0.6, -0.5 0.6, -0.5 0.2))'),
                            0.0001
                        ),
                        0, 0, 0.6
                    )),
                    0, 0, 2.4
                ) as geom_translated
            )
            SELECT 
                'Column side X=0' as description,
                ST_Area(col_side_x1.geom) as original_area,
                ST_3DIntersects(col_side_x1.geom, beam_solid.geom_translated) as intersects_beam
            FROM col_side_x1, beam_solid
        """)
        
        try:
            res = await db.execute(sql_practical)
            info = res.fetchone()
            print(f"  側面（元）面積: {info.original_area}")
            print(f"  梁との交差: {info.intersects_beam}")
        except Exception as e:
            print(f"  [ERROR] {e}")
            await db.rollback()

        # =====================================================
        # TEST 3: ST_ReducePrecision の効果
        # =====================================================
        print("\n[TEST 3] ST_ReducePrecision の効果")
        print("-" * 50)
        
        sql_precision = text("""
            WITH 
            raw_extrude AS (
                SELECT ST_MakeSolid(ST_Extrude(
                    ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'),
                    0, 0, 1
                )) as geom
            ),
            reduced_extrude AS (
                SELECT ST_MakeSolid(ST_Extrude(
                    ST_ReducePrecision(
                        ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'),
                        0.0001
                    ),
                    0, 0, 1
                )) as geom
            )
            SELECT 
                ST_IsSolid(raw.geom) as raw_is_solid,
                ST_IsSolid(reduced.geom) as reduced_is_solid,
                ST_Volume(raw.geom) as raw_volume,
                ST_Volume(reduced.geom) as reduced_volume
            FROM raw_extrude raw, reduced_extrude reduced
        """)
        
        try:
            res = await db.execute(sql_precision)
            info = res.fetchone()
            print(f"  Raw IsSolid: {info.raw_is_solid}")
            print(f"  Reduced IsSolid: {info.reduced_is_solid}")
            print(f"  Raw Volume: {info.raw_volume}")
            print(f"  Reduced Volume: {info.reduced_volume}")
            
            if info.reduced_is_solid and not info.raw_is_solid:
                print("  [BREAKTHROUGH] ReducePrecision がソリッド化を改善！")
        except Exception as e:
            print(f"  [ERROR] {e}")
            await db.rollback()

        print("\n" + "=" * 70)
        print("テスト完了")
        print("=" * 70)


if __name__ == "__main__":
    asyncio.run(test_surface_vs_solid())
