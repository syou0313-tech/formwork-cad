"""
新栄1丁目構造図モックデータをDBにシードするスクリプト

JSONファイル（shinei_verified.json）を読み込み、DBに投入する。
グリッドシステム（例: ①-A）を座標系（mm）に変換してGeometryを生成する。
"""

import sys
import os
import json
import math
import psycopg2
from psycopg2.extras import RealDictCursor
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

# パス設定
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

# DB接続
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db')
if 'postgresql+asyncpg' in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.replace('postgresql+asyncpg', 'postgresql')

DEMO_PROJECT_ID = "00000000-0000-0000-0000-000000000001"
# 優先順位: Agent生成ファイル > 完全版verified > 元ファイル
AGENT_JSON_PATH = os.path.join(BASE_DIR, "data", "mock_detections", "shinei_verified_agent.json")
COMPLETE_JSON_PATH = os.path.join(BASE_DIR, "data", "mock_detections", "shinei_verified_complete.json")
ORIGINAL_JSON_PATH = os.path.join(BASE_DIR, "data", "mock_detections", "shinei_verified.json")

# 優先順位: 完全版 > Agent生成版 > 元ファイル
# 完全版には階段・全壁タイプ・小梁・片持梁が含まれる
if os.path.exists(COMPLETE_JSON_PATH):
    JSON_FILE_PATH = COMPLETE_JSON_PATH
    print(f"[INFO] 完全版データを使用します: {JSON_FILE_PATH}")
elif os.path.exists(AGENT_JSON_PATH):
    JSON_FILE_PATH = AGENT_JSON_PATH
    print(f"[INFO] Agent生成データを使用します: {JSON_FILE_PATH}")
else:
    JSON_FILE_PATH = ORIGINAL_JSON_PATH
    print(f"[INFO] オリジナルデータを使用します: {JSON_FILE_PATH}")

class GridSystem:
    def __init__(self, grid_data):
        self.x_axis = grid_data['x_axis'] # ["①", "②", ...]
        self.y_axis = grid_data['y_axis'] # ["A", "B", ...]
        self.x_spans = grid_data['x_spans_mm']
        self.y_spans = grid_data['y_spans_mm']
        
        # 座標マップ作成
        self.x_coords = {}
        current_x = 0
        for i, label in enumerate(self.x_axis):
            self.x_coords[label] = current_x
            if i < len(self.x_spans):
                current_x += self.x_spans[i]
                
        self.y_coords = {}
        current_y = 0
        for i, label in enumerate(self.y_axis):
            self.y_coords[label] = current_y
            if i < len(self.y_spans):
                current_y += self.y_spans[i]

    def get_point(self, grid_x, grid_y, offset_x=0, offset_y=0):
        """グリッド名から座標(m単位)を取得。offsetはmm指定"""
        gx = str(grid_x)
        gy = str(grid_y)
        
        # X座標計算
        if gx in self.x_coords:
            x = self.x_coords[gx]
        elif '.' in gx:
            base, decimal = gx.split('.')
            if base in self.x_coords:
                idx = self.x_axis.index(base)
                if idx < len(self.x_spans):
                    x = self.x_coords[base] + self.x_spans[idx] * (float(f"0.{decimal}"))
                else:
                    x = self.x_coords[base]
            else:
                 x = 0
        else:
            x = 0

        # Y座標計算
        if gy in self.y_coords:
            y = self.y_coords[gy]
        elif '.' in gy:
            base, decimal = gy.split('.')
            if base in self.y_coords:
                idx = self.y_axis.index(base)
                if idx < len(self.y_spans):
                    y = self.y_coords[base] + self.y_spans[idx] * (float(f"0.{decimal}"))
                else:
                    y = self.y_coords[base]
            else:
                y = 0
        else:
            y = 0

        final_x = (x + float(offset_x)) / 1000.0
        final_y = (y + float(offset_y)) / 1000.0
        return final_x, final_y

def load_json():
    print(f"[INFO] JSONファイル読み込み: {JSON_FILE_PATH}")
    with open(JSON_FILE_PATH, 'r', encoding='utf-8') as f:
        return json.load(f)

