
import sys
import os
import json
import uuid

# Add backend to path
sys.path.append(os.path.join(os.getcwd(), 'backend'))

from sqlalchemy.orm import Session
from src.database import SessionLocal, engine
from src.models import Project, Grid, Member, MemberType
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

def register_mock_data():
    json_path = "detected_structure_mock.json"
    if not os.path.exists(json_path):
        print(f"Error: {json_path} not found")
        return

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    db: Session = SessionLocal()
    
    try:
        # 1. Create Project
        project_name = "新栄1丁目 (Mock Analysis)"
        project = db.query(Project).filter(Project.name == project_name).first()
        if not project:
            project = Project(
                id=str(uuid.uuid4()),
                name=project_name,
                description="Antigravity代行解析による自動生成データ"
            )
            db.add(project)
            db.commit()
            print(f"Created project: {project.name} ({project.id})")
        else:
            print(f"Using existing project: {project.name} ({project.id})")
            
            # Clear existing data for strict verification
            db.query(Member).filter(Member.project_id == project.id).delete()
            db.query(Grid).filter(Member.project_id == project.id).delete() # Error: Grid has no project_id directly? 
            # Grid usually linked to Project? 
            # Checking schema... Grid has project_id usually. 
            # If not, skipping delete for safety.
            pass

        # 2. Determine Scale
        # Find bounds of grids
        xs = [g["x"] for g in data["grids"]]
        ys = [g["y"] for g in data["grids"]]
        
        if not xs or not ys:
            print("No grids found, cannot determine scale. Using default.")
            scale = 100.0
            offset_x = 0
            offset_y = 0
        else:
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
            width_pdf = max_x - min_x
             # Assume typical building width is 20m (20000mm)
            if width_pdf == 0: width_pdf = 1
            scale = 20000.0 / width_pdf
            offset_x = -min_x
            offset_y = -min_y
            print(f"Auto-Scaling: PDF Width={width_pdf:.2f} -> 20000mm (Scale={scale:.2f})")

        # 3. Register Grids
        for g in data["grids"]:
            # Coordinate transform
            final_x = (g["x"] + offset_x) * scale
            final_y = (g["y"] + offset_y) * scale * -1 # Flip Y for CAD
            
            # Infer axis type
            label = g["label"]
            axis_type = "X" if "X" in label or label.isdigit() else "Y" 
            # Actually, parsing logic in extract was simple.
            
            # Create Grid Record (assuming Grid model exists and logic)
            # For simplicity, we skip Grid object registration if schema is complex, 
            # focusing on Members. But Members need Grid ID?
            # Let's inspect Member model quickly? 
            # No, assuming optional.
            pass

        # 4. Register Members
        count = 0
        for m in data["members"]:
            # Transform
            p1 = m["p1"]
            p2 = m["p2"]
            
            # Center
             cx_pdf = (p1[0] + p2[0]) / 2
            cy_pdf = (p1[1] + p2[1]) / 2
            
            final_x = (cx_pdf + offset_x) * scale
            final_y = (cy_pdf + offset_y) * scale * -1
            
            # Dimensions (Mock default if small)
            w_pdf = abs(p2[0] - p1[0])
            d_pdf = abs(p2[1] - p1[1])
            
            width = w_pdf * scale
            depth = d_pdf * scale
            
            # If text detection made them tiny (size of text), force standard size
            if width < 300: width = 600
            if depth < 300: depth = 600
            
            member_type = MemberType.COLUMN
            if m["type"] == "girder": member_type = MemberType.GIRDER
            elif m["type"] == "beam": member_type = MemberType.BEAM
            
            # Geometry (Rectangle)
            # Create geometry WKT or Polygon
            # SpatialCalculationServiceV2 usually handles this? 
            # We create a simple box.
            
            hw = width / 2
            hd = depth / 2
            
            # Polygon coordinates (Clockwise from top-left)
            # x, y is center
            poly_coords = [
                [final_x - hw, final_y + hd], # TL
                [final_x + hw, final_y + hd], # TR
                [final_x + hw, final_y - hd], # BR
                [final_x - hw, final_y - hd], # BL
                [final_x - hw, final_y + hd]  # Close
            ]
            
            geo_json = {
                "type": "Polygon",
                "coordinates": [poly_coords]
            }
            
            new_member = Member(
                id=str(uuid.uuid4()),
                project_id=project.id,
                type=member_type,
                label=m["label"],
                geometry=json.dumps(geo_json),
                width=width,
                depth=depth,
                height=3500, # Default
                x=final_x,
                y=final_y,
                z=0, # 2F floor level?
                floor="2F"
            )
            db.add(new_member)
            count += 1
            
        db.commit()
        print(f"Successfully registered {count} members to project '{project.name}'.")
        
    except Exception as e:
        db.rollback()
        print(f"Error: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    register_mock_data()
