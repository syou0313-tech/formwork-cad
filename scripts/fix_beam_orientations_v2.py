import json
import math

def fix_beams():
    try:
        with open('test_building_data.json', 'r', encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        print("File not found.")
        return

    # Index Columns by Floor
    # Store as list of (x, y) for each floor
    floor_columns = {}
    
    for floor_name, members in data.get('members', {}).items():
        cols = []
        for m in members:
            if m.get('type') == 'COL':
                cols.append((m.get('pos_x', 0), m.get('pos_y', 0)))
        floor_columns[floor_name] = cols

    fixed_count = 0
    
    for floor_name, members in data.get('members', {}).items():
        cols = floor_columns.get(floor_name, [])
        
        for m in members:
            if m.get('type') in ['GIR', 'BEM']:
                # Check if it needs fixing (Height is large, e.g. > 1.0)
                h = m.get('height', 0)
                w = m.get('width', 0)
                d = m.get('depth', 0)
                
                # Assume beams are "thin" (W/D < H) if they are standing up
                if h > w and h > d and h > 1.5:
                    # Candidate for fixing
                    cx, cy = m.get('pos_x', 0), m.get('pos_y', 0)
                    L = h # Assume current height is Length
                    
                    # Check X-Axis alignment: Columns at cx +/- L/2, cy
                    x_match = False
                    start_x = cx - L/2
                    end_x = cx + L/2
                    
                    # Fuzzy match columns
                    tolerance = 0.2
                    has_start = any(math.hypot(c[0]-start_x, c[1]-cy) < tolerance for c in cols)
                    has_end = any(math.hypot(c[0]-end_x, c[1]-cy) < tolerance for c in cols)
                    
                    if has_start and has_end:
                        x_match = True
                    
                    # Check Y-Axis alignment
                    y_match = False
                    start_y = cy - L/2
                    end_y = cy + L/2
                    
                    has_start_y = any(math.hypot(c[0]-cx, c[1]-start_y) < tolerance for c in cols)
                    has_end_y = any(math.hypot(c[0]-cx, c[1]-end_y) < tolerance for c in cols)
                    
                    if has_start_y and has_end_y:
                        y_match = True
                        
                    # Decision
                    if x_match and not y_match:
                        # Lay down on X
                        # New W = L (old H)
                        # New D = old W (Beam Width)
                        # New H = old D (Beam Depth - usually larger of the remaining two?)
                        # Typically Width < Depth for a beam.
                        # Existing data logic: W=0.3, D=0.6.
                        # So New Depth (Y-size) = 0.3 (Thickness)
                        # New Height (Z-size) = 0.6 (Beam Depth)
                        
                        m['width'] = L
                        m['depth'] = w
                        m['height'] = d
                        fixed_count += 1
                        print(f"Fixed {m['name']} (X-Axis): {L}x{w}x{d}")
                        
                    elif y_match and not x_match:
                        # Lay down on Y
                        # New W = old W (Thickness)
                        # New D = L (old H)
                        # New H = old D (Beam Depth)
                        
                        m['width'] = w
                        m['depth'] = L
                        m['height'] = d
                        fixed_count += 1
                        print(f"Fixed {m['name']} (Y-Axis): {w}x{L}x{d}")
                        
                    else:
                        # Ambiguous or no columns found.
                        # Fallback: Check if x or y is "grid-like" (integer)
                        pass
                        print(f"Skipped {m['name']}: No clear column match (L={L} at {cx},{cy})")

    if fixed_count > 0:
        with open('test_building_data.json', 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        print(f"Updated test_building_data.json with {fixed_count} fixes.")
    else:
        print("No beams needed fixing.")

if __name__ == "__main__":
    fix_beams()
