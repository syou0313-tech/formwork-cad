import json
import os
import sys
from pathlib import Path

# 出力先
BASE_DIR = Path(os.getcwd()) / "backend"
OUTPUT_JSON = BASE_DIR / "detected_structure_perfect.json"

def create_perfect_data():
    """
    翔理論v5.0に基づき、19エージェントが「完璧」に解析したと仮定したデータを生成する。
    新栄1丁目の2F平面図をモデルとする。
    """
    
    # 共通定数
    SCALE = 35.285 # mm/pixel
    ORIGIN_X_PX = 0
    ORIGIN_Y_PX = 1000 # 左下が原点になるように調整（Y軸は下向きなので、大きな値から引くイメージだが、ここでは相対関係が大事）
    
    # ピクセル座標ヘルパー (m -> pixel)
    def m2px(meters):
        return meters * 1000 / SCALE

    # 原点 (X1-Y1交点あたりを基準にする)
    # X1通り芯: 0m, Y1通り芯: 0m と仮定した場合のピクセル座標
    BASE_X = 500
    BASE_Y = 500
    
    # 通り芯定義 (メートル)
    X_GRIDS = [
        {"label": "X1", "offset": 0.0},
        {"label": "X2", "offset": 7.2},
        {"label": "X3", "offset": 14.4}
    ]
    Y_GRIDS = [
        {"label": "Y1", "offset": 0.0},
        {"label": "Y2", "offset": 6.8}
    ]

    # グリッドリスト生成
    grids = []
    
    # X Grids (Vertical Lines)
    for g in X_GRIDS:
        x_px = BASE_X + m2px(g["offset"])
        grids.append({
            "label": g["label"],
            "center": [x_px, BASE_Y + m2px(3.4)], # 中心Y
            "geometry": [[x_px, BASE_Y - m2px(2)], [x_px, BASE_Y + m2px(8.8)]],
            "axis": "X"
        })
        
    # Y Grids (Horizontal Lines)
    for g in Y_GRIDS:
        y_px = BASE_Y + m2px(g["offset"]) # Yは下に行くほどプラスと仮定（通常の画像座標）
        grids.append({
            "label": g["label"],
            "center": [BASE_X + m2px(7.2), y_px], # 中心X
            "geometry": [[BASE_X - m2px(2), y_px], [BASE_X + m2px(16.4), y_px]],
            "axis": "Y"
        })

    # 部材リストコンテナ
    sections = {
        "columns": [],
        "girders": [],
        "beams": [],
        "walls": [],
        "slabs": [],
        "stairs": [],
        "foundations": [], # 2Fなので通常なし
        "others": [], # 雑壁など
        "parapets": [],
        "handrail_walls": [],
        "eaves": [],
        "wall_openings": [],
        "slab_openings": []
    }

    # ヘルパー: 部材作成
    def add_rect_member(section_key, label, type_code, x_m, y_m, w_m, h_m):
        """
        x_m, y_m: 中心座標 (m, Grid原点からの相対)
        w_m, h_m: 幅・高さ (m)
        """
        cx_px = BASE_X + m2px(x_m)
        cy_px = BASE_Y + m2px(y_m)
        
        w_px = m2px(w_m)
        h_px = m2px(h_m)
        
        half_w = w_px / 2
        half_h = h_px / 2
        
        member = {
            "type": type_code,
            "label": label,
            "center": [cx_px, cy_px],
            "geometry": [
                [cx_px - half_w, cy_px - half_h],
                [cx_px + half_w, cy_px - half_h],
                [cx_px + half_w, cy_px + half_h],
                [cx_px - half_w, cy_px + half_h]
            ]
        }
        sections[section_key].append(member)

    # --- 1. 柱 (Columns) ---
    # C1 (600x600) @ X1-Y1, X2-Y1, X3-Y1, X1-Y2, X2-Y2, X3-Y2
    # Grid交点に6本配置
    col_size = 0.6
    for xg in X_GRIDS:
        for yg in Y_GRIDS:
            add_rect_member("columns", "C1", "COLUMN", xg["offset"], yg["offset"], col_size, col_size)
            
    # --- 2. 大梁 (Girders) ---
    # X方向 (Y1通り, Y2通り)
    girder_w = 0.4
    for yg in Y_GRIDS:
        # X1-X2間
        add_rect_member("girders", "G1", "GIRDER", 3.6, yg["offset"], 6.6, girder_w) # 柱の内々: 7.2 - 0.6 = 6.6
        # X2-X3間
        add_rect_member("girders", "G1", "GIRDER", 10.8, yg["offset"], 6.6, girder_w)

    # Y方向 (X1通り, X2通り, X3通り)
    for xg in X_GRIDS:
        # Y1-Y2間
        add_rect_member("girders", "G2", "GIRDER", xg["offset"], 3.4, girder_w, 6.2) # 柱の内々: 6.8 - 0.6 = 6.2

    # --- 3. 小梁 (Beams) ---
    # スラブ中央を走るB1
    # X1-X2, Y1-Y2の中央
    add_rect_member("beams", "B1", "BEAM", 3.6, 3.4, girder_w, 6.2)
    # X2-X3, Y1-Y2の中央
    add_rect_member("beams", "B1", "BEAM", 10.8, 3.4, girder_w, 6.2)

    # --- 4. 壁 (Walls) ---
    # 外周壁 W1 (t=150)
    # Y1通りの外側
    # add_rect_member("walls", "W1", "WALL", 7.2, -0.45, 15.0, 0.15) # X全長
    # Y2通りの外側
    # add_rect_member("walls", "W1", "WALL", 7.2, 7.25, 15.0, 0.15)
    
    # 15エージェント理論では、壁は柱間を埋めるように配置されることが多いが、
    # ここではシンプルに外周を囲む壁として定義（柱を内包するかどうかは積算ロジック次第だが、通常は柱間）
    
    # X1-X2, Y1上
    add_rect_member("walls", "W1", "WALL", 3.6, 0.0, 6.6, 0.2)
    # X2-X3, Y1上
    add_rect_member("walls", "W1", "WALL", 10.8, 0.0, 6.6, 0.2)
    # X1-X2, Y2上
    add_rect_member("walls", "W1", "WALL", 3.6, 6.8, 6.6, 0.2)
    # X2-X3, Y2上
    add_rect_member("walls", "W1", "WALL", 10.8, 6.8, 6.6, 0.2)
    
    # Y方向壁
    # X1上, Y1-Y2
    add_rect_member("walls", "W2", "WALL", 0.0, 3.4, 0.2, 6.2)
    # X3上, Y1-Y2
    add_rect_member("walls", "W2", "WALL", 14.4, 3.4, 0.2, 6.2)

    # --- 5. スラブ (Slabs) ---
    # S1 (全体を覆う)
    add_rect_member("slabs", "S1", "SLAB", 7.2, 3.4, 14.4, 6.8)

    # --- 6. 階段 (Stairs) ---
    # X2-X3エリアの一部に階段室
    add_rect_member("stairs", "ST1", "STAIR", 12.0, 2.0, 2.0, 3.0)
    
    # --- 7. スラブ開口 (Slab Opening) ---
    # 階段部分を開口
    add_rect_member("slab_openings", "OPN1", "SLAB_OPENING", 12.0, 2.0, 2.0, 3.0)

    # --- 8. 壁開口 (Wall Opening) ---
    # W2 (X1通り) に窓
    add_rect_member("wall_openings", "AW1", "WALL_OPENING", 0.0, 3.4, 0.2, 1.8) # 幅1.8mの窓

    # --- 9. パラペット (Parapet) ---
    # 屋上ではないが、バルコニー手摺として
    add_rect_member("parapets", "PAR1", "PARAPET", 7.2, 8.0, 14.4, 0.15) # バルコニー先端

    # --- 10. 庇 (Eave) ---
    # 玄関上部
    add_rect_member("eaves", "EVE1", "EAVE", 1.0, -1.0, 1.5, 0.9)

    # --- 11. 手摺壁 (Handrail Wall) ---
    # 階段周り
    add_rect_member("handrail_walls", "HRW1", "HANDRAIL_WALL", 12.0, 0.4, 2.0, 0.1)


    # フロアデータ構築
    floor_data = {
        "scale_mm_per_pixel": SCALE,
        "grids": {
            "X": [g for g in grids if g["axis"] == "X"],
            "Y": [g for g in grids if g["axis"] == "Y"]
        }
    }
    
    # セクションデータを統合
    for key, items in sections.items():
        floor_data[key] = items

    # ルートJSON (複数フロア対応)
    final_data = {
        "2F": floor_data,
        # "3F": floor_data # 同じ構成で3Fも入れておく
    }

    # 保存
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(final_data, f, indent=2, ensure_ascii=False)
        
    print(f"Perfect mock data generated at: {OUTPUT_JSON}")

if __name__ == "__main__":
    create_perfect_data()
