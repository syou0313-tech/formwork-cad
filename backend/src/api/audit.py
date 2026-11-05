import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from src.api.admin import require_admin
from src.api.deps import get_db, get_current_user, get_current_org_id
from src.api.members import verify_member_access
from src.db.models import OrgAuditLog, User
from ..services.audit_service import AuditService

# 注: main.py 側で prefix="/api/audit" を付けてマウントされる。
# ここに prefix="/audit" を重ねると /api/audit/audit/... になり
# フロントエンド（/api/audit/members/...）から永遠に 404 だった（2026-06-11 是正）
router = APIRouter(tags=["audit"])
logger = logging.getLogger(__name__)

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
    except Exception:
        logger.exception("控除内訳の作成に失敗: member_id=%s", member_id)
        raise HTTPException(
            status_code=500,
            detail="控除の内訳を作成できませんでした。時間をおいて再実行し、解決しない場合は管理者に連絡してください。",
        )


@router.get("/organizations/audit-events")
async def list_org_audit_events(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
    org_id: UUID = Depends(get_current_org_id),
):
    """組織スコープの監査証跡（案件削除など）を新しい順に返す（2026-08-06 S6）

    operation_logs は案件の CASCADE で消えるため、消えた案件の記録は
    org_audit_logs にしか無い。admin 以上・自組織のみ。UI は無い（API 直参照）。

    user_email は表示用に users を LEFT JOIN で引く。利用者が削除されていれば
    NULL（user_id も SET NULL 済み）＝「誰か分からないが操作の事実は残る」。
    """

    total = (await db.execute(
        select(func.count(OrgAuditLog.id))
        .where(OrgAuditLog.organization_id == org_id)
    )).scalar_one()

    rows = (await db.execute(
        select(OrgAuditLog, User.email)
        .outerjoin(User, OrgAuditLog.user_id == User.id)
        .where(OrgAuditLog.organization_id == org_id)
        .order_by(OrgAuditLog.seq.desc())
        .limit(limit)
        .offset(offset)
    )).all()

    return {
        "total": total,
        "events": [
            {
                "id": str(log.id),
                "seq": log.seq,
                "action_type": log.action_type,
                "user_id": str(log.user_id) if log.user_id else None,
                "user_email": email,
                "project_id": str(log.project_id) if log.project_id else None,
                "project_name": log.project_name,
                "detail": log.detail,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log, email in rows
        ],
    }
