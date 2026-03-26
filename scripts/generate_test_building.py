"""
2階建てRC造建物のテストデータ生成スクリプト
積算の鬼・幾何学の魔術師・業務フローの神の三者合意に基づく

建物仕様:
- 構造: RC造 2階建て + 屋上
- 平面: 10m × 15m (X × Y)
- 階高: 1F: 3.5m, 2F: 3.0m
- 柱スパン: 5m × 5m グリッド (3×4=12本/階)
"""

import json
from uuid import uuid4

# 建物の基本パラメータ
BUILDING_WIDTH = 10.0  # X方向 (m)
BUILDING_DEPTH = 15.0  # Y方向 (m)
FLOOR_HEIGHT_1F = 3.5  # 1Fの階高 (m)
FLOOR_HEIGHT_2F = 3.0  # 2Fの階高 (m)
COLUMN_SPAN_X = 5.0    # X方向スパン (m)
COLUMN_SPAN_Y = 5.0    # Y方向スパン (m)

# 柱の寸法
COL_WIDTH = 0.6
COL_DEPTH = 0.6

# 梁の寸法
GIR_WIDTH = 0.4
GIR_HEIGHT = 0.8
BEM_WIDTH = 0.3
BEM_HEIGHT = 0.6

# 壁の寸法
WALL_THICKNESS = 0.2
WALL_HEIGHT_1F = 3.5
WALL_HEIGHT_2F = 3.0

# スラブの寸法
SLAB_THICKNESS = 0.2

# 基礎の寸法
FND_WIDTH = 1.2
FND_DEPTH = 1.2
FND_HEIGHT = 0.6

# 基礎梁の寸法
FGB_WIDTH = 0.4
FGB_HEIGHT = 0.8

# パラペットの寸法
PRB_THICKNESS = 0.15
PRB_HEIGHT = 1.2


