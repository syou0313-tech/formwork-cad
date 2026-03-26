"""
検証済みモックデータ投入スクリプト

このスクリプトは、目視確認（マルチエージェント模擬）によって
実際の構造図から抽出したデータをDBに投入します。

ハルシネーションなし - 全てのデータは図面を直接確認して記録

出典:
- 新栄1丁目　構造図.pdf（ページ6-12）
- 作成日: 2025-12-30
"""

import json
import os
import sys
import uuid
from sqlmodel import Session, select, delete
from uuid import UUID

# プロジェクトルートをパスに追加
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from app.models.spatial import MemberMaster

# DB接続
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/formwork_db")
engine = create_engine(DATABASE_URL.replace("+asyncpg", ""))

def load_verified_data():
    """検証済みJSONデータを読み込む"""
    data_path = os.path.join(os.path.dirname(__file__), "..", "data", "mock_detections", "shinei_verified.json")
    with open(data_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def seed_verified_data():
    """検証済みデータをDBに投入"""
    print("=" * 60)
    print("[INFO] 検証済みモックデータ投入（目視確認によるハルシネーションなしデータ）")
    print("=" * 60)
    
    data = load_verified_data()
    metadata = data['metadata']
    grid = metadata['grid_system']
    floors = metadata['floor_heights']
    
    # グリッド定義
    x_axis_labels = grid['x_axis'] # ["①", "②", "③", "④", "⑤", "⑥"]
    y_axis_labels = grid['y_axis'] # ["A", "B", "C", "D", "E", "F", "G"]
    
    # グリッド座標を計算してキャッシュ
    x_coords = [0.0]
    current_x = 0.0
    for span in grid['x_spans_mm']:
        current_x += span
        x_coords.append(current_x / 1000.0)
        
    y_coords = [0.0]
    current_y = 0.0
    for span in grid['y_spans_mm']:
        current_y += span
        y_coords.append(current_y / 1000.0)

    def parse_grid_val(val_str: str, labels: list) -> float:
        """グリッド文字列（例: '①', '3.5', 'A', 'D'）をインデックス（float）に変換"""
        # 数値そのものの場合（例: "3.5"）
        try:
            return float(val_str) - 1.0 # 1-based to 0-based
        except ValueError:
            pass

        # ラベルの場合（例: "①", "A"）
        if val_str in labels:
            return float(labels.index(val_str))
            
        # 複合ラベル（例: "③.5"）対応
        for i, label in enumerate(labels):
            if val_str.startswith(label):
                try:
                    suffix = val_str[len(label):]
                    return float(i) + float(suffix)
                except ValueError:
                    pass
        
        return 0.0


    def grid_to_meters(grid_x: str, grid_y: str) -> tuple:
        """通り芯座標をメートル座標に変換 (線形補間対応)"""
        ix = parse_grid_val(grid_x, x_axis_labels)
        iy = parse_grid_val(grid_y, y_axis_labels)
        
        # X座標計算
        idx_x = int(ix)
        frac_x = ix - idx_x
        if idx_x >= len(x_coords) - 1:
            x_m = x_coords[-1]
        else:
            x_m = x_coords[idx_x] + (x_coords[idx_x+1] - x_coords[idx_x]) * frac_x
            
        # Y座標計算
        idx_y = int(iy)
        frac_y = iy - idx_y
        if idx_y >= len(y_coords) - 1:
            y_m = y_coords[-1]
        else:
            y_m = y_coords[idx_y] + (y_coords[idx_y+1] - y_coords[idx_y]) * frac_y
            
        return x_m, y_m
    
    project_id = uuid.UUID("00000000-0000-0000-0000-000000000000")
    
    with Session(engine) as session:
        # 既存データ削除
        for table in ['spatial_columns', 'spatial_beams', 'spatial_walls', 'spatial_slabs']:
            session.execute(text(f"DELETE FROM {table} WHERE project_id = :pid"), {"pid": project_id})
        session.commit()
        print("[OK] 既存データ削除完了")
        
        # MemberMaster ID Map作成
        master_map = {}
        masters = session.query(MemberMaster).filter(MemberMaster.project_id == project_id).all()
        for m in masters:
            master_map[m.member_code] = m.id
        print(f"[INFO] Loaded {len(master_map)} master records for linking.")

        counts = {"columns": 0, "beams": 0, "walls": 0, "slabs": 0}
        
        # === 柱の投入 ===
        print(f"[INFO] Loading data from file... (Check logs for path)")
        # Debug: Print first wall openings
        if data.get("walls"):
             w0 = data["walls"][0]
             if w0.get("locations") and w0["locations"][0].get("openings"):
                 print(f"[DEBUG] First Wall Opening Data: {w0['locations'][0]['openings'][0]}")
        print("\n[INFO] 柱データ投入...")
        for col_def in data['columns']:
            symbol = col_def['symbol']
            width = col_def['dimensions']['width_mm']
            depth = col_def['dimensions']['depth_mm']
            confidence = col_def.get('confidence', 0.9)
            
            for loc in col_def['locations']:
                grid_x = loc['grid_x']
                grid_y = loc['grid_y']
                x_m, y_m = grid_to_meters(grid_x, grid_y)
                
                for floor in loc['floors']:
                    floor_level = floors[floor]['fl_mm'] / 1000.0
                    height = floors[floor]['height_mm']
                    
                    # WKT Polygon（柱の断面）
                    hw = (width / 1000.0) / 2
                    hd = (depth / 1000.0) / 2
                    wkt = f"POLYGON(({x_m-hw} {y_m-hd}, {x_m+hw} {y_m-hd}, {x_m+hw} {y_m+hd}, {x_m-hw} {y_m+hd}, {x_m-hw} {y_m-hd}))"
                    
                    member_name = f"{symbol}_{floor}"
                    
                    session.execute(text("""
                        INSERT INTO spatial_columns 
                        (project_id, geometry, width_mm, depth_mm, height_mm, floor, floor_level_mm, 
                         grid_x, grid_y, member_name, layer, status, confidence, edited_by_user, member_master_id)
                        VALUES (:pid, ST_GeomFromText(:wkt, 4326), :w, :d, :h, :floor, :fl,
                                :gx, :gy, :name, 'L1_AI', 'ai_suggestion', :conf, false, :mid)
                    """), {
                        "pid": project_id, "wkt": wkt, "w": width, "d": depth, 
                        "h": height, "floor": floor, "fl": floor_level * 1000,
                        "gx": grid_x, "gy": grid_y, "name": member_name, "conf": confidence,
                        "mid": master_map.get(symbol)
                    })
                    counts["columns"] += 1
        
        print(f"   [OK] 柱 {counts['columns']} 本を登録")
        
        # === 梁の投入 (大梁・小梁・片持ち梁) ===
        print("\n[INFO] 梁データ投入...")
        beams_data = data['beams']
        
        # 全ての梁タイプを統合して処理
        all_beams = []
        if 'girders' in beams_data: all_beams.extend(beams_data['girders'])
        if 'secondary_beams' in beams_data: all_beams.extend(beams_data['secondary_beams'])
        if 'cantilevers' in beams_data: all_beams.extend(beams_data['cantilevers'])
        
        for beam in all_beams:
            symbol = beam['symbol']
            width = beam['dimensions']['width_mm']
            height = beam['dimensions']['height_mm']
            confidence = beam.get('confidence', 0.85)
            
            for span in beam['spans']:
                from_grid = span['from_grid']
                to_grid = span['to_grid']
                
                # グリッド解析 (ハイフン区切り対応)
                if '-' in from_grid:
                    parts = from_grid.split('-')
                    from_x, from_y = parts[0], parts[1]
                else:
                    # グリッド指定エラー回避
                    continue
                    
                if '-' in to_grid:
                    parts = to_grid.split('-')
                    to_x, to_y = parts[0], parts[1]
                else:
                    continue
                
                x1, y1 = grid_to_meters(from_x, from_y)
                x2, y2 = grid_to_meters(to_x, to_y)

                # オフセット適用
                if 'offset_y_mm' in span:
                    offset_m = span['offset_y_mm'] / 1000.0
                    y1 += offset_m
                    y2 += offset_m
                
                # 梁の長さを計算
                length_m = ((x2-x1)**2 + (y2-y1)**2)**0.5
                length_mm = length_m * 1000
                
                for floor in span['floors']:
                    floor_level = floors[floor]['fl_mm'] / 1000.0
                    
                    # 梁の中心線からポリゴンを生成
                    hw = (width / 1000.0) / 2
                    
                    # 方向ベクトル
                    if length_m > 0:
                        dx, dy = (x2-x1)/length_m, (y2-y1)/length_m
                    else:
                        dx, dy = 1, 0
                    
                    # 垂直ベクトル
                    px, py = -dy, dx
                    
                    # 4頂点
                    p1 = (x1 - px*hw, y1 - py*hw)
                    p2 = (x2 - px*hw, y2 - py*hw)
                    p3 = (x2 + px*hw, y2 + py*hw)
                    p4 = (x1 + px*hw, y1 + py*hw)
                    
                    wkt = f"POLYGON(({p1[0]} {p1[1]}, {p2[0]} {p2[1]}, {p3[0]} {p3[1]}, {p4[0]} {p4[1]}, {p1[0]} {p1[1]}))"
                    member_name = f"{symbol}_{from_grid}-{to_grid}_{floor}"
                    
                    session.execute(text("""
                        INSERT INTO spatial_beams 
                        (project_id, geometry, width_mm, height_mm, length_mm, floor, floor_level_mm,
                         member_name, layer, status, confidence, edited_by_user, member_master_id)
                        VALUES (:pid, ST_GeomFromText(:wkt, 4326), :w, :h, :l, :floor, :fl,
                                :name, 'L1_AI', 'ai_suggestion', :conf, false, :mid)
                    """), {
                        "pid": project_id, "wkt": wkt, "w": width, "h": height,
                        "l": length_mm, "floor": floor, "fl": floor_level * 1000,
                        "name": member_name, "conf": confidence,
                        "mid": master_map.get(symbol)
                    })
                    counts["beams"] += 1
        
        print(f"   [OK] 梁 {counts['beams']} 本を登録")
        
        # === 壁の投入 ===
        print("\n[INFO] 壁データ投入...")
        for wall_def in data['walls']:
            thickness = wall_def['thickness_mm']
            confidence = wall_def.get('confidence', 0.80)
            
            for loc in wall_def['locations']:
                start_parts = loc['start_grid'].split('-')
                end_parts = loc['end_grid'].split('-')
                
                x1, y1 = grid_to_meters(start_parts[0], start_parts[1])
                x2, y2 = grid_to_meters(end_parts[0], end_parts[1])
                
                for floor in loc['floors']:
                    floor_level = floors[floor]['fl_mm'] / 1000.0
                    wall_height = floors[floor]['height_mm']
                    
                    # 壁の厚さを考慮したポリゴン
                    ht = (thickness / 1000.0) / 2
                    length_m = ((x2-x1)**2 + (y2-y1)**2)**0.5
                    
                    if length_m > 0:
                        dx, dy = (x2-x1)/length_m, (y2-y1)/length_m
                    else:
                        dx, dy = 1, 0
                    
                    px, py = -dy, dx
                    
                    p1 = (x1 - px*ht, y1 - py*ht)
                    p2 = (x2 - px*ht, y2 - py*ht)
                    p3 = (x2 + px*ht, y2 + py*ht)
                    p4 = (x1 + px*ht, y1 + py*ht)
                    
                    wkt = f"POLYGON(({p1[0]} {p1[1]}, {p2[0]} {p2[1]}, {p3[0]} {p3[1]}, {p4[0]} {p4[1]}, {p1[0]} {p1[1]}))"
                    desc = loc.get('description', 'Wall')
                    member_name = f"W_{floor}_{desc[:10]}"
                    
                    # 開口部情報の取得 (JSON内のlocationにopeningsがある前提)
                    wall_openings = []
                    if 'openings' in loc:
                        for op in loc['openings']:
                            # 開口部がこの階にあるかチェック
                            if 'floors' not in op['location'] or floor in op['location']['floors']:
                                wall_openings.append({
                                    "type": op['type'],
                                    "symbol": op.get('symbol', ''),
                                    "width": op['dimensions']['width_mm'],
                                    "height": op['dimensions']['height_mm'],
                                    "sill_height": op['dimensions'].get('sill_height_mm', 0),
                                    "offset": op['location'].get('offset_from_start_mm', 0),
                                    "deduction": "standard" if op['type'] in ["elevator_door", "window", "door"] else "none",
                                    "status": op.get('verification_status', 'unverified'),
                                    "note": op.get('note', '')
                                })
                    
                    original_ai_data_json = json.dumps({"openings": wall_openings}, ensure_ascii=False) if wall_openings else None

                    wall_symbol_match = desc.split(' ')[0] if ' ' in desc else "W12" # 簡易仮定: W12 or W_EV
                    if "EV" in desc: wall_symbol_match = "W_EV"

                    session.execute(text("""
                        INSERT INTO spatial_walls
                        (project_id, geometry, thickness_mm, height_mm, floor, floor_level_mm,
                         member_name, layer, status, confidence, edited_by_user, original_ai_data, member_master_id)
                        VALUES (:pid, ST_GeomFromText(:wkt, 4326), :t, :h, :floor, :fl,
                                :name, 'L1_AI', 'ai_suggestion', :conf, false, :ai_data, :mid)
                    """), {
                        "pid": project_id, "wkt": wkt, "t": thickness, "h": wall_height,
                        "floor": floor, "fl": floor_level * 1000,
                        "name": member_name, "conf": confidence, "ai_data": original_ai_data_json,
                        "mid": master_map.get(wall_symbol_match)
                    })
                    counts["walls"] += 1
        
        print(f"   [OK] 壁 {counts['walls']} 枚を登録")
        
        # === スラブの投入 ===
        print("\n[INFO] スラブデータ投入...")
        for slab_def in data['slabs']:
            thickness = slab_def['thickness_mm']
            confidence = slab_def.get('confidence', 0.85)
            
            for loc in slab_def['locations']:
                x_range = loc['grid_range']['x']
                y_range = loc['grid_range']['y']
                
                x1, y1 = grid_to_meters(x_range[0], y_range[0])
                x2, y2 = grid_to_meters(x_range[1], y_range[1])
                
                for floor in loc['floors']:
                    floor_level = floors.get(floor, {"fl_mm": 0})['fl_mm'] / 1000.0
                    
                    wkt = f"POLYGON(({x1} {y1}, {x2} {y1}, {x2} {y2}, {x1} {y2}, {x1} {y1}))"
                    member_name = f"S1_{floor}"
                    
                    # スラブ開口部情報 (階段室かどうかのフラグなどを付与)
                    slab_openings = []
                    if 'openings' in loc:
                        for op in loc['openings']:
                            slab_openings.append({
                                "type": op['type'],
                                "dimensions": op['dimensions'],
                                "location": op['location'],
                                "dimensions": op['dimensions'],
                                "location": op['location'],
                                "description": op.get('description', '開口'),
                                "note": op.get('note', ''),
                                "verification_status": op.get('verification_status', 'unverified')
                            })

                    original_ai_data_json = json.dumps({"openings": slab_openings}, ensure_ascii=False) if slab_openings else None

                    session.execute(text("""
                        INSERT INTO spatial_slabs
                        (project_id, geometry, thickness_mm, floor, floor_level_mm,
                         member_name, layer, status, confidence, edited_by_user, original_ai_data, member_master_id)
                        VALUES (:pid, ST_GeomFromText(:wkt, 4326), :t, :floor, :fl,
                                :name, 'L1_AI', 'ai_suggestion', :conf, false, :ai_data, :mid)
                    """), {
                        "pid": project_id, "wkt": wkt, "t": thickness,
                        "floor": floor, "fl": floor_level * 1000,
                        "name": member_name, "conf": confidence, "ai_data": original_ai_data_json,
                        "mid": master_map.get("S1")
                    })
                    counts["slabs"] += 1
        
        print(f"   [OK] スラブ {counts['slabs']} 枚を登録")
        
        session.commit()
        
        print("\n" + "=" * 60)
        print("[COMPLETE] 検証済みモックデータ投入完了")
        print("=" * 60)
        print(f"  柱:     {counts['columns']} 本")
        print(f"  梁:     {counts['beams']} 本")
        print(f"  壁:     {counts['walls']} 枚")
        print(f"  スラブ: {counts['slabs']} 枚")
        print(f"  合計:   {sum(counts.values())} 部材")
        print("=" * 60)


if __name__ == "__main__":
    seed_verified_data()
