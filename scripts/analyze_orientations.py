
import json

def analyze_orientations():
    with open("test_building_data.json", "r", encoding="utf-8") as f:
        data = json.load(f)
    
    corrections = []

    print(f"{'Name':<10} {'Type':<5} {'Pos':<20} {'Size (W x D)':<20} {'Diagnosis':<30}")
    print("-" * 90)

    for floor_name, members in data["members"].items():
        for m in members:
            # Check Side Edges (X=~0 or X=~10) -> Expect Vertical (Depth > Width)
            is_side_edge = abs(m["pos_x"] - 0.0) < 0.2 or abs(m["pos_x"] - 10.0) < 0.2
            if not is_side_edge:
                # Also check slightly outside edges (e.g., -0.1, 10.1)
                is_side_edge = abs(m["pos_x"]) < 0.2 or abs(m["pos_x"] - 10.0) < 0.2
                # Correct logic for "near 0" includes -0.1. "near 10" includes 10.1.
                # Actually, let's just use a threshold: distance from 0 or 10.
            
            dist_x0 = abs(m["pos_x"] - 0.0)
            dist_x10 = abs(m["pos_x"] - 10.0)
            
            # Threshold for "being on the side wall line"
            EDGE_THRESHOLD = 0.5

            if (dist_x0 < EDGE_THRESHOLD or dist_x10 < EDGE_THRESHOLD):
                # Should be Vertical (Depth > Width) if it is a Wall-like thing
                if m["type"] in ["WAL", "OTH", "PAR", "RWL"]:
                    if m["width"] > m["depth"]:
                        print(f"{m['name']:<10} {m['type']:<5} ({m['pos_x']}, {m['pos_y']})    {m['width']} x {m['depth']}           [ERROR] Should be Vertical?")
                        corrections.append(m["name"])
            
            # Check Top/Bottom Edges (Y=~0 or Y=~15) -> Expect Horizontal (Width > Depth)
            dist_y0 = abs(m["pos_y"] - 0.0)
            dist_y15 = abs(m["pos_y"] - 15.0)

            if (dist_y0 < EDGE_THRESHOLD or dist_y15 < EDGE_THRESHOLD):
                 if m["type"] in ["WAL", "OTH", "PAR", "RWL"]:
                    if m["depth"] > m["width"]:
                         print(f"{m['name']:<10} {m['type']:<5} ({m['pos_x']}, {m['pos_y']})    {m['width']} x {m['depth']}           [ERROR] Should be Horizontal?")
                         corrections.append(m["name"])

    print("\nSuspects:", sorted(list(set(corrections))))

if __name__ == "__main__":
    analyze_orientations()
