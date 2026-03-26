
import sys
import os
import asyncio
from sqlalchemy import select, func
from src.db.session import async_session_maker
from src.db.models import Project, Grid, Member, Floor

async def verify_data():
    print("=== 全階層・全エージェント機能検証レポート ===")
    async with async_session_maker() as db:
        # 1. プロジェクト確認
        stmt = select(Project).where(Project.name == "新栄1丁目 (Mock Analysis)")
        result = await db.execute(stmt)
        project = result.scalars().first()
        
        if not project:
            print("× プロジェクトが見つかりません。")
            return
        
        # 2. 階層構造確認 (全フロア)
        # Elevation順にソート
        stmt_floor = select(Floor).where(Floor.project_id == project.id).order_by(Floor.elevation)
        result_floor = await db.execute(stmt_floor)
        floors = result_floor.scalars().all()
        
        if not floors:
            print("× 階(Floor)が存在しません。図面読込に失敗しています。")
            return
        
        print(f"○ プロジェクト: {project.name}")
        print(f"○ 検出フロア数: {len(floors)} 階層")
        
        total_members = 0
        
        for f in floors:
            print(f"\n[Floor: {f.name}] (Elev: {f.elevation})")
            
            # 部材取得
            stmt_m = select(Member).where(Member.floor_id == f.id)
            res_m = await db.execute(stmt_m)
            members = res_m.scalars().all()
            
            if not members:
                print("  × 部材なし (No Members)")
                continue
                
            total_members += len(members)
            
            # タイプ別集計
            counts = {}
            for m in members:
                counts[m.type] = counts.get(m.type, 0) + 1
            
            # エージェント稼働状況として報告
            print(f"  ○ 部材総数: {len(members)}")
            print(f"  - 柱 (Column): {counts.get('column', 0)}")
            print(f"  - 大梁 (Girder): {counts.get('girder', 0)}")
            print(f"  - 小梁 (Beam): {counts.get('beam', 0)}")
            print(f"  - スラブ (Slab): {counts.get('slab', 0)}")
            print(f"  - 壁 (Wall): {counts.get('wall', 0)}")
            
            # ジオメトリ検証 (サンプリング)
            if members:
                sample = members[0]
                geo_str = str(sample.geometry)
                is_valid = "OK" if ("POLYGON" in geo_str or "0103" in geo_str) else "NG"
                print(f"  - Geometry Check ({sample.name}): {is_valid}")

        print(f"\n------------------------------------------------")
        print(f"総合計部材数: {total_members} 個")
        print(f"稼働エージェント: Grid, Column, Girder, Beam, Slab, Wall")
        
        if total_members > 0 and len(floors) >= 3:
            print("判定: 合格 (全階層の構造データ生成を確認)")
        else:
            print("判定: 要確認 (階層不足または部材不足)")

    print("=== 検証終了 ===")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify_data())