def clean_database(cur):
    print("既存データの削除...")
    tables = ['spatial_columns', 'spatial_beams', 'spatial_walls', 'spatial_slabs', 'spatial_foundations']
    for t in tables:
        # spatial_foundations might fail if run before migration, but schema should be applied now
        try:
             cur.execute(f"DELETE FROM {t} WHERE project_id = %s", (DEMO_PROJECT_ID,))
        except psycopg2.Error:
            print(f"⚠️ {t} delete failed (maybe table missing), skipping")
            pass
            
    cur.execute("DELETE FROM floor_master WHERE project_id = %s", (DEMO_PROJECT_ID,))
    cur.execute("DELETE FROM member_master WHERE project_id = %s", (DEMO_PROJECT_ID,))
    print("✅ 削除完了")

def create_project(cur):
    cur.execute("SELECT id FROM projects WHERE id = %s", (DEMO_PROJECT_ID,))
    if not cur.fetchone():
        print("🆕 プロジェクト作成...")
        cur.execute("""
            INSERT INTO projects (id, name, status, created_at, updated_at)
            VALUES (%s, '新栄1丁目構造モデル', 'active', NOW(), NOW())
        """, (DEMO_PROJECT_ID,))

def seed_floors(cur, floor_data):
    if not floor_data:
        print("⚠️ WARNING: floor_data is None/Empty in seed_floors!")
        return
        
    print("\n🏢 フロアデータの投入...")
    order_index = 0
    for floor_name, details in floor_data.items():
        level = details.get('floor_level_mm', details.get('fl_mm', 0))
        cur.execute("""
            INSERT INTO floor_master (project_id, floor_name, floor_level_mm, order_index, verified_by_user, created_at, updated_at)
            VALUES (%s, %s, %s, %s, FALSE, NOW(), NOW())
        """, (DEMO_PROJECT_ID, floor_name, level, order_index))
        order_index += 1
    print(f"✅ {len(floor_data)} フロア")



def seed_columns(cur, data, grid_sys, master_map, floor_heights):
    count = 0
    print("\n🏛️ 柱データの投入...")
    for item in data:
        symbol = item['symbol']
        w = item['dimensions']['width_mm']
        d = item['dimensions']['depth_mm']
        
        for loc in item['locations']:
            gx, gy = loc['grid_x'], loc['grid_y']
            cx, cy = grid_sys.get_point(gx, gy)
            
            hw, hd = w / 2000.0, d / 2000.0
            wkt = f"POLYGON(({cx-hw} {cy-hd}, {cx+hw} {cy-hd}, {cx+hw} {cy+hd}, {cx-hw} {cy+hd}, {cx-hw} {cy-hd}))"
            
            for floor in loc['floors']:
                mm_id = master_map.get((symbol, floor))
                # height_mm from floor height dict
                h = floor_heights.get(floor, {}).get('height_mm', 3000)
                fl = floor_heights.get(floor, {}).get('fl_mm', 0)
                
                cur.execute("""
                    INSERT INTO spatial_columns (
                        project_id, geometry, width_mm, depth_mm, height_mm,
                        floor_level_mm, z_offset_mm,
                        column_type_name, layer, status, floor, member_name,
                        grid_x, grid_y, edited_by_user, member_master_id, source_page, created_at, updated_at
                    ) VALUES (%s, ST_GeomFromText(%s, 4326), %s, %s, %s,
                              %s, 0,
                              %s, 'L1_COL', 'detected', %s, %s,
                              %s, %s, FALSE, %s, 120, NOW(), NOW())
                """, (DEMO_PROJECT_ID, wkt, w, d, h, fl, symbol, floor, f"{symbol}_{floor}", gx, gy, mm_id))
                count += 1

                
                # Synthesis: Create Foundation if 1F
                if floor == '1F':
                    seed_synthetic_foundation(cur, cx, cy, symbol, gx, gy)
                    
    print(f"✅ 柱 {count} 本")

