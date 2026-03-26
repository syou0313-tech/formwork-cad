"""
AI抽出データをDBにシードするスクリプト

shinei_ai_extracted.json を読み込み、空間データテーブルに投入
"""
import json
import math
import psycopg2
from datetime import datetime

DEMO_PROJECT_ID = "00000000-0000-0000-0000-000000000001"
JSON_FILE_PATH = "/app/data/mock_detections/shinei_ai_extracted.json"

# グリッド座標マッピング（メートル単位）
GRID_X_COORDS = {
    "X1": 0.0,
    "X2": 3.0,
    "X3": 6.0,
    "X4": 9.0,
    "X5": 12.0
}
GRID_Y_COORDS = {
    "Y1": 0.0,
    "Y2": 3.0,
    "Y3": 6.0,
    "Y4": 9.0
}
FLOOR_LEVELS = {
    "1F": 0,
    "2F": 3000,
    "3F": 6000,
    "RF": 9000
}
FLOOR_HEIGHT = 3000  # mm

def load_ai_extracted_data():
    """AI抽出データを読み込む"""
    with open(JSON_FILE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def create_column_polygon(x_center, y_center, width_m, depth_m):
    """柱のポリゴンを生成"""
    half_w = width_m / 2
    half_d = depth_m / 2
    return f"POLYGON(({x_center-half_w} {y_center-half_d}, {x_center+half_w} {y_center-half_d}, {x_center+half_w} {y_center+half_d}, {x_center-half_w} {y_center+half_d}, {x_center-half_w} {y_center-half_d}))"

def seed_columns(cur, columns_data):
    """柱データを投入"""
    print("📍 柱データを投入中...")
    count = 0
    
    for col_type in columns_data:
        symbol = col_type["symbol"]
        width_mm = col_type["dimensions"]["width_mm"]
        depth_mm = col_type["dimensions"]["depth_mm"]
        height_mm = FLOOR_HEIGHT
        
        for loc in col_type["locations"]:
            grid_x = loc["grid_x"]
            grid_y = loc["grid_y"]
            x_center = GRID_X_COORDS[grid_x]
            y_center = GRID_Y_COORDS[grid_y]
            
            for floor in loc["floors"]:
                floor_level = FLOOR_LEVELS[floor]
                polygon = create_column_polygon(x_center, y_center, width_mm/1000, depth_mm/1000)
                
                cur.execute("""
                    INSERT INTO spatial_columns 
                    (project_id, layer, geometry, width_mm, height_mm, depth_mm, 
                     floor_level_mm, member_name, status, confidence, source_page, 
                     floor, grid_x, grid_y, edited_by_user)
                    VALUES (%s, %s, ST_GeomFromText(%s, 4326), %s, %s, %s, 
                            %s, %s, %s, %s, %s, 
                            %s, %s, %s, %s)
                """, (
                    DEMO_PROJECT_ID,
                    "L1_AI",
                    polygon,
                    width_mm,
                    height_mm,
                    depth_mm,
                    floor_level,
                    f"{symbol}_{floor}",
                    "detected",
                    col_type["confidence"],
                    1,
                    floor,
                    grid_x,
                    grid_y,
                    False
                ))
                count += 1
    
    print(f"   ✅ 柱 {count} 本投入完了")
    return count

def seed_beams(cur, beams_data):
    """梁データを投入"""
    print("📍 梁データを投入中...")
    count = 0
    
    # 大梁
    for girder in beams_data.get("girders", []):
        symbol = girder["symbol"]
        width_mm = girder["dimensions"]["width_mm"]
        height_mm = girder["dimensions"]["depth_mm"]  # 梁成
        
        for span in girder["spans"]:
            from_grid = span["from"].split("-")
            to_grid = span["to"].split("-")
            
            start_x = GRID_X_COORDS[from_grid[0]]
            start_y = GRID_Y_COORDS[from_grid[1]]
            end_x = GRID_X_COORDS[to_grid[0]]
            end_y = GRID_Y_COORDS[to_grid[1]]
            
            # 長さを計算
            length_mm = math.sqrt((end_x - start_x)**2 + (end_y - start_y)**2) * 1000
            
            for floor in girder["floors"]:
                floor_level = FLOOR_LEVELS[floor]
                half_w = width_mm / 1000 / 2
                
                if girder["direction"] == "X":
                    polygon = f"POLYGON(({start_x} {start_y-half_w}, {end_x} {start_y-half_w}, {end_x} {start_y+half_w}, {start_x} {start_y+half_w}, {start_x} {start_y-half_w}))"
                else:
                    polygon = f"POLYGON(({start_x-half_w} {start_y}, {start_x+half_w} {start_y}, {start_x+half_w} {end_y}, {start_x-half_w} {end_y}, {start_x-half_w} {start_y}))"
                
                cur.execute("""
                    INSERT INTO spatial_beams 
                    (project_id, layer, geometry, width_mm, height_mm, length_mm, 
                     floor_level_mm, member_name, status, confidence, source_page,
                     floor, start_grid_x, start_grid_y, end_grid_x, end_grid_y, edited_by_user)
                    VALUES (%s, %s, ST_GeomFromText(%s, 4326), %s, %s, %s, 
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s)
                """, (
                    DEMO_PROJECT_ID,
                    "L1_AI",
                    polygon,
                    width_mm,
                    height_mm,
                    length_mm,
                    floor_level,
                    f"{symbol}_{floor}",
                    "detected",
                    girder["confidence"],
                    1,
                    floor,
                    from_grid[0], from_grid[1],
                    to_grid[0], to_grid[1],
                    False
                ))
                count += 1
    
    # 小梁
    for beam in beams_data.get("secondary_beams", []):
        symbol = beam["symbol"]
        width_mm = beam["dimensions"]["width_mm"]
        height_mm = beam["dimensions"]["depth_mm"]
        
        for span in beam["spans"]:
            from_parts = span["from"].split("-")
            to_parts = span["to"].split("-")
            
            start_x = GRID_X_COORDS[from_parts[0]]
            start_y = GRID_Y_COORDS[from_parts[1]]
            end_x = GRID_X_COORDS[to_parts[0]]
            end_y = GRID_Y_COORDS[to_parts[1]]
            
            length_mm = math.sqrt((end_x - start_x)**2 + (end_y - start_y)**2) * 1000
            
            for floor in beam["floors"]:
                floor_level = FLOOR_LEVELS[floor]
                half_w = width_mm / 1000 / 2
                
                if beam["direction"] == "X":
                    polygon = f"POLYGON(({start_x} {start_y-half_w}, {end_x} {start_y-half_w}, {end_x} {start_y+half_w}, {start_x} {start_y+half_w}, {start_x} {start_y-half_w}))"
                else:
                    polygon = f"POLYGON(({start_x-half_w} {start_y}, {start_x+half_w} {start_y}, {start_x+half_w} {end_y}, {start_x-half_w} {end_y}, {start_x-half_w} {start_y}))"
                
                cur.execute("""
                    INSERT INTO spatial_beams 
                    (project_id, layer, geometry, width_mm, height_mm, length_mm, 
                     floor_level_mm, member_name, status, confidence, source_page,
                     floor, start_grid_x, start_grid_y, end_grid_x, end_grid_y, edited_by_user)
                    VALUES (%s, %s, ST_GeomFromText(%s, 4326), %s, %s, %s, 
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s)
                """, (
                    DEMO_PROJECT_ID,
                    "L1_AI",
                    polygon,
                    width_mm,
                    height_mm,
                    length_mm,
                    floor_level,
                    f"{symbol}_{floor}",
                    "detected",
                    beam["confidence"],
                    1,
                    floor,
                    from_parts[0], from_parts[1],
                    to_parts[0], to_parts[1],
                    False
                ))
                count += 1
    
    print(f"   ✅ 梁 {count} 本投入完了")
    return count

def seed_walls(cur, walls_data):
    """壁データを投入"""
    print("📍 壁データを投入中...")
    count = 0
    
    for wall in walls_data:
        symbol = wall["symbol"]
        thickness_mm = wall["thickness_mm"]
        
        for loc in wall["locations"]:
            from_parts = loc["from"].split("-")
            to_parts = loc["to"].split("-")
            
            start_x = GRID_X_COORDS[from_parts[0]]
            start_y = GRID_Y_COORDS[from_parts[1]]
            end_x = GRID_X_COORDS[to_parts[0]]
            end_y = GRID_Y_COORDS[to_parts[1]]
            floor = loc["floor"]
            floor_level = FLOOR_LEVELS[floor]
            
            half_t = thickness_mm / 1000 / 2
            
            if abs(end_x - start_x) > abs(end_y - start_y):
                # X方向の壁
                polygon = f"POLYGON(({start_x} {start_y-half_t}, {end_x} {start_y-half_t}, {end_x} {start_y+half_t}, {start_x} {start_y+half_t}, {start_x} {start_y-half_t}))"
            else:
                # Y方向の壁
                polygon = f"POLYGON(({start_x-half_t} {start_y}, {start_x+half_t} {start_y}, {start_x+half_t} {end_y}, {start_x-half_t} {end_y}, {start_x-half_t} {start_y}))"
            
            height_mm = FLOOR_HEIGHT - 700  # 階高 - 梁成
            
            cur.execute("""
                INSERT INTO spatial_walls 
                (project_id, layer, geometry, thickness_mm, height_mm, 
                 floor_level_mm, member_name, status, confidence, source_page,
                 floor, start_grid_x, start_grid_y, end_grid_x, end_grid_y, edited_by_user)
                VALUES (%s, %s, ST_GeomFromText(%s, 4326), %s, %s, 
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s)
            """, (
                DEMO_PROJECT_ID,
                "L1_AI",
                polygon,
                thickness_mm,
                height_mm,
                floor_level,
                f"{symbol}_{floor}",
                "detected",
                wall["confidence"],
                1,
                floor,
                from_parts[0], from_parts[1],
                to_parts[0], to_parts[1],
                False
            ))
            count += 1
    
    print(f"   ✅ 壁 {count} 面投入完了")
    return count

def seed_slabs(cur, slabs_data):
    """スラブデータを投入"""
    print("📍 スラブデータを投入中...")
    count = 0
    
    for slab in slabs_data:
        symbol = slab["symbol"]
        thickness_mm = slab["thickness_mm"]
        
        x_from = GRID_X_COORDS[slab["area_range"]["x_from"]]
        x_to = GRID_X_COORDS[slab["area_range"]["x_to"]]
        y_from = GRID_Y_COORDS[slab["area_range"]["y_from"]]
        y_to = GRID_Y_COORDS[slab["area_range"]["y_to"]]
        
        grid_x_from = slab["area_range"]["x_from"]
        grid_x_to = slab["area_range"]["x_to"]
        grid_y_from = slab["area_range"]["y_from"]
        grid_y_to = slab["area_range"]["y_to"]
        
        for floor in slab["floors"]:
            floor_level = FLOOR_LEVELS[floor]
            
            polygon = f"POLYGON(({x_from} {y_from}, {x_to} {y_from}, {x_to} {y_to}, {x_from} {y_to}, {x_from} {y_from}))"
            
            net_area = slab["net_area_per_floor_m2"].get(floor, slab["gross_area_m2"])
            gross_area = slab["gross_area_m2"]
            deduction = gross_area - net_area
            
            cur.execute("""
                INSERT INTO spatial_slabs 
                (project_id, layer, geometry, thickness_mm, 
                 floor_level_mm, member_name, status, confidence, source_page,
                 floor, grid_x_from, grid_x_to, grid_y_from, grid_y_to, 
                 gross_area_sqm, deduction_area_sqm, net_area_sqm, edited_by_user)
                VALUES (%s, %s, ST_GeomFromText(%s, 4326), %s, 
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s)
            """, (
                DEMO_PROJECT_ID,
                "L1_AI",
                polygon,
                thickness_mm,
                floor_level,
                f"{symbol}_{floor}",
                "detected",
                slab["confidence"],
                1,
                floor,
                grid_x_from, grid_x_to, grid_y_from, grid_y_to,
                gross_area, deduction, net_area,
                False
            ))
            count += 1
    
    print(f"   ✅ スラブ {count} 枚投入完了")
    return count

def clear_existing_data(cur):
    """既存データをクリア"""
    print("🗑️ 既存データをクリア中...")
    cur.execute("DELETE FROM spatial_columns WHERE project_id = %s", (DEMO_PROJECT_ID,))
    cur.execute("DELETE FROM spatial_beams WHERE project_id = %s", (DEMO_PROJECT_ID,))
    cur.execute("DELETE FROM spatial_walls WHERE project_id = %s", (DEMO_PROJECT_ID,))
    cur.execute("DELETE FROM spatial_slabs WHERE project_id = %s", (DEMO_PROJECT_ID,))
    print("   ✅ クリア完了")

def seed_ai_extracted_data():
    """AI抽出データをDBにシード"""
    print("=" * 60)
    print("AI抽出データ シード開始")
    print("=" * 60)
    
    # データ読み込み
    data = load_ai_extracted_data()
    print(f"📂 データソース: {data['metadata']['source']}")
    print(f"📅 抽出日: {data['metadata']['extraction_date']}")
    
    # DB接続
    conn = psycopg2.connect(
        host="db",
        port=5432,
        dbname="formwork_db",
        user="postgres",
        password="postgres"
    )
    
    try:
        cur = conn.cursor()
        
        # 既存データクリア
        clear_existing_data(cur)
        
        # データ投入
        col_count = seed_columns(cur, data["columns"])
        beam_count = seed_beams(cur, data["beams"])
        wall_count = seed_walls(cur, data["walls"])
        slab_count = seed_slabs(cur, data["slabs"])
        
        conn.commit()
        
        print("=" * 60)
        print("✅ シード完了サマリー")
        print("=" * 60)
        print(f"   柱:     {col_count} 本")
        print(f"   梁:     {beam_count} 本")
        print(f"   壁:     {wall_count} 面")
        print(f"   スラブ: {slab_count} 枚")
        print(f"   合計:   {col_count + beam_count + wall_count + slab_count} 部材")
        print("=" * 60)
        
    except Exception as e:
        conn.rollback()
        print(f"❌ エラー: {e}")
        raise
    finally:
        cur.close()
        conn.close()

if __name__ == "__main__":
    seed_ai_extracted_data()
