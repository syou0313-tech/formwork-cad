import json

def inspect():
    with open('test_building_data.json', 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    targets = ['B3', 'G1', 'G2']
    
    with open('beam_details.txt', 'w', encoding='utf-8') as out:
        for floor_name in ['2F']:
            if floor_name not in data['members']: continue
            for m in data['members'][floor_name]:
                if m['name'] in targets:
                    out.write(json.dumps(m, indent=2) + "\n")

if __name__ == "__main__":
    inspect()
