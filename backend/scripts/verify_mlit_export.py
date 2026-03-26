import asyncio
import sys
import os
import uuid

# パス設定
sys.path.append(os.path.join(os.getcwd(), 'backend'))

from src.db.session import get_db_session
from src.services.mlit_export_service import MLITExportService
from sqlalchemy import select
from src.db.models import Project

async def verify_mlit_export():
    async with get_db_session() as db:
        print("Start verify_mlit_export...")
        
        # 1. 任意のプロジェクト取得
        stmt = select(Project).limit(1)
        res = await db.execute(stmt)
        project = res.scalar_one_or_none()
        
        if not project:
            print("No Project found. Skipping.")
            return

        print(f"Testing MLIT Export for Project: {project.name} ({project.id})")
        
        # 2. Summary Export
        try:
            print("Exporting Summary...")
            excel_bytes = await MLITExportService.export_summary(db, project.id)
            if len(excel_bytes) > 0:
                print("SUCCESS: Summary Excel generated.")
                with open("summary_test.xlsx", "wb") as f:
                    f.write(excel_bytes)
            else:
                print("FAILURE: Empty byte array.")
        except Exception as e:
            print(f"FAILURE: export_summary error: {e}")
            import traceback
            traceback.print_exc()

        # 3. Detail Export
        try:
            print("Exporting Detail...")
            excel_bytes = await MLITExportService.export_detail(db, project.id)
            if len(excel_bytes) > 0:
                print("SUCCESS: Detail Excel generated.")
            else:
                print("FAILURE: Empty byte array.")
        except Exception as e:
            print(f"FAILURE: export_detail error: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify_mlit_export())
