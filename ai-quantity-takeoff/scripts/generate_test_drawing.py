"""
テスト用2D図面画像生成スクリプト

既存の3Dテストデータに対応する平面図を生成
- 柱6本、梁3本、壁2枚、スラブ1枚
- グリッド、寸法線、部材の配置を描画
"""

from PIL import Image, ImageDraw, ImageFont
import os

def generate_test_drawing():
    """テスト用の平面図を生成"""
    
    # 画像サイズ（A3サイズ相当: 4961 x 3508 px @ 300dpi）
    # テスト用に縮小: 1654 x 1169 px @ 100dpi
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
    
    # テストデータに対応する部材を描画
    # （既存の3Dテストデータ: create_test_3d_simple.py参照）
    
    # === 柱（6本）===
    # Test Column 1: position (0, 0, 0)
    # Test Column 2: position (5, 0, 0)
    # Test Column 3: position (0, 0, 5)
    # Test Column 4: position (5, 0, 5)
    # Test Column 5: position (2.5, 0, 2.5)
    # Test Column 6: position (7.5, 0, 2.5)
    
    columns = [
        (0, 0),
        (5, 0),
        (0, 5),
        (5, 5),
        (2.5, 2.5),
        (7.5, 2.5),
    ]
    
    column_size = 30  # px (= 300mm)
    
    for cx, cz in columns:
        # 3DのX-Z平面を2DのX-Y平面にマッピング
        x = origin_x + int(cx * 100)  # m to px
        y = origin_y - int(cz * 100)  # m to px (Y軸反転)
        
        # 柱を矩形で描画
        draw.rectangle(
            [x - column_size//2, y - column_size//2, 
             x + column_size//2, y + column_size//2],
            outline='black',
            fill='lightblue',
            width=2
        )
    
    # === 梁（3本）===
    # Test Beam 1: start (0, 3, 0), end (5, 3, 0)
    # Test Beam 2: start (0, 3, 0), end (0, 3, 5)
    # Test Beam 3: start (5, 3, 0), end (5, 3, 5)
    
    beams = [
        ((0, 0), (5, 0)),
        ((0, 0), (0, 5)),
        ((5, 0), (5, 5)),
    ]
    
    for (sx, sz), (ex, ez) in beams:
        x1 = origin_x + int(sx * 100)
        y1 = origin_y - int(sz * 100)
        x2 = origin_x + int(ex * 100)
        y2 = origin_y - int(ez * 100)
        
        # 梁を太線で描画
        draw.line([(x1, y1), (x2, y2)], fill='darkblue', width=4)
    
    # === 壁（2枚）===
    # Test Wall 1: vertices [(0,0,0), (5,0,0), (5,0,0.18), (0,0,0.18)]
    # Test Wall 2: vertices [(0,0,0), (0,0,5), (0.18,0,5), (0.18,0,0)]
    
    walls = [
        [(0, 0), (5, 0), (5, 0.18), (0, 0.18)],  # 簡略化
        [(0, 0), (0, 5), (0.18, 5), (0.18, 0)],
    ]
    
    for wall_vertices in walls:
        points = []
        for wx, wz in wall_vertices:
            x = origin_x + int(wx * 100)
            y = origin_y - int(wz * 100)
            points.append((x, y))
        
        # 壁をポリゴンで描画
        draw.polygon(points, outline='black', fill='lightgray')
    
    # === スラブ（1枚）===
    # Test Slab 1: vertices [(0,0,0), (5,0,0), (5,0,5), (0,0,5)]
    
    slab_vertices = [(0, 0), (5, 0), (5, 5), (0, 5)]
    slab_points = []
    for sx, sz in slab_vertices:
        x = origin_x + int(sx * 100)
        y = origin_y - int(sz * 100)
        slab_points.append((x, y))
    
    # スラブを半透明で描画（塗りつぶし）
    draw.polygon(slab_points, outline='darkgreen', fill=None, width=3)
    
    # タイトル
    try:
        font = ImageFont.truetype("arial.ttf", 24)
    except:
        font = ImageFont.load_default()
    
    draw.text((50, 30), "Test Drawing - Floor Plan", fill='black', font=font)
    draw.text((50, 60), "Scale: 1:100", fill='black', font=font)
    
    # 保存
    output_dir = '/app/backend/uploads/drawings'
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, 'test_floor_plan.png')
    
    img.save(output_path)
    print(f"[SUCCESS] Test drawing generated: {output_path}")
    
    return output_path

if __name__ == '__main__':
    generate_test_drawing()
