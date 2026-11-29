"""工区（施工の範囲）の API（板 T-K0・決定 24・2026-11-29）

    GET /api/projects/{project_id}/work-zones
        工区の決めごとと、工区ごとの小計（保存値を読むだけ。帳票の合計と同じ計算の読み出しを使う）。
        決めごとが無い案件は {"configured": false}（工区を分けない＝今までどおり）
    PUT /api/projects/{project_id}/work-zones
        工区の決めごとを書く（境の通り芯・工区ごとの側の通り芯・拾う工区・境をまたぐ部材の扱い）。
        案件の現場の決めごと（estimating_conventions・鍵 work_zone）に残し、操作の記録に残す

この版は小計を出すまで。拾う工区を選んでも、今は数量と帳票の合計は変わらない（範囲外を計算しない所は板 T-K0 の
次のまとまり。その時に PUT は要再計算の印を付ける）。
"""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db, require_project_editable
from src.core.permissions import Role, has_permission
from src.db.models import EstimatingConvention, Project, User
from src.services import work_zones as service
from src.services.operation_log_service import build_entry, log_operations

router = APIRouter()


class ZoneSide(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=40)
    toward: str = Field(min_length=1, max_length=40)


class ZoneBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    axis: Literal["X", "Y"]
    grid: str = Field(min_length=1, max_length=40)
    zones: list[ZoneSide] = Field(min_length=2, max_length=2)
    selected: str = Field(default=service.SELECT_BOTH, max_length=40)
    straddle: str = Field(default=service.STRADDLE_PRORATE, max_length=40)
    reason: str = Field(default="", max_length=500)


async def _project(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    """他組織の案件は 404（存在を漏らさない。ほかの API と同じ扱い）"""
    project = (await db.execute(
        select(Project).where(Project.id == project_id).where(Project.organization_id == org_id)
    )).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


@router.get("/projects/{project_id}/work-zones")
async def get_work_zones(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    await _project(db, project_id, org_id)
    return await service.zone_report(db, project_id)


@router.put("/projects/{project_id}/work-zones")
async def put_work_zones(
    project_id: UUID,
    body: ZoneBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="工区を決める権限がありません")
    project = await _project(db, project_id, org_id)
    value = body.model_dump(exclude={"reason"})
    spec, errors = service.parse_spec(value)
    if spec is None:
        raise HTTPException(status_code=422, detail="／".join(errors))
    row = (await db.execute(select(EstimatingConvention).where(
        EstimatingConvention.project_id == project_id, EstimatingConvention.scope == "project",
        EstimatingConvention.key == service.CONVENTION_KEY))).scalar_one_or_none()
    before = row.value if row is not None else None
    if row is None:
        row = EstimatingConvention(organization_id=project.organization_id, scope="project", project_id=project_id,
                                   key=service.CONVENTION_KEY, value=spec.to_json(),
                                   standard_value={"selected": service.SELECT_BOTH},
                                   reason=body.reason or None, decided_by=current_user.id)
        db.add(row)
    else:
        row.value = spec.to_json()
        row.reason = body.reason or None
        row.decided_by = current_user.id
    await db.flush()
    if before != row.value:
        # 決めごとと記録を同じ取引で確定する（記録に失敗したら決めごとごと巻き戻る）
        await log_operations(db, [build_entry(
            user_id=current_user.id, project_id=project_id, action_type="SETTINGS_UPDATE",
            target_table="estimating_conventions", target_id=row.id, target_name=project.name,
            old_value={"work_zone": before}, new_value={"work_zone": row.value},
        )])
    else:
        await db.commit()
    return await service.zone_report(db, project_id)
