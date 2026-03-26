from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from ..db.session import get_db_session
from ..services.audit_service import AuditService

router = APIRouter(prefix="/audit", tags=["audit"])

@router.get("/members/{member_id}")
async def audit_member_deductions(
    member_id: UUID,
    db: AsyncSession = Depends(get_db_session)
):
    """
    部材の詳細な控除内訳（Audit Report）を取得する
    オンデマンドで空間演算を行い、根拠データを生成・保存して返す
    """
    try:
        report = await AuditService.analyze_deductions(db, member_id)
        if "error" in report:
            raise HTTPException(status_code=404, detail=report["error"])
        return report
    except Exception as e:
        raise HTTPException(
            status_code=500, 
            detail=f"Audit analysis failed: {str(e)}"
        )
