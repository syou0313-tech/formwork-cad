"""
大規模テストデータ作成スクリプト（100+部材）
POLYGON構造対応版 - 完全版

ビューポート・カリングの効果を実測するため:
- 10m×10mの建物
- 柱25個（5×5グリッド、2m間隔）- POLYGON（0.3m×0.3m矩形）
- 梁40個（柱を繋ぐ）- POLYGON（ST_Bufferで幅0.3m）
- 壁20個（柱を避けて配置）- POLYGON
- スラブ20個（各階）- POLYGON
"""

import sys
import os
sys.path.insert(0, '/app')

import psycopg2
from psycopg2.extras import RealDictCursor

# 環境変数から接続情報を取得（psycopg2用）
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@db:5432/formwork_db')
# asyncpgの形式を修正
if 'postgresql+asyncpg' in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.replace('postgresql+asyncpg', 'postgresql')

def create_large_test_data():
    """100+部材の大規模テストデータを作成（POLYGON構造）"""
    
    # データベース接続
    conn = psycopg2.connect(DATABASE_URL)
    conn.autocommit = True
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    try:
        # プロジェクトIDを取得
        cur.execute("SELECT id FROM projects LIMIT 1")
        project = cur.fetchone()
        
        if not project:
            print("[ERROR] No projects found")
            return
        
        project_id = project['id']
        print(f"[OK] Project ID: {project_id}")
        
        # 既存のテストデータを削除
        cur.execute("DELETE FROM spatial_columns WHERE project_id = %s", (project_id,))
        cur.execute("DELETE FROM spatial_beams WHERE project_id = %s", (project_id,))
        cur.execute("DELETE FROM spatial_walls WHERE project_id = %s", (project_id,))
        cur.execute("DELETE FROM spatial_slabs WHERE project_id = %s", (project_id,))
        print("[OK] Deleted existing test data")
        
        # === 柱（25個）: 5×5グリッド、2m間隔、POLYGON（0.3m×0.3m矩形）===
        columns_created = 0
        for i in range(5):
            for j in range(5):
                x_center = i * 2.0  # 0, 2, 4, 6, 8
                z_center = j * 2.0  # 0, 2, 4, 6, 8
                half_width = 0.15   # 0.3m / 2
                
                # POLYGON（矩形）を生成
                polygon = f'POLYGON(({x_center-half_width} {z_center-half_width}, {x_center+half_width} {z_center-half_width}, {x_center+half_width} {z_center+half_width}, {x_center-half_width} {z_center+half_width}, {x_center-half_width} {z_center-half_width}))'
                
                cur.execute("""
                    INSERT INTO spatial_columns (
                        project_id, geometry, width_mm, depth_mm, height_mm
                    )
                    VALUES (%s, ST_GeomFromText(%s, 4326), 300, 300, 3000)
                """, (project_id, polygon))
                columns_created += 1
        
        print(f"[OK] Created {columns_created} columns (POLYGON)")
        
        # === 梁（40個）: 柱を繋ぐ、POLYGON（ST_Bufferで幅0.3m）===
        beams_created = 0
        
        # X方向の梁（20本）
        for j in range(5):
            for i in range(4):
                x1 = i * 2.0
                x2 = (i + 1) * 2.0
                z = j * 2.0
                
                # LINESTRINGを作成し、ST_Bufferで幅を持たせる
                linestring = f'LINESTRING({x1} {z}, {x2} {z})'
                
                cur.execute("""
                    INSERT INTO spatial_beams (
                        project_id, geometry, width_mm, height_mm, length_mm
                    )
                    VALUES (%s, ST_Buffer(ST_GeomFromText(%s, 4326)::geography, 0.15)::geometry, 300, 400, 2000)
                """, (project_id, linestring))
                beams_created += 1
        
        # Z方向の梁（20本）
        for i in range(5):
            for j in range(4):
                x = i * 2.0
                z1 = j * 2.0
                z2 = (j + 1) * 2.0
                
                # LINESTRINGを作成し、ST_Bufferで幅を持たせる
                linestring = f'LINESTRING({x} {z1}, {x} {z2})'
                
                cur.execute("""
                    INSERT INTO spatial_beams (
                        project_id, geometry, width_mm, height_mm, length_mm
                    )
                    VALUES (%s, ST_Buffer(ST_GeomFromText(%s, 4326)::geography, 0.15)::geometry, 300, 400, 2000)
                """, (project_id, linestring))
                beams_created += 1
        
        print(f"[OK] Created {beams_created} beams (POLYGON via ST_Buffer)")
        
        # === 壁（20個）: 柱を避けて配置、POLYGON ===
        walls_created = 0
        
        # X方向の壁（10枚）
        for j in range(5):
            for i in range(2):
                x1 = i * 4.0 + 0.3  # 柱を避ける
                x2 = i * 4.0 + 1.7
                z = j * 2.0
                
                # ポリゴン頂点（矩形）
                vertices = f'POLYGON(({x1} {z}, {x2} {z}, {x2} {z+0.18}, {x1} {z+0.18}, {x1} {z}))'
                
                cur.execute("""
                    INSERT INTO spatial_walls (
                        project_id, geometry, height_mm, thickness_mm
                    )
                    VALUES (%s, ST_GeomFromText(%s, 4326), 3000, 180)
                """, (project_id, vertices))
                walls_created += 1
        
        # Z方向の壁（10枚）
        for i in range(5):
            for j in range(2):
                x = i * 2.0
                z1 = j * 4.0 + 0.3  # 柱を避ける
                z2 = j * 4.0 + 1.7
                
                # ポリゴン頂点（矩形）
                vertices = f'POLYGON(({x} {z1}, {x+0.18} {z1}, {x+0.18} {z2}, {x} {z2}, {x} {z1}))'
                
                cur.execute("""
                    INSERT INTO spatial_walls (
                        project_id, geometry, height_mm, thickness_mm
                    )
                    VALUES (%s, ST_GeomFromText(%s, 4326), 3000, 180)
                """, (project_id, vertices))
                walls_created += 1
        
        print(f"[OK] Created {walls_created} walls (POLYGON)")
        
        # === スラブ（20個）: 2m×2mのグリッド、POLYGON ===
        slabs_created = 0
        
        for i in range(4):
            for j in range(5):
                x1 = i * 2.0
                x2 = (i + 1) * 2.0
                z1 = j * 2.0
                z2 = (j + 1) * 2.0
                
                # ポリゴン頂点（矩形）
                vertices = f'POLYGON(({x1} {z1}, {x2} {z1}, {x2} {z2}, {x1} {z2}, {x1} {z1}))'
                
                cur.execute("""
                    INSERT INTO spatial_slabs (
                        project_id, geometry, thickness_mm
                    )
                    VALUES (%s, ST_GeomFromText(%s, 4326), 150)
                """, (project_id, vertices))
                slabs_created += 1
        
        print(f"[OK] Created {slabs_created} slabs (POLYGON)")
        
        # 合計確認
        total = columns_created + beams_created + walls_created + slabs_created
        print(f"\n[SUCCESS] Large test data created (POLYGON structure)!")
        print(f"  Total: {total} elements")
        print(f"  - Columns: {columns_created} (0.3m×0.3m POLYGON)")
        print(f"  - Beams: {beams_created} (POLYGON via ST_Buffer)")
        print(f"  - Walls: {walls_created} (POLYGON)")
        print(f"  - Slabs: {slabs_created} (POLYGON)")
        
        # データ検証
        print("\n[VERIFICATION] Checking geometry types...")
        cur.execute("""
            SELECT 
                'columns' as table_name,
                COUNT(*) as count,
                ST_GeometryType(geometry) as geom_type
            FROM spatial_columns 
            WHERE project_id = %s
            GROUP BY ST_GeometryType(geometry)
        """, (project_id,))
        for row in cur.fetchall():
            print(f"  {row['table_name']}: {row['count']} x {row['geom_type']}")
        
        cur.execute("""
            SELECT 
                'beams' as table_name,
                COUNT(*) as count,
                ST_GeometryType(geometry) as geom_type
            FROM spatial_beams 
            WHERE project_id = %s
            GROUP BY ST_GeometryType(geometry)
        """, (project_id,))
        for row in cur.fetchall():
            print(f"  {row['table_name']}: {row['count']} x {row['geom_type']}")
    
    except Exception as e:
        print(f"\n[ERROR] Failed to create test data: {e}")
        import traceback
        traceback.print_exc()
        raise
    
    finally:
        cur.close()
        conn.close()

if __name__ == '__main__':
    create_large_test_data()