def seed_synthetic_foundation(cur, cx, cy, col_symbol, gx, gy):
    """1F柱直下に独立基礎（フーチング）を生成"""
    # 簡易ロジック: 柱幅+600mmのフーチング
    f_width = 1000 # mm
    f_depth = 1000 # mm
    f_height = 600 # mm
    
    hw, hd = f_width / 2000.0, f_depth / 2000.0
    wkt = f"POLYGON(({cx-hw} {cy-hd}, {cx+hw} {cy-hd}, {cx+hw} {cy+hd}, {cx-hw} {cy+hd}, {cx-hw} {cy-hd}))"
    
    cur.execute("""
        INSERT INTO spatial_foundations (
            project_id, geometry, width_mm, depth_mm, height_mm,
            foundation_type_name, layer, status, floor, member_name,
            edited_by_user, created_at, updated_at
        ) VALUES (%s, ST_GeomFromText(%s, 4326), %s, %s, %s,
                  %s, 'L0_FOUNDATION', 'synthetic', '1F', %s,
                  FALSE, NOW(), NOW())
    """, (DEMO_PROJECT_ID, wkt, f_width, f_depth, f_height, 
          f"F_{col_symbol}", f"F_{col_symbol}_{gx}_{gy}"))

def seed_beams(cur, beams_data, grid_sys, master_map, floor_heights):
    count = 0
    print("\n🔨 梁・片持ち梁・基礎小梁データの投入...")
    
    # Girders, Secondary Beams, Cantilevers, Foundation Beams
    sources = [
        (beams_data.get('girders', []), 'L2_BEAM'),
        (beams_data.get('secondary_beams', []), 'L2_BEAM_SUB'),
        (beams_data.get('cantilevers', []), 'L2_BEAM_CANTILEVER'),
        (beams_data.get('foundation_beams', []), 'L0_FOUNDATION_BEAM')
    ]
    
    for items, layer_name in sources:
        for item in items:
            symbol = item['symbol']
            w = item['dimensions']['width_mm']
            h = item['dimensions']['height_mm']
            
            for span in item['spans']:
                fx, fy = span['from_grid'].split('-')
                tx, ty = span['to_grid'].split('-')
                
                off_y = span.get('offset_y_mm', 0) # Cantilever offset
                
                x1, y1 = grid_sys.get_point(fx, fy, 0, off_y)
                x2, y2 = grid_sys.get_point(tx, ty, 0, off_y)
                
                hw = w / 2000.0
                # Geometry calculation (Simple rectangle aligned with axis for demo)
                if abs(x1 - x2) < 0.01: # Vertical
                    wkt = f"POLYGON(({x1-hw} {y1}, {x1+hw} {y1}, {x1+hw} {y2}, {x1-hw} {y2}, {x1-hw} {y1}))"
                    length = abs(y2 - y1) * 1000
                else: # Horizontal
                    wkt = f"POLYGON(({x1} {y1-hw}, {x2} {y1-hw}, {x2} {y1+hw}, {x1} {y1+hw}, {x1} {y1-hw}))"
                    length = abs(x2 - x1) * 1000
                    
                for floor in span['floors']:
                    try:
                        mm_id = master_map.get((symbol, floor))
                        fl = floor_heights.get(floor, {}).get('fl_mm', 0)
                        
                        cur.execute("""
                            INSERT INTO spatial_beams (
                                project_id, geometry, width_mm, height_mm, length_mm,
                                floor_level_mm, z_offset_mm,
                                beam_type_name, layer, status, floor, member_name,
                                start_grid_x, start_grid_y, end_grid_x, end_grid_y,
                                edited_by_user, member_master_id, source_page, created_at, updated_at
                            ) VALUES (%s, ST_GeomFromText(%s, 4326), %s, %s, %s,
                                      %s, 0,
                                      %s, %s, 'detected', %s, %s,
                                      %s, %s, %s, %s,
                                      FALSE, %s, 120, NOW(), NOW())
                        """, (DEMO_PROJECT_ID, wkt, w, h, length, fl, symbol, layer_name, floor, f"{symbol}_{floor}", fx, fy, tx, ty, mm_id))
                        count += 1
                    except Exception as e:
                        print(f"[ERROR] seed_beams failed for {symbol} on {floor}: {e}", flush=True)
                        print(f"Debug: w={type(w)} h={type(h)} fl={type(fl)} mm_id={type(mm_id)} length={type(length)}", flush=True)
                        # continue instead of raise
    print(f"✅ 梁系合計 {count} 本")

