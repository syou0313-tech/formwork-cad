import json
import os

path = 'backend/data/mock_detections/shinei_structure_elements.json'
with open(path, 'r', encoding='utf-8') as f:
    data = json.load(f)

cols = [e for e in data['elements'] if e['type'] == 'column']
print(f"Total columns: {len(cols)}")
ids = [e['id'] for e in cols]
print(f"IDs: {ids}")

# 重複チェック
unique_ids = set(ids)
print(f"Unique IDs: {len(unique_ids)}")
