import sys
import os
import psycopg2

# ANSI colors for output
GREEN = "\033[92m"
RED = "\033[91m"
RESET = "\033[0m"
BOLD = "\033[1m"
YELLOW = "\033[93m"

DB_HOST = "formwork-db"
DB_NAME = "formwork"
DB_USER = "postgres" 
DB_PASS = "postgres" 

def get_connection():
    try:
        return psycopg2.connect(
            host=DB_HOST,
            database=DB_NAME,
            user=DB_USER,
            password=DB_PASS
        )
    except Exception:
        return psycopg2.connect(
            host=DB_HOST,
            database=DB_NAME,
            user="user",
            password="password"
        )

def run_proof():
    print(f"{BOLD}=== Mathematical Integrity Proof: Synthetic Conflict Test (Raw SQL) ==={RESET}")
    print("Connecting to PostGIS via psycopg2...")
    
    conn = None
    try:
        conn = get_connection()
        conn.autocommit = True
        cur = conn.cursor()
        
        cur.execute("SELECT PostGIS_Version();")
        ver = cur.fetchone()[0]
        print(f"Connected to: {ver}")
        
        # Enable SFCGAL for ST_Volume
        try:
            cur.execute("CREATE EXTENSION IF NOT EXISTS postgis_sfcgal;")
            print("SFCGAL extension enabled (or already active).")
        except Exception as e:
            print(f"{YELLOW}Warning: Could not enable SFCGAL: {e}{RESET}")

        # 1. Setup Test Data
        print("\n1. Defining Geometries...")
        
        # Use simpler query first to test ST_Volume
        try:
            cur.execute("SELECT ST_Volume(ST_MakeSolid(ST_MakeBox3D(ST_Point(0,0,0), ST_Point(1,1,1))))")
            v = cur.fetchone()[0]
            print(f"ST_Volume test: {v}")
        except Exception as e:
            print(f"{RED}ST_Volume check failed: {e}{RESET}")
            return
        
        shapes_sql = """
        WITH test_shapes AS (
             SELECT 
                1 as id, 'COLUMN' as type, 10 as priority,
                ST_Translate(ST_Scale(ST_MakeSolid(ST_MakeBox3D(ST_Point(0,0,0), ST_Point(1,1,1))), 1, 1, 3), 0, 0, 0) as geom
             UNION ALL
             SELECT 
                2 as id, 'BEAM' as type, 30 as priority,
                ST_Translate(ST_Scale(ST_MakeSolid(ST_MakeBox3D(ST_Point(0,0,0), ST_Point(1,1,1))), 1.5, 1, 0.5), 0.5, 0, 2) as geom
        )
        SELECT id, type, priority, ST_AsText(geom), ST_Volume(geom) FROM test_shapes
        """
        cur.execute(shapes_sql)
        rows = cur.fetchall()
        
        col_geom = None
        beam_geom = None
        
        for row in rows:
            rtype = row[1]
            rpriority = row[2]
            rwkt = row[3]
            rvol = row[4]
            print(f"   [{rtype}] Priority: {rpriority}, Volume: {rvol:.4f} m3")
            if rtype == 'COLUMN': col_geom = rwkt
            if rtype == 'BEAM': beam_geom = rwkt

        # Helper for escaping
        def esc(val):
            return val.replace("'", "''")

        # 2. Raw Overlap
        print("\n2. Measuring Raw Overlap (Expected Collision)...")
        col_wkt = esc(col_geom)
        beam_wkt = esc(beam_geom)
        
        # 2. Raw Overlap (3D Volume)
        print("\n2. Measuring Raw Overlap (Expected Collision)...")
        col_wkt = esc(col_geom)
        beam_wkt = esc(beam_geom)
        
        # Explicit casting to geometry for SFCGAL functions
        # Use ST_Dump to handle potential GeometryCollections from Intersection
        overlap_sql = f"""
            SELECT SUM(ST_Volume(geom))
            FROM ST_Dump(ST_3DIntersection('{col_wkt}'::geometry, '{beam_wkt}'::geometry))
        """
        cur.execute(overlap_sql)
        raw_overlap = cur.fetchone()[0]
        if raw_overlap is None: raw_overlap = 0.0
        
        print(f"   {BOLD}Raw Overlap Volume: {raw_overlap:.6f} m3{RESET}")
        
        expected_overlap = 0.5 * 1.0 * 0.5 
        print(f"   (Theoretical Expected: {expected_overlap:.6f} m3) (0.25)")
        
        if raw_overlap < 0.000001:
            print(f"   {RED}ERROR: No overlap detected!{RESET}")
            return

        # 3. Resolution
        print("\n3. Executing Resolution (High Priority cuts Low Priority)...")
        print(f"   Logic: NetBeam = ST_3DDifference(Beam, Column)")
        
        resolve_sql = f"SELECT ST_AsText(ST_3DDifference('{beam_wkt}'::geometry, '{col_wkt}'::geometry))"
        cur.execute(resolve_sql)
        net_beam_wkt = cur.fetchone()[0]
        
        print(f"   Net Beam WKT generated.")
        
        # Calculate Volume of Net Beam
        # Net Beam (Difference output) might be collection too
        net_beam_wkt_esc = esc(net_beam_wkt)
        vol_sql = f"SELECT SUM(ST_Volume(geom)) FROM ST_Dump('{net_beam_wkt_esc}'::geometry)"
        cur.execute(vol_sql)
        net_beam_vol = cur.fetchone()[0]
        if net_beam_vol is None: net_beam_vol = 0.0
        
        print(f"   Original Beam Volume: 0.7500 m3")
        print(f"   Net Beam Volume     : {net_beam_vol:.6f} m3")
        print(f"   Volume Reduction    : {0.75 - net_beam_vol:.6f} m3")

        # 4. Verify
        print("\n4. Verifying Post-Resolution Integrity (The Proof)...")
        
        # Residue = Volume(Intersection(Column, NetBeam))
        # Use ST_Dump to handle Collections safely equivalent to backend logic
        verify_sql = f"""
        SELECT SUM(ST_Volume(geom))
        FROM ST_Dump(ST_3DIntersection(
            '{col_wkt}'::geometry, 
            ST_GeomFromText('{net_beam_wkt_esc}')
        ))
        """
        cur.execute(verify_sql)
        residue = cur.fetchone()[0]
        if residue is None: residue = 0.0
        
        print(f"   {BOLD}Residue (Remaining Overlap): {residue:.10f} m3{RESET}")
        
        if residue < 0.00000001:
            print(f"\n{GREEN}   [VERDICT] PASS: No physical overlap remains.{RESET}")
            print(f"{GREEN}   System logic is MATHEMATICALLY SOUND.{RESET}")
        else:
            print(f"\n{RED}   [VERDICT] FAIL: Overlap still exists!{RESET}")

    except Exception as e:
        print(f"\n{RED}Execution Error: {e}{RESET}")
    finally:
        if conn: conn.close()
        print("\n=== End of Proof ===")

if __name__ == "__main__":
    run_proof()