def seed_walls(cur, walls_data, grid_sys, master_map, floor_heights):
    count = 0
    print("\n🧱 壁データの投入...")
    for item in walls_data:
        symbol = item['symbol']
        t = item['thickness_mm']
        
        for loc in item['locations']:
            fx, fy = loc['start_grid'].split('-')
            tx, ty = loc['end_grid'].split('-')
            
            x1, y1 = grid_sys.get_point(fx, fy)
            x2, y2 = grid_sys.get_point(tx, ty)
            
            ht = t / 2000.0
            
            # Base Wall Polygon (Outer Ring)
            if abs(x1 - x2) < 0.01: # Vertical Wall (Y-axis)
                wall_poly = box(x1-ht, min(y1, y2), x1+ht, max(y1, y2))
                wall_length = abs(y2 - y1)
                is_vertical = True
                start_pt = (x1, min(y1, y2))
            else: # Horizontal Wall (X-axis)
                wall_poly = box(min(x1, x2), y1-ht, max(x1, x2), y1+ht)
                wall_length = abs(x2 - x1)
                is_vertical = False
                start_pt = (min(x1, x2), y1)

            # Openings preparation
            openings_data = loc.get('openings', [])
            ai_data = json.dumps({"openings": openings_data}) if openings_data else None

            for floor in loc['floors']:
                mm_id = master_map.get((symbol, floor))
                fh_val = floor_heights.get(floor, {})
                h_val = fh_val.get('height_mm', 3000) if isinstance(fh_val, dict) else fh_val if isinstance(fh_val, (int, float)) else 3000
                
                # Calculate Holes for this specific wall instance
                # Note: This is 2D plan view hole. Windows are strictly speaking "above floor", 
                # but on a 2D Plan, a window usually cuts the wall lines.
                # However, usually for formwork, we want 3D substraction. 
                # Be careful: PostGIS Geometry here is 2D Polygon (Floor Plan representation).
                # Subtracting window from 2D Plan Polygon means the wall is "cut" in plan view?
                # Usually detailed drawings show window details.
                # The User said "Reflect on Drawing". 
                # If we cut the 2D polygon, it looks like a gap in 2D view.
                
                # Let's create holes based on length ratio
                holes = []
                for opening in openings_data:
                    ow = opening.get('width_mm', 900) / 1000.0 # m
                    ratio = opening.get('position_ratio', 0.5)
                    
                    # Center of opening along the wall
                    center_dist = wall_length * ratio
                    
                    if is_vertical:
                        # Y-axis wall
                        cy = start_pt[1] + center_dist
                        cx = start_pt[0]
                        # Hole geo
                        hole_min_y = cy - (ow / 2)
                        hole_max_y = cy + (ow / 2)
                        hole_min_x = cx - ht + 0.01 # Slightly inside to ensure valid polygon if needed, or exact
                        hole_max_x = cx + ht - 0.01
                         # Actually for plan view, full thickness cut is clear
                        hole_poly = box(cx - ht*0.9, hole_min_y, cx + ht*0.9, hole_max_y)
                    else:
                        # X-axis wall
                        cx = start_pt[0] + center_dist
                        cy = start_pt[1]
                        hole_min_x = cx - (ow / 2)
                        hole_max_x = cx + (ow / 2)
                        hole_poly = box(hole_min_x, cy - ht*0.9, hole_max_x, cy + ht*0.9)
                        
                    holes.append(hole_poly)
                
                # Subtract holes
                final_poly = wall_poly
                for hole in holes:
                    final_poly = final_poly.difference(hole)
                wkt = final_poly.wkt
                try:
                    fl = floor_heights.get(floor, 0)
                    if isinstance(fl, dict): fl = fl.get('fl_mm', 0)
                    h = floor_heights.get(floor, {}).get('height_mm', 3000) if isinstance(floor_heights.get(floor), dict) else 3000
                    
                    cur.execute("""
                        INSERT INTO spatial_walls (
                            project_id, geometry, thickness_mm, height_mm,
                            floor_level_mm, z_offset_mm,
                            wall_type_name, layer, status, floor, member_name,
                            start_grid_x, start_grid_y, end_grid_x, end_grid_y,
                            edited_by_user, original_ai_data, member_master_id, source_page, created_at, updated_at
                        ) VALUES (%s, ST_GeomFromText(%s, 4326), %s, %s,
                                  %s, 0,
                                  %s, 'L3_WALL', 'detected', %s, %s,
                                  %s, %s, %s, %s,
                                  FALSE, %s, %s, 120, NOW(), NOW())
                    """, (DEMO_PROJECT_ID, wkt, t, h_val, fl, symbol, floor, f"{symbol}_{floor}", fx, fy, tx, ty, ai_data, mm_id))
                    count += 1
                except Exception as e:
                    print(f"[ERROR] seed_walls failed for {symbol} on {floor}: {e}")
                    print(f"Debug: fl={type(fl)}")
                    raise e
    print(f"✅ 壁 {count} 枚")

