"""
プロジェクト API (認証・IDOR対策済み)
"""
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import bindparam, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from geoalchemy2.shape import to_shape

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Project, User
from src.services.calculation_constants import HYBRID_B_TYPES

router = APIRouter()


class ProjectCreate(BaseModel):
    """プロジェクト作成リクエスト"""
    name: str
    description: str | None = None


def _wkt(geometry) -> str | None:
    if geometry is None:
        return None
    try:
        return to_shape(geometry).wkt
    except Exception:
        return None


class MemberResponse(BaseModel):
    """部材レスポンス"""
    id: UUID
    floor_id: UUID
    type: str
    name: str
    width: float | None = None
    height: float | None = None
    depth: float | None = None
    pos_x: float
    pos_y: float
    pos_z: float
    formwork_area: float | None = None
    formwork_area_sfcgal: float | None = None
    geometry: str | None = None  # WKT Polygon for 2D canvas rendering
    is_locked: bool = False
    is_anchor: bool = False
    relative_x: float | None = None
    relative_y: float | None = None
    pickup_order: int | None = None
    confidence_score: float | None = None
    integrity_status: str | None = None
    needs_review: bool = False
    review_reason: str | None = None  # S1-3: 計算エラー理由
    formwork_type: str | None = None
    location_type: str | None = None
    # 図面出所（2026-07-30 フェーズ3-3 視覚トレーサビリティ）
    # プロジェクト読込時点で持っておく（照合パネルが部材ごとに再取得しないで済む）
    source_drawing_id: UUID | None = None
    source_page: int | None = None
    source_bbox: list[float] | None = None
    ai_extracted: dict | None = None
    # 部材固有の属性（2026-08-01 段階1-2）。階段の段数・蹴上・踏面等。
    # 画面はプロジェクト読込で部材を組み立てるため、ここに載せないと
    # 保存済みの段数が再読込で消えたように見え、人が入れ直す羽目になる
    properties: dict | None = None


class GridResponse(BaseModel):
    """通り芯レスポンス"""
    id: UUID
    axis_type: str
    label: str
    coordinate: float

class FloorResponse(BaseModel):
    """階レスポンス"""
    id: UUID
    name: str
    elevation: float
    # 階高（m）＝支保工が受け持つ高さ。未入力は None（2026-08-03 段階3-2）。
    # 画面（Sidebar の階設定）がこれを見て入力欄の初期値と「未設定」表示を出す
    story_height: float | None = None
    members: list[MemberResponse] = []
    grids: list[GridResponse] = []


class ProjectResponse(BaseModel):
    """プロジェクトレスポンス"""
    id: UUID
    name: str
    description: str | None = None
    created_at: datetime
    floors: list[FloorResponse] = []
    settings: dict | None = None  # S1-E: 打込み金物手間等


class ProjectUpdate(BaseModel):
    """プロジェクト更新リクエスト（S1-E）"""
    name: str | None = None
    description: str | None = None
    settings: dict | None = None


