"""
メートル単位のモックデータ生成スクリプト

建物サイズ: 20m × 15m
グリッド: 5m間隔
柱: 4×4グリッド = 16本/階 × 3階 = 48本
梁: X方向12本 + Y方向12本 = 24本/階 × 3階 = 36本相当
壁: 外周 8枚/階 × 3階 = 24枚
スラブ: 4枚/階 × 3階 = 12枚

座標系: メートル単位（建物左下が原点）
"""
import json
import os
from datetime import datetime

# 建物仕様
BUILDING_WIDTH_M = 20.0  # X方向
BUILDING_DEPTH_M = 15.0  # Y方向
GRID_SPACING_M = 5.0     # グリッド間隔
FLOOR_HEIGHT_M = 2.8     # 階高

# 部材寸法
COLUMN_SIZE_M = 0.5      # 柱 500mm角
BEAM_WIDTH_M = 0.3       # 梁幅 300mm
BEAM_HEIGHT_M = 0.6      # 梁成 600mm
WALL_THICKNESS_M = 0.15  # 壁厚 150mm
SLAB_THICKNESS_M = 0.15  # スラブ厚 150mm

def generate_column(grid_x, grid_y, floor, floor_idx):
    """柱データを生成（メートル座標）"""
    x = grid_x * GRID_SPACING_M
    y = grid_y * GRID_SPACING_M
    half_size = COLUMN_SIZE_M / 2.0
    
    return {
        "id": f"col_X{grid_x+1}_Y{grid_y+1}_{floor}",
        "type": "column",
        "confidence": 0.95,
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [x - half_size, y - half_size],
                [x + half_size, y - half_size],
                [x + half_size, y + half_size],
                [x - half_size, y + half_size],
                [x - half_size, y - half_size]
            ]]
        },
        "dimensions": {
            "width_mm": int(COLUMN_SIZE_M * 1000),
            "depth_mm": int(COLUMN_SIZE_M * 1000),
            "height_mm": int(FLOOR_HEIGHT_M * 1000)
        },
        "floor": floor,
        "floor_level_mm": int(floor_idx * FLOOR_HEIGHT_M * 1000),
        "grid_x": f"X{grid_x+1}",
        "grid_y": f"Y{grid_y+1}",
        "member_name": f"C{grid_x*4+grid_y+1}_{floor}",
        "page": floor_idx + 1
    }

def generate_beam(start_x, start_y, end_x, end_y, floor, floor_idx, beam_id):
    """梁データを生成（メートル座標）"""
    half_width = BEAM_WIDTH_M / 2.0
    
    # 梁の方向を判定
    if abs(end_x - start_x) > abs(end_y - start_y):
        # X方向の梁
        vertices = [
            [start_x, start_y - half_width],
            [end_x, start_y - half_width],
            [end_x, start_y + half_width],
            [start_x, start_y + half_width],
            [start_x, start_y - half_width]
        ]
    else:
        # Y方向の梁
        vertices = [
            [start_x - half_width, start_y],
            [start_x + half_width, start_y],
            [start_x + half_width, end_y],
            [start_x - half_width, end_y],
            [start_x - half_width, start_y]
        ]
    
    return {
        "id": f"beam_{beam_id}_{floor}",
        "type": "beam",
        "confidence": 0.90,
        "geometry": {
            "type": "Polygon",
            "coordinates": [vertices]
        },
        "dimensions": {
            "width_mm": int(BEAM_WIDTH_M * 1000),
            "depth_mm": int(BEAM_HEIGHT_M * 1000),
            "height_mm": int(BEAM_HEIGHT_M * 1000)
        },
        "floor": floor,
        "floor_level_mm": int(floor_idx * FLOOR_HEIGHT_M * 1000),
        "start_point": [start_x, start_y],
        "end_point": [end_x, end_y],
        "member_name": f"G{beam_id}_{floor}",
        "page": floor_idx + 1
    }

