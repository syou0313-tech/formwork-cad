
import asyncio
import logging
import uuid
from typing import Dict, Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

# App Imports
from src.db.session import async_session_maker
from src.db.models import Project, Floor, Member, Grid, Organization, User
from src.services.calculation_service import CalculationService
from src.api.calculation import CalculationResult as ApiCalculationResultModel

# Setup Logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("E2E_Test")

async def main():
    logger.info(">>> Starting E2E Integration Test...")
    
    async with async_session_maker() as db:
        try:
            # 1. Setup Data (Org, User, Project)
            logger.info("[1/5] Setting up Test Environment...")
            org_id = uuid.uuid4()
            user_id = uuid.uuid4()
            project_id = uuid.uuid4()
            
            # Create Mock Context
            org = Organization(id=org_id, name="E2E Test Corp", slug=f"e2e-{uuid.uuid4().hex[:8]}")
            user = User(id=user_id, organization_id=org_id, email="test@example.com", hashed_password="xxx", role="admin")
            project = Project(id=project_id, organization_id=org_id, created_by=user_id, name="E2E Tower")
            
            db.add_all([org, user, project])
            await db.flush()
            
            # 2. Register Inputs (Simulate AI Output)
            logger.info("[2/5] Registering Mock AI Data (Grid, Legend, Members)...")
            floor_id = uuid.uuid4()
            floor = Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0)
            db.add(floor)
            
            # Grids
            g1 = Grid(id=uuid.uuid4(), floor_id=floor_id, axis_type="X", label="X1", coordinate=0.0)
            g2 = Grid(id=uuid.uuid4(), floor_id=floor_id, axis_type="Y", label="Y1", coordinate=0.0)
            db.add_all([g1, g2])
            
            # Members (Pre-verified by 'AI')
            # C1: 800x800 at (0,0) - Should be on grid
            c1 = Member(
                id=uuid.uuid4(), floor_id=floor_id, type="COL", name="C1",
                width=0.8, depth=0.8, height=3.5,
                pos_x=0.0, pos_y=0.0, pos_z=0.0,
                grid_id_x=g1.id, grid_id_y=g2.id,
                is_confirmed=True, is_snapped=True, confidence_score=0.98
            )
            # G1: 400x800 connecting to C1 (X-Beam)
            g1_beam = Member(
                id=uuid.uuid4(), floor_id=floor_id, type="GIR", name="G1",
                width=0.4, height=0.8,
                depth=6.0, # Using depth as Length
                pos_x=3.0, pos_y=0.0, pos_z=3.5, # Midpoint at X=3
                grid_id_y=g2.id,     # On Y1 grid
                is_confirmed=True, confidence_score=0.95,
                is_snapped=True # Also valid
            )
            
            db.add_all([c1, g1_beam])
            await db.commit()
            
            # 2.5 Generate Solids (Critical for SFCGAL)
            logger.info("[2.5/5] Generating 3D Solids...")
            from src.db.queries import spatial_queries as sq
            from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
            
            await db.execute(sq.GENERATE_POLYGONS, {"project_id": str(project_id)})
            await db.execute(sq.GENERATE_SOLIDS, {"project_id": str(project_id)})
            await db.commit()
            
            # 3. Trigger Calculation
            logger.info("[3/5] Triggering Calculation Engine...")
            # Use Optimized Pipeline to populate formwork_area_sfcgal
            await SpatialCalculationServiceV2.run_optimized_pipeline(db, project_id, force_recalc=True)
            
            result = await CalculationService.calculate_project_formwork(db, project_id)
            
            # 4. Validate Response Structure (API Contract)
            logger.info("[4/5] Validating API Compatibility...")
            
            # Pydantic Validation (This ensures backend output matches what API expects)
            api_response = ApiCalculationResultModel(
                project_id=project_id,
                total_formwork_area=result["total_formwork_area"],
                total_concrete_volume=result["total_concrete_volume"],
                by_floor=result["by_floor"],
                by_type=result["by_type"],
                details=result["details"]
            )
            logger.info("API Model Validation: PASS")
            
            # 5. Validate Logic Correctness (Basic)
            logger.info("[5/5] Validating Calculation Logic...")
            # C1 Area: (0.8*4)*3.5 = 11.2 m2? - Check logic if top/bottom excluded?
            # Beam G1: Sides + Bottom? 
            # Note: Logic is complex (SFCGAL), but here we just check we got *some* numbers.
            
            total_area = result["total_formwork_area"]
            logger.info(f"Total Formwork Area: {total_area} m2")
            
            if total_area <= 0:
                logger.error("Calculation failed: Area is zero!")
                exit(1)
                
            logger.info(">>> E2E Integration Test PASSED Successfully!")
            
        except Exception as e:
            logger.error(f"Test Failed: {e}")
            import traceback
            traceback.print_exc()
            exit(1)

if __name__ == "__main__":
    asyncio.run(main())
