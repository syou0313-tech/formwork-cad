"""
パフォーマンス負荷試験用 合成データ生成スクリプト
翔理論・憲法に基づき、日本語で記述

使用方法:
  python scripts/stress_test_seeder.py --count 1000
  python scripts/stress_test_seeder.py --count 10000
  python scripts/stress_test_seeder.py --count 50000
"""

import sys
import os
import asyncio
import argparse
import time
import math
from sqlalchemy import select, delete
from shapely.geometry import box

# バックエンドルートをパスに追加
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

from src.db.session import async_session_maker
from src.db.models import Project, Floor, Member
from geoalchemy2 import WKTElement


async def seed_stress_data(target_count: int):
    """
    指定された数のオブジェクトを格子状に配置して生成する。
    重なりを避けるため、グリッド配置を採用。
    """
    print(f"=== パフォーマンス負荷試験 ===")
    print(f"目標オブジェクト数: {target_count:,}")
    
    # グリッドサイズを計算 (正方形に近い配置)
    grid_size = math.ceil(math.sqrt(target_count))
    actual_count = grid_size * grid_size
    print(f"グリッドサイズ: {grid_size} x {grid_size} = {actual_count:,} オブジェクト")
    
    # 柱サイズとピッチ
    column_size = 0.6  # m
    pitch = 5.0  # m (柱間隔)
    
    print(f"柱サイズ: {column_size}m x {column_size}m")
    print(f"柱間隔: {pitch}m")
    
    async with async_session_maker() as db:
        # 最新のプロジェクトを取得
        res = await db.execute(select(Project).order_by(Project.created_at.desc()).limit(1))
        project = res.scalar_one_or_none()
        
        if not project:
            print("エラー: プロジェクトが存在しません。UIから作成してください。")
            return
            
        print(f"対象プロジェクト: {project.name} ({project.id})")

        # フロアを取得または作成
        res = await db.execute(select(Floor).where(Floor.project_id == project.id).limit(1))
        floor = res.scalar_one_or_none()
        if not floor:
            print("1Fを作成中...")
            floor = Floor(project_id=project.id, name="1F", elevation=0.0)
            db.add(floor)
            await db.commit()
            await db.refresh(floor)
        else:
            print(f"対象フロア: {floor.name} ({floor.id})")
        
        # 既存部材の削除
        print("既存部材を削除中...")
        await db.execute(delete(Member).where(Member.floor_id == floor.id))
        await db.commit()
        
        # 部材生成開始
        print(f"部材生成開始... (バッチ処理)")
        start_time = time.perf_counter()
        
        batch_size = 500
        members_buffer = []
        total_inserted = 0
        
        for row in range(grid_size):
            for col in range(grid_size):
                x = col * pitch
                y = row * pitch
                
                # ジオメトリ作成 (中心座標から矩形を生成)
                half = column_size / 2
                poly = box(x - half, y - half, x + half, y + half)
                
                member = Member(
                    floor_id=floor.id,
                    type="COL",
                    name=f"C{row * grid_size + col + 1}",
                    width=column_size,
                    depth=column_size,
                    height=3.0,
                    pos_x=float(x),
                    pos_y=float(y),
                    pos_z=0.0,
                    geometry=WKTElement(poly.wkt, srid=0)
                )
                members_buffer.append(member)
                
                # バッチコミット
                if len(members_buffer) >= batch_size:
                    db.add_all(members_buffer)
                    await db.commit()
                    total_inserted += len(members_buffer)
                    print(f"  進捗: {total_inserted:,}/{actual_count:,} ({100*total_inserted/actual_count:.1f}%)")
                    members_buffer = []
        
        # 残りをコミット
        if members_buffer:
            db.add_all(members_buffer)
            await db.commit()
            total_inserted += len(members_buffer)
        
        end_time = time.perf_counter()
        duration = end_time - start_time
        
        print(f"\n=== 結果 ===")
        print(f"生成オブジェクト数: {total_inserted:,}")
        print(f"処理時間: {duration:.2f} 秒")
        print(f"スループット: {total_inserted / duration:.1f} オブジェクト/秒")
        print(f"プロジェクトID: {project.id}")
        print(f"フロアID: {floor.id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="負荷試験用データ生成")
    parser.add_argument("--count", type=int, default=1000, help="生成するオブジェクト数 (デフォルト: 1000)")
    args = parser.parse_args()
    
    asyncio.run(seed_stress_data(args.count))
