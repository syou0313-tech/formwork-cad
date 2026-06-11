from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from src.api.deps import get_db, get_current_user, get_current_org_id
from src.api.members import verify_member_access
from src.db.models import User
from ..services.audit_service import AuditService

# 注: main.py 側で prefix="/api/audit" を付けてマウントされる。
# ここに prefix="/audit" を重ねると /api/audit/audit/... になり
# フロントエンド（/api/audit/members/...）から永遠に 404 だった（2026-06-11 是正）
router = APIRouter(tags=["audit"])

@router.get("/members/{member_id}")
async def audit_member_deductions(
    member_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    部材の詳細な控除内訳（Audit Report）を取得する
    オンデマンドで空間演算を行い、根拠データを生成・保存して返す
    """
    # IDOR対策: 自組織の部材のみ（旧実装は完全無認証だった）
    await verify_member_access(db, member_id, org_id)

    try:
        report = await AuditService.analyze_deductions(db, member_id)
        if "error" in report:
            raise HTTPException(status_code=404, detail=report["error"])
        return report
    except HTTPException:
        # 内側の 404 等を 500 に変換しない
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Audit analysis failed: {str(e)}"
        )