@router.get("", response_model=dict)
async def list_projects(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """プロジェクト一覧を取得"""
    # IDOR対策: organization_id でフィルタリング
    try:
        result = await db.execute(
            select(Project)
            .options(selectinload(Project.floors).selectinload(Floor.members))
            .where(Project.organization_id == org_id)
            .order_by(Project.created_at.desc())
        )
        projects = result.scalars().all()
    except Exception as e:
        raise

    project_list = []
    for p in projects:
        # 階数
        floor_count = len(p.floors)

        # 部材数（削除済みを除く＝エディタ表示と同じ母集団）
        member_count = sum(
            1 for f in p.floors for m in f.members if not getattr(m, 'is_deleted', False)
        )

        # 型枠面積・コンクリート量（計算済みなら集計）
        total_formwork = 0.0
        total_concrete = 0.0
        has_calculation = False
        has_dirty = False

        for f in p.floors:
            for m in f.members:
                if getattr(m, 'is_deleted', False):
                    continue
                # 採用値は calculation_service の CASE 合算と同一規則（SSoT）:
                # ロック=人間確定値 / コア型=幾何補正値優先 / それ以外=積算式値
                fw_a = getattr(m, 'formwork_area', None)
                fw_b = getattr(m, 'formwork_area_sfcgal', None)
                if getattr(m, 'is_locked', False):
                    fw_area = fw_a
                elif m.type in HYBRID_B_TYPES:
                    fw_area = fw_b if fw_b is not None else fw_a
                else:
                    fw_area = fw_a
                cv_volume = getattr(m, 'concrete_volume', None)
                if fw_area is not None:
                    total_formwork += fw_area
                    has_calculation = True
                if cv_volume is not None:
                    total_concrete += cv_volume
                if getattr(m, 'is_dirty', False):
                    has_dirty = True

        # 計算状況
        if not has_calculation:
            calc_status = 'not_calculated'
        elif has_dirty:
            calc_status = 'outdated'
        else:
            calc_status = 'calculated'

        project_list.append({
            "id": p.id,
            "name": p.name,
            "description": p.description,
            "created_at": p.created_at,
            "updated_at": getattr(p, 'updated_at', None),
            "floor_count": floor_count,
            "member_count": member_count,
            "total_formwork_area": round(total_formwork, 2) if has_calculation else None,
            "total_concrete_volume": round(total_concrete, 3) if has_calculation else None,
            "calculation_status": calc_status,
        })

    return {
        "projects": project_list,
        "total": len(projects)
    }


@router.post("", response_model=ProjectResponse)
async def create_project(
    project_in: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """プロジェクトを作成"""
    project = Project(
        name=project_in.name,
        description=project_in.description,
        organization_id=org_id,  # 組織に紐付け
        created_by=current_user.id,  # 作成者を記録
    )

    # 権限チェック: MEMBER以上
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="プロジェクトを作成する権限がありません"
        )

    db.add(project)

    # デフォルトの階を作成 (1F: 0m)
    floor = Floor(
        project=project,
        name="1F",
        elevation=0.0
    )
    db.add(floor)

    await db.commit()
    await db.refresh(project, attribute_names=["floors"])

    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        created_at=project.created_at,
        floors=[
            FloorResponse(id=floor.id, name=floor.name, elevation=floor.elevation)
        ]
    )


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """プロジェクト詳細を取得"""

    # 1. Fetch Project Basics including Floors and Members
    # Note: Using selectinload is efficient enough for metadata.
    # We do NOT fetch net_geometry here (too heavy/complex).
    # Frontend fetches geometries via /api/spatial-calc/floors/{id}/geometries
    p_result = await db.execute(
        select(Project)
        .options(
            selectinload(Project.floors).selectinload(Floor.members),
            selectinload(Project.floors).selectinload(Floor.grids)
        )
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = p_result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        created_at=project.created_at,
        settings=project.settings,
        floors=[
            FloorResponse(
                id=f.id,
                name=f.name,
                elevation=f.elevation,
                members=[
                    MemberResponse(
                        id=m.id,
                        floor_id=m.floor_id,
                        type=m.type,
                        name=m.name,
                        width=m.width,
                        height=m.height,
                        depth=m.depth,
                        pos_x=m.pos_x,
                        pos_y=m.pos_y,
                        pos_z=m.pos_z,
                        formwork_area=m.formwork_area,
                        formwork_area_sfcgal=m.formwork_area_sfcgal,
                        geometry=_wkt(m.geometry),
                        is_locked=m.is_locked or False,
                        is_anchor=m.is_anchor or False,
                        relative_x=m.relative_x,
                        relative_y=m.relative_y,
                        pickup_order=m.pickup_order,
                        confidence_score=m.confidence_score,
                        integrity_status=m.integrity_status.value if m.integrity_status else None,
                        needs_review=m.needs_review or False,
                        review_reason=m.review_reason,
                        formwork_type=m.formwork_type.value if m.formwork_type else None,
                        location_type=m.location_type.value if m.location_type else None,
                        source_drawing_id=m.source_drawing_id,
                        source_page=m.source_page,
                        source_bbox=m.source_bbox,
                        ai_extracted=m.ai_extracted,
                        properties=m.properties,
                    ) for m in f.members
                ],
                grids=[
                    GridResponse(
                        id=g.id,
                        axis_type=g.axis_type,
                        label=g.label,
                        coordinate=g.coordinate
                    ) for g in f.grids
                ]
            )
            for f in project.floors
        ]
    )


