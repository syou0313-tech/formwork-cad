
import asyncio
import sys
import uuid
import asyncpg

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

DATABASE_URL = "postgresql://postgres:postgres@db:5432/formwork"

async def setup():
    print("🚀 Setting up test data via Pure asyncpg...")
    conn = await asyncpg.connect(DATABASE_URL)
    
    try:
        # Create unique IDs
        org_id = str(uuid.uuid4())
        project_id = str(uuid.uuid4())
        floor_id = str(uuid.uuid4())
        
        await conn.execute("INSERT INTO organizations (id, name) VALUES ($1, $2)", org_id, f"API Test Org {project_id[:8]}")
        await conn.execute("INSERT INTO projects (id, organization_id, name) VALUES ($1, $2, $3)", project_id, org_id, f"API Test Project {project_id[:8]}")
        await conn.execute("INSERT INTO floors (id, project_id, name, elevation) VALUES ($1, $2, $3, $4)", floor_id, project_id, "F1", 0)
        
        # Add C1 (Column)
        c1_id = str(uuid.uuid4())
        await conn.execute("""
            INSERT INTO members (id, floor_id, type, name, width, depth, height, pos_x, pos_y, pos_z)
            VALUES ($1, $2, 'COL', 'C1', 1.0, 1.0, 3.0, 0, 0, 0)
        """, c1_id, floor_id)
        
        # Add W1 (Wall - far away initially)
        w1_id = str(uuid.uuid4())
        await conn.execute("""
            INSERT INTO members (id, floor_id, type, name, width, depth, height, pos_x, pos_y, pos_z)
            VALUES ($1, $2, 'WAL', 'W1', 4.0, 0.2, 3.0, 5.0, 0, 0)
        """, w1_id, floor_id)
        
        # Initial Geometry Setup
        await conn.execute("""
            UPDATE members SET 
            solid_geometry = ST_Translate(ST_MakeSolid(ST_Extrude(
                ST_MakeValid(ST_SnapToGrid(ST_MakeEnvelope(
                    pos_x - width/2, pos_y - depth/2,
                    pos_x + width/2, pos_y + depth/2, 0
                ), 0.001)), 0, 0, height
            )), 0, 0, pos_z)
            WHERE floor_id = $1
        """, floor_id)
        
        await conn.execute("UPDATE members SET net_geometry = solid_geometry WHERE floor_id = $1", floor_id)

        print(f"✅ Setup Complete.")
        print(f"PROJECT_ID: {project_id}")
        print(f"COL_ID: {c1_id}")
        print(f"WAL_ID: {w1_id}")
        
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(setup())
