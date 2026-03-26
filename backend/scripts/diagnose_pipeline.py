"""
Clean Solid 生成パイプライン - 段階別診断
各ステップで何が起きているかを詳細に調査
"""
import asyncio
import sys
import os

current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, '..'))
sys.path.insert(0, project_root)

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings


async def diagnose_pipeline():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    print("=" * 80)
    print("Clean Solid 生成パイプライン - 段階別診断")
    print("=" * 80)

    async with async_session() as db:
        pid = "e4efa319-2b61-446b-a56b-04e7a2be3d96"

        # ========================================
        # STEP 1: 2D geometry の状態確認
        # ========================================
        print("\n[STEP 1] 2D geometry (元データ) の検証")
        print("-" * 60)

        sql = text("""
            SELECT 
                m.id,
                m.name,
                m.type,
                ST_GeometryType(m.geometry) as geom_type,
                ST_IsValid(m.geometry) as is_valid,
                ST_IsValidReason(m.geometry) as valid_reason,
                ST_NPoints(m.geometry) as num_points,
                ST_Area(m.geometry) as area
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND m.geometry IS NOT NULL
            ORDER BY m.type, m.name
            LIMIT 20
        """)
        res = await db.execute(sql, {"pid": pid})
        rows = res.fetchall()

        invalid_2d = []
        print(f"  {'Name':<15} | {'Type':<4} | {'GeomType':<12} | Valid | Points | Area")
        print("-" * 75)
        for r in rows:
            valid_str = "YES" if r.is_valid else "NO"
            print(f"  {r.name[:15]:<15} | {r.type:<4} | {r.geom_type:<12} | {valid_str:<5} | {r.num_points:>6} | {r.area:.4f}")
            if not r.is_valid:
                invalid_2d.append((r.name, r.valid_reason))

        if invalid_2d:
            print(f"\n  [WARNING] 無効な2Dジオメトリ: {len(invalid_2d)}件")
            for name, reason in invalid_2d[:5]:
                print(f"    - {name}: {reason}")

        # ========================================
        # STEP 2: ST_SnapToGrid の効果確認
        # ========================================
        print("\n[STEP 2] ST_SnapToGrid(geometry, 0.001) の効果")
        print("-" * 60)

        sql = text("""
            SELECT 
                m.name,
                m.type,
                ST_IsValid(m.geometry) as orig_valid,
                ST_IsValid(ST_SnapToGrid(m.geometry, 0.001)) as snapped_valid,
                ST_NPoints(m.geometry) as orig_points,
                ST_NPoints(ST_SnapToGrid(m.geometry, 0.001)) as snapped_points
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND m.geometry IS NOT NULL
            LIMIT 10
        """)
        res = await db.execute(sql, {"pid": pid})
        rows = res.fetchall()

        print(f"  {'Name':<15} | {'Type':<4} | Orig Valid | Snapped Valid | Orig Pts | Snap Pts")
        print("-" * 80)
        for r in rows:
            print(f"  {r.name[:15]:<15} | {r.type:<4} | {str(r.orig_valid):<10} | {str(r.snapped_valid):<13} | {r.orig_points:>8} | {r.snapped_points:>8}")

        # ========================================
        # STEP 3: ST_MakeValid の効果確認
        # ========================================
        print("\n[STEP 3] ST_MakeValid(ST_SnapToGrid(...)) の効果")
        print("-" * 60)

        sql = text("""
            SELECT 
                m.name,
                m.type,
                ST_IsValid(ST_MakeValid(ST_SnapToGrid(m.geometry, 0.001))) as final_valid,
                ST_GeometryType(ST_MakeValid(ST_SnapToGrid(m.geometry, 0.001))) as final_type
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND m.geometry IS NOT NULL
              AND NOT ST_IsValid(ST_SnapToGrid(m.geometry, 0.001))
            LIMIT 10
        """)
        res = await db.execute(sql, {"pid": pid})
        rows = res.fetchall()

        if rows:
            print("  SnapToGrid後も無効 → MakeValid適用後:")
            for r in rows:
                print(f"    {r.name}: Valid={r.final_valid}, Type={r.final_type}")
        else:
            print("  [OK] SnapToGrid後に無効なジオメトリなし")

        # ========================================
        # STEP 4: ST_Extrude の結果確認
        # ========================================
        print("\n[STEP 4] ST_Extrude 結果の検証")
        print("-" * 60)

        sql = text("""
            SELECT 
                m.name,
                m.type,
                m.height,
                ST_GeometryType(
                    ST_Extrude(
                        ST_MakeValid(ST_SnapToGrid(m.geometry, 0.001)),
                        0, 0, GREATEST(COALESCE(m.height, 3.0), 0.001)
                    )
                ) as extruded_type,
                ST_IsSolid(
                    ST_Extrude(
                        ST_MakeValid(ST_SnapToGrid(m.geometry, 0.001)),
                        0, 0, GREATEST(COALESCE(m.height, 3.0), 0.001)
                    )
                ) as is_solid_before_make
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND m.geometry IS NOT NULL
            LIMIT 15
        """)
        res = await db.execute(sql, {"pid": pid})
        rows = res.fetchall()

        print(f"  {'Name':<15} | {'Type':<4} | Height | Extruded Type      | IsSolid (before MakeSolid)")
        print("-" * 85)
        for r in rows:
            h = f"{r.height:.2f}" if r.height else "NULL"
            print(f"  {r.name[:15]:<15} | {r.type:<4} | {h:<6} | {r.extruded_type:<18} | {r.is_solid_before_make}")

        # ========================================
        # STEP 5: ST_MakeSolid の結果確認
        # ========================================
        print("\n[STEP 5] ST_MakeSolid 後の検証")
        print("-" * 60)

        sql = text("""
            SELECT 
                m.name,
                m.type,
                ST_IsSolid(
                    ST_MakeSolid(
                        ST_Extrude(
                            ST_MakeValid(ST_SnapToGrid(m.geometry, 0.001)),
                            0, 0, GREATEST(COALESCE(m.height, 3.0), 0.001)
                        )
                    )
                ) as is_solid_after_make,
                ST_Volume(
                    ST_MakeSolid(
                        ST_Extrude(
                            ST_MakeValid(ST_SnapToGrid(m.geometry, 0.001)),
                            0, 0, GREATEST(COALESCE(m.height, 3.0), 0.001)
                        )
                    )
                ) as volume
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND m.geometry IS NOT NULL
            LIMIT 15
        """)
        res = await db.execute(sql, {"pid": pid})
        rows = res.fetchall()

        print(f"  {'Name':<15} | {'Type':<4} | IsSolid | Volume")
        print("-" * 50)
        solid_count = 0
        for r in rows:
            if r.is_solid_after_make:
                solid_count += 1
            print(f"  {r.name[:15]:<15} | {r.type:<4} | {str(r.is_solid_after_make):<7} | {r.volume:.4f}")

        print(f"\n  [SUMMARY] MakeSolid後 IsSolid=True: {solid_count}/{len(rows)}")

        # ========================================
        # STEP 6: solid_geometry (DB格納値) との比較
        # ========================================
        print("\n[STEP 6] DB格納 solid_geometry と clean_solid の比較")
        print("-" * 60)

        sql = text("""
            SELECT 
                m.name,
                m.type,
                ST_IsSolid(m.solid_geometry) as db_solid_is_valid,
                ST_IsSolid(
                    ST_Translate(
                        ST_MakeSolid(ST_Extrude(
                            ST_MakeValid(ST_SnapToGrid(m.geometry, 0.001)),
                            0, 0, GREATEST(COALESCE(m.height, 3.0), 0.001)
                        )),
                        0, 0, COALESCE(m.pos_z, 0)
                    )
                ) as clean_solid_is_valid,
                ST_Volume(m.solid_geometry) as db_vol,
                ST_Volume(
                    ST_Translate(
                        ST_MakeSolid(ST_Extrude(
                            ST_MakeValid(ST_SnapToGrid(m.geometry, 0.001)),
                            0, 0, GREATEST(COALESCE(m.height, 3.0), 0.001)
                        )),
                        0, 0, COALESCE(m.pos_z, 0)
                    )
                ) as clean_vol
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND m.solid_geometry IS NOT NULL
            LIMIT 15
        """)
        res = await db.execute(sql, {"pid": pid})
        rows = res.fetchall()

        print(f"  {'Name':<15} | {'Type':<4} | DB Solid | Clean Solid | DB Vol  | Clean Vol")
        print("-" * 80)
        mismatch = 0
        for r in rows:
            db_ok = "YES" if r.db_solid_is_valid else "NO"
            clean_ok = "YES" if r.clean_solid_is_valid else "NO"
            if r.db_solid_is_valid != r.clean_solid_is_valid:
                mismatch += 1
            print(f"  {r.name[:15]:<15} | {r.type:<4} | {db_ok:<8} | {clean_ok:<11} | {r.db_vol:>7.4f} | {r.clean_vol:>7.4f}")

        if mismatch > 0:
            print(f"\n  [WARNING] DB solid と clean solid で IsSolid が異なる: {mismatch}件")

        # ========================================
        # STEP 7: ST_3DDifference の詳細テスト
        # ========================================
        print("\n[STEP 7] ST_3DDifference 詳細テスト (clean_solid 同士)")
        print("-" * 60)

        # まず交差するペアを1組だけ取得
        sql = text("""
            SELECT 
                c.id as col_id,
                c.name as col_name,
                g.id as gir_id,
                g.name as gir_name
            FROM members c
            JOIN floors f_c ON c.floor_id = f_c.id
            JOIN members g ON g.type = 'GIR'
            JOIN floors f_g ON g.floor_id = f_g.id
            WHERE c.type = 'COL'
              AND f_c.project_id = :pid
              AND f_g.project_id = :pid
              AND c.solid_geometry &&& g.solid_geometry
            LIMIT 1
        """)
        res = await db.execute(sql, {"pid": pid})
        pair = res.fetchone()

        if pair:
            print(f"  テスト対象: {pair.col_name} (COL) x {pair.gir_name} (GIR)")

            # 個別にテスト
            try:
                # COL の clean_solid
                sql_col = text("""
                    SELECT 
                        ST_IsSolid(
                            ST_Translate(
                                ST_MakeSolid(ST_Extrude(
                                    ST_MakeValid(ST_SnapToGrid(geometry, 0.001)),
                                    0, 0, GREATEST(COALESCE(height, 3.0), 0.001)
                                )),
                                0, 0, COALESCE(pos_z, 0)
                            )
                        ) as is_solid,
                        ST_Volume(
                            ST_Translate(
                                ST_MakeSolid(ST_Extrude(
                                    ST_MakeValid(ST_SnapToGrid(geometry, 0.001)),
                                    0, 0, GREATEST(COALESCE(height, 3.0), 0.001)
                                )),
                                0, 0, COALESCE(pos_z, 0)
                            )
                        ) as vol
                    FROM members WHERE id = :id
                """)
                res = await db.execute(sql_col, {"id": pair.col_id})
                col_info = res.fetchone()
                print(f"  COL clean_solid: IsSolid={col_info.is_solid}, Vol={col_info.vol:.4f}")

                # GIR の clean_solid
                res = await db.execute(sql_col, {"id": pair.gir_id})
                gir_info = res.fetchone()
                print(f"  GIR clean_solid: IsSolid={gir_info.is_solid}, Vol={gir_info.vol:.4f}")

                # 交差テスト
                sql_intersect = text("""
                    WITH 
                    col_clean AS (
                        SELECT ST_Translate(
                            ST_MakeSolid(ST_Extrude(
                                ST_MakeValid(ST_SnapToGrid(geometry, 0.001)),
                                0, 0, GREATEST(COALESCE(height, 3.0), 0.001)
                            )),
                            0, 0, COALESCE(pos_z, 0)
                        ) as geom
                        FROM members WHERE id = :col_id
                    ),
                    gir_clean AS (
                        SELECT ST_Translate(
                            ST_MakeSolid(ST_Extrude(
                                ST_MakeValid(ST_SnapToGrid(geometry, 0.001)),
                                0, 0, GREATEST(COALESCE(height, 3.0), 0.001)
                            )),
                            0, 0, COALESCE(pos_z, 0)
                        ) as geom
                        FROM members WHERE id = :gir_id
                    )
                    SELECT 
                        ST_3DIntersects(c.geom, g.geom) as intersects,
                        ST_Volume(ST_3DIntersection(c.geom, g.geom)) as intersection_vol
                    FROM col_clean c, gir_clean g
                """)
                res = await db.execute(sql_intersect, {"col_id": pair.col_id, "gir_id": pair.gir_id})
                int_info = res.fetchone()
                print(f"  交差: {int_info.intersects}, 交差体積: {int_info.intersection_vol:.6f}")

                # ST_3DDifference テスト
                sql_diff = text("""
                    WITH 
                    col_clean AS (
                        SELECT ST_Translate(
                            ST_MakeSolid(ST_Extrude(
                                ST_MakeValid(ST_SnapToGrid(geometry, 0.001)),
                                0, 0, GREATEST(COALESCE(height, 3.0), 0.001)
                            )),
                            0, 0, COALESCE(pos_z, 0)
                        ) as geom
                        FROM members WHERE id = :col_id
                    ),
                    gir_clean AS (
                        SELECT ST_Translate(
                            ST_MakeSolid(ST_Extrude(
                                ST_MakeValid(ST_SnapToGrid(geometry, 0.001)),
                                0, 0, GREATEST(COALESCE(height, 3.0), 0.001)
                            )),
                            0, 0, COALESCE(pos_z, 0)
                        ) as geom
                        FROM members WHERE id = :gir_id
                    )
                    SELECT 
                        ST_IsSolid(ST_3DDifference(g.geom, c.geom)) as diff_is_solid,
                        ST_Volume(ST_3DDifference(g.geom, c.geom)) as diff_vol
                    FROM col_clean c, gir_clean g
                """)
                res = await db.execute(sql_diff, {"col_id": pair.col_id, "gir_id": pair.gir_id})
                diff_info = res.fetchone()
                print(f"  ST_3DDifference結果: IsSolid={diff_info.diff_is_solid}, Vol={diff_info.diff_vol:.4f}")
                
                expected_vol = gir_info.vol - int_info.intersection_vol
                print(f"  期待体積: {gir_info.vol:.4f} - {int_info.intersection_vol:.4f} = {expected_vol:.4f}")

            except Exception as e:
                print(f"  [ERROR] {e}")
                await db.rollback()

        print("\n" + "=" * 80)
        print("診断完了")
        print("=" * 80)


if __name__ == "__main__":
    asyncio.run(diagnose_pipeline())
