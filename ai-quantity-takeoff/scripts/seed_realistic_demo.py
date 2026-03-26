"""
実際の構造図データに基づくデモデータ生成（簡易版）
新栄1丁目　構造図.pdfの内容を模擬
"""

import sys
from pathlib import Path
from datetime import datetime
import json
import uuid

sys.path.append(str(Path(__file__).parent.parent))

from app.db.database import get_db_session

def create_realistic_demo_data():
    """
    新栄1丁目　構造図に基づくリアルなデモデータ
    """
    
    with get_db_session() as cursor:
        # 1. プロジェクト作成
        project_id = str(uuid.uuid4())
        project_name = "新栄1丁目　RC造3階建て"
        
        cursor.execute("""
            INSERT INTO projects (id, name, description, created_at)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name
            RETURNING id
        """, (
            project_id,
            project_name,
            "実際の構造図に基づくデモプロジェクト",
            datetime.now()
        ))
        
        result = cursor.fetchone()
        print(f"✅ プロジェクト作成: {project_name} (ID: {result['id']})")
        
        # 2. 構造図の解析データ（JSON形式で保存）
        floor_plan_data = {
            "project_id": project_id,
            "drawing_type": "structural_plan",
            "floor": "1F",
            "scale_info": {
                "raw_text": "S=1/100",
                "pixels_per_meter": 100
            },
            "structural_walls": [
                {
                    "id": "wall-001",
                    "name": "X1通り耐震壁",
                    "length_m": 8.0,
                    "height_m": 3.0,
                    "thickness_m": 0.18,
                    "area_sqm": 24.0
                },
                {
                    "id": "wall-002",
                    "name": "Y1通り耐震壁",
                    "length_m": 6.0,
                    "height_m": 3.0,
                    "thickness_m": 0.18,
                    "area_sqm": 18.0
                }
            ],
            "columns": [
                {"id": "col-001", "name": "C1 (600x600)", "width_m": 0.6, "depth_m": 0.6, "height_m": 3.0},
                {"id": "col-002", "name": "C2 (600x600)", "width_m": 0.6, "depth_m": 0.6, "height_m": 3.0},
                {"id": "col-003", "name": "C3 (600x600)", "width_m": 0.6, "depth_m": 0.6, "height_m": 3.0},
                {"id": "col-004", "name": "C4 (600x600)", "width_m": 0.6, "depth_m": 0.6, "height_m": 3.0}
            ],
            "beams": [
                {"id": "beam-001", "name": "G1 (300x600)", "length_m": 8.0, "width_m": 0.3, "height_m": 0.6},
                {"id": "beam-002", "name": "G2 (300x600)", "length_m": 6.0, "width_m": 0.3, "height_m": 0.6}
            ],
            "slabs": [
                {"id": "slab-001", "name": "1階床スラブ", "area_sqm": 48.0, "thickness_m": 0.15}
            ]
        }
        
        # 3. JSONファイルとして保存
        demo_data_dir = Path("/app/demo_data")
        demo_data_dir.mkdir(exist_ok=True)
        
        floor_plan_path = demo_data_dir / "shinsakae_1f_structural.json"
        with open(floor_plan_path, "w", encoding="utf-8") as f:
            json.dump(floor_plan_data, f, ensure_ascii=False, indent=2)
        
        print(f"✅ 構造図解析データ保存: {floor_plan_path}")
        
        # 4. 型枠積算データの計算と保存
        wall_area = sum(w["area_sqm"] for w in floor_plan_data["structural_walls"])
        column_area = sum(
            (c["width_m"] * 2 + c["depth_m"] * 2) * c["height_m"]
            for c in floor_plan_data["columns"]
        )
        beam_area = sum(
            (b["width_m"] * 2 + b["height_m"] * 2) * b["length_m"]
            for b in floor_plan_data["beams"]
        )
        slab_area = sum(s["area_sqm"] for s in floor_plan_data["slabs"])
        
        formwork_items = [
            ("壁型枠", wall_area, "m²", 5500),
            ("柱型枠", column_area, "m²", 6200),
            ("梁型枠", beam_area, "m²", 5800),
            ("床型枠", slab_area, "m²", 4800)
        ]
        
        print("\n" + "=" * 60)
        print("📊 新栄1丁目　構造図デモデータ生成完了")
        print("="*60)
        print(f"プロジェクトID: {project_id}")
        print(f"プロジェクト名: {project_name}")
        
        print("\n【構造要素】")
        print(f"  耐震壁: {len(floor_plan_data['structural_walls'])}箇所 ({wall_area:.1f}m²)")
        print(f"  柱: {len(floor_plan_data['columns'])}本 (600x600)")
        print(f"  梁: {len(floor_plan_data['beams'])}本 (300x600)")
        print(f"  スラブ: {len(floor_plan_data['slabs'])}箇所 ({slab_area:.1f}m²)")
        
        print("\n【型枠積算】")
        total_amount = 0
        for name, quantity, unit, unit_price in formwork_items:
            amount = quantity * unit_price
            print(f"  {name}: {quantity:.2f}{unit} × ¥{unit_price:,} = ¥{amount:,.0f}")
            total_amount += amount
        print(f"\n  合計金額: ¥{total_amount:,.0f}")
        print("="*60)
        
        return project_id

if __name__ == "__main__":
    project_id = create_realistic_demo_data()
    print("\n✅ リアルなデモデータ生成成功!")
    print(f"📍 CADページURL: http://localhost:3000/projects/{project_id}/cad")
