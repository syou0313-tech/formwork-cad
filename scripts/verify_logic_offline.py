import sys
import os
import asyncio
from typing import List

# Add backend to path
sys.path.append(os.path.join(os.getcwd(), 'backend'))

from src.services.orientation_service import OrientationService
from src.db.models import Member

# Mock Member class to mimic SQLAlchemy behavior if needed, 
# but we imported the real one. 
# Problem: Real one implies DB? No, Pydantic/SQLAlchemy models are classes.

def test_logic():
    print("Testing OrientationService Logic...")
    
    # Setup Mock Data matching the failing scenario
    # Columns at (0,5), (5,5), (0,10), (5,10)
    cols = [
        Member(type='COL', pos_x=0, pos_y=5),
        Member(type='COL', pos_x=5, pos_y=5),
        Member(type='COL', pos_x=0, pos_y=10),
        Member(type='COL', pos_x=5, pos_y=10),
    ]
    
    # Girders connecting them (G1 at Y=5, G2 at Y=10)
    # Mock Data
    # B2: Vertical (H=5.0) at (7.5, 2.5) Z=2.7
    b2 = Member(name='B2', type='BEM', pos_x=7.5, pos_y=2.5, pos_z=2.7, width=0.3, depth=0.6, height=5.0)
    
    # Neighbors (Grid)
    # X-Axis Neighbors (Start/End)
    g12y = Member(name='G12Y', type='GIR', pos_x=5.0, pos_y=2.5, pos_z=2.7, width=0.4, depth=0.8, height=0.6) # @Start
    g15y = Member(name='G15Y', type='GIR', pos_x=10.0, pos_y=2.5, pos_z=2.7, width=0.4, depth=0.8, height=0.6) # @End
    
    # Y-Axis Neighbors (Start/End)
    g2x = Member(name='G2X', type='GIR', pos_x=7.5, pos_y=0.0, pos_z=2.7, width=0.4, depth=0.8, height=0.6) # @Start
    g4x = Member(name='G4X', type='GIR', pos_x=7.5, pos_y=5.0, pos_z=2.7, width=0.4, depth=0.8, height=0.6) # @End
    
    # Bad Z Neighbor (Foundation Girder) - Should be ignored
    fg1 = Member(name='FG1', type='GIR', pos_x=5.0, pos_y=2.5, pos_z=-1.0, width=0.6, depth=1.5, height=0.0)

    target_members = [b2]
    reference_columns = [g12y, g15y, g2x, g4x, fg1]
    
    print(f"Before: B2 W={b2.width} D={b2.depth} H={b2.height}")
    
    count = OrientationService.fix_orientations(target_members, reference_columns)
    
    print(f"Fixed Count: {count}")
    print(f"After : B2 W={b2.width} D={b2.depth} H={b2.height}")
    
    if count == 1 and b2.width == 5.0:
        print("SUCCESS: B2 is fixed to X-Axis (Width=5.0)")
    else:
        print("FAILURE: B2 is NOT fixed or count is wrong")
        
    # Additional Test: Z-Mismatch
    print("\n--- Testing Z-Mismatch Case ---")
    b3_high = Member(name='B3_High', type='BEM', pos_x=7.5, pos_y=2.5, pos_z=5.0, width=0.3, depth=0.6, height=5.0)
    # Only FG1 (Z=-1) is near? No, G12Y is Z=2.7. 
    # B3 at Z=5.0 vs G12Y at Z=2.7. Diff = 2.3. Tolerance = 2.0. Should FAIL.
    
    count_z = OrientationService.fix_orientations([b3_high], reference_columns)
    print(f"B3 (Z=5.0) vs Neighbors(Z=2.7). Fixed Count: {count_z}")
    if count_z == 0:
        print("SUCCESS: B3 was NOT fixed (Z-Mismatch correctly detected)")
    else:
        print("FAILURE: B3 WAS fixed (Z-Check failed)")
    
    # Girders connecting them (G1 at Y=5, G2 at Y=10)
    # G1: Center (2.5, 5). Length 5.
    girs = [
        Member(type='GIR', name='G1', pos_x=2.5, pos_y=5, width=5.0, depth=0.4, height=0.8),
        Member(type='GIR', name='G2', pos_x=2.5, pos_y=10, width=5.0, depth=0.4, height=0.8),
    ]
    
    # The Problematic Beam B3
    # Pos (2.5, 7.5). Vertical (Length 5).
    # "Standing Up": W=0.3, D=0.6, H=5.0
    b3 = Member(
        type='BEM', name='B3', 
        pos_x=2.5, pos_y=7.5, 
        width=0.3, depth=0.6, height=5.0
    )
    
    targets = [b3]
    existing = cols + girs
    
    print(f"Before: {b3.name} W={b3.width} D={b3.depth} H={b3.height}")
    
    count = OrientationService.fix_orientations(targets, existing)
    
    print(f"Fixed Count: {count}")
    print(f"After : {b3.name} W={b3.width} D={b3.depth} H={b3.height}")
    
    # Verification
    # Should be rotated to Y-axis. 
    # Original: W=0.3, D=0.6, H=5.0
    # Fixed Y: W=0.3, D=5.0 (Length), H=0.6 (Depth)
    
    if b3.depth == 5.0 and b3.height == 0.6:
        print("SUCCESS: B3 Rotated to Y-Axis.")
    else:
        print("FAILURE: B3 Not Rotated.")

if __name__ == "__main__":
    test_logic()
