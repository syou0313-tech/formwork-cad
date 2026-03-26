import sys
import os
import asyncio

# プロジェクトルートをパスに追加
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.services.ai_service import ai_service

def verify_mock_logic():
    print("Verifying AI Service Mock Data Logic...")
    
    # モックデータを直接取得 (画像リストは空でもモックが返ればOK)
    # _mock_analysis は同期メソッドなのでそのまま呼べるか確認
    # ai_service.analyze_pdf_multi は async なので、内部ロジックだけ確認
    
    try:
        # 空リストを渡すとダミー画像生成ルートを通るはず
        data = ai_service._mock_analysis([])
    except Exception as e:
        print(f"Failed to generate mock data: {e}")
        sys.exit(1)

    if not data.get("success"):
        print("Mock data missing success flag")
        sys.exit(1)
        
    objects = data.get("detected_objects", [])
    print(f"Received {len(objects)} mock objects.")

    required_categories = {"column", "wall", "beam", "slab"}
    categories_found = set()

    for obj in objects:
        cat = obj.get("category")
        categories_found.add(cat)
        
        # Priority Logic Validation
        # Column -> Solid Rect
        if cat == "column":
            if obj["type"] != "rect":
                print(f"[WARN] Column {obj['id']} is not type: rect")
        
        # Wall -> Line
        if cat == "wall":
            if obj["type"] != "line":
                print(f"[WARN] Wall {obj['id']} is not type: line")

    print(f"Categories found: {categories_found}")
    
    missing = required_categories - categories_found
    if missing:
        print(f"[FAIL] Mock data is missing categories for logic test: {missing}")
        sys.exit(1)
        
    print("[SUCCESS] Mock data contains all necessary categories for Priority Logic verification.")

if __name__ == "__main__":
    verify_mock_logic()
