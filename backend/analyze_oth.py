"""
OTHに入っているデータを分析して、何が誤分類されているか調べる
"""
import json
from collections import Counter

with open('detected_structure.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

print("=== OTH (Others) の内容分析 ===\n")

for floor_name, floor_data in data.items():
    others = floor_data.get('others', [])
    print(f"\n--- {floor_name}: {len(others)} 件 ---")
    
    # ラベルの分布を確認
    labels = [o.get('label', '?') for o in others]
    label_counts = Counter(labels)
    
    print("\nラベル分布（上位20件）:")
    for label, count in label_counts.most_common(20):
        print(f"  {label}: {count}件")
    
    # タイプの分布を確認
    types = [o.get('type', 'UNKNOWN') for o in others]
    type_counts = Counter(types)
    
    print("\nタイプ分布:")
    for t, count in type_counts.items():
        print(f"  {t}: {count}件")

    # ラベルが Unknown でないものを表示
    labeled_others = [o for o in others if o.get('label', 'Unknown') != 'Unknown']
    print(f"\nラベルありのOTH: {len(labeled_others)}件")
    for o in labeled_others[:10]:
        print(f"  - {o.get('label')}: type={o.get('type')}")
