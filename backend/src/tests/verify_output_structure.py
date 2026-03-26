
import asyncio
import uuid
import logging
from src.db.session import async_session_maker
from src.db.models import Project, Floor, Member, Organization, User
from src.services.calculation_service import CalculationService
from sqlalchemy import text

# Setup Logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("PayloadVerifier")

async def reset_db(db):
    await db.execute(text("TRUNCATE TABLE members, floors, projects, users, organizations CASCADE"))
    await db.commit()

async def run_test():
    async with async_session_maker() as db:
        await reset_db(db)
        
        # Setup Data
        org = Organization(name="Payload Test Org", slug="payload-test")
        user = User(organization=org, email="payload@test.com", hashed_password="pw", role="admin")
        db.add_all([org, user])
        await db.commit()
        await db.refresh(user)
        
        project = Project(organization=org, created_by=user.id, name="Payload Verification")
        floor = Floor(project=project, name="1F", elevation=0.0)
        db.add_all([project, floor])
        await db.commit()
        await db.refresh(floor)
        
        c1 = Member(floor_id=floor.id, type="COL", name="C1", width=0.6, depth=0.6, height=3.0, pos_x=0, pos_y=0, pos_z=0, is_confirmed=True)
        db.add(c1)
        await db.commit()
        
        # Call Service
        logger.info("Calling CalculationService...")
        result = await CalculationService.calculate_project_formwork(db, project.id, save_history=False)
        
        # Simulate API Injection
        result["project_id"] = str(project.id)
        
        # Validate Structure (Frontend Contract)
        required_root_keys = {
            "project_id": str,
            "total_formwork_area": float,
            "total_concrete_volume": float,
            "by_floor": dict,
            "by_type": dict,
            "details": list
        }
        
        logger.info("Validating Root Keys...")
        for key, type_ in required_root_keys.items():
            if key not in result:
                logger.error(f"MISSING KEY: {key}")
            elif not isinstance(result[key], type_):
                 # Allow float/int flexibility for numbers
                 if type_ == float and isinstance(result[key], int): continue
                 logger.error(f"WRONG TYPE: {key} expected {type_}, got {type(result[key])}")
            else:
                logger.info(f"OK: {key}")
                
        # Validate Details
        if not result["details"]:
            logger.error("Details empty!")
        else:
            detail = result["details"][0]
            required_detail_keys = {
                "id": str,
                "name": str,
                "type": str,
                "floor_name": str,
                "formwork_area": float,
                "concrete_volume": float,
                "effective_area": float
            }
            logger.info("Validating Detail Item Keys...")
            for key, type_ in required_detail_keys.items():
                if key not in detail:
                    logger.error(f"MISSING DETAIL KEY: {key}")
                elif not isinstance(detail[key], type_):
                     if type_ == float and isinstance(detail[key], int): continue
                     logger.error(f"WRONG DETAIL TYPE: {key} expected {type_}, got {type(detail[key])}")
                else:
                    logger.info(f"OK Detail: {key}")

        # Check by_type structure specifically (critical for graphs)
        # Type: {formwork: number, concrete: number}
        logger.info("Validating Aggregations...")
        if "COL" in result["by_type"]:
            col_agg = result["by_type"]["COL"]
            if "formwork" in col_agg and "concrete" in col_agg:
                logger.info("OK: Aggregation Structure")
            else:
                logger.error(f"BAD Aggregation: {col_agg}")

        # Final Verdict
        import json
        logger.info("--- JSON DUMP ---")
        # remove wkt for brevity
        if "details" in result:
             for d in result["details"]:
                 if "geometry_wkt" in d: d["geometry_wkt"] = "WKT_HIDDEN"
        print(json.dumps(result, indent=2))

if __name__ == "__main__":
    asyncio.run(run_test())
