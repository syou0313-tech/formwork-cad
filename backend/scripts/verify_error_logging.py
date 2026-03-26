
import asyncio
import logging
import uuid
from sqlalchemy import text
from src.db.session import get_db_session
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def main():
    async with get_db_session() as session:
        try:
            # 1. Get a target project (assuming the first one)
            project_result = await session.execute(text("SELECT id FROM projects LIMIT 1"))
            project_id = project_result.scalar()
            
            if not project_id:
                logger.error("No project found.")
                return

            logger.info(f"Using Project ID: {project_id}")

            # 2. Pick a random wall or column to corrupt
            target_sql = text("""
                SELECT id, name FROM members 
                WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
                  AND type = 'WAL'
                LIMIT 1
            """)
            target_res = await session.execute(target_sql, {"pid": project_id})
            target_row = target_res.fetchone()
            
            if not target_row:
                logger.error("No wall found to corrupt.")
                return
                
            target_id = target_row.id
            logger.info(f"Target Member for Corruption: {target_row.name} ({target_id})")
            
            # 3. Inject Invalid Geometry (SKIPPED)
            # PostGIS validation is too strong, so we use injected code in service instead.
            logger.info("Skipping geometry corruption, relying on injected service error...")
            
            # Ensure Log Table with new column
            await SpatialCalculationServiceV2.ensure_calculation_log_table(session)

            # 4. Run Calculation
            logger.info("Running Calculation...")
            await SpatialCalculationServiceV2.calculate_net_geometries_optimized(session, project_id)
            
            # 5. Verify Error Log
            log_sql = text("""
                SELECT error_message, algorithm_phase 
                FROM member_calculation_logs 
                WHERE target_member_id = :tid 
                  AND algorithm_phase = 'NET_CALC_FAILED'
                ORDER BY created_at DESC
                LIMIT 1
            """)
            
            log_res = await session.execute(log_sql, {"tid": target_id})
            log_row = log_res.fetchone()
            
            if log_row:
                logger.info("✅ SUCCESS: Error log found!")
                logger.info(f"Error Message: {log_row.error_message}")
            else:
                logger.warning("❌ FAILURE: No error log found.")
                
                # Check current status
                status_sql = text("SELECT integrity_message FROM members WHERE id = :tid")
                status = (await session.execute(status_sql, {"tid": target_id})).scalar()
                logger.info(f"Current Integrity Message: {status}")

        except Exception as e:
            logger.error(f"Script Error: {e}")
            await session.rollback()

if __name__ == "__main__":
    asyncio.run(main())
