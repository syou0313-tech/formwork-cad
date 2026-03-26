"""
型枠積算の正しい2D図面生成スクリプト

3Dテストデータと完全に一致する平面図を生成:
- 柱4本（四隅）
- 梁4本（柱を繋ぐ）
- 壁2枚（柱を避けた配置）
- スラブ1枚（5m×5m）
"""

from PIL import Image, ImageDraw, ImageFont
import os

def generate_correct_test_drawing():
    """型枠積算に正しい平面図を生成"""
    
    # 画像サイズ
    width, height = 1654, 1169
    
    # 白背景の画像を作成
    img = Image.new('RGB', (width, height), 'white')
    draw = ImageDraw.Draw(img)
    
    # スケール設定: 1px = 10mm
    scale = 10  # mm/px
    
    # グリッド描画（1m間隔）
    grid_spacing = 100  # px (= 1000mm)
    margin = 100  # px
    
    # 縦線
    for x in range(margin, width - margin, grid_spacing):
        draw.line([(x, margin), (x, height - margin)], fill='lightgray', width=1)
    
    # 横線
    for y in range(margin, height - margin, grid_spacing):
        draw.line([(margin, y), (width - margin, y)], fill='lightgray', width=1)
    
    # 原点
    origin_x, origin_y = margin + 200, height - margin - 200
    
    # === 柱（4本）: 四隅に配置 ===
    # Column A1: (0, 0)
    # Column A2: (5, 0)
    # Column B1: (0, 5)
    # Column B2: (5, 5)
    
    columns = [
        (0, 0, 'A1'),
        (5, 0, 'A2'),
        (0, 5, 'B1'),
        (5, 5, 'B2'),
    ]
    
    column_size = 30  # px (= 300mm = 0.3m)
    
    for cx, cz, label in columns:
        # 3DのX-Z平面を2DのX-Y平面にマッピング
        x = origin_x + int(cx * 100)  # m to px
        y = origin_y - int(cz * 100)  # m to px (Y軸反転)
        
        # 柱を矩形で描画
        draw.rectangle(
            [x - column_size//2, y - column_size//2, 
             x + column_size//2, y + column_size//2],
            outline='red',
            fill='lightcoral',
            width=3
        )
        
        # 柱のラベル
        try:
            font_small = ImageFont.truetype("arial.ttf", 12)
        except:
            font_small = ImageFont.load_default()
        draw.text((x - 10, y - 5), label, fill='darkred', font=font_small)
    
    # === 梁（4本）: 柱を繋ぐ ===
    # Beam 1: A1-A2 (X軸方向)
    # Beam 2: A1-B1 (Z軸方向)
    # Beam 3: A2-B2 (Z軸方向)
    # Beam 4: B1-B2 (X軸方向)
    
    beams = [
        ((0, 0), (5, 0), 'A1-A2'),
        ((0, 0), (0, 5), 'A1-B1'),
        ((5, 0), (5, 5), 'A2-B2'),
        ((0, 5), (5, 5), 'B1-B2'),
    ]
    
    for (sx, sz), (ex, ez), label in beams:
        x1 = origin_x + int(sx * 100)
        y1 = origin_y - int(sz * 100)
        x2 = origin_x + int(ex * 100)
        y2 = origin_y - int(ez * 100)
        
        # 梁を太線で描画
        draw.line([(x1, y1), (x2, y2)], fill='blue', width=4)
    
    # === 壁（2枚）: 柱を避けた配置 ===
    # Wall 1 (South): X軸方向（Z=0の位置、柱A1とA2の間）
    #   開始: X=0.3（柱A1の右端）, 終了: X=4.7（柱A2の左端）
    # Wall 2 (West): Z軸方向（X=0の位置、柱A1とB1の間）
    #   開始: Z=0.3（柱A1の上端）, 終了: Z=4.7（柱B1の下端）
    
    walls = [
        # Wall 1: [(0.3, 0), (4.7, 0), (4.7, 0.18), (0.3, 0.18)]
        [(0.3, 0), (4.7, 0), (4.7, 0.18), (0.3, 0.18), 'South'],
        # Wall 2: [(0, 0.3), (0, 4.7), (0.18, 4.7), (0.18, 0.3)]
        [(0, 0.3), (0, 4.7), (0.18, 4.7), (0.18, 0.3), 'West'],
    ]
    
    for wall_data in walls:
        wall_vertices = wall_data[:-1]
        label = wall_data[-1]
        points = []
        for wx, wz in wall_vertices:
            x = origin_x + int(wx * 100)
            y = origin_y - int(wz * 100)
            points.append((x, y))
        
        # 壁をポリゴンで描画
        draw.polygon(points, outline='darkgray', fill='lightgray')
    
    # === スラブ（1枚）: 5m×5mの範囲全体 ===
    slab_vertices = [(0, 0), (5, 0), (5, 5), (0, 5)]
    slab_points = []
    for sx, sz in slab_vertices:
        x = origin_x + int(sx * 100)
        y = origin_y - int(sz * 100)
        slab_points.append((x, y))
    
    # スラブを枠線のみで描画
    draw.polygon(slab_points, outline='darkgreen', fill=None, width=3)
    
    # タイトル
    try:
        font = ImageFont.truetype("arial.ttf", 24)
        font_small = ImageFont.truetype("arial.ttf", 16)
    except:
        font = ImageFont.load_default()
        font_small = ImageFont.load_default()
    
    draw.text((50, 30), "Correct Test Drawing - Floor Plan", fill='black', font=font)
    draw.text((50, 60), "Scale: 1:100", fill='black', font=font_small)
    draw.text((50, 85), "Columns: 4 (0.3m x 0.3m)", fill='darkred', font=font_small)
    draw.text((50, 105), "Walls: 2 (avoiding columns)", fill='darkgray', font=font_small)
    
    # 凡例
    legend_x, legend_y = width - 250, 50
    draw.rectangle([legend_x, legend_y, legend_x + 200, legend_y + 120], outline='black', width=2)
    draw.text((legend_x + 10, legend_y + 10), "Legend:", fill='black', font=font_small)
    
    # 柱
    draw.rectangle([legend_x + 10, legend_y + 35, legend_x + 30, legend_y + 55], outline='red', fill='lightcoral', width=2)
    draw.text((legend_x + 40, legend_y + 38), "Column (0.3m)", fill='darkred', font=font_small)
    
    # 壁
    draw.rectangle([legend_x + 10, legend_y + 65, legend_x + 30, legend_y + 85], outline='darkgray', fill='lightgray')
    draw.text((legend_x + 40, legend_y + 68), "Wall (0.18m)", fill='darkgray', font=font_small)
    
    # スラブ
    draw.rectangle([legend_x + 10, legend_y + 95, legend_x + 30, legend_y + 115], outline='darkgreen', fill=None, width=2)
    draw.text((legend_x + 40, legend_y + 98), "Slab", fill='darkgreen', font=font_small)
    
    # 保存
    output_dir = '/app/backend/uploads/drawings'
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, 'test_floor_plan.png')
    
    img.save(output_path)
    print(f"[SUCCESS] Correct test drawing generated: {output_path}")
    print("\n型枠計算の原則:")
    print("  1. 柱（4本）: 四隅に配置、0.3m × 0.3m")
    print("  2. 梁（4本）: 柱の上部を繋ぐ")
    print("  3. 壁（2枚）: 柱を避けて配置（柱の0.3m分を控除）")
    print("  4. スラブ（1枚）: 5m×5mの範囲全体")
    
    return output_path

if __name__ == '__main__':
    generate_correct_test_drawing()