def seed_slabs(cur, slabs_data, grid_sys, master_map, floor_heights):
    """スラブデータをDBに投入"""
    count = 0
    print("\n[INFO] スラブデータの投入...")
    for item in slabs_data:
        symbol = item['symbol']
        t = item['thickness_mm']
        slab_type = item.get('slab_type', 'standard')
        
        for loc in item['locations']:
            # 新フォーマット: grid_start, grid_end (例: "①-A", "⑤-C")
            grid_start = loc.get('grid_start', '')
            grid_end = loc.get('grid_end', '')
            
            if grid_start and grid_end:
                # "①-A" → grid_x="①", grid_y="A"
                gx_start, gy_start = grid_start.split('-')
                gx_end, gy_end = grid_end.split('-')
            else:
                # 旧フォーマット（互換性）
                gx_start = loc['grid_range']['x'][0]
                gx_end = loc['grid_range']['x'][1]
                gy_start = loc['grid_range']['y'][0]
                gy_end = loc['grid_range']['y'][1]
            
            x1, y1 = grid_sys.get_point(gx_start, gy_start)
            x2, y2 = grid_sys.get_point(gx_end, gy_end)
            
            # Simple rectangle
            wkt = f"POLYGON(({x1} {y1}, {x2} {y1}, {x2} {y2}, {x1} {y2}, {x1} {y1}))"
            
            # AI data (openings, cantilever info)
            ai_data_dict = {}
            if loc.get('openings'):
                ai_data_dict['openings'] = loc['openings']
            if loc.get('cantilever_mm'):
                ai_data_dict['cantilever_mm'] = loc['cantilever_mm']
            if loc.get('note'):
                ai_data_dict['note'] = loc['note']
            ai_data = json.dumps(ai_data_dict) if ai_data_dict else None

            for floor in loc['floors']:
                mm_id = master_map.get((symbol, floor))
                # Z軸データを取得
                fh = floor_heights.get(floor, {})
                fl_mm = fh.get('fl_mm', 0) if isinstance(fh, dict) else 0
                
                cur.execute("""
                    INSERT INTO spatial_slabs (
                        project_id, geometry, thickness_mm,
                        floor_level_mm, z_offset_mm,
                        slab_type_name, layer, status, floor, member_name,
                        edited_by_user, original_ai_data, member_master_id, source_page, created_at, updated_at
                    ) VALUES (%s, ST_GeomFromText(%s, 4326), %s,
                              %s, 0,
                              %s, 'L4_SLAB', 'detected', %s, %s,
                              FALSE, %s, %s, 120, NOW(), NOW())
                """, (DEMO_PROJECT_ID, wkt, t, fl_mm, slab_type, floor, f"{symbol}_{floor}", ai_data, mm_id))
                count += 1
    print(f"[OK] スラブ {count} 枚")

