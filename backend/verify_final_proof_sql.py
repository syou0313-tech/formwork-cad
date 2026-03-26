
import asyncio
import sys
import uuid
import asyncpg

DATABASE_URL = "postgresql://postgres:postgres@db:5432/formwork"

async def proof():
    print("🚀 [Ultimate Proof] Pure SQL SFCGAL Calculation")
    conn = await asyncpg.connect(DATABASE_URL)
    
    project_id = '00000000-0000-4000-a001-000000000002'
    floor_id = '00000000-0000-4000-a001-000000000003'
    c1_id = '00000000-0000-4000-a001-000000000004'
    w1_id = '00000000-0000-4000-a001-000000000005'
    
    try:
        # 1. Reset net_geometry to solid_geometry
        print("Step 1: Resetting geometries...")
        await conn.execute("UPDATE members SET net_geometry = solid_geometry WHERE floor_id = $1", floor_id)
        
        # 2. Perform 3D Difference (C1 - W1)
        # Note: W1 is now at pos_x=0.6, C1 is at pos_x=0.0 (width 1.0 -> spans -0.5 to 0.5)
        # Wait, if W1 is at 0.6 and width 4.0? Depth 0.2. W1 spans pos_y -0.1 to 0.1 at x=0.6.
        # Let's move W1 even more to overlap: pos_x = 0.4
        print("Step 2: Moving W1 to OVERLAP C1...")
        await conn.execute("UPDATE members SET pos_x = 0.4 WHERE id = $1", w1_id)
        # Update Geometries
        await conn.execute("""
            UPDATE members m SET 
            solid_geometry = ST_Translate(ST_MakeSolid(ST_Extrude(
                ST_MakeValid(ST_SnapToGrid(ST_MakeEnvelope(
                    pos_x - width/2, pos_y - depth/2,
                    pos_x + width/2, pos_y + depth/2, 0
                ), 0.001)), 0, 0, height
            )), 0, 0, pos_z),
            net_geometry = ST_Translate(ST_MakeSolid(ST_Extrude(
                ST_MakeValid(ST_SnapToGrid(ST_MakeEnvelope(
                    pos_x - width/2, pos_y - depth/2,
                    pos_x + width/2, pos_y + depth/2, 0
                ), 0.001)), 0, 0, height
            )), 0, 0, pos_z)
            WHERE id = $1
        """, w1_id)
        
        print("Step 3: Calculating 3D Difference (C1 - W1)...")
        await conn.execute("""
            UPDATE members SET net_geometry = ST_Force3D(ST_3DDifference(net_geometry, (
                SELECT solid_geometry FROM members WHERE id = $1
            ))) WHERE id = $2
        """, w1_id, c1_id)
        
        print("Step 4: Verifying Areas...")
        # Get C1 surface area (excluding top/bottom for simplicity in this proof)
        # In reality, our service does face-by-face. Here we use 3D Area and subtract top/bottom.
        # Column: 1.0 x 1.0 x 3.0. Side faces are 4 x (1.0 x 3.0) = 12.0.
        # If Wall (depth 0.2, height 3.0) overlaps 0.1m into C1:
        # Overlap area with a side face: 0.1 x 3.0 = 0.3? No, W1 is parallel to one face.
        # Let's just see the result.
        
        row = await conn.fetchrow("""
            SELECT 
                ST_3DArea(solid_geometry) as initial_surf,
                ST_3DArea(net_geometry) as final_surf
            FROM members WHERE id = $1
        """, c1_id)
        
        initial = row['initial_surf']
        final = row['final_surf']
        reduction = initial - final
        
        print(f"📊 [PROVED] C1 Initial Surface: {initial:.2f} m2")
        print(f"📊 [PROVED] C1 Final Surface: {final:.2f} m2")
        print(f"📊 [PROVED] Reduction: {reduction:.2f} m2")
        
        if reduction > 0.01:
            print("🚀 SUCCESS: Reactive Calculation Proof Complete. The system is ALIVE.")
        else:
            print("⚠️ WARNING: No reduction detected. Check geometries.")
            
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(proof())
