import requests
import json
import math

def debug():
    pid = '0cf01b8d-908a-4807-82fb-fe094a0fe5bc' # Valid Project ID
    
    # Check all floors
    project = requests.get(f'http://localhost:8000/api/projects/{pid}').json()
    
    for floor in project['floors']:
        fid = floor['id']
        fname = floor['name']
        print(f"--- Floor: {fname} ({fid}) ---")
        
        members = requests.get(f'http://localhost:8000/api/floors/{fid}/members').json().get('members', [])
        
        cols = [m for m in members if m['type'] == 'COL']
        b3s = [m for m in members if 'B3' in m['name']]
        
        print(f"Columns: {len(cols)}")
        for c in cols:
             print(f"  COL: ({c['pos_x']}, {c['pos_y']})")
             
        print(f"B3s: {len(b3s)}")
        for b in b3s:
            print(f"  {b['name']}: pos=({b['pos_x']}, {b['pos_y']}) W={b['width']} D={b['depth']} H={b['height']}")
            
            # Simulate Logic Check
            h = b['height']
            L = h
            cx, cy = b['pos_x'], b['pos_y']
            
            # Y-Axis Check targets
            sy, ey = cy - L/2, cy + L/2
            print(f"    Target Y-Ends: ({cx}, {sy}) and ({cx}, {ey})")
            
            # Check Distances
            d_start = min([math.hypot(c['pos_x']-cx, c['pos_y']-sy) for c in cols], default=999)
            d_end = min([math.hypot(c['pos_x']-cx, c['pos_y']-ey) for c in cols], default=999)
            
            print(f"    Min Dist Start: {d_start}")
            print(f"    Min Dist End: {d_end}")
            
            if d_start < 0.4 and d_end < 0.4:
                print("    -> LOGIC SHOULD MATCH Y")
            else:
                print("    -> LOGIC FAILS Y")

if __name__ == "__main__":
    debug()