def seed_stairs(cur, stairs_data, grid_sys, master_map, floor_heights):
    """階段データをDBに投入（新テーブル構造対応）"""
    count = 0
    print("\n[INFO] 階段データの投入...")
    for item in stairs_data:
        symbol = item['symbol']
        stair_type = item.get('stair_type', 'straight')
        dims = item.get('dimensions', {})
        width_mm = dims.get('width_mm', 1200)
        tread_mm = dims.get('tread_mm', 270)
        riser_mm = dims.get('riser_mm', 170)
        
        for loc in item['locations']:
            # grid_range: {x: [start, end], y: [start, end]}
            gx_start = loc['grid_range']['x'][0]
            gx_end = loc['grid_range']['x'][1]
            gy_start = loc['grid_range']['y'][0]
            gy_end = loc['grid_range']['y'][1]
            
            x1, y1 = grid_sys.get_point(gx_start, gy_start)
            x2, y2 = grid_sys.get_point(gx_end, gy_end)
            
            # Simple rectangle for stair footprint
            wkt = f"POLYGON(({x1} {y1}, {x2} {y1}, {x2} {y2}, {x1} {y2}, {x1} {y1}))"
            
            # 階段は start_floor から end_floor をカバー
            floors = loc['floors']
            start_floor = floors[0] if floors else '1F'
            end_floor = floors[-1] if len(floors) > 1 else floors[0] if floors else '2F'
            
            # Z軸データを取得
            fh_start = floor_heights.get(start_floor, {})
            fl_mm = fh_start.get('fl_mm', 0) if isinstance(fh_start, dict) else 0
            
            # 階段の総高さ = 終了階FL - 開始階FL
            fh_end = floor_heights.get(end_floor, {})
            end_fl = fh_end.get('fl_mm', 3000) if isinstance(fh_end, dict) else 3000
            height_mm = end_fl - fl_mm if end_fl > fl_mm else 3000
            
            # 段数計算
            number_of_steps = int(height_mm / riser_mm) if riser_mm > 0 else 17
            total_rise_mm = riser_mm * number_of_steps
            
            # 型枠面積計算（簡易）
            formwork_area = 0
            for comp in loc.get('components', []):
                formwork_area += comp.get('formwork_sqm', 0)
            
            # AI data
            ai_data = json.dumps({
                "components": loc.get('components', []),
                "note": item.get('note', '')
            })
            
            cur.execute("""
                INSERT INTO spatial_stairs (
                    project_id, geometry, stair_type, symbol, description, width_mm,
                    riser_mm, tread_mm, landing_thickness_mm, step_count,
                    floor, floor_level_mm,
                    layer, status, confidence,
                    grid_x_from, grid_y_from, grid_x_to, grid_y_to, member_name,
                    landing_formwork_sqm, flight_formwork_sqm, stringer_formwork_sqm, total_formwork_sqm,
                    edited_by_user, original_ai_data,
                    source_page, created_at, updated_at
                ) VALUES (%s, ST_GeomFromText(%s, 4326), %s, %s, %s, %s,
                          %s, %s, %s, %s,
                          %s, %s,
                          'L5_STAIR', 'detected', 0.9,
                          %s, %s, %s, %s, %s,
                          %s, %s, %s, %s,
                          FALSE, %s,
                          120, NOW(), NOW())
            """, (DEMO_PROJECT_ID, wkt, stair_type, symbol, item.get('description', ''), width_mm,
                  riser_mm, tread_mm, dims.get('landing_thickness_mm', 150), number_of_steps,
                  start_floor, fl_mm,
                  gx_start, gy_start, gx_end, gy_end, f"{symbol}_{start_floor}",
                  # 型枠面積の内訳を取得
                  next((c.get('formwork_sqm', 0) for c in loc.get('components', []) if c.get('type') == 'landing_slab'), 0),
                  next((c.get('formwork_sqm', 0) for c in loc.get('components', []) if c.get('type') == 'flight'), 0),
                  next((c.get('formwork_sqm', 0) for c in loc.get('components', []) if c.get('type') == 'stringer'), 0),
                  formwork_area,
                  ai_data))
            count += 1
    print(f"[OK] 階段 {count} 箇所")