@router.put("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: UUID,
    project_in: ProjectUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """プロジェクトを更新（S1-E: settings 含む）"""
    result = await db.execute(
        select(Project)
        .options(
            selectinload(Project.floors).selectinload(Floor.members),
            selectinload(Project.floors).selectinload(Floor.grids)
        )
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    if project_in.name is not None:
        project.name = project_in.name
    if project_in.description is not None:
        project.description = project_in.description
    if project_in.settings is not None:
        project.settings = {**(project.settings or {}), **project_in.settings}

    await db.commit()

    # 再クエリ（commit後は selectinload が無効になるため）
    result2 = await db.execute(
        select(Project)
        .options(
            selectinload(Project.floors).selectinload(Floor.members),
            selectinload(Project.floors).selectinload(Floor.grids)
        )
        .where(Project.id == project_id)
    )
    project = result2.scalar_one()

    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        created_at=project.created_at,
        settings=project.settings,
        floors=[
            FloorResponse(
                id=f.id,
                name=f.name,
                elevation=f.elevation,
                members=[
                    MemberResponse(
                        id=m.id,
                        floor_id=m.floor_id,
                        type=m.type,
                        name=m.name,
                        width=m.width,
                        height=m.height,
                        depth=m.depth,
                        pos_x=m.pos_x,
                        pos_y=m.pos_y,
                        pos_z=m.pos_z,
                        formwork_area=m.formwork_area,
                        formwork_area_sfcgal=m.formwork_area_sfcgal,
                        geometry=_wkt(m.geometry),
                        is_locked=m.is_locked or False,
                        is_anchor=m.is_anchor or False,
                        relative_x=m.relative_x,
                        relative_y=m.relative_y,
                        pickup_order=m.pickup_order,
                        confidence_score=m.confidence_score,
                        integrity_status=m.integrity_status.value if m.integrity_status else None,
                        needs_review=m.needs_review or False,
                        review_reason=m.review_reason,
                        formwork_type=m.formwork_type.value if m.formwork_type else None,
                        location_type=m.location_type.value if m.location_type else None,
                        source_drawing_id=m.source_drawing_id,
                        source_page=m.source_page,
                        source_bbox=m.source_bbox,
                        ai_extracted=m.ai_extracted,
                        properties=m.properties,
                    ) for m in f.members
                ],
                grids=[
                    GridResponse(
                        id=g.id,
                        axis_type=g.axis_type,
                        label=g.label,
                        coordinate=g.coordinate
                    ) for g in f.grids
                ]
            )
            for f in project.floors
        ]
    )


@router.delete("/{project_id}")
async def delete_project(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """プロジェクトを削除"""
    # IDOR対策: organization_id でフィルタリング
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)  # 必須
    )
    project = result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    # 権限チェック: 作成者本人 or ADMIN以上
    is_owner = project.created_by == current_user.id
    is_admin = has_permission(current_user.role, Role.ADMIN)

    if not is_owner and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="プロジェクトを削除する権限がありません"
        )

    await db.delete(project)
    await db.commit()

    return {"message": "削除しました"}


# =============================================================================
# Phase 9: 承認（ロック）機能
# =============================================================================


class ApproveRequest(BaseModel):
    """プロジェクト承認リクエスト"""
    safety_factor: float = 1.0  # 安全率係数（デフォルト1.0=補正なし）
    comment: str = ""           # 承認コメント


