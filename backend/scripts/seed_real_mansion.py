
import asyncio
import sys
import os
from sqlalchemy import select
from uuid import uuid4

# パス解決
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Project, Floor, Member, User

PROJECT_NAME = "Antigravity Showcase (High Density)"

# Specs
ELEV_B1 = -2.0
ELEV_1F = 0.0
ELEV_2F = 3.5
ELEV_RF = 6.5
ELEV_PH = 6.5 # PH starts at RF level

# Grid X (Width)
X1 = 0.0 # Corridor Out
X2 = 2.0 # Corridor In / Ent
X3 = 9.0 # Balcony In (Span 7.0m)
X4 = 10.5 # Balcony Out

# Grid Y (Depth)
Y1 = 0.0
Y2 = 4.0 # Unit 1 Width (4.0m)
Y3 = 8.0 # Unit 2 Width (4.0m)
Y4 = 11.0 # Stair End

async def main():
    print(f"=== Antigravity: Seeding {PROJECT_NAME} ===")
    
    async with get_db_session() as db:
        # 1. Cleanup
        result = await db.execute(select(Project).where(Project.name == PROJECT_NAME))
        existing_project = result.scalar_one_or_none()
        if existing_project:
            print(f"Deleting existing project...")
            await db.delete(existing_project)
            await db.commit()

        # 2. Get User
        result = await db.execute(select(User).where(User.email == "admin@example.com"))
        user = result.scalar_one_or_none()
        if not user:
            print("User not found.")
            return

        # 3. Create Project
        project = Project(
            id=uuid4(),
            name=PROJECT_NAME,
            description="High density showcase - Expanded Layout (28sqm/unit) with Interior Walls",
            organization_id=user.organization_id,
            created_by=user.id
        )
        db.add(project)
        await db.commit()

        # Helper
        # z_mode: 'center' (default) or 'bottom'
        def create_member(floor_id, m_type, name, x, y, z, w, h, d, z_mode='bottom', **kwargs):
            pos_z = z
            if z_mode == 'bottom':
                pos_z = z + h / 2
            
            return Member(
                id=uuid4(),
                floor_id=floor_id,
                type=m_type,
                name=name,
                pos_x=x, pos_y=y, pos_z=pos_z,
                width=w, height=h, depth=d,
                **kwargs
            )

        # --- Structural Levels (The "Logic") ---
        # 基準: 1F FL = +/- 0.000
        LEVEL_1F_FL = 0.0
        
        # 基礎 (Foundation)
        # FND sits on Excavation Bottom.
        # FGB (Foundation Beam) sits on FND or at same level? 
        # Usually:
        #   FND Top = FG Bottom? No, usually FG sits ON FND or FND is part of FG line.
        #   Let's assume "Top of Foundation Concrete" (Tenba) is at -0.15 (Slab Soffit) to allow Slab connection.
        #   Or simpler: FND Top = -0.2 (as before), BUT Column MUST start at -0.2.
        
        LEVEL_FND_TOP = -0.2
        LEVEL_FND_BOTTOM = -1.0 # Thickness 0.8
        
        # Pit Slab
        LEVEL_PIT_SLAB_TOP = LEVEL_FND_TOP # Flush with foundation top?
        
        # 1F
        LEVEL_1F_CEILING = ELEV_2F # 3.5
        
        # --- B1F: Foundation & Pit ---
        floor_b1 = Floor(id=uuid4(), project_id=project.id, name="B1F (Foundation)", elevation=ELEV_B1)
        db.add(floor_b1)
        
        b1_members = []
        
        # Pit Slab (S-PIT)
        # Top at FND Level
        b1_members.append(create_member(floor_b1.id, 'SLB', 'S-PIT', (X2+X3)/2, (Y1+Y3)/2, LEVEL_FND_TOP - 0.2, X3-X2-0.6, 0.2, Y3-Y1-0.6, z_mode='bottom'))

        # Independent Footing (FND) under Columns
        # Sits from Bottom to Top
        FND_H = LEVEL_FND_TOP - LEVEL_FND_BOTTOM
        for gx in [X2, X3]:
            for gy in [Y1, Y2, Y3]:
                # Logic: FND supports the column above.
                b1_members.append(create_member(floor_b1.id, 'FND', 'F1', gx, gy, LEVEL_FND_BOTTOM, 1.2, FND_H, 1.2, z_mode='bottom'))
        
        # Foundation Beams (FGB)
        # Top aligned with FND Top (or Slab Soffit).
        FGB_H = 0.8
        FGB_Z_BOTTOM = LEVEL_FND_TOP - FGB_H
        
        # X-Direction
        for gy in [Y1, Y2, Y3]:
            b1_members.append(create_member(floor_b1.id, 'FGB', 'FG1', (X2+X3)/2, gy, FGB_Z_BOTTOM, X3-X2, FGB_H, 0.45, z_mode='bottom'))
        # Y-Direction
        for gx in [X2, X3]:
            b1_members.append(create_member(floor_b1.id, 'FGB', 'FG2', gx, (Y1+Y3)/2, FGB_Z_BOTTOM, 0.45, FGB_H, Y3-Y1, z_mode='bottom'))

        # Pit (Sump) (PIT)
        b1_members.append(create_member(floor_b1.id, 'PIT', 'P1', X2+1.5, Y3-1.5, LEVEL_FND_BOTTOM - 0.5, 0.8, 0.5, 0.8, z_mode='bottom'))

        db.add_all(b1_members)
        print("Generated B1F (Foundation)")

        # --- 1F: Entrance & Apartment ---
        floor_1f = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=ELEV_1F)
        db.add(floor_1f)
        
        m1 = []
        
        # Logic: Column Height = (Next Floor FL) - (Start Level)
        # Column starts from Foundation Top (-0.2) to support the structure.
        COL_START_Z = LEVEL_FND_TOP # -0.2
        COL_TOP_Z = ELEV_2F # 3.5
        COL_H = COL_TOP_Z - COL_START_Z # 3.7m
        
        # For Interior Walls (on Slab), height is standard floor height
        H_1F = ELEV_2F - ELEV_1F # 3.5

        # Columns (C1)
        for gx in [X2, X3]:
            for gy in [Y1, Y2, Y3]:
                # Connects FND to 2F Beam
                m1.append(create_member(floor_1f.id, 'COL', 'C1', gx, gy, COL_START_Z, 0.6, COL_H, 0.6, z_mode='bottom'))

        # Walls (W1, W2)
        # Walls sit on Foundation Beams (Top = -0.2)
        WAL_START_Z = LEVEL_FND_TOP
        WAL_TOP_Z = ELEV_2F
        WAL_H = WAL_TOP_Z - WAL_START_Z

        # X2 Line
        m1.append(create_member(floor_1f.id, 'WAL', 'W1', X2, (Y1+Y3)/2, WAL_START_Z, 0.2, WAL_H, Y3-Y1, z_mode='bottom'))
        # X3 Line
        m1.append(create_member(floor_1f.id, 'WAL', 'W1', X3, (Y1+Y3)/2, WAL_START_Z, 0.2, WAL_H, Y3-Y1, z_mode='bottom'))
        # Y1 South
        m1.append(create_member(floor_1f.id, 'WAL', 'W1', (X2+X3)/2, Y1, WAL_START_Z, X3-X2, WAL_H, 0.2, z_mode='bottom'))
        # Y2 Party
        m1.append(create_member(floor_1f.id, 'WAL', 'W2', (X2+X3)/2, Y2, WAL_START_Z, X3-X2, WAL_H, 0.18, z_mode='bottom'))
        # Y3 North
        m1.append(create_member(floor_1f.id, 'WAL', 'W1', (X2+X3)/2, Y3, WAL_START_Z, X3-X2, WAL_H, 0.2, z_mode='bottom'))

        # Openings (OPN)
        # Door D1
        m1.append(create_member(floor_1f.id, 'OPN', 'D1', X2, Y1+1.0, 0, 0.25, 2.0, 0.9, z_mode='bottom'))
        m1.append(create_member(floor_1f.id, 'OPN', 'D1', X2, Y2+1.0, 0, 0.25, 2.0, 0.9, z_mode='bottom'))
        
        # Window WD1
        m1.append(create_member(floor_1f.id, 'OPN', 'WD1', X3, Y1+2.0, 0, 0.25, 2.2, 1.8, z_mode='bottom')) 
        m1.append(create_member(floor_1f.id, 'OPN', 'WD1', X3, Y2+2.0, 0, 0.25, 2.2, 1.8, z_mode='bottom'))

        # --- INTERIOR PARTITIONS (W3: t=0.1) ---
        # Unit 1 & 2
        for offset_y in [Y1, Y2]:
            # Hall / Room Partition (Approx X=X2+2.5m)
            # Wall along Y (Width of unit ~4m)
            # Corridor part wide 1.5m?
            # Place visual partition
            room_start_x = X2 + 2.5 
            m1.append(create_member(floor_1f.id, 'WAL', 'W3-Hall', room_start_x, offset_y + 2.0, 0, 0.1, H_1F, 4.0, z_mode='bottom'))
            # Door in Partition? (No opening needed for visual confirmation of space)
            
            # Bath/Toilet Box (UB) - 1616 size (1.6x1.6)
            # Located near Entrance
            ub_x = X2 + 0.5
            ub_y = offset_y + 2.0 # Middle of unit y width?
            # Creating a box wall
            m1.append(create_member(floor_1f.id, 'WAL', 'W3-UB', ub_x + 0.8, ub_y, 0, 0.1, 2.2, 1.6, z_mode='bottom')) # Front
            m1.append(create_member(floor_1f.id, 'WAL', 'W3-UB', ub_x, ub_y, 0, 1.6, 2.2, 0.1, z_mode='bottom')) # Side

        # Slab S1 (Indoor)
        m1.append(create_member(floor_1f.id, 'SLB', 'S1', (X2+X3)/2, (Y1+Y3)/2, -0.15, X3-X2, 0.15, Y3-Y1, z_mode='bottom'))
        
        # Slab S2 (Corridor)
        m1.append(create_member(floor_1f.id, 'SLB', 'S2', (X1+X2)/2, (Y1+Y4)/2, -0.20, X2-X1, 0.15, Y4-Y1, z_mode='bottom'))

        # Stair (STR)
        m1.append(create_member(floor_1f.id, 'STR', 'L1', (X1+X2)/2, Y4-0.5, 0, 1.5, 0.2, 1.2, z_mode='bottom'))
        m1.append(create_member(floor_1f.id, 'STR', 'Run1', (X1+X2)/2, Y3+0.5, 0.2, 1.5, 1.55, 1.5, z_mode='bottom'))
        m1.append(create_member(floor_1f.id, 'STR', 'L2', (X1+X2)/2, Y3, 1.75, 1.5, 0.2, 1.0, z_mode='bottom'))
        m1.append(create_member(floor_1f.id, 'STR', 'Run2', (X1+X2)/2, Y3-2.0, 1.95, 1.5, 1.55, 1.5, z_mode='bottom'))

        # Retaining Wall RW1
        m1.append(create_member(floor_1f.id, 'RWL', 'RW1', X4+1.0, (Y1+Y3)/2, -0.5, 0.2, 2.0, Y3-Y1+2.0, z_mode='bottom'))

        db.add_all(m1)
        print("Generated 1F (Expanded)")

        # --- 2F: Typical ---
        floor_2f = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=ELEV_2F)
        db.add(floor_2f)
        m2 = []
        H_2F = 3.0
        
        # NOTE: Z must be ABSOLUTE. So add ELEV_2F.
        
        # Columns
        # Bottom at ELEV_2F (3.5).
        for gx in [X2, X3]:
            for gy in [Y1, Y2, Y3]:
                m2.append(create_member(floor_2f.id, 'COL', 'C1', gx, gy, ELEV_2F + 0, 0.6, H_2F, 0.6, z_mode='bottom'))
        
        # Beams (GIR)
        # G1
        for gy in [Y1, Y2, Y3]:
            m2.append(create_member(floor_2f.id, 'GIR', 'G1', (X2+X3)/2, gy, ELEV_2F - 0.6, X3-X2, 0.6, 0.35, z_mode='bottom'))
        # G2
        for gx in [X2, X3]:
            m2.append(create_member(floor_2f.id, 'GIR', 'G2', gx, (Y1+Y3)/2, ELEV_2F - 0.6, 0.35, 0.6, Y3-Y1, z_mode='bottom'))

        # Small Beam B1 (Adjusted for larger Span)
        m2.append(create_member(floor_2f.id, 'BEM', 'B1', (X2+X3)/2, Y1+2.0, ELEV_2F - 0.4, X3-X2, 0.4, 0.25, z_mode='bottom'))

        # Walls 2F
        m2.append(create_member(floor_2f.id, 'WAL', 'W1', X2, (Y1+Y3)/2, ELEV_2F + 0, 0.2, H_2F, Y3-Y1, z_mode='bottom'))
        m2.append(create_member(floor_2f.id, 'WAL', 'W1', X3, (Y1+Y3)/2, ELEV_2F + 0, 0.2, H_2F, Y3-Y1, z_mode='bottom'))
        m2.append(create_member(floor_2f.id, 'WAL', 'W1', (X2+X3)/2, Y1, ELEV_2F + 0, X3-X2, H_2F, 0.2, z_mode='bottom'))
        m2.append(create_member(floor_2f.id, 'WAL', 'W2', (X2+X3)/2, Y2, ELEV_2F + 0, X3-X2, H_2F, 0.18, z_mode='bottom'))
        m2.append(create_member(floor_2f.id, 'WAL', 'W1', (X2+X3)/2, Y3, ELEV_2F + 0, X3-X2, H_2F, 0.2, z_mode='bottom'))
        
        # Interior Walls 2F (Same layout)
        for offset_y in [Y1, Y2]:
            room_start_x = X2 + 2.5 
            m2.append(create_member(floor_2f.id, 'WAL', 'W3-Hall', room_start_x, offset_y + 2.0, ELEV_2F + 0, 0.1, H_2F, 4.0, z_mode='bottom'))
            ub_x = X2 + 0.5
            ub_y = offset_y + 2.0
            m2.append(create_member(floor_2f.id, 'WAL', 'W3-UB', ub_x + 0.8, ub_y, ELEV_2F + 0, 0.1, 2.2, 1.6, z_mode='bottom'))
            m2.append(create_member(floor_2f.id, 'WAL', 'W3-UB', ub_x, ub_y, ELEV_2F + 0, 1.6, 2.2, 0.1, z_mode='bottom'))

        # Slab 2F (S1)
        m2.append(create_member(floor_2f.id, 'SLB', 'S1', (X2+X3)/2, (Y1+Y3)/2, ELEV_2F - 0.15, X3-X2, 0.15, Y3-Y1, z_mode='bottom'))
        
        # Balcony S3
        m2.append(create_member(floor_2f.id, 'SLB', 'S3', (X3+X4)/2, (Y1+Y3)/2, ELEV_2F - 0.25, X4-X3, 0.15, Y3-Y1, z_mode='bottom'))

        # Canopy
        m2.append(create_member(floor_2f.id, 'OTH', 'Canopy', X1+1.0, (Y1+Y2)/2, ELEV_2F + 0, 1.5, 0.1, 2.0, z_mode='bottom'))

        db.add_all(m2)
        print("Generated 2F (Expanded)")

        # --- PH: Penthouse / Roof ---
        floor_ph = Floor(id=uuid4(), project_id=project.id, name="PH/RF", elevation=ELEV_RF)
        db.add(floor_ph)
        mph = []
        
        # Roof Beams
        for gy in [Y1, Y2, Y3]:
            mph.append(create_member(floor_ph.id, 'GIR', 'RG1', (X2+X3)/2, gy, ELEV_RF - 0.6, X3-X2, 0.6, 0.35, z_mode='bottom'))
        for gx in [X2, X3]:
            mph.append(create_member(floor_ph.id, 'GIR', 'RG2', gx, (Y1+Y3)/2, ELEV_RF - 0.6, 0.35, 0.6, Y3-Y1, z_mode='bottom'))
        
        # Roof Slab
        mph.append(create_member(floor_ph.id, 'SLB', 'S-RF', (X2+X3)/2, (Y1+Y3)/2, ELEV_RF - 0.15, X3-X2, 0.15, Y3-Y1, z_mode='bottom'))

        # Parapet
        mph.append(create_member(floor_ph.id, 'PAR', 'P1', X2, (Y1+Y3)/2, ELEV_RF + 0, 0.18, 0.6, Y3-Y1, z_mode='bottom'))
        mph.append(create_member(floor_ph.id, 'PAR', 'P1', X3, (Y1+Y3)/2, ELEV_RF + 0, 0.18, 0.6, Y3-Y1, z_mode='bottom'))
        mph.append(create_member(floor_ph.id, 'PAR', 'P1', (X2+X3)/2, Y1, ELEV_RF + 0, X3-X2, 0.6, 0.18, z_mode='bottom'))
        mph.append(create_member(floor_ph.id, 'PAR', 'P1', (X2+X3)/2, Y3, ELEV_RF + 0, X3-X2, 0.6, 0.18, z_mode='bottom'))
        
        # Coping
        mph.append(create_member(floor_ph.id, 'OTH', 'Coping', X2, (Y1+Y3)/2, ELEV_RF + 0.6, 0.25, 0.05, Y3-Y1, z_mode='bottom')) 
        
        # Penthouse
        PH_H = 2.5
        mph.append(create_member(floor_ph.id, 'COL', 'C_PH', X2, Y3, ELEV_PH + 0, 0.4, PH_H, 0.4, z_mode='bottom'))
        mph.append(create_member(floor_ph.id, 'COL', 'C_PH', X3, Y3, ELEV_PH + 0, 0.4, PH_H, 0.4, z_mode='bottom'))
        mph.append(create_member(floor_ph.id, 'COL', 'C_PH', X2, Y3-2.0, ELEV_PH + 0, 0.4, PH_H, 0.4, z_mode='bottom'))
        mph.append(create_member(floor_ph.id, 'COL', 'C_PH', X3, Y3-2.0, ELEV_PH + 0, 0.4, PH_H, 0.4, z_mode='bottom'))
        
        mph.append(create_member(floor_ph.id, 'WAL', 'W_PH', (X2+X3)/2, Y3, ELEV_PH + 0, X3-X2, PH_H, 0.15, z_mode='bottom'))
        mph.append(create_member(floor_ph.id, 'SLB', 'S_PH_RF', (X2+X3)/2, Y3-1.0, ELEV_PH + PH_H, X3-X2, 0.15, 2.0, z_mode='bottom'))

        db.add_all(mph)
        print("Generated PH")

        await db.commit()
        print("Done! Real Mansion Seeded.")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