def seed_member_masters(cur, data):
    print("\n📚 部材マスターデータの投入...")
    count = 0
    seen = set() # (code, floor) to prevent duplicates via multiple locations
    master_map = {} # (code, floor) -> id

    # Get floor heights mapping
    meta = data.get('metadata', {})
    raw_fh = meta.get('floor_heights')
    if raw_fh is None:
        print("⚠️ WARNING: floor_heights is None in metadata. Using defaults.")
        raw_fh = {}
    
    floor_heights = {}
    for k, v in raw_fh.items():
        if isinstance(v, dict) and 'height_mm' in v:
            floor_heights[k] = v['height_mm']
        else:
            floor_heights[k] = 3000 # Default fallback

    # 1. Columns
    for item in data.get('columns', []):
        code = item['symbol']
        w = item['dimensions']['width_mm']
        d = item['dimensions']['depth_mm']
        rebar = json.dumps(item.get('rebar_spec', {}))
        fc = item.get('concrete_fc', 21)
        
        # Collect all floors for this symbol
        floors = set()
        for loc in item['locations']:
            floors.update(loc['floors'])
            
        for floor in floors:
            if (code, floor) in seen: continue
            h = floor_heights.get(floor, 3000)
            cur.execute("""
                INSERT INTO member_master (
                    project_id, member_code, member_type, floor_name, 
                    width_mm, depth_mm, height_mm, concrete_fc, 
                    rebar_spec,
                    detected_by_ai, verified_by_user, created_at, updated_at
                ) VALUES (%s, %s, 'column', %s, %s, %s, %s, %s, %s, FALSE, FALSE, NOW(), NOW())
                RETURNING id
            """, (DEMO_PROJECT_ID, code, floor, w, d, h, fc, rebar))
            new_id = cur.fetchone()['id']
            master_map[(code, floor)] = new_id
            seen.add((code, floor))
            count += 1

    # 2. Beams (including Foundation Beams)
    beams_data = data.get('beams', {})
    sources = [
        (beams_data.get('girders', []), 'beam'),
        (beams_data.get('secondary_beams', []), 'beam'),
        (beams_data.get('cantilevers', []), 'beam'),
        (beams_data.get('foundation_beams', []), 'foundation_beam')
    ]
    for items, mtype in sources:
        for item in items:
            code = item['symbol']
            w = item['dimensions']['width_mm']
            h = item['dimensions']['height_mm'] # depth for beam
            rebar = json.dumps(item.get('rebar_spec', {}))
            fc = item.get('concrete_fc', 21)
            
            floors = set()
            for span in item['spans']:
                floors.update(span['floors'])
                
            for floor in floors:
                if (code, floor) in seen: continue
                
                cur.execute("""
                    INSERT INTO member_master (
                        project_id, member_code, member_type, floor_name,
                        width_mm, depth_mm, concrete_fc, 
                        rebar_spec,
                        detected_by_ai, verified_by_user, created_at, updated_at
                    ) VALUES (%s, %s, 'beam', %s, %s, %s, %s, %s, FALSE, FALSE, NOW(), NOW())
                    RETURNING id
                """, (DEMO_PROJECT_ID, code, floor, w, h, fc, rebar))
                new_id = cur.fetchone()['id']
                master_map[(code, floor)] = new_id
                seen.add((code, floor))
                count += 1

    # 3. Walls
    for item in data.get('walls', []):
        code = item['symbol']
        t = item['thickness_mm']
        rebar = json.dumps(item.get('rebar_spec', {}))
        fc = item.get('concrete_fc', 21)
        
        floors = set()
        for loc in item['locations']:
            floors.update(loc['floors'])
            
        for floor in floors:
            if (code, floor) in seen: continue
            
            h = floor_heights.get(floor, 3000)
            
            cur.execute("""
                INSERT INTO member_master (
                    project_id, member_code, member_type, floor_name,
                    thickness_mm, height_mm, concrete_fc, 
                    rebar_spec,
                    detected_by_ai, verified_by_user, created_at, updated_at
                ) VALUES (%s, %s, 'wall', %s, %s, %s, %s, %s, FALSE, FALSE, NOW(), NOW())
                RETURNING id
            """, (DEMO_PROJECT_ID, code, floor, t, h, fc, rebar))
            new_id = cur.fetchone()['id']
            master_map[(code, floor)] = new_id
            seen.add((code, floor))
            count += 1
            
    # 4. Slabs
    for item in data.get('slabs', []):
        code = item['symbol']
        t = item['thickness_mm']
        rebar = json.dumps(item.get('rebar_spec', {}))
        fc = item.get('concrete_fc', 21)
        
        floors = set()
        for loc in item['locations']:
            floors.update(loc['floors'])
            
        for floor in floors:
            if (code, floor) in seen: continue
            cur.execute("""
                INSERT INTO member_master (
                    project_id, member_code, member_type, floor_name,
                    thickness_mm, concrete_fc, 
                    rebar_spec,
                    detected_by_ai, verified_by_user, created_at, updated_at
                ) VALUES (%s, %s, 'slab', %s, %s, %s, %s, FALSE, FALSE, NOW(), NOW())
                RETURNING id
            """, (DEMO_PROJECT_ID, code, floor, t, fc, rebar))
            new_id = cur.fetchone()['id']
            master_map[(code, floor)] = new_id
            seen.add((code, floor))
            count += 1

    # 5. Openings (Windows, Doors from Walls)
    for item in data.get('walls', []):
        for loc in item['locations']:
            floors = loc['floors']
            for opening in loc.get('openings', []):
                code = opening['symbol']
                otype = opening['type'] # window, door
                w = opening.get('width_mm', 0)
                h = opening.get('height_mm', 0)
                
                for floor in floors:
                    member_type_val = f"opening_{otype}" 
                    
                    if (code, floor) in seen: continue
                    
                    cur.execute("""
                        INSERT INTO member_master (
                            project_id, member_code, member_type, floor_name,
                            width_mm, height_mm, 
                            detected_by_ai, verified_by_user, created_at, updated_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, FALSE, FALSE, NOW(), NOW())
                        RETURNING id
                    """, (DEMO_PROJECT_ID, code, member_type_val, floor, w, h))
                    
                    new_id = cur.fetchone()['id']
                    master_map[(code, floor)] = new_id
                    seen.add((code, floor))
                    count += 1

    print(f"✅ 部材マスター {count} 件")
    return master_map

