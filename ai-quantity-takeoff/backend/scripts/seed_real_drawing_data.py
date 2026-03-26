"""
実図面データ（shinei_ai_extracted.json）をDBに投入するスクリプト

このスクリプトは以下の正確なAI抽出データを使用します：
- 柱: C1(4本/F), C2(4本/F), C3(6本/F), C4(6本/F) = 20本/F x 3F = 60本
- 梁: 大梁4種 + 小梁2種
- 壁: 外周4面（開口部情報あり）
- スラブ: 108m2/F（階段開口あり）

グリッド: X1-X5 x Y1-Y4 (5x4 = 20ポイント)
階高: 3000mm
"""

import json
import os
import sys
from uuid import uuid4
from datetime import datetime

sys.path.append(os.path.join(os.path.dirname(__file__), '../'))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

DATA_PATH = os.path.join(os.path.dirname(__file__), '../data/mock_detections/shinei_ai_extracted.json')
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@db:5432/formwork_db').replace('+asyncpg', '')

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# グリッド座標定義 (メートル)
GRID_X = {"X1": 0.0, "X2": 3.0, "X3": 6.0, "X4": 9.0, "X5": 12.0}
GRID_Y = {"Y1": 0.0, "Y2": 3.0, "Y3": 6.0, "Y4": 9.0}
FLOOR_LEVELS = {"1F": 0, "2F": 3000, "3F": 6000, "RF": 9000}
FLOOR_HEIGHT = 3000  # mm

def load_data():
    with open(DATA_PATH, 'r', encoding='utf-8') as f:
        return json.load(f)

def create_column_geometry(grid_x, grid_y, width_mm, depth_mm):
    """柱のWKT Polygon生成（中心座標から矩形を生成）"""
    cx = GRID_X[grid_x]
    cy = GRID_Y[grid_y]
    hw = width_mm / 2000.0  # mm to m, half width
    hd = depth_mm / 2000.0
    return f"POLYGON(({cx-hw} {cy-hd}, {cx+hw} {cy-hd}, {cx+hw} {cy+hd}, {cx-hw} {cy+hd}, {cx-hw} {cy-hd}))"

def create_wall_geometry(from_pos, to_pos, thickness_mm):
    """壁のWKT Polygon生成"""
    from_parts = from_pos.split("-")
    to_parts = to_pos.split("-")
    
    x1 = GRID_X[from_parts[0]]
    y1 = GRID_Y[from_parts[1]]
    x2 = GRID_X[to_parts[0]]
    y2 = GRID_Y[to_parts[1]]
    
    ht = thickness_mm / 2000.0  # half thickness
    
    if x1 == x2:  # Y方向の壁
        return f"POLYGON(({x1-ht} {y1}, {x1+ht} {y1}, {x1+ht} {y2}, {x1-ht} {y2}, {x1-ht} {y1}))"
    else:  # X方向の壁
        return f"POLYGON(({x1} {y1-ht}, {x2} {y1-ht}, {x2} {y1+ht}, {x1} {y1+ht}, {x1} {y1-ht}))"

def create_slab_geometry():
    """スラブのWKT Polygon生成"""
    x1, y1 = GRID_X["X1"], GRID_Y["Y1"]
    x2, y2 = GRID_X["X5"], GRID_Y["Y4"]
    return f"POLYGON(({x1} {y1}, {x2} {y1}, {x2} {y2}, {x1} {y2}, {x1} {y1}))"

