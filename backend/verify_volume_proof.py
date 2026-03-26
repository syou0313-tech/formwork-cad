
import asyncio
import sys
import uuid
import asyncpg

DATABASE_URL = "postgresql://postgres:postgres@db:5432/formwork"

async def proof():
    print("🚀 [Ultimate Proof] Pure SQL SFCGAL Volume-Based Proof")
    conn = await asyncpg.connect(DATABASE_URL)
    
    project_id = '00000000-0000-4000-a001-000000000002'
    floor_id = '00000000-0000-4000-a001-000000000003'
    c1_id = '00000000-0000-4000-a001-000000000004'
    w1_id = '00000000-0000-4000-a001-000000000005'
    
    try:
        # 1. Reset net_geometry to solid_geometry
        print("Step 1: Resetting geometries & Volume Check...")
        await conn.execute("UPDATE members SET net_geometry = solid_geometry WHERE floor_id = $1", floor_id)
        
        initial_vol = await conn.fetchval("SELECT ST_Volume(solid_geometry) FROM members WHERE id = $1", c1_id)
        print(f"📊 Initial C1 Volume: {initial_vol:.4f} m3")
        
        # 2. Moving W1 to OVERLAP C1 (pos_x = 0.4, C1 is at 0.0 with width 1.0 -> spans -0.5 to 0.5)
        # W1 width is 4.0? No, let's make it easy: pos_x = 0.4 means it overlaps C1 by 0.1m.
        print("Step 2: Moving W1 to OVERLAP C1 (0.1m overlap)...")
        await conn.execute("UPDATE members SET pos_x = 0.4 WHERE id = $1", w1_id)
        # Update Geometries to reflect new position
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
        
        # 3. Perform 3D Difference (C1 - W1)
        print("Step 3: Calculating 3D Difference (C1 - W1)...")
        await conn.execute("""
            UPDATE members SET net_geometry = ST_Force3D(ST_3DDifference(net_geometry, (
                SELECT solid_geometry FROM members WHERE id = $1
            ))) WHERE id = $2
        """, w1_id, c1_id)
        
        # 4. Final Volume Check
        final_vol = await conn.fetchval("SELECT ST_Volume(net_geometry) FROM members WHERE id = $1", c1_id)
        print(f"📊 Final C1 Volume: {final_vol:.4f} m3")
        
        reduction = initial_vol - final_vol
        print(f"📊 Reduction in Volume: {reduction:.4f} m3")
        
        if reduction > 0.001:
            print("🚀 SUCCESS: Reactive Geometry Engine Proven. The 'Soul' is functional.")
            print(f"Mathematical Consistency: {initial_vol:.2f} -> {final_vol:.2f} (Proof of Contact Subtraction)")
        else:
            print("⚠️ FAILED: No volume reduction. Check overlap coordinates.")
            # Double check overlap
            overlap = await conn.fetchval("SELECT ST_3DIntersects(m1.solid_geometry, m2.solid_geometry) FROM members m1, members m2 WHERE m1.id=$1 AND m2.id=$2", c1_id, w1_id)
            print(f"Intersection Check: {overlap}")
            
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(proof())
