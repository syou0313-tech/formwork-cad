"""
デモデータ投入スクリプト
AI APIの代わりに手動で解析したデータを投入
"""

import asyncio
import sys
from pathlib import Path
from datetime import datetime
import json

# プロジェクトルートをパスに追加
sys.path.append(str(Path(__file__).parent.parent))

from app.database import get_db, engine
from app.models import Base, Project, EstimationItem

async def seed_demo_with_analysis():
    """
    サンプル図面の解析結果をデータベースに投入
    """
    
    # データベース初期化
    Base.metadata.create_all(bind=engine)
    
    db = next(get_db())
    
    try:
        # 1. プロジェクト作成
        project = Project(
            id="demo-project-001",
            name="デモプロジェクト - RC造3階建て",
            description="AI認識デモ用のサンプルプロジェクト（手動解析データ）",
            created_at=datetime.now()
        )
        db.add(project)
        db.commit()
        
        print(f"✅ プロジェクト作成: {project.name}")
        
        # 2. 図面データ作成
        # サンプル図面の解析結果（私が視覚的に解析）
        drawing_data = {
            "project_id": project.id,
            "file_name": "sample_floor_plan.png",
            "page_count": 1,
            "current_page": 1,
            "scale_info": {
                "raw_text": "1/100",
                "pixels_per_meter": 100,
                "confidence": 0.95
            },
            # AI認識結果（部屋）
            "rooms": [
                {
                    "id": "room-001",
                    "name": "居室1",
                    "area_sqm": 25.5,
                    "polygon_vertices": [
                        {"x": 100, "y": 100},
                        {"x": 600, "y": 100},
                        {"x": 600, "y": 600},
                        {"x": 100, "y": 600}
                    ],
                    "confidence": 0.92
                },
                {
                    "id": "room-002",
                    "name": "居室2",
                    "area_sqm": 18.3,
                    "polygon_vertices": [
                        {"x": 650, "y": 100},
                        {"x": 1000, "y": 100},
                        {"x": 1000, "y": 600},
                        {"x": 650, "y": 600}
                    ],
                    "confidence": 0.89
                },
                {
                    "id": "room-003",
                    "name": "居室3",
                    "area_sqm": 15.2,
                    "polygon_vertices": [
                        {"x": 100, "y": 650},
                        {"x": 500, "y": 650},
                        {"x": 500, "y": 1000},
                        {"x": 100, "y": 1000}
                    ],
                    "confidence": 0.94
                }
            ],
            # AI認識結果（開口部）
            "openings": [
                {
                    "id": "opening-001",
                    "type": "window",
                    "width_m": 1.8,
                    "height_m": 1.2,
                    "position": {"x": 350, "y": 100},
                    "confidence": 0.88
                },
                {
                    "id": "opening-002",
                    "type": "window",
                    "width_m": 1.8,
                    "height_m": 1.2,
                    "position": {"x": 825, "y": 100},
                    "confidence": 0.91
                },
                {
                    "id": "opening-003",
                    "type": "door",
                    "width_m": 0.9,
                    "height_m": 2.0,
                    "position": {"x": 600, "y": 350},
                    "confidence": 0.93
                }
            ]
        }
        
        # JSONとして保存
        drawing_json_path = Path(__file__).parent.parent / "demo_data" / "drawing_analysis.json"
        drawing_json_path.parent.mkdir(exist_ok=True)
        with open(drawing_json_path, "w", encoding="utf-8") as f:
            json.dump(drawing_data, f, ensure_ascii=False, indent=2)
        
        print(f"✅ 図面解析データ保存: {drawing_json_path}")
        
        # 3. 積算結果作成
        estimation_items = [
            EstimationItem(
                project_id=project.id,
                name="壁型枠",
                description="居室1-3の壁型枠",
                quantity=150.5,
                unit="m²",
                unit_price=5500,
                amount=827750,
                category="formwork",
                formwork_type="wall",
                created_at=datetime.now()
            ),
            EstimationItem(
                project_id=project.id,
                name="床型枠",
                description="居室1-3の床型枠",
                quantity=59.0,
                unit="m²",
                unit_price=4800,
                amount=283200,
                category="formwork",
                formwork_type="slab",
                created_at=datetime.now()
            ),
            EstimationItem(
                project_id=project.id,
                name="開口部控除",
                description="窓・ドアの控除",
                quantity=-5.4,
                unit="m²",
                unit_price=5500,
                amount=-29700,
                category="deduction",
                created_at=datetime.now()
            )
        ]
        
        for item in estimation_items:
            db.add(item)
        
        db.commit()
        
        print(f"✅ 積算項目作成: {len(estimation_items)}件")
        
        # 4. サマリー表示
        print("\n" + "="*50)
        print("📊 デモデータ投入完了")
        print("="*50)
        print(f"プロジェクトID: {project.id}")
        print(f"プロジェクト名: {project.name}")
        print(f"\n部屋数: {len(drawing_data['rooms'])}室")
        for room in drawing_data['rooms']:
            print(f"  - {room['name']}: {room['area_sqm']}m²")
        print(f"\n開口部数: {len(drawing_data['openings'])}箇所")
        for opening in drawing_data['openings']:
            print(f"  - {opening['type']}: {opening['width_m']}m x {opening['height_m']}m")
        print(f"\n積算項目数: {len(estimation_items)}件")
        total_amount = sum(item.amount for item in estimation_items)
        print(f"合計金額: ¥{total_amount:,}")
        print("="*50)
        
        return project.id
        
    except Exception as e:
        db.rollback()
        print(f"❌ エラー: {e}")
        raise
    finally:
        db.close()

if __name__ == "__main__":
    project_id = asyncio.run(seed_demo_with_analysis())
    print("\n✅ デモデータ投入成功!")
    print(f"📍 CADページURL: http://localhost:3000/projects/{project_id}/cad")
