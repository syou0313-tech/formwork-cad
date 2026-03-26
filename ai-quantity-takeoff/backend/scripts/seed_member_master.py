
"""
部材マスターおよび階層マスターの初期データ投入スクリプト
積算「拾い」の基準となるマスターデータ（カタログ）を整備する
"""
import os
import sys
import json
from uuid import uuid4

# プロジェクトルートをパスに追加
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.models.spatial import MemberMaster, FloorMaster, DrawingGridMaster
from app.db.database import Base

# DB接続
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/formwork_db")
engine = create_engine(DATABASE_URL.replace("+asyncpg", ""))

def seed_masters():
    project_id = "00000000-0000-0000-0000-000000000001"
    
    with Session(engine) as session:
        print("[INFO] Cleaning existing master data...")
        session.query(MemberMaster).filter(MemberMaster.project_id == project_id).delete()
        session.query(FloorMaster).filter(FloorMaster.project_id == project_id).delete()
        session.commit()

        print("[INFO] Seeding FloorMaster...")
        floors = [
            {"name": "1F", "level": 0, "height": 3000, "slab": 0}, # 1Fは土間扱い
            {"name": "2F", "level": 3000, "height": 3000, "slab": 150},
            {"name": "3F", "level": 6000, "height": 3000, "slab": 150},
            {"name": "RF", "level": 9000, "height": 0, "slab": 150},
        ]
        
        floor_map = {}
        for i, f in enumerate(floors):
            floor = FloorMaster(
                project_id=project_id,
                floor_name=f["name"],
                order_index=i,
                floor_level_mm=f["level"],
                floor_height_mm=f["height"],
                slab_thickness_mm=f["slab"],
                verified_by_user=True
            )
            session.add(floor)
            session.flush() # ID取得のため
            floor_map[f["name"]] = floor.id
        
        print(f"   [OK] {len(floors)} floors created.")

        print("[INFO] Seeding MemberMaster (Structure)...")
        # 構造部材 (Verified structure)
        structures = [
            # Columns (C1, C2, C3)
            {"code": "C1", "type": "column", "name": "柱 C1", "w": 400, "d": 400, "h": 3000, "fc": 21},
            {"code": "C2", "type": "column", "name": "柱 C2", "w": 350, "d": 350, "h": 3000, "fc": 21},
            {"code": "C3", "type": "column", "name": "柱 C3", "w": 300, "d": 300, "h": 3000, "fc": 21},
            # Beams (G11, G12, B1, B2)
            {"code": "G11", "type": "beam", "name": "大梁 G11", "w": 300, "d": 500, "fc": 21},
            {"code": "G12", "type": "beam", "name": "大梁 G12", "w": 300, "d": 500, "fc": 21},
            {"code": "B1", "type": "beam", "name": "小梁 B1", "w": 200, "d": 400, "fc": 21},
            {"code": "B2", "type": "beam", "name": "小梁 B2", "w": 200, "d": 350, "fc": 21},
            {"code": "CS3", "type": "beam", "name": "片持梁 CS3", "w": 250, "d": 450, "fc": 21},
            # Walls (W12, W_EV)
            {"code": "W12", "type": "wall", "name": "外壁 W12", "t": 200, "h": 3000, "fc": 21},
            {"code": "W_EV", "type": "wall", "name": "EVシャフト壁", "t": 180, "h": 3000, "fc": 21},
            # Slabs (S1)
            {"code": "S1", "type": "slab", "name": "スラブ S1", "t": 150, "fc": 21},
        ]

        for s in structures:
            mm = MemberMaster(
                project_id=project_id,
                member_code=s["code"],
                member_type=s["type"],
                member_name=s["name"],
                width_mm=s.get("w"),
                depth_mm=s.get("d"),
                height_mm=s.get("h"),
                thickness_mm=s.get("t"),
                concrete_fc=s.get("fc"),
                verified_by_user=True,
                detected_by_ai=False
            )
            session.add(mm)

        print("[INFO] Seeding MemberMaster (Fittings/Openings)...")
        # 建具表 (From Page 41 & Inference)
        # 優先順位: AW-1, AD-1 をマスタ化し、インスタンス生成時の参照元とする
        fittings = [
            # AW-1: Page 41/56 detected. Standard Window.
            {"code": "AW-1", "type": "window", "name": "アルミ製窓 AW-1", "w": 1800, "h": 2000, 
             "spec": {"material": "Aluminum", "glazing": "Double", "sill": 1100}},
            # AD-1: Page 41 detected. "3,600", "2,000".
            {"code": "AD-1", "type": "door", "name": "アルミ製自動ドア AD-1", "w": 3600, "h": 2000, 
             "spec": {"material": "Aluminum", "type": "Sliding", "note": "ゴミ置場/エントランス"}},
            # AD_EV: EV Door (Standard)
            {"code": "AD_EV", "type": "elevator_door", "name": "EV乗場三方枠", "w": 1000, "h": 2100, 
             "spec": {"material": "Steel", "note": "三方枠"}},
            # Stair Opening
            {"code": "OPEN_STAIR", "type": "stair_well", "name": "階段室開口", "w": 2500, "d": 4000, 
             "spec": {"note": "階段型枠対象エリア"}}
        ]

        for f in fittings:
            mm = MemberMaster(
                project_id=project_id,
                member_code=f["code"],
                member_type=f["type"],
                member_name=f["name"],
                width_mm=f.get("w"),
                height_mm=f.get("h"),
                depth_mm=f.get("d"), # For stair well depth
                specifications=f.get("spec"),
                verified_by_user=True, # 意匠図41ページ等で確認済み
                detected_by_ai=True,
                ai_confidence=0.9
            )
            session.add(mm)

        session.commit()
        print(f"   [OK] {len(structures) + len(fittings)} member masters created.")
        print("="*60)

if __name__ == "__main__":
    seed_masters()