def seed_data():
    print("=" * 60)
    print("[INFO] Seeding REAL drawing data from shinei_ai_extracted.json")
    print("=" * 60)
    
    data = load_data()
    session = SessionLocal()
    project_id = "00000000-0000-0000-0000-000000000001"
    
    try:
        # 既存データ削除
        for table in ['spatial_columns', 'spatial_beams', 'spatial_walls', 'spatial_slabs']:
            session.execute(text(f"DELETE FROM {table} WHERE project_id = :pid"), {"pid": project_id})
        session.commit()
        print("[OK] Cleared existing data")
        
        counts = {"columns": 0, "beams": 0, "walls": 0, "slabs": 0}
        
        # === 柱の投入 ===
        print("\n[INFO] Seeding columns...")
        for col_type in data["columns"]:
            symbol = col_type["symbol"]
            width = col_type["dimensions"]["width_mm"]
            depth = col_type["dimensions"]["depth_mm"]
            
            for loc in col_type["locations"]:
                grid_x = loc["grid_x"]
                grid_y = loc["grid_y"]
                
                for floor in loc["floors"]:
                    wkt = create_column_geometry(grid_x, grid_y, width, depth)
                    floor_level = FLOOR_LEVELS.get(floor, 0)
                    member_name = f"{symbol}_{grid_x}_{grid_y}_{floor}"
                    
                    sql = text("""
                        INSERT INTO spatial_columns 
                        (project_id, floor, floor_level_mm, geometry, 
                         width_mm, depth_mm, height_mm, member_name, 
                         grid_x, grid_y, layer, status, edited_by_user, 
                         confidence, created_at, updated_at)
                        VALUES (:pid, :flr, :lvl, ST_GeomFromText(:wkt), 
                         :w, :d, :h, :name, 
                         :gx, :gy, 'L12_AI_DETECTED', 'detected', FALSE,
                         :conf, NOW(), NOW())
                    """)
                    params = {
                        "pid": project_id, "flr": floor, "lvl": floor_level, "wkt": wkt,
                        "w": width, "d": depth, "h": FLOOR_HEIGHT, "name": member_name,
                        "gx": grid_x, "gy": grid_y, "conf": col_type.get("confidence", 0.9)
                    }
                    session.execute(sql, params)
                    counts["columns"] += 1
        
        print(f"   Columns: {counts['columns']}")
        
        # === 梁の投入 ===
        print("[INFO] Seeding beams...")
        
        def create_beam_geometry(from_pos, to_pos, width_mm):
            """梁のWKT Polygon生成"""
            from_parts = from_pos.split("-")
            to_parts = to_pos.split("-")
            
            x1 = GRID_X[from_parts[0]]
            y1 = GRID_Y[from_parts[1]]
            x2 = GRID_X[to_parts[0]]
            y2 = GRID_Y[to_parts[1]]
            
            hw = width_mm / 2000.0  # half width
            
            if x1 == x2:  # Y方向の梁
                return f"POLYGON(({x1-hw} {y1}, {x1+hw} {y1}, {x1+hw} {y2}, {x1-hw} {y2}, {x1-hw} {y1}))"
            else:  # X方向の梁
                return f"POLYGON(({x1} {y1-hw}, {x2} {y1-hw}, {x2} {y1+hw}, {x1} {y1+hw}, {x1} {y1-hw}))"
        
        # 大梁(Girders)
        for beam_type in data["beams"]["girders"]:
            symbol = beam_type["symbol"]
            width = beam_type["dimensions"]["width_mm"]
            height = beam_type["dimensions"]["depth_mm"]
            
            for span in beam_type["spans"]:
                for floor in beam_type["floors"]:
                    wkt = create_beam_geometry(span["from"], span["to"], width)
                    floor_level = FLOOR_LEVELS.get(floor, 0)
                    member_name = f"{symbol}_{span['from']}_{span['to']}_{floor}"
                    
                    # 梁長さを計算
                    from_parts = span["from"].split("-")
                    to_parts = span["to"].split("-")
                    x1, y1 = GRID_X[from_parts[0]], GRID_Y[from_parts[1]]
                    x2, y2 = GRID_X[to_parts[0]], GRID_Y[to_parts[1]]
                    length_m = ((x2-x1)**2 + (y2-y1)**2)**0.5
                    length_mm = length_m * 1000
                    
                    sql = text("""
                        INSERT INTO spatial_beams 
                        (project_id, floor, floor_level_mm, geometry, 
                         width_mm, height_mm, length_mm, member_name, 
                         layer, status, edited_by_user, 
                         confidence, created_at, updated_at)
                        VALUES (:pid, :flr, :lvl, ST_GeomFromText(:wkt), 
                         :w, :h, :l, :name, 
                         'L12_AI_DETECTED', 'detected', FALSE,
                         :conf, NOW(), NOW())
                    """)
                    params = {
                        "pid": project_id, "flr": floor, "lvl": floor_level, "wkt": wkt,
                        "w": width, "h": height, "l": length_mm, "name": member_name,
                        "conf": beam_type.get("confidence", 0.9)
                    }
                    session.execute(sql, params)
                    counts["beams"] += 1
        
        # 小梁(Secondary Beams)
        for beam_type in data["beams"]["secondary_beams"]:
            symbol = beam_type["symbol"]
            width = beam_type["dimensions"]["width_mm"]
            height = beam_type["dimensions"]["depth_mm"]
            
            for span in beam_type["spans"]:
                for floor in beam_type["floors"]:
                    wkt = create_beam_geometry(span["from"], span["to"], width)
                    floor_level = FLOOR_LEVELS.get(floor, 0)
                    member_name = f"{symbol}_{span['from']}_{span['to']}_{floor}"
                    
                    from_parts = span["from"].split("-")
                    to_parts = span["to"].split("-")
                    x1, y1 = GRID_X[from_parts[0]], GRID_Y[from_parts[1]]
                    x2, y2 = GRID_X[to_parts[0]], GRID_Y[to_parts[1]]
                    length_m = ((x2-x1)**2 + (y2-y1)**2)**0.5
                    length_mm = length_m * 1000
                    
                    sql = text("""
                        INSERT INTO spatial_beams 
                        (project_id, floor, floor_level_mm, geometry, 
                         width_mm, height_mm, length_mm, member_name, 
                         layer, status, edited_by_user, 
                         confidence, created_at, updated_at)
                        VALUES (:pid, :flr, :lvl, ST_GeomFromText(:wkt), 
                         :w, :h, :l, :name, 
                         'L12_AI_DETECTED', 'detected', FALSE,
                         :conf, NOW(), NOW())
                    """)
                    params = {
                        "pid": project_id, "flr": floor, "lvl": floor_level, "wkt": wkt,
                        "w": width, "h": height, "l": length_mm, "name": member_name,
                        "conf": beam_type.get("confidence", 0.85)
                    }
                    session.execute(sql, params)
                    counts["beams"] += 1
        
        print(f"   Beams: {counts['beams']}")
        
        # === 壁の投入 ===
        print("[INFO] Seeding walls with openings...")
        for wall in data["walls"]:
            symbol = wall["symbol"]
            thickness = wall["thickness_mm"]
            openings = wall.get("openings", [])
            
            for loc in wall["locations"]:
                floor = loc["floor"]
                wkt = create_wall_geometry(loc["from"], loc["to"], thickness)
                floor_level = FLOOR_LEVELS.get(floor, 0)
                member_name = f"{symbol}_{floor}"
                
                # 開口情報をJSONとして格納
                floor_openings = [o for o in openings if o.get("floor") == floor]
                opening_data = json.dumps(floor_openings) if floor_openings else None
                
                sql = text("""
                    INSERT INTO spatial_walls 
                    (project_id, floor, floor_level_mm, geometry, 
                     thickness_mm, height_mm, member_name, 
                     layer, status, edited_by_user, 
                     confidence, original_ai_data, created_at, updated_at)
                    VALUES (:pid, :flr, :lvl, ST_GeomFromText(:wkt), 
                     :t, :h, :name, 
                     'L12_AI_DETECTED', 'detected', FALSE,
                     :conf, :openings, NOW(), NOW())
                """)
                params = {
                    "pid": project_id, "flr": floor, "lvl": floor_level, "wkt": wkt,
                    "t": thickness, "h": FLOOR_HEIGHT, "name": member_name,
                    "conf": wall.get("confidence", 0.8),
                    "openings": opening_data
                }
                session.execute(sql, params)
                counts["walls"] += 1
        
        print(f"   Walls: {counts['walls']}")
        
        # === スラブの投入 ===
        print("[INFO] Seeding slabs with voids...")
        for slab in data["slabs"]:
            symbol = slab["symbol"]
            thickness = slab["thickness_mm"]
            voids = slab.get("voids", [])
            net_areas = slab.get("net_area_per_floor_m2", {})
            
            for floor in slab["floors"]:
                wkt = create_slab_geometry()
                floor_level = FLOOR_LEVELS.get(floor, 0)
                member_name = f"{symbol}_{floor}"
                
                # 開口（階段など）情報をJSONとして格納
                floor_voids = [v for v in voids if floor in v.get("floors", [])]
                void_data = json.dumps(floor_voids) if floor_voids else None
                
                sql = text("""
                    INSERT INTO spatial_slabs 
                    (project_id, floor, floor_level_mm, geometry, 
                     thickness_mm, member_name, 
                     layer, status, edited_by_user, 
                     confidence, original_ai_data, created_at, updated_at)
                    VALUES (:pid, :flr, :lvl, ST_GeomFromText(:wkt), 
                     :t, :name, 
                     'L12_AI_DETECTED', 'detected', FALSE,
                     :conf, :voids, NOW(), NOW())
                """)
                params = {
                    "pid": project_id, "flr": floor, "lvl": floor_level, "wkt": wkt,
                    "t": thickness, "name": member_name,
                    "conf": slab.get("confidence", 0.85),
                    "voids": void_data
                }
                session.execute(sql, params)
                counts["slabs"] += 1
        
        print(f"   Slabs: {counts['slabs']}")
        
        session.commit()
        
        print("\n" + "=" * 60)
        print("[OK] REAL drawing data seeded successfully!")
        print("=" * 60)
        print(f"   Columns: {counts['columns']} (should be 60)")
        print(f"   Walls:   {counts['walls']} (with opening info)")
        print(f"   Slabs:   {counts['slabs']} (with void info)")
        print(f"   Total:   {sum(counts.values())}")
        print("=" * 60)
        
    except Exception as e:
        session.rollback()
        print(f"[ERROR] {e}")
        import traceback
        traceback.print_exc()
    finally:
        session.close()

if __name__ == "__main__":
    seed_data()
