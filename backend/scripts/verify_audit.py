import asyncio
import sys
import os

# パス設定
sys.path.append(os.getcwd())

from src.db.session import get_db_session
from src.services.audit_service import AuditService
from sqlalchemy import select
from src.db.models import Member

async def verify_audit():
    async with get_db_session() as db:
        print("Start verify_audit...")
        
        # 1. 適当な部材を取得 (計算済みのもの)
        stmt = select(Member).where(Member.type == 'WAL').limit(1)
        res = await db.execute(stmt)
        member = res.scalar_one_or_none()
        
        if not member:
            print("No WAL member found. Skipping.")
            return

        print(f"Testing Audit for Member: {member.name} ({member.id})")
        
        # 2. Audit実行
        try:
            report = await AuditService.analyze_deductions(db, member.id)
            print("Audit Result:")
            print(report)
            
            if "total_deducted_volume" in report:
                print("SUCCESS: Audit report generated.")
            else:
                print("FAILURE: Invalid report format.")
                
        except Exception as e:
            print(f"FAILURE: AuditService error: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify_audit())