def generate_wall(start_x, start_y, end_x, end_y, floor, floor_idx, wall_id):
    """壁データを生成（メートル座標）"""
    half_thickness = WALL_THICKNESS_M / 2.0
    
    # 壁の方向を判定
    if abs(end_x - start_x) > abs(end_y - start_y):
        # X方向の壁
        vertices = [
            [start_x, start_y - half_thickness],
            [end_x, start_y - half_thickness],
            [end_x, start_y + half_thickness],
            [start_x, start_y + half_thickness],
            [start_x, start_y - half_thickness]
        ]
    else:
        # Y方向の壁
        vertices = [
            [start_x - half_thickness, start_y],
            [start_x + half_thickness, start_y],
            [start_x + half_thickness, end_y],
            [start_x - half_thickness, end_y],
            [start_x - half_thickness, start_y]
        ]
    
    return {
        "id": f"wall_{wall_id}_{floor}",
        "type": "wall",
        "confidence": 0.85,
        "geometry": {
            "type": "Polygon",
            "coordinates": [vertices]
        },
        "dimensions": {
            "thickness_mm": int(WALL_THICKNESS_M * 1000),
            "height_mm": int((FLOOR_HEIGHT_M - BEAM_HEIGHT_M) * 1000)
        },
        "floor": floor,
        "floor_level_mm": int(floor_idx * FLOOR_HEIGHT_M * 1000),
        "member_name": f"W{wall_id}_{floor}",
        "page": floor_idx + 1
    }

def generate_slab(x1, y1, x2, y2, floor, floor_idx, slab_id):
    """スラブデータを生成（メートル座標）"""
    return {
        "id": f"slab_{slab_id}_{floor}",
        "type": "slab",
        "confidence": 0.80,
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [x1, y1],
                [x2, y1],
                [x2, y2],
                [x1, y2],
                [x1, y1]
            ]]
        },
        "dimensions": {
            "thickness_mm": int(SLAB_THICKNESS_M * 1000)
        },
        "floor": floor,
        "floor_level_mm": int(floor_idx * FLOOR_HEIGHT_M * 1000),
        "member_name": f"S{slab_id}_{floor}",
        "page": floor_idx + 1
    }

def generate_all_elements():
    """全部材を生成"""
    elements = []
    floors = ["1F", "2F", "3F"]
    
    for floor_idx, floor in enumerate(floors):
        # 柱: 4×4グリッド
        for gx in range(4):
            for gy in range(4):
                elements.append(generate_column(gx, gy, floor, floor_idx))
        
        # 梁: X方向（4列×3本）
        beam_id = 1
        for gy in range(4):
            y = gy * GRID_SPACING_M
            for segment in range(3):
                start_x = segment * GRID_SPACING_M
                end_x = (segment + 1) * GRID_SPACING_M
                elements.append(generate_beam(start_x, y, end_x, y, floor, floor_idx, beam_id))
                beam_id += 1
        
        # 壁: 外周（上下左右）
        wall_id = 1
        # 下辺
        for segment in range(3):
            elements.append(generate_wall(segment * GRID_SPACING_M, 0, (segment + 1) * GRID_SPACING_M, 0, floor, floor_idx, wall_id))
            wall_id += 1
        # 上辺
        for segment in range(3):
            elements.append(generate_wall(segment * GRID_SPACING_M, 15, (segment + 1) * GRID_SPACING_M, 15, floor, floor_idx, wall_id))
            wall_id += 1
        # 左辺
        elements.append(generate_wall(0, 0, 0, 15, floor, floor_idx, wall_id))
        wall_id += 1
        # 右辺
        elements.append(generate_wall(15, 0, 15, 15, floor, floor_idx, wall_id))
        wall_id += 1
        
        # スラブ: 2×2グリッド = 4枚
        slab_id = 1
        for sx in range(2):
            for sy in range(2):
                x1 = sx * 10
                y1 = sy * 7.5
                x2 = (sx + 1) * 10
                y2 = (sy + 1) * 7.5
                elements.append(generate_slab(x1, y1, x2, y2, floor, floor_idx, slab_id))
                slab_id += 1
    
    return elements

def main():
    elements = generate_all_elements()
    
    # 部材数カウント
    type_counts = {}
    for e in elements:
        t = e["type"]
        type_counts[t] = type_counts.get(t, 0) + 1
    
    data = {
        "source": "メートル座標モック（積算用）",
        "coordinate_system": "meters",
        "building_spec": {
            "width_m": BUILDING_WIDTH_M,
            "depth_m": BUILDING_DEPTH_M,
            "grid_spacing_m": GRID_SPACING_M,
            "floor_height_mm": int(FLOOR_HEIGHT_M * 1000)
        },
        "total_elements": len(elements),
        "type_summary": type_counts,
        "elements": elements
    }
    
    # 保存
    output_path = "/app/data/mock_detections/shinei_structure_meters.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    
    print(f"✅ 生成完了: {len(elements)} 部材")
    print(f"   柱: {type_counts.get('column', 0)}本")
    print(f"   梁: {type_counts.get('beam', 0)}本")
    print(f"   壁: {type_counts.get('wall', 0)}枚")
    print(f"   スラブ: {type_counts.get('slab', 0)}枚")
    print(f"   保存先: {output_path}")

if __name__ == "__main__":
    main()
