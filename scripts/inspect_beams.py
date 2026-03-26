import json
import sys

def inspect_beams():
    try:
        with open('test_building_data.json', 'r', encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        print("test_building_data.json not found.")
        return

    with open('beam_inspection_result.txt', 'w', encoding='utf-8') as out:
        out.write(f"{'Name':<6} {'Type':<4} {'Width':<6} {'Depth':<6} {'Height':<6} {'PosX':<8} {'PosY':<8}\n")
        out.write("-" * 60 + "\n")

        for floor in data.get('floors', []):
            for m in floor.get('members', []):
                name = m.get('name', '')
                m_type = m.get('type', '')
                
                # Target B3 and Girders/Beams
                if 'B3' in name or m_type in ['GIR', 'BEM']:
                    out.write(f"{name:<6} {m_type:<4} {m.get('width', '-'):<6} {m.get('depth', '-'):<6} {m.get('height', '-'):<6} {m.get('pos_x', 0):<8} {m.get('pos_y', 0):<8}\n")

if __name__ == "__main__":
    inspect_beams()
