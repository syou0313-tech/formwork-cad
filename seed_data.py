import pandas as pd
import requests

def seed_master_data():
    """
    シミュレーション用マスターデータを登録する
    """
    materials = [
        # 一般合板
        {"name": "パネコート (12mm)", "category": "plywood", "unit_price": 2200, "unit": "枚"},
        {"name": "合板 (12mm)", "category": "plywood", "unit_price": 1800, "unit": "枚"},
        {"name": "曲面用合板 (9mm)", "category": "plywood", "unit_price": 2500, "unit": "枚"},
        
        # 桟木
        {"name": "桟木 (30x60)", "category": "timber", "unit_price": 400, "unit": "本"},
        {"name": "バタ角 (90x90)", "category": "timber", "unit_price": 3500, "unit": "本"},
        
        # 支保工
        {"name": "パイプサポート (3尺)", "category": "support", "unit_price": 600, "unit": "本"},
        {"name": "パイプサポート (6尺)", "category": "support", "unit_price": 800, "unit": "本"},
        {"name": "パイプサポート (9尺)", "category": "support", "unit_price": 1200, "unit": "本"},
        
        # 金物
        {"name": "セパレーター (W5/16-200)", "category": "hardware", "unit_price": 120, "unit": "本"},
        {"name": "Pコン (W5/16)", "category": "hardware", "unit_price": 45, "unit": "個"},
        {"name": "フォームタイ", "category": "hardware", "unit_price": 150, "unit": "個"},
        
        # 安全仮設
        {"name": "単管パイプ (4m)", "category": "safety", "unit_price": 2000, "unit": "本"},
        {"name": "クランプ (直交)", "category": "safety", "unit_price": 250, "unit": "個"}
    ]

    labor_costs = [
        {"name": "型枠大工 (職長)", "category": "labor", "unit_price": 32000, "unit": "人日"},
        {"name": "型枠大工 (一般)", "category": "labor", "unit_price": 25000, "unit": "人日"},
        {"name": "型枠解体工", "category": "labor", "unit_price": 20000, "unit": "人日"},
        {"name": "運搬工", "category": "labor", "unit_price": 18000, "unit": "人日"}
    ]

    base_url = "http://127.0.0.1:8000/api/master"

    # 材料登録
    print("--- Registering Materials ---")
    for m in materials:
        try:
            res = requests.post(f"{base_url}/materials/", json=m)
            if res.status_code in [200, 201]:
                print(f"OK: {m['name']}")
            else:
                print(f"Failed: {m['name']} - {res.text}")
        except Exception as e:
            print(f"Error connecting: {e}")

    # 労務単価登録 (APIエンドポイントがあれば)
    # 現在の実装ではMaterialsエンドポイントで統合的に扱うか、Labor用があるか確認
    # ここではMaterialsとして登録（Categoryで区別）
    print("\n--- Registering Labor Costs ---")
    for l in labor_costs:
        try:
            res = requests.post(f"{base_url}/materials/", json=l) # Use same endpoint as flexible master
            if res.status_code in [200, 201]:
                print(f"OK: {l['name']}")
            else:
                print(f"Failed: {l['name']} - {res.text}")
        except Exception as e:
            print(f"Error connecting: {e}")

if __name__ == "__main__":
    seed_master_data()
