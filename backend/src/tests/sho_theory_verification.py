
import asyncio
import uuid
import logging
from sqlalchemy import text
from src.db.session import async_session_maker
from src.db.models import Project, Floor, Member, Opening, Grid, Organization, User
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.db.queries import spatial_queries as sq

# Setup Logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ShoVerifier")

async def reset_db(db):
    logger.info("Cleaning up DB...")
    await db.execute(text("TRUNCATE TABLE members, openings, grids, floors, projects, users, organizations CASCADE"))
    await db.commit()

async def run_test():
    async with async_session_maker() as db:
        await reset_db(db)
        
        # Setup Context
        org = Organization(name="Sho Test Org", slug="sho-test")
        user = User(organization=org, email="test@sho.com", hashed_password="pw", role="admin")
        db.add_all([org, user])
        await db.commit()
        await db.refresh(user)

        uid = user.id # Explicit ID
        project = Project(organization=org, created_by=uid, name="Sho Theory Verification")
        floor = Floor(project=project, name="1F", elevation=0.0)
        
        db.add_all([project, floor])
        await db.commit()
        await db.refresh(floor)
        
        fid = floor.id
        pid = project.id

        logger.info("=== TEST CASE 1: Column & Beam Intersection (Deduction) ===")
        # Col: 0.8x0.8 at (0,0), Height 4.0
        c1 = Member(
            floor_id=fid, type="COL", name="C1",
            width=0.8, depth=0.8, height=4.0,
            pos_x=0.0, pos_y=0.0, pos_z=0.0,
            is_confirmed=True
        )
        
        # G1: Width 4.0 (Length along X), Depth 0.4 (Thickness Y), Height 0.6.
        # Center (2.0, 0.0). Z=3.0.
        # Intersects C1 (0,0).
        b1 = Member(
            floor_id=fid, type="GIR", name="G1",
            width=4.0, depth=0.4, height=0.6,
            pos_x=2.0, pos_y=0.0, pos_z=3.0,
            is_confirmed=True
        )
        
        db.add_all([c1, b1])
        await db.commit()
        
        # Gen Solids
        await db.execute(sq.GENERATE_POLYGONS, {"project_id": str(pid)})
        await db.execute(sq.GENERATE_SOLIDS, {"project_id": str(pid)})
        await db.commit()
        
        # Verify Solids
        wkt_c1 = (await db.execute(text("SELECT ST_AsText(solid_geometry) FROM members WHERE id=:id"), {"id": str(c1.id)})).scalar()
        wkt_g1 = (await db.execute(text("SELECT ST_AsText(solid_geometry) FROM members WHERE id=:id"), {"id": str(b1.id)})).scalar()
        logger.info(f"C1 Solid: {wkt_c1[:50]}...")
        logger.info(f"G1 Solid: {wkt_g1[:50]}...")
        
        logger.info("Running Pipeline for Case 1...")
        await SpatialCalculationServiceV2.run_optimized_pipeline(db, pid, force_recalc=True)
        await db.refresh(c1)
        await db.refresh(b1)
        
        # Debugging Net Geometry
        vol_c1 = (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"), {"id": str(c1.id)})).scalar()
        vol_g1 = (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"), {"id": str(b1.id)})).scalar()
        
        logger.info(f"C1 Net Volume: {vol_c1} (Original: {0.8*0.8*4})")
        logger.info(f"G1 Net Volume: {vol_g1} (Original: {4.0*0.4*0.6} = 0.96)")
        
        # Expected G1 Net: (4.0 - 0.4) * 0.4 * 0.6 = 3.6 * 0.24 = 0.864
        
        logger.info(f"C1 Area: {c1.formwork_area_sfcgal}")
        logger.info(f"G1 Area: {b1.formwork_area_sfcgal}")
        
        if c1.formwork_area_sfcgal > 12.85:
            logger.error("C1 Area too large!")
        if b1.formwork_area_sfcgal > 6.2:
            logger.error("G1 Area indicates NO CUT!")

if __name__ == "__main__":
    asyncio.run(run_test())
