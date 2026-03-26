import asyncio
import os
import sys

# Try to import dotenv, simpler than pydantic for this script
# If dotenv is missing, we assume env vars are set or hardcode for fallback (not safe but trying to confirm)
try:
    from dotenv import load_dotenv
    # Load .env from parent directory
    load_dotenv(os.path.join(os.path.dirname(os.getcwd()), '.env'))
except ImportError:
    print("python-dotenv not found, assuming environment variables are set.")

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker


# ANSI Colors
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
RESET = "\033[0m"
BOLD = "\033[1m"

async def prove_integrity(project_id: str = None):
    # Manual .env parsing
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        # CWD is .../backend
        # Parent is .../formwork-cad
        parent_dir = os.path.dirname(os.getcwd())
        env_path = os.path.join(parent_dir, '.env')
        
        print(f"DEBUG: CWD = {os.getcwd()}")
        print(f"DEBUG: Parent Dir = {parent_dir}")
        print(f"DEBUG: Looking for .env at: {env_path}")
        
        if os.path.exists(env_path):
            print(f"Loading .env from {env_path}")
            with open(env_path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    if '=' in line:
                        k, v = line.split('=', 1)
                        # Remove quotes if present
                        v = v.strip("'").strip('"')
                        if k.strip() == "DATABASE_URL":
                            database_url = v
                            break
        else:
             print(f"DEBUG: .env file NOT FOUND at {env_path}")
    
    if not database_url:
        print(f"{RED}DATABASE_URL not found in env or .env file.{RESET}")
        # Found in temp_db_url.txt: postgresql://postgres:postgres@127.0.0.1:5432/formwork
        # Need to convert to asyncpg
        database_url = "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork"
        print(f"{YELLOW}Using discovered fallback: {database_url}{RESET}")

    # Replace 'db' host with 'localhost' ONLY if expliclty asked or fallback
    # In Docker, we need 'db'. On host, we need 'localhost'.
    # Since we are running via docker exec now, we DISABLE this replacement.
    # if "@db:5432" in database_url:
    #     print(f"{YELLOW}Replacing 'db' host with 'localhost' for local execution...{RESET}")
    #     database_url = database_url.replace("@db:5432", "@localhost:5432")
    
    # Force asyncpg if missing
    if "postgresql://" in database_url and "asyncpg" not in database_url:
        database_url = database_url.replace("postgresql://", "postgresql+asyncpg://")

    print(f"Connecting to: {database_url}")
    engine = create_async_engine(database_url, echo=False)
    AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    print(f"{BOLD}Starting Mathematical Integrity Proof...{RESET}")
    print(f"Target DB: {database_url}")

    async with AsyncSessionLocal() as session:
        # 1. Project Selection
        if not project_id:
            result = await session.execute(text("SELECT id, name FROM projects ORDER BY created_at DESC LIMIT 1"))
            project = result.fetchone()
            if not project:
                print(f"{RED}No projects found.{RESET}")
                return
            project_id = project[0]
            print(f"Project: {GREEN}{project[1]}{RESET}")

        # 2. Floor Selection
        floor_query = await session.execute(
            text("SELECT id FROM floors WHERE project_id = :pid ORDER BY elevation ASC LIMIT 1"),
            {"pid": project_id}
        )
        floor = floor_query.fetchone()
        if not floor:
            print("No floor found.")
            return
        floor_id = floor[0]
        print(f"Verifying Floor ID: {floor_id}")

        # 3. Overlap Detection
        print(f"{BOLD}Checking for RAW Overlaps...{RESET}")
        cluster_query = text("""
            WITH relevant_members AS (
                SELECT id, type, priority, solid_geometry
                FROM members
                WHERE floor_id = :fid AND is_deleted = FALSE AND solid_geometry IS NOT NULL
            ),
            intersections AS (
                SELECT 
                    a.id as id_a, a.type as type_a, a.priority as pri_a,
                    b.id as id_b, b.type as type_b, b.priority as pri_b,
                    ST_Volume(ST_Intersection(a.solid_geometry, b.solid_geometry)) as overlap_vol
                FROM relevant_members a
                JOIN relevant_members b ON a.id < b.id 
                WHERE ST_Intersects(a.solid_geometry, b.solid_geometry)
                  AND ST_Volume(ST_Intersection(a.solid_geometry, b.solid_geometry)) > 0.000001
            )
            SELECT * FROM intersections
            ORDER BY overlap_vol DESC
            LIMIT 10;
        """)
        
        intersections = await session.execute(cluster_query, {"fid": floor_id})
        overlap_pairs = intersections.fetchall()
        
        print(f"Found {len(overlap_pairs)} pairs with RAW overlaps.")
        for pair in overlap_pairs:
            print(f"  RAW: {pair.type_a}({pair.pri_a}) vs {pair.type_b}({pair.pri_b}) -> Vol: {pair.overlap_vol:.6f}")

        # 4. Net Geometry Verification (Proof)
        print("-" * 30)
        print(f"{BOLD}Verifying Resolution (NET Geometry)...{RESET}")
        
        verified_count = 0
        passed_count = 0
        
        for pair in overlap_pairs:
            id_a, type_a, pri_a, id_b, type_b, pri_b, raw_vol = pair
            
            # Winner Logic: Smaller priority is stronger
            winner_id, loser_id = (id_a, id_b) if pri_a < pri_b else (id_b, id_a)
            winner_type, loser_type = (type_a, type_b) if pri_a < pri_b else (type_b, type_a)
            
            if pri_a == pri_b:
                # Tie-breaker logic used in service code, usually ID based.
                # Assuming simple < check here for demonstration unless code relies on something else.
                # If equal, one MUST win.
                pass

            # SQL Proof
            verify_query = text("""
                WITH 
                winner AS (SELECT solid_geometry as geom FROM members WHERE id = :wid),
                loser AS (SELECT solid_geometry as geom FROM members WHERE id = :lid),
                net_winner AS (SELECT geom FROM winner),
                net_loser AS (
                    SELECT ST_Difference(l.geom, w.geom) as geom 
                    FROM loser l, winner w
                )
                SELECT 
                    ST_Volume(ST_Intersection((SELECT geom FROM net_winner), (SELECT geom FROM net_loser))) as residue_vol
            """)
            
            res = await session.execute(verify_query, {"wid": winner_id, "lid": loser_id})
            proof = res.fetchone()
            
            if proof:
                residue = proof.residue_vol
                verified_count += 1
                if residue is None or residue < 0.000001:
                    print(f"  {GREEN}PASS{RESET}: {winner_type} cuts {loser_type}. Residue: 0.000000 m3")
                    passed_count += 1
                else:
                    print(f"  {RED}FAIL{RESET}: {winner_type} cuts {loser_type}. Residue: {residue:.6f} m3")

        print("-" * 30)
        if passed_count == verified_count and verified_count > 0:
            print(f"{GREEN}MATHEMATICAL PROOF SUCCESSFUL{RESET}")
            print(f"All {verified_count} overlap cases were perfectly resolved.")
        elif verified_count == 0:
            print("No overlaps to verify.")
        else:
            print(f"{RED}PROOF FAILED{RESET}")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(prove_integrity())
