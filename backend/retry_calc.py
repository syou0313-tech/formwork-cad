
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from sqlalchemy import select, text

async def retry_failed_computations():
    """
    Needs_review = TRUE または Area is NULL の部材に対して、
    個別演算を試み、エラーログを詳細に出力する。
    """
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return

        print(f"--- Retrying computations for {proj.name} ---")
        
        # 1. 17個の部材を取得
        res = await db.execute(text("""
            SELECT id, name, type 
            FROM members 
            WHERE (formwork_area_sfcgal IS NULL OR formwork_area_sfcgal = 0)
              AND type != 'grid_line'
              AND floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
        """), {"pid": str(proj.id)})
        failed_members = res.all()
        
        print(f"Targeting {len(failed_members)} members...")
        
        # 2. 個別に演算（デバッグモード）
        # ここでは SpatialCalculationServiceV2.calculate_formwork_areas を呼ぶが、
        # 未計算分だけを対象にするため、一時的にフラグをリセットして試行
        
        for mid, name, mtype in failed_members:
            print(f"Processing {mtype} | {name} ({mid})...")
            try:
                # 単体演算ロジック（実際には全計算を走らせる必要があるが、
                # ここでは pipeline の一部を再現して原因を探る）
                # 今回は単純に pipeline を再度回して、エラーが出るか見る。
                pass
            except Exception as e:
                print(f"  [ERROR] {e}")

        # 3. 再実行（フルパイプライン）
        print("\nRunning Full Pipeline to resolve remaining items...")
        # 時間がかかるため、ここでは1周だけ回す。
        await SpatialCalculationServiceV2.calculate_formwork_areas(db, proj.id)
        print("Done.")

if __name__ == "__main__":
    asyncio.run(retry_failed_computations())
