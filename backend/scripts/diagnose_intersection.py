"""
減算量ゼロ問題の診断スクリプト
交差判定 (&&& と ST_3DIntersects) の動作確認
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


async def diagnose():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    print("=" * 70)
    print("減算量ゼロ問題 - 診断レポート")
    print("=" * 70)

    async with async_session() as db:
        # Get project
        res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
        pid = res.scalar()
        print(f"Project ID: {pid}\n")

        # === TEST 1: Check member counts by type ===
        print("[TEST 1] 部材タイプ別カウント")
        print("-" * 50)
        sql = text("""
            SELECT type, COUNT(*) as cnt
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
            GROUP BY type
            ORDER BY cnt DESC
        """)
        res = await db.execute(sql, {"pid": pid})
        for r in res.fetchall():
            print(f"  {r.type}: {r.cnt}")

        # === TEST 2: Check if solid_geometry exists ===
        print("\n[TEST 2] solid_geometry の存在確認")
        print("-" * 50)
        sql = text("""
            SELECT 
                COUNT(*) as total,
                COUNT(solid_geometry) as has_solid,
                COUNT(geometry) as has_2d
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
        """)
        res = await db.execute(sql, {"pid": pid})
        r = res.fetchone()
        print(f"  総数: {r.total}")
        print(f"  solid_geometry あり: {r.has_solid}")
        print(f"  geometry (2D) あり: {r.has_2d}")

        # === TEST 3: Bounding Box Intersection (&&& operator) ===
        print("\n[TEST 3] BBox交差判定 (&&& operator)")
        print("-" * 50)
        sql = text("""
            SELECT 
                t.type as target_type,
                s.type as subtrahend_type,
                COUNT(*) as intersection_count
            FROM members t
            JOIN floors f_t ON t.floor_id = f_t.id
            JOIN members s ON s.solid_geometry &&& t.solid_geometry
                AND s.id != t.id
            JOIN floors f_s ON s.floor_id = f_s.id
            WHERE f_t.project_id = :pid
              AND f_s.project_id = :pid
            GROUP BY t.type, s.type
            ORDER BY intersection_count DESC
            LIMIT 15
        """)
        res = await db.execute(sql, {"pid": pid})
        rows = res.fetchall()
        if rows:
            print("  Target | Subtrahend | Count")
            for r in rows:
                print(f"  {r.target_type:6} | {r.subtrahend_type:10} | {r.intersection_count}")
        else:
            print("  [CRITICAL] BBox交差が一切検出されていません！")

        # === TEST 4: Actual 3D Intersection (ST_3DIntersects) ===
        print("\n[TEST 4] 実3D交差判定 (ST_3DIntersects)")
        print("-" * 50)
        # Sample: Check COL vs GIR specifically
        sql = text("""
            SELECT 
                c.id as col_id,
                c.name as col_name,
                g.id as gir_id,
                g.name as gir_name,
                ST_3DIntersects(c.solid_geometry, g.solid_geometry) as intersects,
                ST_Volume(ST_3DIntersection(c.solid_geometry, g.solid_geometry)) as intersection_volume
            FROM members c
            JOIN floors f_c ON c.floor_id = f_c.id
            JOIN members g ON g.type = 'GIR'
            JOIN floors f_g ON g.floor_id = f_g.id
            WHERE c.type = 'COL'
              AND f_c.project_id = :pid
              AND f_g.project_id = :pid
              AND c.solid_geometry &&& g.solid_geometry
            LIMIT 5
        """)
        try:
            res = await db.execute(sql, {"pid": pid})
            rows = res.fetchall()
            if rows:
                print("  COL vs GIR の交差サンプル:")
                for r in rows:
                    status = "[OK]" if r.intersects else "[NG]"
                    print(f"    {status} {r.col_name} x {r.gir_name}: Vol={r.intersection_volume:.6f} m3")
            else:
                print("  COL と GIR の BBox交差ペアが存在しません")
        except Exception as e:
            print(f"  [ERROR] ST_3DIntersection failed: {e}")

        # === TEST 5: Check priority chain logic ===
        print("\n[TEST 5] 優先度チェーン - GIR vs COL")
        print("-" * 50)
        sql = text("""
            SELECT 
                g.id,
                g.name,
                EXISTS (
                    SELECT 1 FROM members c
                    JOIN floors f_c ON c.floor_id = f_c.id
                    WHERE c.type = 'COL'
                      AND f_c.project_id = :pid
                      AND c.solid_geometry &&& g.solid_geometry
                      AND ST_3DIntersects(c.solid_geometry, g.solid_geometry)
                ) as has_intersecting_col
            FROM members g
            JOIN floors f_g ON g.floor_id = f_g.id
            WHERE g.type = 'GIR'
              AND f_g.project_id = :pid
              AND g.solid_geometry IS NOT NULL
        """)
        res = await db.execute(sql, {"pid": pid})
        rows = res.fetchall()
        has_intersection = sum(1 for r in rows if r.has_intersecting_col)
        print(f"  GIR総数: {len(rows)}")
        print(f"  COLと交差するGIR: {has_intersection}")

        # === TEST 6: Compare solid_geometry vs net_geometry volumes ===
        print("\n[TEST 6] solid_geometry vs net_geometry 体積比較")
        print("-" * 50)
        sql = text("""
            SELECT 
                m.type,
                m.name,
                ST_Volume(m.solid_geometry) as solid_vol,
                ST_Volume(m.net_geometry) as net_vol,
                ST_Volume(m.solid_geometry) - ST_Volume(m.net_geometry) as diff
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND m.solid_geometry IS NOT NULL
              AND m.net_geometry IS NOT NULL
            ORDER BY diff DESC
            LIMIT 10
        """)
        try:
            res = await db.execute(sql, {"pid": pid})
            rows = res.fetchall()
            print("  Type | Name          | Solid    | Net      | Diff")
            for r in rows:
                diff_str = f"{r.diff:.4f}" if r.diff else "N/A"
                print(f"  {r.type:4} | {r.name[:12]:12} | {r.solid_vol:.4f} | {r.net_vol:.4f} | {diff_str}")
        except Exception as e:
            print(f"  [ERROR] Volume calculation failed: {e}")

        # === TEST 7: Check if net_geometry was actually updated ===
        print("\n[TEST 7] net_geometry の更新タイムスタンプ確認")
        print("-" * 50)
        # This requires checking if there's an updated_at column, if not we check by comparing geometry
        sql = text("""
            SELECT 
                type,
                COUNT(*) as total,
                SUM(CASE WHEN ST_Equals(solid_geometry, net_geometry) THEN 1 ELSE 0 END) as unchanged
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND solid_geometry IS NOT NULL
              AND net_geometry IS NOT NULL
            GROUP BY type
        """)
        try:
            res = await db.execute(sql, {"pid": pid})
            rows = res.fetchall()
            print("  Type | Total | Unchanged (solid = net)")
            for r in rows:
                print(f"  {r.type:4} | {r.total:5} | {r.unchanged}")
        except Exception as e:
            print(f"  [ERROR] Comparison failed: {e}")

        print("\n" + "=" * 70)
        print("診断完了")
        print("=" * 70)


if __name__ == "__main__":
    asyncio.run(diagnose())