@router.post("/{project_id}/approve")
async def approve_project(
    project_id: UUID,
    request: ApproveRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    プロジェクトを承認して確定（ロック）する

    - 安全率係数を計算結果に適用
    - プロジェクトのステータスを「approved」に変更
    - 全部材にis_locked=trueを設定
    """
    from sqlalchemy import text
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    # IDOR対策: organization_id でフィルタリング
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    # 権限チェック: 作成者本人 or ADMIN以上
    is_owner = project.created_by == current_user.id
    is_admin = has_permission(current_user.role, Role.ADMIN)

    if not is_owner and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="プロジェクトを承認する権限がありません"
        )

    # 既に承認済みかチェック
    if project.settings and project.settings.get("status") == "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="このプロジェクトは既に承認済みです"
        )

    # 0. 提出版スナップショット（2026-07-29 フェーズ3-4）:
    #    承認＝元請へ提出する数量の確定。後日の変更契約・数量紛争で参照する証跡として
    #    承認直前の全状態を凍結する（復元も可能）。失敗時は承認を中止（証跡なき確定を作らない）
    from src.db.models import Snapshot
    from src.services.snapshot_service import SnapshotService
    _submit_data = await SnapshotService.build_project_data(db, project_id)
    db.add(Snapshot(
        project_id=project_id,
        name=f"提出版 ({datetime.utcnow().strftime('%Y-%m-%d')})",
        description=f"承認（安全率 {request.safety_factor}）時点の提出数量の凍結。承認者: {current_user.email}",
        data=_submit_data,
    ))
    await db.flush()

    # 1. 採用値を formwork_area へ確定コピー（承認＝ロック後は formwork_area が採用値になるため、
    #    コア型で幾何補正値(B)を採用していた部材はここで同期しないと承認の瞬間に数量が変わる）
    await db.execute(
        text("""
            UPDATE members SET formwork_area = formwork_area_sfcgal
            WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
            AND COALESCE(is_locked, false) = false
            AND type IN :b_types
            AND formwork_area_sfcgal IS NOT NULL
            AND COALESCE(is_deleted, false) = false
        """).bindparams(bindparam("b_types", expanding=True)),
        {"pid": str(project_id), "b_types": list(HYBRID_B_TYPES)},
    )

    # 2. 安全率係数を適用
    if request.safety_factor != 1.0:
        await SpatialCalculationServiceV2.apply_safety_factor(
            db, project_id, request.safety_factor
        )

    # 3. settings を更新
    project.settings = {
        **(project.settings or {}),
        "status": "approved",
        "safety_factor": request.safety_factor,
        "approved_by": str(current_user.id),
        "approved_at": datetime.utcnow().isoformat(),
        "comment": request.comment
    }

    # 4. 全部材をロック
    await db.execute(text("""
        UPDATE members SET is_locked = true
        WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
    """), {"pid": str(project_id)})

    await db.commit()

    return {
        "status": "approved",
        "safety_factor": request.safety_factor,
        "approved_at": project.settings["approved_at"],
        "approved_by": current_user.email,
        "message": "プロジェクトを承認しました"
    }


@router.post("/{project_id}/revoke-approval")
async def revoke_approval(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    プロジェクトの承認を取り消す（管理者のみ）
    """
    from sqlalchemy import text

    # IDOR対策
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    # 権限チェック: ADMIN以上のみ
    if not has_permission(current_user.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="承認取り消しには管理者権限が必要です"
        )

    # 安全率係数を元に戻す（承認時に乗算した分を除算で復元）。
    # これを行わないと revoke → 再承認 で係数が複利で掛かる（非冪等事故）
    applied_factor = (project.settings or {}).get("safety_factor", 1.0)
    if applied_factor and applied_factor != 1.0:
        await db.execute(text("""
            UPDATE members SET formwork_area = formwork_area / :factor
            WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
              AND formwork_area IS NOT NULL
              AND COALESCE(is_deleted, false) = false
        """), {"pid": str(project_id), "factor": applied_factor})

    # settings を更新
    project.settings = {
        **(project.settings or {}),
        "status": "draft",
        "safety_factor": 1.0,
        "revoked_by": str(current_user.id),
        "revoked_at": datetime.utcnow().isoformat()
    }

    # 全部材のロックを解除
    await db.execute(text("""
        UPDATE members SET is_locked = false
        WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
    """), {"pid": str(project_id)})

    await db.commit()

    return {"status": "draft", "message": "承認を取り消しました"}
