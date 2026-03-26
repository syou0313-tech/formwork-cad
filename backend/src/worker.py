import asyncio
import logging
import traceback
from uuid import UUID

from src.db.session import get_heavy_db_session
from src.db.models import BackgroundTask, TaskStatus
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from sqlalchemy import select

logger = logging.getLogger(__name__)

class BackgroundWorker:
    """
    Executes tasks in the background using the Heavy DB Lane.
    """

    @staticmethod
    async def process_calculation_task(task_id: UUID, project_id: UUID):
        logger.info(f"Starting background calculation task {task_id} for project {project_id}")
        
        async with get_heavy_db_session() as db:
            # 1. Acquire Task
            result = await db.execute(select(BackgroundTask).where(BackgroundTask.id == task_id))
            task = result.scalar_one_or_none()
            
            if not task:
                logger.error(f"Task {task_id} not found!")
                return

            task.status = TaskStatus.RUNNING
            await db.commit()

            try:
                # 2. Define Progress Callback
                async def update_progress(percent: int, message: str):
                    try:
                        # Re-fetch task to avoid stale state if needed, or just update attributes
                        # Since we share session, direct update is risky if flushed?
                        # Actually, we can just update the object attributes.
                        task.result = {
                            "status": "running",
                            "progress": percent,
                            "message": message
                        }
                        # We commit to save this state. 
                        # This commits usage of db session so far.
                        await db.commit()
                    except Exception as e:
                        logger.error(f"Error updating progress: {e}")

                # 3. Execute Heavy Calculation (V2 Pipeline - Sho Theory)
                pipeline_result = await SpatialCalculationServiceV2.run_full_pipeline(db, project_id, on_progress=update_progress)

                # 4. Complete
                task.status = TaskStatus.COMPLETED
                task.result = pipeline_result
                logger.info(f"Task {task_id} completed successfully.")
                await db.commit()

            except Exception as e:
                logger.error(f"Task {task_id} failed: {e}")
                traceback.print_exc()
                updated_task = await db.execute(select(BackgroundTask).where(BackgroundTask.id == task_id))
                task = updated_task.scalar_one()
                task.status = TaskStatus.FAILED
                task.error = str(e)
                await db.commit()
