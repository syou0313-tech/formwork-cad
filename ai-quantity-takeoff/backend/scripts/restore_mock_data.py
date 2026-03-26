import json
import os
import sys
from typing import List

# パス設定
sys.path.append(os.path.join(os.path.dirname(__file__), '../'))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# データパス
DATA_DIR = os.path.join(os.path.dirname(__file__), '../data/mock_detections')
ELEMENTS_FILE = os.path.join(DATA_DIR, 'shinei_structure_elements.json')

# DB接続
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@db:5432/formwork_db').replace('+asyncpg', '')
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def load_elements():
    with open(ELEMENTS_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

def normalize_polygon(coords: List[List[float]], img_w: int, img_h: int, ppm: float) -> str:
    """正規化座標(0-1)をメートル座標に変換し、WKT形式のPolygon文字列を返す"""
    points = []
    if coords[0] != coords[-1]:
        coords.append(coords[0])
    for x, y in coords:
        meter_x = (x * img_w) / ppm
        meter_y = (y * img_h) / ppm 
        points.append(f"{meter_x} {meter_y}")
    return f"POLYGON(({', '.join(points)}))"

def restore_data():
    print("🚀 Restoring mock data from shinei_structure_elements.json...")
    
    data = load_elements()
    spec = data['drawing_spec']
    img_w = spec['image_width_px']
    img_h = spec['image_height_px']
    ppm = spec['pixels_per_meter']
    
    print(f"   Image Size: {img_w}x{img_h} px")
    print(f"   Scale: {ppm} pixels/meter")
    
    session = SessionLocal()
    
    try:
        # 既存データの削除
        project_id = "00000000-0000-0000-0000-000000000001"
        tables = ['spatial_columns', 'spatial_beams', 'spatial_walls', 'spatial_slabs']
        for table in tables:
            session.execute(text(f"DELETE FROM {table} WHERE project_id = :pid"), {"pid": project_id})
        session.commit()
        print("🗑️  Cleared existing data.")

        counts = {t: 0 for t in tables}
        
        # elements.jsonには既にフロア情報が含まれているので、ループせずにそのまま処理
        print("   Processing all elements...")
        
        for element in data['elements']:
            etype = element['type']
            
            # JSONから直接フロア情報を取得
            floor = element.get('floor', '1F')
            floor_level = element.get('floor_level_mm', 0)
            
            # ジオメトリ変換
            raw_coords = element['geometry']['coordinates'][0]
            wkt_geom = normalize_polygon(raw_coords, img_w, img_h, ppm)
            
            # プロパティ抽出
            dims = element.get('dimensions', {})
            width = dims.get('width_mm', 0)
            depth = dims.get('depth_mm', 0)
            height = dims.get('height_mm', 0)
            length = dims.get('length_mm', 0)
            
            # 梁の長さ計算
            if etype == 'beam' and length == 0:
                pts = raw_coords
                min_x = min(p[0] for p in pts)
                max_x = max(p[0] for p in pts)
                min_y = min(p[1] for p in pts)
                max_y = max(p[1] for p in pts)
                dx = (max_x - min_x) * img_w / ppm
                dy = (max_y - min_y) * img_h / ppm
                length = max(dx, dy) * 1000

            if etype == 'wall' and length == 0:
                pts = raw_coords
                min_x = min(p[0] for p in pts)
                max_x = max(p[0] for p in pts)
                min_y = min(p[1] for p in pts)
                max_y = max(p[1] for p in pts)
                dx = (max_x - min_x) * img_w / ppm
                dy = (max_y - min_y) * img_h / ppm
                length = max(dx, dy) * 1000

            # テーブル振り分け
            target_table = f"spatial_{etype}s"
            if target_table not in tables:
                continue
            
            # SQL実行
            if etype == 'column':
                sql = text("""
                    INSERT INTO spatial_columns 
                    (project_id, floor, floor_level_mm, geometry, 
                     width_mm, depth_mm, height_mm, member_name, layer, status, edited_by_user, created_at, updated_at)
                    VALUES (:pid, :flr, :lvl, ST_GeomFromText(:wkt), 
                     :w, :d, :h, :name, :layer, 'detected', FALSE, NOW(), NOW())
                """)
                params = {
                    "pid": project_id, "flr": floor, "lvl": floor_level, "wkt": wkt_geom,
                    "w": width, "d": depth, "h": height,
                    "name": element.get('member_name'), "layer": element.get('layerId')
                }
            elif etype == 'beam':
                sql = text("""
                    INSERT INTO spatial_beams 
                    (project_id, floor, floor_level_mm, geometry, 
                     width_mm, height_mm, length_mm, member_name, layer, status, edited_by_user, created_at, updated_at)
                    VALUES (:pid, :flr, :lvl, ST_GeomFromText(:wkt), 
                     :w, :h, :l, :name, :layer, 'detected', FALSE, NOW(), NOW())
                """)
                params = {
                    "pid": project_id, "flr": floor, "lvl": floor_level, "wkt": wkt_geom,
                    "w": width, "h": height, "l": length,
                    "name": element.get('member_name'), "layer": element.get('layerId')
                }
            elif etype == 'wall':
                sql = text("""
                    INSERT INTO spatial_walls 
                    (project_id, floor, floor_level_mm, geometry, 
                     thickness_mm, height_mm, member_name, layer, status, edited_by_user, created_at, updated_at)
                    VALUES (:pid, :flr, :lvl, ST_GeomFromText(:wkt), 
                     :t, :h, :name, :layer, 'detected', FALSE, NOW(), NOW())
                """)
                thickness = dims.get('thickness_mm', 0)
                params = {
                    "pid": project_id, "flr": floor, "lvl": floor_level, "wkt": wkt_geom,
                    "t": thickness, "h": height,
                    "name": element.get('member_name'), "layer": element.get('layerId')
                }
            elif etype == 'slab':
                sql = text("""
                    INSERT INTO spatial_slabs 
                    (project_id, floor, floor_level_mm, geometry, 
                     thickness_mm, member_name, layer, status, edited_by_user, created_at, updated_at)
                    VALUES (:pid, :flr, :lvl, ST_GeomFromText(:wkt), 
                     :t, :name, :layer, 'detected', FALSE, NOW(), NOW())
                """)
                thickness = dims.get('thickness_mm', 0)
                params = {
                    "pid": project_id, "flr": floor, "lvl": floor_level, "wkt": wkt_geom,
                    "t": thickness,
                    "name": element.get('member_name'), "layer": element.get('layerId')
                }
            
            session.execute(sql, params)
            counts[target_table] += 1
                
        session.commit()
        
        print("\n✅ Restore Completed!")
        for t, c in counts.items():
            print(f"   - {t}: {c} records")
            
    except Exception as e:
        session.rollback()
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        session.close()

if __name__ == "__main__":
    restore_data()
