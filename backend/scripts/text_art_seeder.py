"""
「ひれ伏せ」を2行横書きで配置するスクリプト

配置:
  ひれ
  伏せ

翔理論・憲法に基づき、日本語で記述
"""

import sys
import os
import asyncio
import time
from sqlalchemy import select, delete
from shapely.geometry import box
from PIL import Image, ImageDraw, ImageFont

backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

from src.db.session import async_session_maker
from src.db.models import Project, Floor, Member
from geoalchemy2 import WKTElement


def generate_2line_mask(line1: str, line2: str, grid_width: int, grid_height: int) -> set[tuple[int, int]]:
    """
    2行の文字を配置したマスクを生成
    """
    img = Image.new('L', (grid_width, grid_height), 255)
    draw = ImageDraw.Draw(img)
    
    try:
        font = ImageFont.truetype("msgothic.ttc", size=int(grid_height * 0.35))
    except Exception:
        try:
            font = ImageFont.truetype("arial.ttf", size=int(grid_height * 0.35))
        except Exception:
            font = ImageFont.load_default()
    
    half_h = grid_height // 2
    
    # 上段（line1）
    bbox = draw.textbbox((0, 0), line1, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    x = (grid_width - text_width) // 2 - bbox[0]
    y = (half_h - text_height) // 2 - bbox[1]
    draw.text((x, y), line1, fill=0, font=font)
    
    # 下段（line2）
    bbox = draw.textbbox((0, 0), line2, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    x = (grid_width - text_width) // 2 - bbox[0]
    y = half_h + (half_h - text_height) // 2 - bbox[1]
    draw.text((x, y), line2, fill=0, font=font)
    
    coords = set()
    for py in range(grid_height):
        for px in range(grid_width):
            if img.getpixel((px, py)) < 128:
                coords.add((px, py))
    
    return coords


async def seed_2line_grid(line1: str = "ひれ", line2: str = "伏せ", grid_size: int = 100):
    """
    2行横書きでグリッドを生成
    """
    print(f"=== 2行横書きスタイル生成 ===")
    print(f"配置:")
    print(f"  {line1}")
    print(f"  {line2}")
    print(f"グリッドサイズ: {grid_size} x {grid_size} = {grid_size**2:,} オブジェクト")
    
    text_coords = generate_2line_mask(line1, line2, grid_size, grid_size)
    print(f"テキスト部分のポイント数: {len(text_coords)}")
    
    column_size = 0.6
    pitch = 5.0
    
    async with async_session_maker() as db:
        res = await db.execute(select(Project).order_by(Project.created_at.desc()).limit(1))
        project = res.scalar_one_or_none()
        
        if not project:
            print("エラー: プロジェクトが存在しません")
            return
            
        print(f"対象プロジェクト: {project.name}")

        res = await db.execute(select(Floor).where(Floor.project_id == project.id).limit(1))
        floor = res.scalar_one_or_none()
        if not floor:
            floor = Floor(project_id=project.id, name="1F", elevation=0.0)
            db.add(floor)
            await db.commit()
            await db.refresh(floor)
        
        print("既存部材を削除中...")
        await db.execute(delete(Member).where(Member.floor_id == floor.id))
        await db.commit()
        
        print("グリッド生成開始...")
        start_time = time.perf_counter()
        
        batch_size = 500
        members_buffer = []
        total_inserted = 0
        text_count = 0
        
        for row in range(grid_size):
            for col in range(grid_size):
                x = col * pitch
                y = (grid_size - row - 1) * pitch
                
                is_text = (col, row) in text_coords
                
                half = column_size / 2
                poly = box(x - half, y - half, x + half, y + half)
                
                if is_text:
                    member_type = "WAL"
                    name_prefix = "文"
                    text_count += 1
                else:
                    member_type = "COL"
                    name_prefix = "C"
                
                member = Member(
                    floor_id=floor.id,
                    type=member_type,
                    name=f"{name_prefix}{total_inserted + 1}",
                    width=column_size,
                    depth=column_size,
                    height=3.0,
                    pos_x=float(x),
                    pos_y=float(y),
                    pos_z=0.0,
                    geometry=WKTElement(poly.wkt, srid=0)
                )
                members_buffer.append(member)
                
                if len(members_buffer) >= batch_size:
                    db.add_all(members_buffer)
                    await db.commit()
                    total_inserted += len(members_buffer)
                    members_buffer = []
        
        if members_buffer:
            db.add_all(members_buffer)
            await db.commit()
            total_inserted += len(members_buffer)
        
        end_time = time.perf_counter()
        
        print(f"\n=== 結果 ===")
        print(f"総オブジェクト数: {total_inserted:,}")
        print(f"テキスト部分: {text_count} オブジェクト (緑色)")
        print(f"背景グリッド: {total_inserted - text_count} オブジェクト (赤色)")
        print(f"処理時間: {end_time - start_time:.2f} 秒")
        print(f"\n※ブラウザでリロードして確認してください！")


if __name__ == "__main__":
    asyncio.run(seed_2line_grid("ひれ", "伏せ", grid_size=100))
