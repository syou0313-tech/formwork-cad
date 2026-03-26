
import json

TARGETS = ["D1", "D2", "W13", "W7", "W8", "W9", "W12"]

def fix_json_orientations():
    with open("test_building_data.json", "r", encoding="utf-8") as f:
        data = json.load(f)
    
    count = 0
    for floor_name, members in data["members"].items():
        for m in members:
            if m["name"] in TARGETS:
                if m["width"] > m["depth"]:
                    print(f"Fixing {m['name']} ({floor_name}): Swapping {m['width']} x {m['depth']}")
                    m["width"], m["depth"] = m["depth"], m["width"]
                    count += 1
    
    with open("test_building_data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    
    print(f"Fixed {count} members in JSON.")

if __name__ == "__main__":
    fix_json_orientations()
