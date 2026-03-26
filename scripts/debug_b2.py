import requests
import json
import math

def debug_b2():
    print("--- Debugging B2 ---")
    
    # Get Project
    projects = requests.get('http://localhost:8000/api/projects').json().get('projects', [])
    if not projects: return
    pid = projects[0]['id']
    fid = requests.get(f'http://localhost:8000/api/projects/{pid}').json()['floors'][0]['id']
    
    members = requests.get(f'http://localhost:8000/api/floors/{fid}/members').json().get('members', [])
    
    # Find B2
    b2 = next((m for m in members if 'B2' == m['name']), None)
    if not b2:
        print("B2 not found")
        return

    print(f"B2: Pos=({b2['pos_x']}, {b2['pos_y']}, Z={b2['pos_z']}) W={b2['width']} D={b2['depth']} H={b2['height']}")
    
    # Check potential connections
    L = b2['height'] # Assuming standing
    cx, cy = b2['pos_x'], b2['pos_y']
    
    # Targets for X-Axis
    sx_x, ex_x = cx - L/2, cx + L/2
    sy_x, ey_x = cy, cy
    
    # Targets for Y-Axis
    sx_y, ex_y = cx, cx
    sy_y, ey_y = cy - L/2, cy + L/2
    
    print(f"Checking targets around center ({cx}, {cy}) with length {L}")
    
    # Find neighbors
    targets = ['COL', 'GIR', 'BEM']
    neighbors = [m for m in members if m['type'] in targets]
    
    print(f"Scanning {len(neighbors)} neighbors...")
    
    min_dist_sx = 999
    min_dist_ex = 999
    min_dist_sy = 999
    min_dist_ey = 999
    
    closest_sx = None
    closest_ex = None
    closest_sy = None
    closest_ey = None

    for n in neighbors:
        nx, ny, nz = n['pos_x'], n['pos_y'], n['pos_z']
        
        # Distances to X-ends
        dsx = math.hypot(nx - sx_x, ny - sy_x)
        dex = math.hypot(nx - ex_x, ny - ey_x)
        
        if dsx < min_dist_sx: 
            min_dist_sx = dsx
            closest_sx = f"{n['name']}(Z={nz})"
        if dex < min_dist_ex: 
            min_dist_ex = dex
            closest_ex = f"{n['name']}(Z={nz})"
            
        # Distances to Y-ends
        dsy = math.hypot(nx - sx_y, ny - sy_y)
        dey = math.hypot(nx - ex_y, ny - ey_y)
        
        if dsy < min_dist_sy: 
            min_dist_sy = dsy
            closest_sy = f"{n['name']}(Z={nz})"
        if dey < min_dist_ey: 
            min_dist_ey = dey
            closest_ey = f"{n['name']}(Z={nz})"

    print(f"X-Axis Check results:")
    print(f"  Start: Dist={min_dist_sx:.3f} (Nearest: {closest_sx})")
    print(f"  End  : Dist={min_dist_ex:.3f} (Nearest: {closest_ex})")
    
    print(f"Y-Axis Check results:")
    print(f"  Start: Dist={min_dist_sy:.3f} (Nearest: {closest_sy})")
    print(f"  End  : Dist={min_dist_ey:.3f} (Nearest: {closest_ey})")

if __name__ == "__main__":
    debug_b2()
