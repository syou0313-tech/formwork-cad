
import sys
import os
import json
import uuid
import re
import fitz # PyMuPDF

# Ensure backend/src is importable
# We assume this script is run from project root with PYTHONPATH=backend
from src.database import SessionLocal
from src.models import Project, Grid, Member, MemberType

# --- Agent Simulation Classes ---

class BaseMockAgent:
    def __init__(self, doc, page_num):
        self.doc = doc
        self.page_num = page_num
        self.page = doc[page_num - 1]
        self.words = self.page.get_text("words")
        self.name = self.__class__.__name__

    def log(self, message):
        print(f"[{self.name}] {message}")

class DrawingListAgent(BaseMockAgent):
    def run(self):
        self.log(f"Identifying Target Page from {len(self.doc)} pages...")
        # (Mock Logic: We already know it's Page 9 based on analysis)
        target_page = 9
        self.log(f"Target '2F Structure Plan' identified as Page {target_page}")
        return target_page

class GridAgent(BaseMockAgent):
    def run(self):
        self.log("Scanning for Grid Lines (X/Y axes)...")
        regex_grid_x = re.compile(r"^[X]?\d+$")
        regex_grid_y = re.compile(r"^[Y]?\d+$")
        
        grids = []
        for w in self.words:
            text = w[4]
            # Simple simulation of detecting grid circles
            if regex_grid_x.match(text) or regex_grid_y.match(text):
                grids.append({"label": text, "x": w[0], "y": w[1]})
        
        # Sort and Filter
        grids = sorted(grids, key=lambda g: (g['label'][0], int(re.search(r'\d+', g['label']).group())))
        
        self.log(f"Detected {len(grids)} Grid Axes.")
        if len(grids) > 0:
            self.log(f"  > Axis X: {[g['label'] for g in grids if 'X' in g['label']][:5]}...")
            self.log(f"  > Axis Y: {[g['label'] for g in grids if 'Y' in g['label']][:5]}...")
        
        # Determine Scale
        # Mock Scale Calculation: Assume distance between X1 and X2 is 7000mm
        # If we found X1 and X2 (or similar)
        scale = 100.0 # Default
        self.log(f"Calculated Scale: 1 PDF unit = {scale} mm (Mock Assumption)")
        
        return {"grids": grids, "scale": scale, "offset": (0,0)}

class ColumnAgent(BaseMockAgent):
    def run(self, context):
        self.log("Searching for Columns relative to Grid intersections...")
        regex_col = re.compile(r"^C\d+$|FC\d+")
        columns = []
        for w in self.words:
            if regex_col.match(w[4]):
                columns.append({
                    "label": w[4], 
                    "rect": [w[0], w[1], w[2], w[3]],
                    "type": "column"
                })
        self.log(f"Identified {len(columns)} Columns.")
        return columns

class GirderAgent(BaseMockAgent):
    def run(self, context):
        self.log("Searching for Main Girders (connecting Columns)...")
        regex_gir = re.compile(r"^G\d+|FG\d+")
        girders = []
        for w in self.words:
            if regex_gir.match(w[4]):
                girders.append({
                    "label": w[4], 
                    "rect": [w[0], w[1], w[2], w[3]],
                    "type": "girder"
                })
        self.log(f"Identified {len(girders)} Girders.")
        return girders

class BeamAgent(BaseMockAgent):
    def run(self, context):
        self.log("Searching for Beams (supported by Girders)...")
        regex_beam = re.compile(r"^B\d+|FB\d+")
        beams = []
        for w in self.words:
            if regex_beam.match(w[4]):
                beams.append({
                    "label": w[4], 
                    "rect": [w[0], w[1], w[2], w[3]],
                    "type": "beam"
                })
        self.log(f"Identified {len(beams)} Beams.")
        return beams

class DatabaseWriter:
    def __init__(self, project_name):
        self.db = SessionLocal()
        self.project_name = project_name
        
    def save(self, grid_data, member_data_list):
        print("\n[System] Committing to Database...")
        try:
            # Get/Create Project
            project = self.db.query(Project).filter(Project.name == self.project_name).first()
            if not project:
                project = Project(id=str(uuid.uuid4()), name=self.project_name)
                self.db.add(project)
                self.db.commit()
            
            # Clear old
            self.db.query(Member).filter(Member.project_id == project.id).delete()
            
            # Scale info
            scale = grid_data['scale']
            
            # Save Members
            count = 0
            for group in member_data_list:
                for m in group:
                    # Simple transform simulation
                    x = (m['rect'][0] + m['rect'][2])/2 * scale
                    y = (m['rect'][1] + m['rect'][3])/2 * scale * -1
                    
                    m_type = MemberType.COLUMN
                    w, d = 600, 600
                    if m['type'] == 'girder': 
                        m_type = MemberType.GIRDER
                        w, d = 400, 800
                    elif m['type'] == 'beam':
                        m_type = MemberType.BEAM
                        w, d = 300, 600
                        
                    # Create Member
                    geo = {
                        "type": "Polygon",
                        "coordinates": [[
                            [x-w/2, y+d/2], [x+w/2, y+d/2], [x+w/2, y-d/2], [x-w/2, y-d/2], [x-w/2, y+d/2]
                        ]]
                    }
                    
                    new_member = Member(
                        id=str(uuid.uuid4()),
                        project_id=project.id,
                        type=m_type,
                        label=m['label'],
                        geometry=json.dumps(geo),
                        width=w, depth=d, height=3500,
                        x=x, y=y, z=0, floor="2F"
                    )
                    self.db.add(new_member)
                    count += 1
            
            self.db.commit()
            print(f"[System] Successfully registered {count} objects.")
            
        except Exception as e:
            print(f"[Error] DB Save failed: {e}")
            self.db.rollback()
        finally:
            self.db.close()

def main():
    pdf_path = r"backend/uploads/新栄1丁目　構造図.pdf"
    if not os.path.exists(pdf_path):
        print("PDF missing.")
        return

    doc = fitz.open(pdf_path)
    
    # 1. Drawing Identification
    target_page = DrawingListAgent(doc, 1).run()
    
    # 2. Grid System
    grid_agent = GridAgent(doc, target_page)
    grid_context = grid_agent.run()
    
    # 3. Structure Agents
    col_agent = ColumnAgent(doc, target_page)
    cols = col_agent.run(grid_context)
    
    gir_agent = GirderAgent(doc, target_page)
    girders = gir_agent.run(grid_context)
    
    beam_agent = BeamAgent(doc, target_page)
    beams = beam_agent.run(grid_context)
    
    # 4. Save
    writer = DatabaseWriter("新栄1丁目 (Mock Analysis)")
    writer.save(grid_context, [cols, girders, beams])

if __name__ == "__main__":
    main()
