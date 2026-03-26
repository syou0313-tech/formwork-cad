import asyncio
import sys
import os
import logging
from uuid import UUID

# Ensure path is set up correctly
sys.path.append('/app')

from src.db.session import async_session_maker
from src.services.structural_validator import StructuralValidator
from sqlalchemy import select
from src.db.models import Project

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("RunValidation")

async def main():
    async with async_session_maker() as db:
        # Get the latest project
        result = await db.execute(select(Project).order_by(Project.created_at.desc()))
        project = result.scalars().first()
        
        if not project:
            logger.error("No project found.")
            return

        logger.info(f"Running Validation for Project: {project.name} ({project.id})")
        
        report = await StructuralValidator.validate_project(db, project.id)
        
        # Persist the validation results (integrity_status='WARNING')
        await db.commit()
        
        if report["valid"]:
            logger.info("✅ Structural Integrity Check Passed! No issues found.")
        else:
            logger.warning(f"❌ Validation Failed! Found {report['issue_count']} issues.")
            for issue in report["issues"]:
                # Translate for User Output
                desc = issue['description']
                logger.warning(f"  - [{issue['type']}] {desc}")

if __name__ == "__main__":
    asyncio.run(main())
