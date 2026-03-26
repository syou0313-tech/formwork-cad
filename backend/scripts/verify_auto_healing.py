
import asyncio
import uuid
import sys
import os
import logging
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# Path setup
sys.path.append(os.getcwd())
sys.path.append(os.path.join(os.getcwd(), "backend"))

from src.db.models import Project, Floor, Member, Grid, Organization, User
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.config import settings

# Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("VerifyHealing")

async def verify_healing():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        logger.info("--- 1. Setup Test Data (Broken Project) ---")
        
        # Create Project
        pid = uuid.uuid4()
        project = Project(id=pid, name="Healing Test Project", organization_id=None, created_by=None)
        db.add(project)
        
        # Create Floor (Elevation 10.0m)
        fid = uuid.uuid4()
        floor = Floor(id=fid, project_id=pid, name="3F", elevation=10.0)
        db.add(floor)
        
        # Create Grid (X=10.0)
        gid = uuid.uuid4()
        grid = Grid(id=gid, floor_id=fid, axis_type="X", label="X1", coordinate=10.0)
        db.add(grid)
        
        # Create Grid (Y=20.0)
        gid_y = uuid.uuid4()
        grid_y = Grid(id=gid_y, floor_id=fid, axis_type="Y", label="Y1", coordinate=20.0)
        db.add(grid_y)

        # Create Broken Member 1: Off-Grid Column
        # Located at X=10.05 (50mm off), Y=20.08 (80mm off) -> Should snap (Threshold 100mm)
        mid1 = uuid.uuid4()
        col = Member(
            id=mid1, floor_id=fid, type="COL", name="C1",
            pos_x=10.05, pos_y=20.08, pos_z=0.0, # Z=0 instead of 10.0
            width=0.6, depth=0.6, height=3.0,
            confidence_score=0.5 # Low confidence
        )
        db.add(col)
        
        # Create Broken Member 2: Floating Beam
        # Located correctly in Plan, but Z is relative (2.4) instead of absolute (12.4)
        mid2 = uuid.uuid4()
        beam = Member(
            id=mid2, floor_id=fid, type="GIR", name="G1",
            pos_x=15.0, pos_y=20.0, pos_z=2.4, # Relative Z (should be 10.0 + 2.4 = 12.4)
            width=0.4, depth=0.6, height=0.6,
            confidence_score=0.8
        )
        db.add(beam)

        await db.commit()
        
        logger.info("--- 2. Execute Auto-Healing ---")
        result = await SpatialCalculationServiceV2.apply_auto_healing(db, pid)
        logger.info(f"Healed Count: {result['healed_count']}")
        
        db.expire_all() # Refresh objects from DB to see raw SQL updates
        
        # Fetch updated members
        col_new = await db.get(Member, mid1)
        beam_new = await db.get(Member, mid2)
        
        logger.info("--- 3. Verify Results ---")
        
        # Check Column Snap
        logger.info(f"Column X: {col.pos_x} -> {col_new.pos_x} (Expected 10.0)")
        logger.info(f"Column Y: {col.pos_y} -> {col_new.pos_y} (Expected 20.0)")
        logger.info(f"Column Z: {col.pos_z} -> {col_new.pos_z} (Expected 10.0)")
        
        # Check Beam Z
        logger.info(f"Beam Z: {beam.pos_z} -> {beam_new.pos_z} (Expected 12.4)")
        
        passed = True
        
        if abs(col_new.pos_x - 10.0) > 0.001:
            logger.error("❌ Column X snap failed")
            passed = False
        if abs(col_new.pos_y - 20.0) > 0.001:
            logger.error("❌ Column Y snap failed")
            passed = False
        if abs(col_new.pos_z - 10.0) > 0.001:
            logger.error("❌ Column Z alignment failed")
            passed = False
            
        if abs(beam_new.pos_z - 12.4) > 0.001:
            logger.error("❌ Beam Z alignment failed")
            passed = False
            
        if passed:
            logger.info("✅ Auto-Healing Verification Passed")
        else:
            logger.error("❌ Verification Failed")

        # Cleanup
        await db.execute(text("DELETE FROM members WHERE floor_id = :fid"), {"fid": fid})
        await db.execute(text("DELETE FROM grids WHERE floor_id = :fid"), {"fid": fid})
        await db.execute(text("DELETE FROM floors WHERE project_id = :pid"), {"pid": pid})
        await db.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": pid})
        await db.commit()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify_healing())
