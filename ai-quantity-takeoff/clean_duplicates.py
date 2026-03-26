"""
shinei_structure_meters.json から重複データを除去するスクリプト

問題: 2F/3Fに重複した部材がある
- C1_2F と C1_1F_2F が両方存在
- 正しくは C1_2F のみであるべき

解決: _1F_2F, _1F_3F のような中間名を持つ部材を除去
"""

import json
import os

DATA_PATH = 'backend/data/mock_detections/shinei_structure_meters.json'
OUTPUT_PATH = 'backend/data/mock_detections/shinei_structure_meters_clean.json'

def clean_duplicates():
    print("[INFO] Loading data...")
    with open(DATA_PATH, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    original_count = len(data['elements'])
    print(f"   Original elements: {original_count}")
    
    # 重複を識別: member_name が "_1F_2F" や "_1F_3F" を含むものを除去
    cleaned_elements = []
    removed_count = 0
    
    for elem in data['elements']:
        name = elem.get('member_name', '')
        # 重複パターンを検出: 例 "C1_1F_2F" は削除、"C1_2F" は保持
        if '_1F_2F' in name or '_1F_3F' in name:
            removed_count += 1
            continue
        cleaned_elements.append(elem)
    
    print(f"   Removed duplicates: {removed_count}")
    print(f"   Remaining elements: {len(cleaned_elements)}")
    
    # 統計を更新
    data['elements'] = cleaned_elements
    data['total_elements'] = len(cleaned_elements)
    
    # 種別ごとのカウント
    type_counts = {}
    for elem in cleaned_elements:
        t = elem['type']
        type_counts[t] = type_counts.get(t, 0) + 1
    data['type_summary'] = type_counts
    
    print(f"   Type breakdown: {type_counts}")
    
    # 保存
    with open(OUTPUT_PATH, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    
    # 元ファイルをバックアップして置き換え
    backup_path = DATA_PATH.replace('.json', '_backup.json')
    os.rename(DATA_PATH, backup_path)
    os.rename(OUTPUT_PATH, DATA_PATH)
    
    print(f"\n[OK] Cleaned data saved to {DATA_PATH}")
    print(f"   Backup saved to {backup_path}")

if __name__ == "__main__":
    clean_duplicates()
