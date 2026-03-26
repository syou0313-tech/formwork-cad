
import json

with open('detected_structure.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

all_types = {}
for floor_name, floor_data in data.items():
    for section in ['columns', 'walls', 'beams', 'others']:
        for item in floor_data.get(section, []):
            t = item.get('type', 'NONE')
            if t not in all_types:
                all_types[t] = {'count': 0, 'section': section, 'sample_label': item.get('label', '?')}
            all_types[t]['count'] += 1

print("=== All Unique AI Agent Types ===")
for t, info in sorted(all_types.items(), key=lambda x: -x[1]['count']):
    print(f"  {t}: {info['count']} items (from '{info['section']}', sample: {info['sample_label']})")
print(f"\nTotal unique types: {len(all_types)}")