def main():
    try:
        conn = psycopg2.connect(DATABASE_URL)
        conn.autocommit = True
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        data = load_json()
        print(f"DEBUG MAIN: metadata keys: {data.get('metadata', {}).keys()}")
        
        grid_sys = GridSystem(data['metadata']['grid_system'])
        
        create_project(cur)
        clean_database(cur)
        
        # Use floor_heights from metadata if floors is missing
        floors_source = data.get('floors')
        if not floors_source:
             floors_source = data.get('metadata', {}).get('floor_heights')
             
        seed_floors(cur, floors_source)
        
        # 1. First, create Member Masters and get mapping
        master_map = seed_member_masters(cur, data)
        # Keep full floor info (fl_mm and height_mm)
        floor_info = data['metadata']['floor_heights']

        # 2. Then, seed spatial elements linked to master
        if 'columns' in data:
            seed_columns(cur, data['columns'], grid_sys, master_map, floor_info)
        if 'beams' in data:
            seed_beams(cur, data['beams'], grid_sys, master_map, floor_info)
        if 'walls' in data:
            seed_walls(cur, data['walls'], grid_sys, master_map, floor_info)
        if 'slabs' in data:
            seed_slabs(cur, data['slabs'], grid_sys, master_map, floor_info)
        if 'stairs' in data:
            seed_stairs(cur, data['stairs'], grid_sys, master_map, floor_info)
            
        cur.close()
        conn.close()
        print("🎉 モックデータ(Foundations, Cantilevers, Openings, Stairs含む)投入完了")
        
    except Exception as e:
        print(f"[ERROR] Error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
