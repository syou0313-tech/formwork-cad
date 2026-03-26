"""
複雑なテストケース用のジオメトリデータ
実際の建築現場で発生する複雑な状況を再現
"""

# ========================================
# シナリオ1: 重なり合う柱
# ========================================
OVERLAPPING_COLUMNS = [
    {
        "geometry": "POLYGON((0 0, 0.5 0, 0.5 0.5, 0 0.5, 0 0))",
        "width_mm": 500,
        "depth_mm": 500,
        "height_mm": 3000,
        "column_type_name": "C1"
    },
    {
        "geometry": "POLYGON((0.3 0, 0.8 0, 0.8 0.5, 0.3 0.5, 0.3 0))",
        "width_mm": 500,
        "depth_mm": 500,
        "height_mm": 3000,
        "column_type_name": "C2"
    }
]

# 期待される結果
# 重なり面積: 0.2m × 0.5m = 0.1㎡
# 総体積: (0.5×0.5 + 0.5×0.5 - 0.1) × 3.0 = 1.2m³
EXPECTED_OVERLAPPING_COLUMNS = {
    "total_volume_m3": 1.2,
    "column1_formwork_sqm": 6.0,  # (0.5+0.5)*2 * 3.0
    "column2_formwork_sqm": 6.0,
    "total_formwork_sqm": 12.0  # 重複部分は型枠として2回カウント
}

# ========================================
# シナリオ2: 壁と柱の交差
# ========================================
WALL_COLUMN_INTERSECTION = {
    "column": {
        "geometry": "POLYGON((0 0, 0.5 0, 0.5 0.5, 0 0.5, 0 0))",
        "width_mm": 500,
        "depth_mm": 500,
        "height_mm": 3000,
        "column_type_name": "C1"
    },
    "wall": {
        # 壁が柱を貫通
        "geometry": "POLYGON((-1 0.2, 2 0.2, 2 0.3, -1 0.3, -1 0.2))",
        "thickness_mm": 100,
        "height_mm": 3000,
        "wall_type_name": "W1"
    }
}

# 期待される結果
# 柱の型枠: (0.5+0.5)*2 * 3.0 = 6.0㎡（変化なし、柱が優先）
# 壁の控除面積: 0.5m × 0.1m = 0.05㎡
# 壁の型枠: (3.0 * 0.1 * 2 - 0.05 * 2) * 3.0 = ...
EXPECTED_WALL_COLUMN_INTERSECTION = {
    "column_formwork_sqm": 6.0,
    "wall_gross_area_sqm": 18.0,  # 3.0m × 3.0m × 2面
    "wall_deduction_area_sqm": 0.3,  # 0.5m × 0.1m × 2面 × 3.0m高さ
    "wall_net_formwork_sqm": 17.7
}

# ========================================
# シナリオ3: 開口部の控除（MLIT基準）
# ========================================
WALL_WITH_OPENINGS = {
    "wall": {
        "geometry": "POLYGON((0 0, 5 0, 5 3, 0 3, 0 0))",
        "thickness_mm": 150,
        "height_mm": 3000,
        "wall_type_name": "W1"
    },
    "small_opening": {
        # 0.4㎡ → 閾値未満、控除しない
        "geometry": "POLYGON((1 1, 1.5 1, 1.5 1.8, 1 1.8, 1 1))",
        "area_sqm": 0.4
    },
    "large_opening": {
        # 1.2㎡ → 閾値以上、控除する
        "geometry": "POLYGON((3 1, 4.2 1, 4.2 2, 3 2, 3 1))",
        "area_sqm": 1.2
    }
}

EXPECTED_WALL_WITH_OPENINGS = {
    "wall_gross_formwork_sqm": 90.0,  # 5m × 3m × 2面 × 3.0m高さ
    "small_opening_deduction": 0.0,  # 閾値未満
    "large_opening_deduction": 7.2,  # 1.2㎡ × 2面 × 3.0m
    "wall_net_formwork_sqm": 82.8
}

# ========================================
# シナリオ4: L字型の柱
# ========================================
L_SHAPED_COLUMN = {
    "geometry": "POLYGON((0 0, 1 0, 1 0.3, 0.3 0.3, 0.3 1, 0 1, 0 0))",
    "width_mm": 1000,
    "depth_mm": 1000,
    "height_mm": 3000,
    "column_type_name": "L-C1"
}

# 期待される結果
# 面積: 1.0×0.3 + 0.3×0.7 = 0.51㎡
# 周長: 1.0 + 0.3 + 0.7 + 0.3 + 0.3 + 0.7 + 1.0 + 1.0 = 5.3m
# 型枠: 5.3m × 3.0m = 15.9㎡
EXPECTED_L_SHAPED_COLUMN = {
    "volume_m3": 1.53,  # 0.51㎡ × 3.0m
    "formwork_sqm": 15.9
}

# ========================================
# シナリオ5: 大規模データセット（パフォーマンステスト用）
# ========================================
def generate_grid_columns(rows: int, cols: int, spacing: float = 5.0):
    """
    グリッド状に配置された柱を生成
    
    Args:
        rows: 行数
        cols: 列数
        spacing: 柱間隔（メートル）
    
    Returns:
        柱データのリスト
    """
    columns = []
    for i in range(rows):
        for j in range(cols):
            x = j * spacing
            y = i * spacing
            columns.append({
                "geometry": f"POLYGON(({x} {y}, {x+0.5} {y}, {x+0.5} {y+0.5}, {x} {y+0.5}, {x} {y}))",
                "width_mm": 500,
                "depth_mm": 500,
                "height_mm": 3000,
                "column_type_name": f"C{i}-{j}"
            })
    return columns

# 10×10 = 100本の柱
GRID_100_COLUMNS = generate_grid_columns(10, 10)

# 30×30 = 900本の柱（大規模テスト用）
GRID_900_COLUMNS = generate_grid_columns(30, 30)
