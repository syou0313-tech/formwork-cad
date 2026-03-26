
import json
import os
import glob

def count_items(filepath):
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            d = json.load(f)
            
        cols = len(d.get('columns', []))
        beams = len(d.get('beams', []))
        walls = len(d.get('walls', []))
        slabs = len(d.get('slabs', []))
        
        # Some files might have different structure (list of items)
        if isinstance(d, list):
            total = len(d)
            return f"{filepath}: List of {total} items"

        total = cols + beams + walls + slabs
        return f"{filepath}: Total {total} (C:{cols}, B:{beams}, W:{walls}, S:{slabs})"
    except Exception as e:
        return f"{filepath}: Error {str(e)}"

files = [
    'backend/data/mock_detections/shinei_structure_mock.json',
    'backend/data/mock_detections/shinei_structure_vectors.json',
    'backend/data/mock_detections/shinei_verified_regenerated.json',
    'backend/data/mock_detections/shinei_verified_complete.json',
    'backend/data/mock_detections/shinei_verified_agent.json',
    'backend/demo_data/shinsakae_1f_structural.json',
    'backend/scripts/db_dump.json',
    'backend/extracted_schedule.json',
    'walls.json',
    'slabs.json',
    'temp_cols.json'
]

print("Scanning for ~140 items...")
for f in files:
    if os.path.exists(f):
        print(count_items(f))
    else:
        print(f"{f}: Not found")
