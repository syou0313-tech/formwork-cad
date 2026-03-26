import math
from typing import List, Tuple
from ..db.models import Member

class OrientationService:
    @staticmethod
    def fix_orientations(members: List[Member], existing_columns: List[Member]) -> int:
        """
        Fix orientation of beams (GIR/BEM) that are 'standing up' (Height > Width/Depth).
        Rotates them to lie on X or Y axis based on proximity to columns.
        
        Args:
            members: List of new members to check and fix.
            existing_columns: List of existing columns on the floor to use as reference.
            
        Returns:
            Count of fixed members.
        """
        
        # Combine existing columns and any new columns in the batch
        # SYSTEMIC FIX: Secondary Beams (B3) connect to Girders (G1), not just columns.
        # So we must include COL, GIR, and BEM as potential connection points.
        target_types = ['COL', 'GIR', 'BEM']
        all_targets = [m for m in existing_columns if m.type in target_types] + \
                      [m for m in members if m.type in target_types]
        
        target_coords = [(c.pos_x, c.pos_y) for c in all_targets]
        fixed_count = 0
        
        # Helper for Z-Level Check
        def check_z_match(m_z: float, targets: List[Member], tolerance: float = 2.0) -> bool:
            # Simple check: Is there any target within vertical tolerance?
            # Columns span height, so stricter check might be needed, but for now
            # just ensuring we don't connect Foundation (Z=-1) to Ceiling (Z=3)
            # if the target is a Girder.
            
            # Determine Z of the checking member (default 0)
            my_z = m_z or 0.0
            
            for t in targets:
                target_z = t.pos_z or 0.0
                
                if t.type == 'COL':
                    # Column spans from z to z+height
                    t_top = target_z + (t.height or 0)
                    if target_z - tolerance <= my_z <= t_top + tolerance:
                        return True
                else:
                    # Girder/Beam: must be roughly same level
                    if abs(target_z - my_z) < tolerance:
                        return True
            return False

        for m in members:
            if m.type in ['GIR', 'BEM']:
                # Heuristic: If Height is significantly larger than Width/Depth -> It's likely Length
                # Standard beam: W=0.3, D=0.6, Length=5.0
                # Wrong data: W=0.3, D=0.6, H=5.0 (Standing up)
                
                h = float(m.height or 0)
                w = float(m.width or 0)
                d = float(m.depth or 0)
                
                # Assume beams are "long" and "standing up" if H is the largest dimension by far
                if h > w and h > d and h > 1.5:
                    
                    cx, cy = m.pos_x, m.pos_y
                    L = h  # Current height is actually Length
                    
                    # Check X-Axis alignment
                    start_x = cx - L/2
                    end_x = cx + L/2
                    
                    tolerance = 0.4 
                    
                    # Find targets near X-ends
                    targets_start_x = [t for t in all_targets if math.hypot(t.pos_x - start_x, t.pos_y - cy) < tolerance]
                    targets_end_x = [t for t in all_targets if math.hypot(t.pos_x - end_x, t.pos_y - cy) < tolerance]
                    
                    if m.name == 'B2':
                        with open("backend_debug_b2.txt", "w") as f:
                             f.write(f"B2 Debug:\n")
                             f.write(f"  Pos=({cx},{cy}, Z={m.pos_z}) H={h} W={w} D={d}\n")
                             f.write(f"  StartX={start_x} Targets={len(targets_start_x)}\n")
                             for t in targets_start_x: f.write(f"    - {t.name} Z={t.pos_z} Dist={math.hypot(t.pos_x - start_x, t.pos_y - cy):.3f}\n")
                             f.write(f"  EndX={end_x} Targets={len(targets_end_x)}\n")
                             for t in targets_end_x: f.write(f"    - {t.name} Z={t.pos_z}\n")

                    has_start_x = check_z_match(m.pos_z, targets_start_x)
                    has_end_x = check_z_match(m.pos_z, targets_end_x)
                    
                    if m.name == 'B2':
                        with open("backend_debug_b2.txt", "a") as f:
                             f.write(f"  has_start_x={has_start_x}, has_end_x={has_end_x}\n")

                    x_match = has_start_x and has_end_x
                    
                    # Check Y-Axis alignment
                    start_y = cy - L/2
                    end_y = cy + L/2
                    
                    targets_start_y = [t for t in all_targets if math.hypot(t.pos_x - cx, t.pos_y - start_y) < tolerance]
                    targets_end_y = [t for t in all_targets if math.hypot(t.pos_x - cx, t.pos_y - end_y) < tolerance]
                    
                    has_start_y = check_z_match(m.pos_z, targets_start_y)
                    has_end_y = check_z_match(m.pos_z, targets_end_y)
                    
                    y_match = has_start_y and has_end_y
                    
                    # SYSTEMIC FIX: Ambiguous Case (Both Match) -> Prioritize X
                    if x_match: 
                        m.width = L
                        m.depth = w
                        m.height = d 
                        fixed_count += 1
                        
                    elif y_match:
                        m.width = w
                        m.depth = L 
                        m.height = d 
                        fixed_count += 1
                        
        return fixed_count
