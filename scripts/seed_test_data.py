"""
生成したテストデータをAPIを通じてDBに投入するスクリプト (同期版)
"""

import json
import requests
import traceback

API_BASE = "http://localhost:8000/api"


def seed_data():
    try:
        # JSONファイルを読み込む
        with open("test_building_data.json", "r", encoding="utf-8") as f:
            data = json.load(f)
        
        building_info = data["building_info"]
        members_by_floor = data["members"]
        
        # 1. 新しいプロジェクトを作成
        print("=== プロジェクト作成 ===")
        project_resp = requests.post(
            f"{API_BASE}/projects/",
            json={
                "name": building_info["name"],
                "description": f"10m×15m, 2階建てRC造テスト建物 (部材数: {sum(len(m) for m in members_by_floor.values())}件)"
            }
        )
        
        if project_resp.status_code != 200:
            print(f"プロジェクト作成失敗: {project_resp.text}")
            return
        
        project = project_resp.json()
        project_id = project["id"]
        print(f"  プロジェクトID: {project_id}")
        
        # floorsは配列で返される
        floors = project["floors"]
        floor_1f_id = floors[0]["id"]
        print(f"  1F ID: {floor_1f_id}")
        
        # 2. 部材を投入 (個別)
        print("\n=== 部材投入 ===")
        
        all_members = []
        for floor_name in ["1F", "2F", "RF"]:
            floor_members = members_by_floor[floor_name]
            all_members.extend(floor_members)
        
        print(f"  投入予定: {len(all_members)} 件")
        
        # SYSTEMIC FIX: Sort by Priority for Insertion
        # COL (1) -> Others (99) to ensure Beam logic has reference columns
        def priority(m):
            return 1 if m['type'] == 'COL' else 99
            
        all_members.sort(key=priority)
        
        # 個別投入
        success_count = 0
        for i, m in enumerate(all_members):
            resp = requests.post(
                f"{API_BASE}/floors/{floor_1f_id}/members",
                json=m
            )
            if resp.status_code == 200:
                success_count += 1
                if success_count % 20 == 0:
                    print(f"    進捗: {success_count}/{len(all_members)}")
            else:
                print(f"    失敗: {m['name']} - {resp.text[:100]}")
        
        print(f"\n  投入完了: {success_count}/{len(all_members)} 件")
        
        print(f"\n=== 完了 ===")
        print(f"プロジェクトURL: http://localhost:3000/projects/{project_id}")
    
    except Exception as e:
        print(f"エラー発生: {e}")
        traceback.print_exc()


if __name__ == "__main__":
    seed_data()