def generate_members():
    members = {
        "1F": [],
        "2F": [],
        "RF": []  # 屋上
    }
    
    # ===== 1F / 2F 共通の柱位置を計算 =====
    column_positions = []
    for ix in range(3):  # X方向 3列
        for iy in range(4):  # Y方向 4列
            x = ix * COLUMN_SPAN_X
            y = iy * COLUMN_SPAN_Y
            column_positions.append((x, y))
    
    # ===== 柱 (COL) =====
    for i, (x, y) in enumerate(column_positions, 1):
        # 1F柱
        members["1F"].append({
            "type": "COL",
            "name": f"C{i}",
            "width": COL_WIDTH,
            "depth": COL_DEPTH,
            "height": FLOOR_HEIGHT_1F,
            "pos_x": x,
            "pos_y": y,
            "pos_z": 0
        })
        # 2F柱
        members["2F"].append({
            "type": "COL",
            "name": f"C{i}",
            "width": COL_WIDTH,
            "depth": COL_DEPTH,
            "height": FLOOR_HEIGHT_2F,
            "pos_x": x,
            "pos_y": y,
            "pos_z": FLOOR_HEIGHT_1F
        })
    
    # ===== 大梁 (GIR) - X方向 =====
    gir_count = 0
    for iy in range(4):  # Y方向の各柱列に対して
        for ix in range(2):  # X方向は2スパン
            gir_count += 1
            x_start = ix * COLUMN_SPAN_X
            y = iy * COLUMN_SPAN_Y
            # 1F大梁
            members["1F"].append({
                "type": "GIR",
                "name": f"G{gir_count}X",
                "width": GIR_WIDTH,
                "depth": GIR_HEIGHT,
                "height": COLUMN_SPAN_X,  # 梁の長さ
                "pos_x": x_start + COLUMN_SPAN_X / 2,
                "pos_y": y,
                "pos_z": FLOOR_HEIGHT_1F - GIR_HEIGHT
            })
            # 2F大梁
            members["2F"].append({
                "type": "GIR",
                "name": f"G{gir_count}X",
                "width": GIR_WIDTH,
                "depth": GIR_HEIGHT,
                "height": COLUMN_SPAN_X,
                "pos_x": x_start + COLUMN_SPAN_X / 2,
                "pos_y": y,
                "pos_z": FLOOR_HEIGHT_1F + FLOOR_HEIGHT_2F - GIR_HEIGHT
            })
    
    # ===== 大梁 (GIR) - Y方向 =====
    for ix in range(3):  # X方向の各柱列に対して
        for iy in range(3):  # Y方向は3スパン
            gir_count += 1
            x = ix * COLUMN_SPAN_X
            y_start = iy * COLUMN_SPAN_Y
            # 1F大梁
            members["1F"].append({
                "type": "GIR",
                "name": f"G{gir_count}Y",
                "width": GIR_WIDTH,
                "depth": GIR_HEIGHT,
                "height": COLUMN_SPAN_Y,
                "pos_x": x,
                "pos_y": y_start + COLUMN_SPAN_Y / 2,
                "pos_z": FLOOR_HEIGHT_1F - GIR_HEIGHT
            })
            # 2F大梁
            members["2F"].append({
                "type": "GIR",
                "name": f"G{gir_count}Y",
                "width": GIR_WIDTH,
                "depth": GIR_HEIGHT,
                "height": COLUMN_SPAN_Y,
                "pos_x": x,
                "pos_y": y_start + COLUMN_SPAN_Y / 2,
                "pos_z": FLOOR_HEIGHT_1F + FLOOR_HEIGHT_2F - GIR_HEIGHT
            })
    
    # ===== 小梁 (BEM) =====
    bem_count = 0
    for iy in range(3):  # Y方向の各スパンに対して
        for ix in range(2):  # X方向は2スパン
            bem_count += 1
            x_start = ix * COLUMN_SPAN_X
            y_start = iy * COLUMN_SPAN_Y
            # 1F小梁 (スパン中央)
            members["1F"].append({
                "type": "BEM",
                "name": f"B{bem_count}",
                "width": BEM_WIDTH,
                "depth": BEM_HEIGHT,
                "height": COLUMN_SPAN_X,
                "pos_x": x_start + COLUMN_SPAN_X / 2,
                "pos_y": y_start + COLUMN_SPAN_Y / 2,
                "pos_z": FLOOR_HEIGHT_1F - BEM_HEIGHT
            })
            # 2F小梁
            members["2F"].append({
                "type": "BEM",
                "name": f"B{bem_count}",
                "width": BEM_WIDTH,
                "depth": BEM_HEIGHT,
                "height": COLUMN_SPAN_X,
                "pos_x": x_start + COLUMN_SPAN_X / 2,
                "pos_y": y_start + COLUMN_SPAN_Y / 2,
                "pos_z": FLOOR_HEIGHT_1F + FLOOR_HEIGHT_2F - BEM_HEIGHT
            })
    
    # ===== 壁 (WAL) =====
    wall_positions = [
        # 1F外壁
        {"floor": "1F", "name": "W1", "x": -WALL_THICKNESS/2, "y": BUILDING_DEPTH/2, "w": WALL_THICKNESS, "d": BUILDING_DEPTH, "h": WALL_HEIGHT_1F},
        {"floor": "1F", "name": "W2", "x": BUILDING_WIDTH + WALL_THICKNESS/2, "y": BUILDING_DEPTH/2, "w": WALL_THICKNESS, "d": BUILDING_DEPTH, "h": WALL_HEIGHT_1F},
        {"floor": "1F", "name": "W3", "x": BUILDING_WIDTH/2, "y": -WALL_THICKNESS/2, "w": BUILDING_WIDTH, "d": WALL_THICKNESS, "h": WALL_HEIGHT_1F},
        {"floor": "1F", "name": "W4", "x": BUILDING_WIDTH/2, "y": BUILDING_DEPTH + WALL_THICKNESS/2, "w": BUILDING_WIDTH, "d": WALL_THICKNESS, "h": WALL_HEIGHT_1F},
        # 1F内壁
        {"floor": "1F", "name": "W5", "x": COLUMN_SPAN_X, "y": BUILDING_DEPTH/2, "w": WALL_THICKNESS, "d": 8, "h": WALL_HEIGHT_1F},
        {"floor": "1F", "name": "W6", "x": BUILDING_WIDTH/2, "y": COLUMN_SPAN_Y, "w": 6, "d": WALL_THICKNESS, "h": WALL_HEIGHT_1F},
        # 2F外壁
        {"floor": "2F", "name": "W1", "x": -WALL_THICKNESS/2, "y": BUILDING_DEPTH/2, "w": WALL_THICKNESS, "d": BUILDING_DEPTH, "h": WALL_HEIGHT_2F, "z": FLOOR_HEIGHT_1F},
        {"floor": "2F", "name": "W2", "x": BUILDING_WIDTH + WALL_THICKNESS/2, "y": BUILDING_DEPTH/2, "w": WALL_THICKNESS, "d": BUILDING_DEPTH, "h": WALL_HEIGHT_2F, "z": FLOOR_HEIGHT_1F},
        {"floor": "2F", "name": "W3", "x": BUILDING_WIDTH/2, "y": -WALL_THICKNESS/2, "w": BUILDING_WIDTH, "d": WALL_THICKNESS, "h": WALL_HEIGHT_2F, "z": FLOOR_HEIGHT_1F},
        {"floor": "2F", "name": "W4", "x": BUILDING_WIDTH/2, "y": BUILDING_DEPTH + WALL_THICKNESS/2, "w": BUILDING_WIDTH, "d": WALL_THICKNESS, "h": WALL_HEIGHT_2F, "z": FLOOR_HEIGHT_1F},
        # 2F内壁
        {"floor": "2F", "name": "W5", "x": COLUMN_SPAN_X, "y": BUILDING_DEPTH/2, "w": WALL_THICKNESS, "d": 6, "h": WALL_HEIGHT_2F, "z": FLOOR_HEIGHT_1F},
    ]
    
    for w in wall_positions:
        members[w["floor"]].append({
            "type": "WAL",
            "name": w["name"],
            "width": w["w"],
            "depth": w["d"],
            "height": w["h"],
            "pos_x": w["x"],
            "pos_y": w["y"],
            "pos_z": w.get("z", 0)
        })
    
    # ===== スラブ (SLB) =====
    # 2Fスラブ (1Fの上)
    for ix in range(2):
        for iy in range(3):
            members["2F"].append({
                "type": "SLB",
                "name": f"S{ix*3+iy+1}",
                "width": COLUMN_SPAN_X,
                "depth": COLUMN_SPAN_Y,
                "height": SLAB_THICKNESS,
                "pos_x": ix * COLUMN_SPAN_X + COLUMN_SPAN_X/2,
                "pos_y": iy * COLUMN_SPAN_Y + COLUMN_SPAN_Y/2,
                "pos_z": FLOOR_HEIGHT_1F
            })
    
    # 屋上スラブ
    members["RF"].append({
        "type": "SLB",
        "name": "S_RF",
        "width": BUILDING_WIDTH,
        "depth": BUILDING_DEPTH,
        "height": SLAB_THICKNESS,
        "pos_x": BUILDING_WIDTH/2,
        "pos_y": BUILDING_DEPTH/2,
        "pos_z": FLOOR_HEIGHT_1F + FLOOR_HEIGHT_2F
    })
    
    # ===== 基礎 (FND) =====
    for i, (x, y) in enumerate(column_positions, 1):
        members["1F"].append({
            "type": "FND",
            "name": f"F{i}",
            "width": FND_WIDTH,
            "depth": FND_DEPTH,
            "height": FND_HEIGHT,
            "pos_x": x,
            "pos_y": y,
            "pos_z": -FND_HEIGHT
        })
    
    # ===== 基礎梁 (FGB) - X方向 =====
    fgb_count = 0
    for iy in range(4):
        for ix in range(2):
            fgb_count += 1
            x_start = ix * COLUMN_SPAN_X
            y = iy * COLUMN_SPAN_Y
            members["1F"].append({
                "type": "FGB",
                "name": f"FG{fgb_count}X",
                "width": FGB_WIDTH,
                "depth": FGB_HEIGHT,
                "height": COLUMN_SPAN_X,
                "pos_x": x_start + COLUMN_SPAN_X / 2,
                "pos_y": y,
                "pos_z": -FGB_HEIGHT
            })
    
    # ===== 地中梁 (UGB) - Y方向の一部 =====
    for ix in [0, 2]:  # 両端のみ
        for iy in range(2):
            members["1F"].append({
                "type": "FGB",  # UGBがなければFGBで代用
                "name": f"UG{ix+iy+1}",
                "width": FGB_WIDTH,
                "depth": FGB_HEIGHT,
                "height": COLUMN_SPAN_Y * 2,
                "pos_x": ix * COLUMN_SPAN_X,
                "pos_y": iy * COLUMN_SPAN_Y * 2 + COLUMN_SPAN_Y,
                "pos_z": -FGB_HEIGHT
            })
    
    # ===== 階段 (STR) =====
    members["1F"].append({
        "type": "STR",
        "name": "ST1",
        "width": 1.2,
        "depth": 3.0,
        "height": FLOOR_HEIGHT_1F,
        "pos_x": 8.0,
        "pos_y": 2.0,
        "pos_z": 0
    })
    members["2F"].append({
        "type": "STR",
        "name": "ST1",
        "width": 1.2,
        "depth": 3.0,
        "height": FLOOR_HEIGHT_2F,
        "pos_x": 8.0,
        "pos_y": 2.0,
        "pos_z": FLOOR_HEIGHT_1F
    })
    
    # ===== 開口部 (OPN) =====
    openings = [
        # 1F開口部
        {"floor": "1F", "name": "D1", "w": 0.9, "d": 0.1, "h": 2.1, "x": -0.1, "y": 3.0, "z": 0},  # ドア
        {"floor": "1F", "name": "D2", "w": 1.8, "d": 0.1, "h": 2.1, "x": -0.1, "y": 10.0, "z": 0},  # 両開きドア
        {"floor": "1F", "name": "W7", "w": 1.8, "d": 0.1, "h": 1.2, "x": 10.1, "y": 3.0, "z": 1.0},  # 窓
        {"floor": "1F", "name": "W8", "w": 1.8, "d": 0.1, "h": 1.2, "x": 10.1, "y": 7.0, "z": 1.0},  # 窓
        {"floor": "1F", "name": "W9", "w": 0.6, "d": 0.1, "h": 0.6, "x": 10.1, "y": 12.0, "z": 1.5},  # 小窓 (0.36㎡)
        {"floor": "1F", "name": "W10", "w": 1.2, "d": 0.1, "h": 1.0, "x": 5.0, "y": -0.1, "z": 1.0},  # 腰窓
        # 2F開口部
        {"floor": "2F", "name": "D3", "w": 0.9, "d": 0.1, "h": 2.1, "x": 8.5, "y": 5.0, "z": FLOOR_HEIGHT_1F},
        {"floor": "2F", "name": "W11", "w": 1.8, "d": 0.1, "h": 1.5, "x": 10.1, "y": 3.0, "z": FLOOR_HEIGHT_1F + 0.8},
        {"floor": "2F", "name": "W12", "w": 1.8, "d": 0.1, "h": 1.5, "x": 10.1, "y": 10.0, "z": FLOOR_HEIGHT_1F + 0.8},
        {"floor": "2F", "name": "W13", "w": 2.0, "d": 0.1, "h": 2.0, "x": -0.1, "y": 7.5, "z": FLOOR_HEIGHT_1F + 0.5},
    ]
    
    for o in openings:
        members[o["floor"]].append({
            "type": "OTH",  # 開口部はOTHタイプで表現
            "name": o["name"],
            "width": o["w"],
            "depth": o["d"],
            "height": o["h"],
            "pos_x": o["x"],
            "pos_y": o["y"],
            "pos_z": o["z"]
        })
    
    # ===== パラペット (PRB) =====
    parapet_positions = [
        {"x": BUILDING_WIDTH/2, "y": -PRB_THICKNESS/2, "w": BUILDING_WIDTH, "d": PRB_THICKNESS, "h": PRB_HEIGHT},
        {"x": BUILDING_WIDTH/2, "y": BUILDING_DEPTH + PRB_THICKNESS/2, "w": BUILDING_WIDTH, "d": PRB_THICKNESS, "h": PRB_HEIGHT},
        {"x": -PRB_THICKNESS/2, "y": BUILDING_DEPTH/2, "w": PRB_THICKNESS, "d": BUILDING_DEPTH, "h": PRB_HEIGHT},
        {"x": BUILDING_WIDTH + PRB_THICKNESS/2, "y": BUILDING_DEPTH/2, "w": PRB_THICKNESS, "d": BUILDING_DEPTH, "h": PRB_HEIGHT},
    ]
    
    for i, p in enumerate(parapet_positions, 1):
        members["RF"].append({
            "type": "WAL",  # パラペットは壁タイプで表現
            "name": f"PRB{i}",
            "width": p["w"],
            "depth": p["d"],
            "height": p["h"],
            "pos_x": p["x"],
            "pos_y": p["y"],
            "pos_z": FLOOR_HEIGHT_1F + FLOOR_HEIGHT_2F
        })
    
    # ===== 庇 (CVR) =====
    members["1F"].append({
        "type": "SLB",  # 庇はスラブタイプで表現
        "name": "CVR1",
        "width": 2.0,
        "depth": 1.0,
        "height": 0.15,
        "pos_x": -0.5,
        "pos_y": 3.0,
        "pos_z": 2.5
    })
    
    return members


def main():
    members = generate_members()
    
    # 統計を出力
    total = sum(len(members[floor]) for floor in members)
    print(f"=== 部材生成完了 ===")
    for floor in ["1F", "2F", "RF"]:
        print(f"  {floor}: {len(members[floor])} 件")
    print(f"  合計: {total} 件")
    
    # JSONファイルに保存
    output = {
        "building_info": {
            "name": "テスト2階建てRC造建物",
            "width": BUILDING_WIDTH,
            "depth": BUILDING_DEPTH,
            "floors": {
                "1F": {"elevation": 0, "height": FLOOR_HEIGHT_1F},
                "2F": {"elevation": FLOOR_HEIGHT_1F, "height": FLOOR_HEIGHT_2F},
                "RF": {"elevation": FLOOR_HEIGHT_1F + FLOOR_HEIGHT_2F, "height": 0},
            }
        },
        "members": members
    }
    
    with open("test_building_data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    
    print(f"\ntest_building_data.json に保存しました。")


if __name__ == "__main__":
    main()
