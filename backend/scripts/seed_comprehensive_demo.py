
import asyncio
import sys
import os
from sqlalchemy import select, delete
from uuid import uuid4

# パス解決
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Project, Floor, Member, Organization, User

PROJECT_NAME = "1K Mansion Demo (RC 10F)"

# Specs
FLOOR_COUNT = 10
HEIGHT_1F = 3.5
HEIGHT_TYP = 3.0

# Grid (Y-axis)
Y1 = 0.0
Y2 = 3.5
Y3 = 7.0
Y4 = 10.0 # Stair/EV

# Grid (X-axis)
X1 = 0.0 # Corridor Edge
X2 = 2.0 # Entrance / PS
X3 = 8.0 # Balcony Sash
X4 = 9.5 # Balcony Edge

async def main():
    print("=== Antigravity: Seeding 1K Mansion Demo Data ===")
    
    async with get_db_session() as db:
        # 1. Cleanup old project
        result = await db.execute(select(Project).where(Project.name == PROJECT_NAME))
        existing_project = result.scalar_one_or_none()
        if existing_project:
            print(f"Deleting existing project: {PROJECT_NAME}")
            await db.delete(existing_project)
            await db.commit()

        # 2. Get/Create Admin User & Organization
        # (Assuming they exist from previous seeds, otherwise creating dummy)
        result = await db.execute(select(User).where(User.email == "test@example.com"))
        user = result.scalar_one_or_none()
        if not user:
            print("test@example.com not found, please run basic seed first.")
            return
        
        org_id = user.organization_id

        # 3. Create Project
        project = Project(
            id=uuid4(),
            name=PROJECT_NAME,
            description="RC 10-story 1K Apartment Complex Demo",
            organization_id=org_id,
            created_by=user.id
        )
        db.add(project)
        await db.commit()
        print(f"Created Project: {project.id}")

        # 4. Generate Floors & Members
        current_elevation = 0.0
        
        for f_idx in range(1, FLOOR_COUNT + 1):
            floor_name = f"{f_idx}F"
            floor_height = HEIGHT_1F if f_idx == 1 else HEIGHT_TYP
            
            floor = Floor(
                id=uuid4(),
                project_id=project.id,
                name=floor_name,
                elevation=current_elevation
            )
            db.add(floor)
            # Commit to get ID? No, uuid is pre-generated.
            
            members = []
            
            # Helper for adding members
            def add_member(m_type, name, x, y, z, w, h, d, **kwargs):
                members.append(Member(
                    id=uuid4(),
                    floor_id=floor.id,
                    type=m_type,
                    name=name,
                    pos_x=x, pos_y=y, pos_z=z,
                    width=w, height=h, depth=d,
                    **kwargs
                ))

            # --- Structural Elements ---
            
            # Columns (C1: Main, C2: Stair)
            # C1 at intersections: (X2, Y1), (X2, Y2), (X2, Y3), (X3, Y1), (X3, Y2), (X3, Y3)
            # Size: 600x600 -> 0.6
            C_SIZE = 0.6
            for gx in [X2, X3]:
                for gy in [Y1, Y2, Y3]:
                    add_member('COL', 'C1', gx, gy, 0, C_SIZE, floor_height, C_SIZE)
            
            # Stair Columns (C2) at Y4 line
            # (X2, Y4), (X3, Y4)
            add_member('COL', 'C2', X2, Y4, 0, 0.5, floor_height, 0.5)
            # add_member('COL', 'C2', X3, Y4, 0, 0.5, floor_height, 0.5) # Maybe wait, X3-Y4 is far? Let's say stair extends.
            add_member('COL', 'C2', X3, Y4, 0, 0.5, floor_height, 0.5)

            # Beams (G1: X-dir, G2: Y-dir)
            # G1 between X2-X3 on Y1, Y2, Y3
            beam_h = 0.7
            beam_w = 0.4
            
            # G1 (X-Direction)
            g1_len = X3 - X2
            g1_cx = (X2 + X3) / 2
            for gy in [Y1, Y2, Y3, Y4]:
                name = 'G1' if gy != Y4 else 'FG1' # Y4 is stair frame
                add_member('GIR', name, g1_cx, gy, floor_height - beam_h/2, g1_len, beam_h, beam_w)

            # G2 (Y-Direction)
            # Between Y1-Y2, Y2-Y3, Y3-Y4 on X2, X3
            g2_len_unit = Y2 - Y1
            g2_len_stair = Y4 - Y3
            
            # Y1-Y2
            add_member('GIR', 'G2', X2, (Y1+Y2)/2, floor_height - 0.65/2, 0.35, 0.65, g2_len_unit)
            add_member('GIR', 'G2', X3, (Y1+Y2)/2, floor_height - 0.65/2, 0.35, 0.65, g2_len_unit)
            
            # Y2-Y3
            add_member('GIR', 'G2', X2, (Y2+Y3)/2, floor_height - 0.65/2, 0.35, 0.65, g2_len_unit)
            add_member('GIR', 'G2', X3, (Y2+Y3)/2, floor_height - 0.65/2, 0.35, 0.65, g2_len_unit)

            # Y3-Y4 (Stair/EV Connection)
            add_member('GIR', 'RG1', X2, (Y3+Y4)/2, floor_height - 0.65/2, 0.35, 0.65, g2_len_stair)
            add_member('GIR', 'RG1', X3, (Y3+Y4)/2, floor_height - 0.65/2, 0.35, 0.65, g2_len_stair)

            # Walls (W1: Exterior, W2: Party)
            # W1: along Y1 (X2-X3), Y3 (X2-X3 if end unit), X2 (Y1-Y4), X3 (Y1-Y3)
            # Let's simple it:
            # W1 (Exterior Y-Face) South
            add_member('WAL', 'W1', (X2+X3)/2, Y1, floor_height/2, g1_len, floor_height, 0.18)
            # W1 (Exterior Y-Face) North (Y3) - Boundary for EV
            add_member('WAL', 'W1', (X2+X3)/2, Y3, floor_height/2, g1_len, floor_height, 0.18)
            
            # W2 (Party Wall) at Y2
            add_member('WAL', 'W2', (X2+X3)/2, Y2, floor_height/2, g1_len, floor_height, 0.18)

            # W1 (Exterior X-Face) West (X2 side - Corridor)
            add_member('WAL', 'W1', X2, (Y1+Y4)/2, floor_height/2, 0.18, floor_height, Y4-Y1)
            
            # W1 (Exterior X-Face) East (X3 side - Balcony)
            # Only up to Y3
            add_member('WAL', 'W1', X3, (Y1+Y3)/2, floor_height/2, 0.18, floor_height, Y3-Y1)
            
            # Stair Walls (X3 side, Y3-Y4)
            add_member('WAL', 'W3', X3, (Y3+Y4)/2, floor_height/2, 0.2, floor_height, Y4-Y3)
            # End Wall (Y4)
            add_member('WAL', 'W3', (X2+X3)/2, Y4, floor_height/2, g1_len, floor_height, 0.2)


            # Slabs
            # Unit 1 (South): X2-X3, Y1-Y2
            add_member('SLB', 'S1', (X2+X3)/2, (Y1+Y2)/2, 0, g1_len, 0.15, g2_len_unit)
            # Unit 2 (North): X2-X3, Y2-Y3
            add_member('SLB', 'S1', (X2+X3)/2, (Y2+Y3)/2, 0, g1_len, 0.15, g2_len_unit)
            
            # Corridor (X1-X2)
            add_member('SLB', 'S2', (X1+X2)/2, (Y1+Y4)/2, 0, X2-X1, 0.15, Y4-Y1)
            
            # Balcony (X3-X4)
            add_member('SLB', 'S3', (X3+X4)/2, (Y1+Y3)/2, -0.05, X4-X3, 0.15, Y3-Y1) # Slightly lower

            # Stair / EV Hall (Y3-Y4)
            add_member('SLB', 'S1', (X2+X3)/2, (Y3+Y4)/2, 0, g1_len, 0.15, Y4-Y3)

            # Stairs (Simplified representation)
            if f_idx < FLOOR_COUNT:
                # Up stair
                add_member('STR', 'Stair', (X2+X3)/2, (Y3+Y4)/2, floor_height/2, 2.0, floor_height, 3.0)

            # Add all members to session
            db.add_all(members)
            
            current_elevation += floor_height
            print(f"Generated Floor: {floor_name} (+{current_elevation}m) - {len(members)} members")

        await db.commit()
        print("Done!")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
