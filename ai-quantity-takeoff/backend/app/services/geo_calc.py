from shapely.geometry import Polygon
from app.schemas import TakeoffResult, RoomDefinition
from app.core.constants import OPENING_DEDUCTION_THRESHOLD
from app.core.math_utils import is_greater_than

def calculate_quantities(ai_result: TakeoffResult) -> list[dict]:
    """
    Refines AI output by calculating real-world quantities.
    """
    quantities = []
    scale_factor = ai_result.scale_info.pixels_per_meter
    
    if scale_factor <= 0:
        raise ValueError("Invalid scale factor detected")

    # Conversion factors
    # Area: px^2 -> m^2
    area_factor = 1.0 / (scale_factor ** 2)
    # Length: px -> m
    length_factor = 1.0 / scale_factor

    # Pre-process features for spatial indexing (simple loop for MVP)
    deductions = [f for f in ai_result.features if f.type in ['column', 'void']]
    openings = [f for f in ai_result.features if f.type == 'opening']

    for room in ai_result.rooms:
        # Create Shapely Polygon
        coords = [(p.x, p.y) for p in room.polygon_vertices]
        if len(coords) < 3:
            continue
            
        poly = Polygon(coords)
        original_area = poly.area
        
        # 1. Floor Deduction (CSG: Room - Columns)
        # Subtract columns/voids that intersect with the room
        deducted_area_px = 0.0
        for d in deductions:
            d_coords = [(p.x, p.y) for p in d.polygon_vertices]
            if len(d_coords) < 3: continue
            d_poly = Polygon(d_coords)
            
            if poly.intersects(d_poly):
                # Calculate intersection area to subtract (safe deduction)
                intersection = poly.intersection(d_poly)
                poly = poly.difference(d_poly) # Update geometry for net area
                deducted_area_px += intersection.area

        # Recalculate properties after CSG
        # Note: poly might become MultiPolygon if split. Handling simple case first.
        net_px_area = poly.area
        px_perimeter = poly.length # Outer perimeter changes? Usually we want internal perimeter logic, keeping simple.
        
        # 2. Wall Deduction (Simplified: Wall Area - Opening Width * Height)
        # For top-down 2D, we usually intersect opening polygon with wall line (perimeter).
        # Strategy: Project opening onto perimeter or just subtract opening area if fully embedded?
        # Japanese Standard: Openings < 0.5m2 are often ignored.
        # Implementation: Find openings "touching" or "inside" room.
        # Simple Logic: Subtract Opening Width * Fixed Height (2.0m)
        opening_deduction_m2 = 0.0
        for op in openings:
            op_coords = [(p.x, p.y) for p in op.polygon_vertices]
            if len(op_coords) < 3: continue
            op_poly = Polygon(op_coords)
            
            if poly.distance(op_poly) < 5.0: # Close enough (5px buffer)
                # Convert Opening Width (px) to Real Width (m)
                # Assuming rectangular opening aligned with wall... hard in 2D top-down without rotation.
                # Simplified: Opening "Length" along the wall * 2.0m height
                # Use geometry length envelope?
                # Better: Use Opening Area (px) * Scale^2 to get real area, 
                # but openings in PDF plan are 'Top View' (Thickness x Width).
                # We need 'Width' to deduct from Wall Area.
                # Approx: Sqrt(Area) or Longest Edge? Longest Edge is safer for Width.
                minx, miny, maxx, maxy = op_poly.bounds
                width_px = max(maxx - minx, maxy - miny)
                width_m = width_px * length_factor
                
                # Deduct: Width * Height(2.0m default)
                # MLIT基準: 0.5m²超の場合のみ控除
                deduction = width_m * 2.0 
                if is_greater_than(deduction, OPENING_DEDUCTION_THRESHOLD):
                    opening_deduction_m2 += deduction

        # Convert to real units
        real_net_area_m2 = net_px_area * area_factor
        real_perimeter_m = px_perimeter * length_factor
        
        # Estimate Wall Area (Height Logic)
        # PRO RULE: Use detected CH or Default 2.5m
        height = 2.5 # Default
        if room.ceiling_height and 1.8 <= room.ceiling_height <= 6.0:
            height = room.ceiling_height
        
        gross_wall_area_m2 = real_perimeter_m * height
        net_wall_area_m2 = max(0.0, gross_wall_area_m2 - opening_deduction_m2)

        quantities.append({
            "id": room.id,
            "name": room.name,
            "category": room.category,
            "area_m2": round(real_net_area_m2, 2), # Net Area (Room - Column)
            "perimeter_m": round(real_perimeter_m, 2),
            "wall_area_m2": round(net_wall_area_m2, 2), # Net Wall (Wall - Opening)
            "height": height # Explicitly return height used
        })

    return quantities

    return quantities
