"""
プロジェクト API (認証・IDOR対策済み)
"""
import functools
import math
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from geoalchemy2.shape import to_shape

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
from src.services.harness_v2.ui_pilot import enabled as reading_v2_pilot_enabled, saved_enabled as reading_v2_saved_enabled
from src.core.permissions import Role, has_permission
from src.db.models import (
    Drawing,
    Floor,
    Grid,
    Member,
    MemberSchedule,
    Opening,
    OperationLog,
    Project,
    User,
)
from src.services.member_input_review import build_input_status
from src.services.calculation_constants import QUANTITY_OPTION_CHOICES, QUANTITY_OPTION_ERRORS
from src.services import face_classes, plan_vertical_members, quantity_rules, unplaced_labels
from src.services.watches import SETTING_ANSWERS as WATCH_ANSWERS
from src.services.wall_answers import SETTING_KEY as WALL_ANSWERS
from src.services.watches.import_discards import SETTING_DISCARDS as IMPORT_DISCARDS
from src.services.watches.import_discards import SETTING_DISCARDS_OMITTED as IMPORT_DISCARDS_OMITTED
from src.services.watches.wall_answer_asks import SETTING_ASKS as WALL_ANSWER_ASKS
from src.services.watches.drawing_words import SETTING_OWNERS as DRAWING_WORDS_OWNER
from src.services.watches.drawing_words import SETTING_WORDS as DRAWING_WORDS
from src.services.watches.fixes import SETTING_FIXES as WATCH_FIXES
from src.services.reading.sections import SETTING_SECTIONS as SECTION_READINGS
from src.services.reading.sections import SETTING_SECTIONS_OMITTED as SECTION_READINGS_OMITTED
from src.services.calculation_staleness import (
    QUANTITY_SETTING_KEYS,
    mark_stale,
    stale_reason_for_settings,
)
from src.services.operation_log_service import (
    ACTION_PROJECT_DELETE,
    build_entry,
    log_operations,
    log_org_event,
    plain_value,
)

router = APIRouter()

# 応答の settings から外す保護するキー（2026-11-18・残作業 03 の記録量の判断）。図面の文字の手がかり（drawing_words）は
# 岐阜で約 141KB（うち壁の帯 90KB）あり、案件を開く度・設定を保存する度に丸ごと送っていた。画面はこの記録を使わない
# （frontend に参照 0）。見張り・答えの棚は DB から読む。保存は保護するキーとして前の値を残すので、応答から外しても記録は
# 失われない（DB の移行なし）。図面ごとの最新の読む依頼（drawing_words_owner・同日 §4 の 3）も画面は使わない。
# 断面の図の読み（section_readings・2026-11-28 W5 の (5)）も同じ（画面は使わない・取込だけが書く・頁 60 まで）
RESPONSE_OMITTED_SETTINGS = (DRAWING_WORDS, DRAWING_WORDS_OWNER, SECTION_READINGS, SECTION_READINGS_OMITTED)


def _settings_for_response(settings: dict | None) -> dict | None:
    """案件の設定の応答用の写し（DB の記録はそのまま）"""
    if not settings:
        return settings
    return {key: value for key, value in settings.items() if key not in RESPONSE_OMITTED_SETTINGS}


# 案件全体に効く操作の action_type（2026-08-03 段階4 是正）。
# 提出する数字を最も大きく動かす操作（承認・取消・安全率の変更）が
# 監査ログに1行も残っていなかった。settings は JSON の上書きなので、
# 承認→取消→再承認を繰り返すと過去の承認者・時刻がどこにも残らない。
ACTION_APPROVE = "APPROVE"
ACTION_REVOKE_APPROVAL = "REVOKE_APPROVAL"
ACTION_SETTINGS_UPDATE = "SETTINGS_UPDATE"


class DrawingPageReviewRequest(BaseModel):
    drawing_id: UUID
    page: int = Field(strict=True, ge=1)
    status: Literal["pending", "reviewed", "excluded", "failed"]
    note: str = Field(default="", strict=True, max_length=2000)


class DrawingCoverageRequest(BaseModel):
    fingerprint: str
    checked: bool = Field(strict=True)
    note: str = Field(default="", strict=True, max_length=5000)
    pages: list[DrawingPageReviewRequest] | None = Field(default=None, max_length=10000)


async def _coverage_project(db, project_id, org_id, *, for_update=False):
    statement = select(Project).where(Project.id == project_id, Project.organization_id == org_id)
    if for_update:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    project = (await db.execute(statement)).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


@router.get("/{project_id}/drawing-coverage")
async def get_drawing_coverage(project_id: UUID, db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user), org_id: UUID = Depends(get_current_org_id)):
    from src.services.drawing_coverage_review import project_drawing_coverage
    project = await _coverage_project(db, project_id, org_id)
    return await project_drawing_coverage(db, project)


@router.post("/{project_id}/drawing-coverage")
async def confirm_drawing_coverage(project_id: UUID, body: DrawingCoverageRequest,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id), _editable=Depends(require_project_editable)):
    from src.services.drawing_coverage_review import project_drawing_coverage, validate_page_reviews
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=403, detail="図面全体を確認する権限がありません")
    project = await _coverage_project(db, project_id, org_id, for_update=True)
    # Re-check after locking, so approval concurrent with review cannot be bypassed.
    if (project.settings or {}).get("status") == "approved":
        raise HTTPException(status_code=409, detail="確定済み案件の図面確認は変更できません。先に確定を解除してください")
    coverage = await project_drawing_coverage(db, project)
    if body.fingerprint != coverage["fingerprint"]:
        raise HTTPException(status_code=409, detail="照合中に図面・部材または確認記録が変わりました。全体照合を読み直してください")
    if body.pages is None:
        raise HTTPException(status_code=422, detail="頁ごとの状態と根拠が必要です。図面確認画面を更新してください")
    try:
        pages = validate_page_reviews(coverage, [row.model_dump(mode="json") for row in body.pages],
                                      checked=body.checked, note=body.note)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    before = (project.settings or {}).get("drawing_coverage_review")
    record = {"version": 2, "source_fingerprint": coverage["source_fingerprint"],
              "checked": body.checked, "pages": pages, "note": body.note.strip(),
              "reviewed_by": str(current_user.id), "reviewed_at": datetime.utcnow().isoformat()}
    project.settings = {**(project.settings or {}), "drawing_coverage_review": record}
    await log_operations(db, [build_entry(user_id=current_user.id, project_id=project_id,
        action_type="DRAWING_COVERAGE_REVIEW", target_table="projects", target_id=project_id,
        target_name=project.name, old_value={"drawing_coverage_review": before},
        new_value={"drawing_coverage_review": record})])
    return await project_drawing_coverage(db, project)


class ProjectCreate(BaseModel):
    """プロジェクト作成リクエスト"""
    name: str
    description: str | None = None
    # 拾いの基準（2026-08-10 P0）。'design'=設計図（構造寸法）＝組向け／'shop'=施工図＝職人向け。
    # 既定は design（見積の入口は設計図しか無い段階が普通のため）。
    # 作成時に人が宣言する＝後から「この案件はどちらの図面から拾ったか」を推測しないための入口
    quantity_basis: Literal["design", "shop"] = "design"


def _wkt(geometry) -> str | None:
    if geometry is None:
        return None
    try:
        return to_shape(geometry).wkt
    except Exception:
        return None


def _member_openings(m) -> list["MemberOpeningResponse"]:
    """部材に同梱する開口（S9・描画/目視検算用）。eager load 済み前提"""
    return [
        MemberOpeningResponse(
            id=o.id, type=o.type, name=o.name,
            shape=o.shape, diameter=o.diameter,
            width=o.width, height=o.height,
            offset_x=o.offset_x, offset_z=o.offset_z,
            area=o.area,
        ) for o in (m.openings or [])
    ]


class MemberOpeningResponse(BaseModel):
    """部材レスポンスに同梱する開口（描画・目視検算用の読み取り専用・S9）"""
    id: UUID
    type: str
    name: str | None = None
    shape: str | None = None
    diameter: float | None = None
    width: float
    height: float
    offset_x: float
    offset_z: float
    area: float | None = None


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
    grid_id_x: UUID | None = None
    grid_id_y: UUID | None = None
    offset_x: float = 0.0
    offset_y: float = 0.0
    offset_z: float = 0.0
    formwork_area: float | None = None
    formwork_area_sfcgal: float | None = None
    geometry: str | None = None  # WKT Polygon for 2D canvas rendering
    is_locked: bool = False
    is_confirmed: bool = False
    input_status: dict | None = None
    is_anchor: bool = False
    relative_x: float | None = None
    relative_y: float | None = None
    pickup_order: int | None = None
    confidence_score: float | None = None
    integrity_status: str | None = None
    needs_review: bool = False
    review_reason: str | None = None  # S1-3: 計算エラー理由
    # 耐圧盤・土間の底面型枠ポリシー（2026-08-06 S3・'exclude' | None=自動）。
    # プロジェクト読込に載せないと、保存済みの「底面不要」印が再読込で
    # 消えたように見え、人が同じ判断を入れ直す羽目になる
    bottom_face_policy: str | None = None
    formwork_type: str | None = None
    location_type: str | None = None
    # 面ごとの型枠の区分（部材ごとの指定。None＝指定なし・2026-11-11）
    side_class: str | None = None
    bottom_class: str | None = None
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
    # 開口（2026-08-07 S9）。2D/3D キャンバスの開口描画コードは以前から実装済みだが、
    # プロジェクト読込に開口が載っておらず一度も動いていなかった（配線修理）。
    # 「入れたのに映らない」は控除漏れを人が目視で見つける手段を奪う
    openings: list[MemberOpeningResponse] = []
    # ソフト削除（2026-08-11 是正）。画面はゴミ箱方式で、削除済みも受け取って
    # 取り消し線で表示し復元ボタンを出す（SpreadsheetTable / SafetySection）。
    # 応答にこの列が無かったため、削除しても再読込で「生きている部材」として
    # 戻って見え、復元ボタンも出なかった（積算からは除外されるので数量は正しい）
    is_deleted: bool = False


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
    reading_v2_pilot: bool = False
    reading_v2_saved: bool = False
    settings: dict | None = None  # S1-E: 打込み金物手間等
    # 要再計算（2026-08-03 段階4-6）。null なら保存値と入力が一致している。
    # 画面ヘッダーの「⚠ 要再計算」バッジはこの2つだけを見る
    # （合計値の一致を画面側で判定させない＝判定の正典をサーバに1本化する）
    calculation_stale_at: datetime | None = None
    calculation_stale_reason: str | None = None
    # 拾いの基準（2026-08-10 P0）。'design'=設計図（構造寸法）／'shop'=施工図
    quantity_basis: str = "design"
    # 同じ現場の対になる案件（設計図案件⇔施工図案件・未設定は None）
    related_project_id: UUID | None = None


class ProjectUpdate(BaseModel):
    """プロジェクト更新リクエスト（S1-E）"""
    name: str | None = None
    description: str | None = None
    settings: dict | None = None
    # 省略は旧クライアント、null は保存前に金物設定が無かったことを表す。
    expected_embedded_hardware: list[dict] | None = None
    # 拾いの基準の訂正用（作成時の選び間違いを直せる必要がある）。
    # 変更は監査ログに残す。数量計算の入力ではないため要再計算は立てない
    quantity_basis: Literal["design", "shop"] | None = None
    # 現場の対の紐付け。None での上書き（紐付け解除）と「未指定」を区別するため、
    # 適用判定は model_fields_set で行う
    related_project_id: UUID | None = None

    @field_validator("settings")
    @classmethod
    def validate_quantity_settings(cls, value):
        if value is None:
            return value
        value = dict(value)
        for key, label in (("small_opening_threshold_m2", "小開口の控除下限"),
                           ("slope_top_n", "傾斜上面の勾配閾値"),
                           ("wall_carried_top_floor_band_m", "壁付きの梁の上面を数えない床の高さの帯")):
            threshold = value.get(key)
            if threshold is not None:
                try:
                    numeric = float(threshold)
                except (TypeError, ValueError):
                    raise ValueError(f"{label}は0以上の有限の数値で指定してください")
                if isinstance(threshold, bool) or not math.isfinite(numeric) or numeric < 0:
                    raise ValueError(f"{label}は0以上の有限の数値で指定してください")
                value[key] = numeric
        # 安全率（2026-11-19・決まりの一覧の試験で見つけた穴）。承認（POST .../approve）は 0.5〜2.0 だけを受けるのに、
        # ここは何でも保存でき、区分ごとの合計（face_classes）がその値を掛けていた。承認と同じ範囲にそろえる
        factor = value.get("safety_factor")
        if factor is not None:
            try:
                numeric = float(factor)
            except (TypeError, ValueError):
                numeric = math.nan
            if isinstance(factor, bool) or not math.isfinite(numeric) or not (0.5 <= numeric <= 2.0):
                raise ValueError("安全率は 0.5〜2.0 の数値で指定してください")
            value["safety_factor"] = numeric
        # 小口の選択は廃止した（数量は基準で決まり、この値を読まない）。古い画面が送っても
        # 失敗させない。ただし壊れた値は入れない
        if value.get("edge_face_policy") not in (None, "include", "exclude"):
            raise ValueError("小口の扱いは「拾う」または「拾わない」を選択してください")
        # 積算の設定（2026-11-11）。決めた値だけを受け付ける（計算は不正値を既定として読むので、
        # 保存を許すと画面と計算の扱いが食い違う）。null はそのキーを外して既定に戻す（update_project）。
        # 別の階の判定は真偽値だけ（1 や "false" は受けない）
        for key, choices in QUANTITY_OPTION_CHOICES.items():
            option = value.get(key)
            if option is None:
                continue
            valid = (isinstance(option, bool) if key == "cross_floor_contacts"
                     else isinstance(option, str) and option in choices)
            if not valid:
                raise ValueError(QUANTITY_OPTION_ERRORS[key])
        # 伏図の柱・壁の階（取込の設定・2026-11-11）。決めた値だけを受け付ける。null は既定（自動）へ戻す
        vertical = value.get(plan_vertical_members.SETTING_KEY)
        if vertical is not None and vertical not in plan_vertical_members.CHOICES:
            raise ValueError(plan_vertical_members.SETTING_ERROR)
        # 「なぜそう決めたか」のメモ（決まり先行方式の段 0・2026-11-19）。一覧にある決まりのキーだけ。null はメモを外す
        if quantity_rules.RULE_REASONS_KEY in value:
            value[quantity_rules.RULE_REASONS_KEY] = quantity_rules.validate_rule_reasons(
                value[quantity_rules.RULE_REASONS_KEY])
        return value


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
            # 一覧は **必ず DB の現在値**を答える（2026-08-03 段階4-6）。
            # 既定では、同じセッションが既に読み込んだ Project は識別マップから
            # そのまま返り、その後に別経路（要再計算の印は UPDATE 文で立てる）で
            # 変わった列が反映されない。1リクエスト1セッションの本番では起きないが、
            # セッションを共有する経路（テスト用クライアント）では
            # 「印は立っているのに一覧は『計算済み』」という**古い表示**が出る。
            # 表示の正しさが仕事の画面なので、ここは常に DB を正とする。
            .execution_options(populate_existing=True)
        )
        projects = result.scalars().all()
    except Exception:
        raise

    project_list = []
    for p in projects:
        # 階数
        floor_count = len(p.floors)

        # 部材数（削除済みを除く＝エディタ表示と同じ母集団）
        member_count = sum(
            1 for f in p.floors for m in f.members if not getattr(m, 'is_deleted', False)
        )

        # 詳細・帳票と同じ読取ゲートを通す。独自合算でNULLや不足入力を復活させない。
        from src.services.calculation_service import CalculationService
        quantities = await CalculationService.calculate_project_formwork(db, p.id, save_history=False)
        completion = quantities["completion"]
        has_calculation = completion["calculated_count"] > 0
        if not has_calculation:
            calc_status = "not_calculated"
        elif p.calculation_stale_at is not None:
            calc_status = "outdated"
        elif completion["status"] == "partial":
            calc_status = "partial"
        else:
            calc_status = "calculated"

        project_list.append({
            "id": p.id,
            "name": p.name,
            "description": p.description,
            "created_at": p.created_at,
            "updated_at": getattr(p, 'updated_at', None),
            "floor_count": floor_count,
            "member_count": member_count,
            "total_formwork_area": quantities["total_formwork_area"] if has_calculation else None,
            "total_concrete_volume": quantities["total_concrete_volume"] if has_calculation else None,
            "calculation_status": calc_status,
            "completion": completion,
            # 一覧のバッジに「なぜ古いのか」を出す（理由の無い警告は押し流される）
            "calculation_stale_at": p.calculation_stale_at,
            "calculation_stale_reason": p.calculation_stale_reason,
            # 拾いの基準（2026-08-10 P0）。一覧バッジで設計図/施工図を常時見せる
            "quantity_basis": p.quantity_basis,
            "related_project_id": p.related_project_id,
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
        # 拾いの基準（設計図/施工図）は作成時に人が宣言する（2026-08-10 P0）
        quantity_basis=project_in.quantity_basis,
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
        quantity_basis=project.quantity_basis,
        related_project_id=project.related_project_id,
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
            selectinload(Project.floors).selectinload(Floor.members)
            .selectinload(Member.openings),  # S9: キャンバスの開口描画用
            selectinload(Project.floors).selectinload(Floor.grids)
        )
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = p_result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    from src.services.member_evidence_review import attach_evidence_source_contexts
    await attach_evidence_source_contexts(
        db, [member for floor in project.floors for member in floor.members],
        project.id, include_unresolved=True,
    )

    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        created_at=project.created_at,
        settings=_settings_for_response(project.settings),
        reading_v2_pilot=reading_v2_pilot_enabled(project.id),
        reading_v2_saved=reading_v2_saved_enabled(project.id),
        calculation_stale_at=project.calculation_stale_at,
        calculation_stale_reason=project.calculation_stale_reason,
        quantity_basis=project.quantity_basis,
        related_project_id=project.related_project_id,
        floors=[
            FloorResponse(
                id=f.id,
                name=f.name,
                elevation=f.elevation,
                # 階高（2026-08-11 是正）。DB には保存されているのに応答へ積んでおらず、
                # 画面の階設定が常に空欄＝「未設定」に見えていた（人は入力が消えたと思い
                # 何度も入れ直す／内訳書の支保工区分の警告と食い違う）
                story_height=f.story_height,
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
                        grid_id_x=m.grid_id_x,
                        grid_id_y=m.grid_id_y,
                        offset_x=m.offset_x or 0.0,
                        offset_y=m.offset_y or 0.0,
                        offset_z=m.offset_z or 0.0,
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
                        bottom_face_policy=m.bottom_face_policy,
                        formwork_type=m.formwork_type.value if m.formwork_type else None,
                        location_type=m.location_type.value if m.location_type else None,
                        side_class=m.side_class,
                        bottom_class=m.bottom_class,
                        source_drawing_id=m.source_drawing_id,
                        source_page=m.source_page,
                        source_bbox=m.source_bbox,
                        ai_extracted=m.ai_extracted,
                        properties=m.properties,
                        is_confirmed=build_input_status(m, project.quantity_basis)["is_confirmed"],
                        input_status=build_input_status(m, project.quantity_basis),
                        openings=_member_openings(m),
                        is_deleted=bool(m.is_deleted),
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
    _editable=Depends(require_project_editable),
):
    """プロジェクトを更新（S1-E: settings 含む）"""
    # 権限チェック: MEMBER以上（2026-08-10 敵対レビュー是正）。
    # 作成・削除・承認には元からあるのに更新だけ無く、閲覧専用ユーザーが
    # 名前・案件設定・拾いの基準を書き換えられる状態だった
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="プロジェクトを更新する権限がありません"
        )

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

    # 現場の対の紐付けの**検証を先に**行う（2026-08-10 敵対レビュー是正:
    # 変更を ORM へ載せた後に検証クエリを打つと、autoflush が載せ済みの変更を
    # 先に flush し得る＝拒否したはずの更新の一部が残る形。検証→変更の順に固定）。
    # 「未指定」と「None での解除」は model_fields_set で区別する
    # UIはsettings全体を返すため同値は許すが、承認記録の作成・改変は専用APIだけ。
    for managed_key in ("status", "approved_by", "approved_at", "calculation_scope_review", "drawing_coverage_review"):
        if (project_in.settings is not None and managed_key in project_in.settings
                and project_in.settings[managed_key] != (project.settings or {}).get(managed_key)):
            raise HTTPException(status_code=422,
                                detail=f"{managed_key} は承認・取消操作でのみ変更できます")

    link_requested = "related_project_id" in project_in.model_fields_set
    if link_requested:
        rid = project_in.related_project_id
        if rid is not None:
            if rid == project_id:
                raise HTTPException(status_code=400,
                                    detail="自分自身を対の案件にはできません")
            # 紐付け先も **同じ組織** に限る（他社案件への紐付け＝情報漏えいの入口を作らない）。
            # 存在しない場合と他組織の場合を応答で区別しない（一覧可能性を漏らさない）
            rel = (await db.execute(
                select(Project.id).where(Project.id == rid)
                .where(Project.organization_id == org_id))).scalar_one_or_none()
            if rel is None:
                raise HTTPException(status_code=404,
                                    detail="紐付け先の案件が見つかりません")

    if project_in.name is not None:
        project.name = project_in.name
    if project_in.description is not None:
        project.description = project_in.description

    # 拾いの基準の訂正（2026-08-10 P0）。宣言の変更＝出力物の意味が変わるため
    # 監査ログに残す（下の SETTINGS_UPDATE と同じ器に相乗り）。
    # 数量計算の入力ではないので要再計算は立てない。
    # 承認済み案件は入口の require_project_editable が409で止める＝承認後に基準を
    # 直したい場合は承認取消→訂正→再承認（他の訂正と同じ経路）が正
    basis_change: dict | None = None
    if (project_in.quantity_basis is not None
            and project_in.quantity_basis != project.quantity_basis):
        basis_change = {"old": {"quantity_basis": project.quantity_basis},
                        "new": {"quantity_basis": project_in.quantity_basis}}
        project.quantity_basis = project_in.quantity_basis

    # 紐付けの変更も監査対象（2026-08-10 敵対レビュー是正: 基準は記録されるのに
    # 紐付けは無記録だった）。値は UUID を文字列化して残す
    link_change: dict | None = None
    if link_requested and project.related_project_id != project_in.related_project_id:
        link_change = {
            "old": {"related_project_id":
                    str(project.related_project_id) if project.related_project_id else None},
            "new": {"related_project_id":
                    str(project_in.related_project_id) if project_in.related_project_id else None},
        }
        project.related_project_id = project_in.related_project_id

    # 案件設定のうち **数量計算の入力**（安全率・打込み金物）が変わったら
    # 「要再計算」を立てる（2026-08-03 段階4-6）。
    # ここで印を立てないと、画面は「✓ 計算済み」のまま古い数量を出し続ける。
    # 名前・説明だけの変更や、同じ値での保存し直しでは立てない
    # （意味の無いバッジを出すと、本物の警告まで無視されるようになる）。
    stale_reason = None
    quantity_setting_change: dict | None = None
    if project_in.settings is not None:
        # 行の鍵を取ってから今の設定を読み直す（2026-11-12 見張りの段 2 のレビュー）。処理担当が書く保護するキー
        # （取込の記録 import_discards・図面の文字の手がかり drawing_words）と、専用の入口が書く答え・区分は、読んだ後に
        # 別の取引が書いていることがある。最初に読んだ古い写しから戻すと、それが黙って消える
        fresh = (await db.execute(select(Project.settings).where(Project.id == project.id)
                                  .with_for_update())).scalar_one_or_none()
        before = dict(fresh or {})
        if ("embedded_hardware" in project_in.settings
                and "expected_embedded_hardware" in project_in.model_fields_set
                and before.get("embedded_hardware") != project_in.expected_embedded_hardware):
            raise HTTPException(
                status_code=409,
                detail="別の画面で打込み金物が変更されました。再読込して数量を確認し、もう一度入力してください。",
            )
        merged = {**before, **project_in.settings}
        # 積算の設定の null は「既定に戻す」。キーを外す（null を保存すると、計算は既定で読むのに
        # 画面には値があるように見える）。要再計算と監査は外した前後を比べる
        for key in (*QUANTITY_OPTION_CHOICES, plan_vertical_members.SETTING_KEY, quantity_rules.RULE_REASONS_KEY):
            if key in project_in.settings and project_in.settings[key] is None:
                merged.pop(key, None)
        # 取込が残した「伏図の柱・壁の階」の候補は、画面から書き換えない
        # （画面が持っている古い写しで、取込が後から書いた候補を上書きしない）
        decided_key = plan_vertical_members.SUGGESTION_KEY
        # 型枠の区分の一覧と決まり（2026-11-11）は、専用の入口（PUT /projects/{id}/face-classes）からだけ書く。
        # 画面のあちこちが設定の全体を送り返すので、古い写しで一覧や決まりが黙って戻らないようにする
        # 読取確認で「対象外にする」と決めた符号（dismissed_labels）も同じ理由で、専用の入口からだけ書く
        # 見落としの疑いへの人の答え（watch_answers・2026-11-12）も同じ（PUT /projects/{id}/watch/answers）。
        # 壁の区間への人の答え（wall_answers・2026-11-19 段A の A-2）も同じ（PUT /projects/{id}/wall-answers）。
        # 壁の答えから作れなかった区間の記録（wall_answer_asks・段A の A-5）は、計算の前の壁を作る処理だけが書く。
        # 取込で捨てた物の記録（import_discards）は取込だけが書く。図面の文字の手がかり（drawing_words）は
        # 図面の文字を読む処理だけが書く（図面ごとの最新の読む依頼 drawing_words_owner も、読む依頼の受付だけが書く）。見張りで直した記録（watch_fixes・2026-11-13）は、見張りの「直す」「取り消す」
        # だけが部材の変更と同じ取引で書く（古い写しで記録が消えると、取り消せなくなる）
        for protected_key in (decided_key, face_classes.SETTING_CLASSES, face_classes.SETTING_RULES,
                              unplaced_labels.SETTING_DISMISSED, WATCH_ANSWERS, IMPORT_DISCARDS,
                              IMPORT_DISCARDS_OMITTED, DRAWING_WORDS,
                              DRAWING_WORDS_OWNER, WATCH_FIXES, WALL_ANSWERS, WALL_ANSWER_ASKS,
                              SECTION_READINGS, SECTION_READINGS_OMITTED):
            if protected_key in before:
                merged[protected_key] = before[protected_key]
            else:
                merged.pop(protected_key, None)
        project.settings = merged
        stale_reason = stale_reason_for_settings(before, project.settings)

        # 数量計算の入力になる設定（安全率・打込み金物）の変更は
        # 監査対象（2026-08-03 段階4 是正）。部材1本の幅の変更は記録されるのに、
        # 全体に効く設定が「誰が・いつ・いくつからいくつへ」を残さないのは
        # 監査として筋が通らない。値が変わったキーだけを前後で記録する。
        # 伏図の柱・壁の階は取込の設定。数量は取り込み直すまで変わらないので要再計算の印は立てないが、
        # 誰が・いつ変えたかは同じ器で残す
        changed = {
            key: (before.get(key), project.settings.get(key))
            for key in (*QUANTITY_SETTING_KEYS, plan_vertical_members.SETTING_KEY)
            if before.get(key) != project.settings.get(key)
        }
        if changed:
            quantity_setting_change = {
                "old": {k: v[0] for k, v in changed.items()},
                "new": {k: v[1] for k, v in changed.items()},
            }

    if stale_reason:
        await db.flush()
        marked_at = await mark_stale(db, project_id, stale_reason)
        # セッションは expire_on_commit=False。ORM 側を揃えないと、
        # 直後の再クエリが同一オブジェクトを返して**応答だけ古い値**になる
        project.calculation_stale_at = marked_at
        project.calculation_stale_reason = stale_reason

    # 拾いの基準・現場の対の変更も同じ SETTINGS_UPDATE の器で記録する
    # （「誰が・いつ・どちらからどちらへ」＝出力物の意味の変更履歴）
    for extra in (basis_change, link_change):
        if extra:
            if quantity_setting_change is None:
                quantity_setting_change = {"old": {}, "new": {}}
            quantity_setting_change["old"].update(extra["old"])
            quantity_setting_change["new"].update(extra["new"])

    try:
        if quantity_setting_change:
            # log_operations が commit を担う（記録に失敗したら設定変更ごと巻き戻る）
            await db.flush()
            await log_operations(db, [build_entry(
                user_id=current_user.id,
                project_id=project_id,
                action_type=ACTION_SETTINGS_UPDATE,
                target_table="projects",
                target_id=project_id,
                target_name=project.name,
                old_value=quantity_setting_change["old"],
                new_value=quantity_setting_change["new"],
            )])
        else:
            await db.commit()
    except IntegrityError:
        # 紐付け先の存在チェックと commit の間に相手案件が削除された競合（2026-08-10
        # 敵対レビュー是正）。素通しすると未翻訳の 500 になり、利用者には
        # 「システムが壊れた」に見える。事実（相手が消えた）をそのまま伝える
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="紐付け先の案件が削除されました。画面を再読み込みしてください")

    # 再クエリ（commit後は selectinload が無効になるため）
    result2 = await db.execute(
        select(Project)
        .options(
            selectinload(Project.floors).selectinload(Floor.members)
            .selectinload(Member.openings),  # S9: レスポンス構築で開口を同梱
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
        settings=_settings_for_response(project.settings),
        calculation_stale_at=project.calculation_stale_at,
        calculation_stale_reason=project.calculation_stale_reason,
        quantity_basis=project.quantity_basis,
        related_project_id=project.related_project_id,
        floors=[
            FloorResponse(
                id=f.id,
                name=f.name,
                elevation=f.elevation,
                # 階高（2026-08-11 是正）。DB には保存されているのに応答へ積んでおらず、
                # 画面の階設定が常に空欄＝「未設定」に見えていた（人は入力が消えたと思い
                # 何度も入れ直す／内訳書の支保工区分の警告と食い違う）
                story_height=f.story_height,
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
                        bottom_face_policy=m.bottom_face_policy,
                        formwork_type=m.formwork_type.value if m.formwork_type else None,
                        location_type=m.location_type.value if m.location_type else None,
                        side_class=m.side_class,
                        bottom_class=m.bottom_class,
                        source_drawing_id=m.source_drawing_id,
                        source_page=m.source_page,
                        source_bbox=m.source_bbox,
                        ai_extracted=m.ai_extracted,
                        properties=m.properties,
                        openings=_member_openings(m),
                        is_deleted=bool(m.is_deleted),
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
    _editable=Depends(require_project_editable),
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

    # ------------------------------------------------------------
    # 削除の証跡を org_audit_logs へ残す（2026-08-06 S6）
    # operation_logs は projects への CASCADE で案件ごと消えるため、
    # 「誰がいつどの案件を消したか」はこの1枚にしか残らない。
    # 消える内容の要約は削除前にしか数えられないので、ここで先に集める
    # ------------------------------------------------------------
    detail = await _build_delete_detail(db, project)
    project_name = project.name

    await db.delete(project)
    await db.flush()
    # 挿入と削除は同一トランザクション（挿入に失敗したら削除ごと巻き戻る）
    await log_org_event(
        db,
        organization_id=org_id,
        user_id=current_user.id,
        action_type=ACTION_PROJECT_DELETE,
        project_id=project_id,
        project_name=project_name,
        detail=detail,
    )

    return {"message": "削除しました"}


# 削除記録に部材一覧まで残す上限。これを超える案件は counts のみ
# （JSONB 1行が MB 級に膨れて閲覧APIごと重くなるのを防ぐ）
_DELETE_DETAIL_MEMBER_LIMIT = 5000


async def _build_delete_detail(db: AsyncSession, project: Project) -> dict:
    """削除で消える内容の要約を作る（件数サマリ＋作成者/作成日＋部材一覧）

    部材一覧は「消した案件に何がいくつ入っていたか」を後から検証する最後の手掛かり。
    面積は保存値（A式=formwork_area / B式=formwork_area_sfcgal）をそのまま写す。
    採用値ロジック（ロック/コア/特殊の分岐）をここに複製すると系統が割れるので、
    どちらの列かを明示した生の値だけを残す。
    """
    floor_count = (await db.execute(
        select(func.count(Floor.id)).where(Floor.project_id == project.id)
    )).scalar_one()
    member_count = (await db.execute(
        select(func.count(Member.id))
        .join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == project.id)
    )).scalar_one()
    grid_count = (await db.execute(
        select(func.count(Grid.id))
        .join(Floor, Grid.floor_id == Floor.id)
        .where(Floor.project_id == project.id)
    )).scalar_one()
    opening_count = (await db.execute(
        select(func.count(Opening.id))
        .join(Member, Opening.member_id == Member.id)
        .join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == project.id)
    )).scalar_one()
    schedule_count = (await db.execute(
        select(func.count(MemberSchedule.id))
        .where(MemberSchedule.project_id == project.id)
    )).scalar_one()
    drawing_count = (await db.execute(
        select(func.count(Drawing.id)).where(Drawing.project_id == project.id)
    )).scalar_one()
    # 何件の人手修正記録が道連れに消えるか（CASCADE で消えること自体は設計どおり）
    oplog_count = (await db.execute(
        select(func.count(OperationLog.id))
        .where(OperationLog.project_id == project.id)
    )).scalar_one()

    members_detail = None
    if member_count <= _DELETE_DETAIL_MEMBER_LIMIT:
        rows = (await db.execute(
            select(Floor.name, Member.name, Member.type,
                   Member.formwork_area, Member.formwork_area_sfcgal)
            .join(Floor, Member.floor_id == Floor.id)
            .where(Floor.project_id == project.id)
            .order_by(Floor.name, Member.name)
        )).all()
        members_detail = [
            {
                "floor": floor_name,
                "name": member_name,
                "type": plain_value(member_type),
                "area_a": area_a,
                "area_b": area_b,
            }
            for floor_name, member_name, member_type, area_a, area_b in rows
        ]

    # この案件を「現場の対」として参照している案件（2026-08-10 敵対レビュー是正）。
    # 削除すると参照元の related_project_id は DB の SET NULL で外れる（設計どおり）が、
    # その変更は承認済みガードも監査ログも通らない。唯一書ける場所がこの削除証跡なので、
    # 「どの案件の対が外れたか」をここに名指しで残す（後から突き合わせを辿れるように）
    related_from = [
        {"id": str(rid), "name": rname}
        for rid, rname in (await db.execute(
            select(Project.id, Project.name)
            .where(Project.related_project_id == project.id)
        )).all()
    ]

    return {
        "counts": {
            "floors": floor_count,
            "members": member_count,
            "grids": grid_count,
            "openings": opening_count,
            "schedules": schedule_count,
            "drawings": drawing_count,
            "operation_logs": oplog_count,
        },
        "project_created_by": str(project.created_by) if project.created_by else None,
        "project_created_at": (project.created_at.isoformat()
                               if project.created_at else None),
        # 削除で対が外れる案件の名指し（空リスト=どこからも参照されていない）
        "related_from": related_from,
        # 部材5,000件超は counts のみ（None）。件数と上限をここに残して
        # 「一覧が無い」が仕様か欠損かを後から区別できるようにする
        "members": members_detail,
        "members_omitted": members_detail is None,
    }


# =============================================================================
# Phase 9: 承認（ロック）機能
# =============================================================================


class ScopeReviewRequest(BaseModel):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def nonempty_reason(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("基準外の採用数量を確認した根拠を記録してください")
        return value


class ApproveRequest(BaseModel):
    """プロジェクト承認リクエスト"""
    safety_factor: float = 1.0  # 安全率係数（デフォルト1.0=補正なし）
    comment: str = ""           # 承認コメント
    scope_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    scope_review: ScopeReviewRequest | None = None


@router.get("/{project_id}/calculation-scope")
async def get_calculation_scope(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    from src.services.calculation_scope_review import project_calculation_scope
    project = (await db.execute(select(Project).where(
        Project.id == project_id, Project.organization_id == org_id))).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return await project_calculation_scope(db, project)


class RevokeRequest(BaseModel):
    """承認取消リクエスト（本文は任意。旧承認の救済にだけ使う）"""

    # 旧方式（2026-08-03 段階4-3 以前）の承認は元値を退避していないため、
    # 安全率を割り戻せない。それでも「承認を解除する経路が1本も無い」状態は
    # 案件が永久に編集不能になることを意味する（実測: PUT も DELETE も
    # スナップショット復元も承認済みガードで 409＝DB 直叩き以外に出口が無い）。
    # 数量を推測で動かさない代わりに、**数量はそのまま**で確定だけ解除する
    # 出口を、人が明示的に選んだ場合に限り開ける。
    keep_quantities_as_is: bool = False


# 同時実行が DB 側で弾かれたときの SQLSTATE。
#   40001 serialization_failure … REPEATABLE READ 以上で「他が先に更新した」
#   40P01 deadlock_detected
# 既定の接続は REPEATABLE READ（src/db/session.py）なので、承認 API を同時に2本叩くと
# 先着が commit した時点で後発の SELECT ... FOR UPDATE がこの状態で落ちる。
# **安全側には倒れている**（後発は丸ごと巻き戻るので係数は二度掛からない）が、
# そのままだと利用者には 500 に見える＝何が起きたか分からない。
# 「同時に承認された」という事実に翻訳して返す。
_CONCURRENT_UPDATE_SQLSTATES = {"40001", "40P01"}


def _is_concurrent_update_error(exc: Exception) -> bool:
    orig = getattr(exc, "orig", None)
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code in _CONCURRENT_UPDATE_SQLSTATES


_CONCURRENT_DETAIL = (
    "他の操作が同時に同じプロジェクトの承認状態を変更したため、処理を中止しました"
    "（数量は変更していません）。画面を再読み込みして現在の状態を確認してください"
)


def _translate_concurrent_update(fn):
    """同時更新の DB エラーを 409 に翻訳する（500 のまま返さない）

    500 は「何が起きたか分からない」という報告で、この製品では
    「数量が壊れたのかどうか分からない」に直結する。実際には巻き戻っていて
    数量は無事なので、その事実をそのまま返す。
    """
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except DBAPIError as exc:
            if _is_concurrent_update_error(exc):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail=_CONCURRENT_DETAIL,
                ) from exc
            raise
    return wrapper


@router.post("/{project_id}/approve")
@_translate_concurrent_update
async def approve_project(
    project_id: UUID,
    request: ApproveRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    プロジェクトを承認して確定（ロック）する

    - 承認直前の全状態を提出版スナップショットとして凍結する
    - 安全率係数を適用する（承認直前の元値を部材ごとに退避してから乗算）
    - ステータスを「approved」にし、全部材に is_locked_by_approval=true を立てる
      （人手ロック is_locked は触らない・2026-08-03 段階4-4）

    ## 二重承認の防止（2026-08-03 段階4-3）
    旧実装は行ロックを取らずに settings を読むだけで判定していたため、承認 API を
    同時に2本叩くと両方が「未承認」を見て通り、安全率が2回掛かった（×1.21）。
    ここでは `SELECT ... FOR UPDATE` でプロジェクト行を排他ロックし、
    さらに apply_approval_lock 側の冪等トークン（is_locked_by_approval）でも
    二重適用を止める（二重の防波堤・どちらか一方が破れても係数は1回しか乗らない）。

    ## トランザクション境界
    スナップショット作成 → 元値退避＋安全率適用 → settings 更新 を
    **1つのトランザクション**で行い、最後に一度だけ commit する。
    途中で例外が出れば全部巻き戻る（「数量だけ1.1倍で未承認」を作らない）。
    """
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    # IDOR対策: organization_id でフィルタリング。
    # with_for_update(): 同一プロジェクトへの承認要求を直列化する（二重承認の防止）
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
        .with_for_update()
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

    # 既に承認済みかチェック。
    # 上の with_for_update() で行を掴んでから読んでいるので、同時実行の2本目は
    # 1本目の commit を待ってからこの行を評価する＝必ず「承認済み」を見る
    if project.settings and project.settings.get("status") == "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="このプロジェクトは既に承認済みです"
        )

    # 監査ログの「変更前」。settings を上書きする前に控える
    _prev_status = (project.settings or {}).get("status")
    _prev_factor = (project.settings or {}).get("safety_factor", 1.0)

    # 安全率は数量を直接動かす値なので入口で範囲を検める。
    # 0 や負値を通すと数量が消える・符号が反転する（提出物が壊れる）
    if not (0.5 <= request.safety_factor <= 2.0):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"安全率係数は 0.5〜2.0 の範囲で指定してください（受信値: {request.safety_factor}）",
        )

    # 入力と保存数量の一致・開口配置を確認してから提出版を作る。
    # 警告付き出力とは異なり、承認はその数量を確定・凍結する操作。
    from src.services.calculation_staleness import staleness_of
    from src.services.opening_input_review import project_opening_placement_issues
    placement_issues = await project_opening_placement_issues(db, project_id)
    if placement_issues:
        raise HTTPException(
            status_code=422,
            detail=f"壁の開口位置が未解決です（{len(placement_issues)}件）。"
                   "開口一覧で重複・壁の範囲外の寸法と位置を修正し、再計算してください",
        )
    if staleness_of(project):
        raise HTTPException(
            status_code=422,
            detail="入力変更後の数量が未計算です。積算を再実行し、数量を確認してから承認してください",
        )

    from src.services.calculation_scope_review import project_calculation_scope
    scope = await project_calculation_scope(db, project)
    blockers = [issue for issue in scope["issues"] if issue["level"] == "blocker"]
    if blockers:
        first = blockers[0]
        raise HTTPException(status_code=422, detail=(
            f"確定前に解決が必要です（{len(blockers)}件）: "
            f"{first['member_name'] or '案件'} — {first['message_ja']}。{first['hint_ja']}"))
    if ((request.scope_fingerprint is not None and request.scope_fingerprint != scope["fingerprint"])
            or (request.scope_review and request.scope_review.fingerprint != scope["fingerprint"])):
        raise HTTPException(status_code=409,
            detail="確認後に入力・数量・計算根拠が変わりました。対応範囲を再読み込みし、確認し直してください")
    if scope["summary"]["requires_scope_review"] and not request.scope_review:
        raise HTTPException(status_code=422,
            detail="自動計算の対応範囲外・未確定の扱いがあります。対象と採用数量を検算し、根拠を記録してから承認してください")
    scope_record = {
        "version": scope["version"], "fingerprint": scope["fingerprint"],
        "adopted_basis": scope["adopted_basis"], "issues": scope["issues"],
        "reason": request.scope_review.reason if request.scope_review else None,
        "reviewed_by": str(current_user.id), "reviewed_at": datetime.utcnow().isoformat(),
        # 承認の時の見張りの結果と区切りの値（承認の後は答えを書けないので、帳票の未確定の文の元を残す）
        "watch": scope.get("watch"),
    }

    # 0. 提出版スナップショット（2026-07-29 フェーズ3-4）:
    #    承認＝元請へ提出する数量の確定。後日の変更契約・数量紛争で参照する証跡として
    #    承認直前の全状態を凍結する（復元も可能）。失敗時は承認を中止（証跡なき確定を作らない）
    from src.db.models import Snapshot
    from src.services.snapshot_service import SnapshotService
    _submit_data = await SnapshotService.build_project_data(db, project_id)
    _submit_data["calculation_scope_review"] = scope_record
    db.add(Snapshot(
        project_id=project_id,
        name=f"提出版 ({datetime.utcnow().strftime('%Y-%m-%d')})",
        description=f"承認（安全率 {request.safety_factor}）時点の提出数量の凍結。承認者: {current_user.email}",
        data=_submit_data,
    ))
    await db.flush()

    # 1. 元値の退避 ＋ 安全率の適用 ＋ 承認ロック（1文・冪等トークン付き）。
    #
    #    旧実装にあった「採用値を formwork_area へ確定コピー」は削除した（2026-08-03 段階4-3）。
    #    あのコピーは承認が is_locked を立てることで採用系統が locked に切り替わる前提の
    #    辻褄合わせで、A式の値（formwork_area）を破壊するうえ承認取消でも戻らなかった。
    #    承認ロックを is_locked_by_approval へ分離した結果、採用系統は承認の前後で
    #    変わらなくなり（採用規則が見るのは is_locked だけ）、コピー自体が不要になった。
    #    ＝承認の瞬間に数量が動かない、という保証をコピーではなく構造で得ている。
    lock_result = await SpatialCalculationServiceV2.apply_approval_lock(
        db, project_id, request.safety_factor
    )

    # 2. settings を更新
    project.settings = {
        **(project.settings or {}),
        "status": "approved",
        "safety_factor": request.safety_factor,
        "approved_by": str(current_user.id),
        "approved_at": datetime.utcnow().isoformat(),
        "comment": request.comment,
        "calculation_scope_review": scope_record,
    }

    # 3. 承認そのものを監査ログへ1件追記する（2026-08-03 段階4 是正）。
    #    settings は上書きなので、承認→取消→再承認を繰り返すと
    #    過去の承認者・時刻・安全率がどこにも残らなかった。
    #    log_operations が同じトランザクションで commit する
    #    ＝「記録に失敗したのに承認だけ残る」を作らない。
    #
    # 4. ここまでを1回の commit で確定する。
    #    途中で例外が出た場合は何も残らない（数量だけ動いて未承認、を作らない）
    await db.flush()
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=project_id,
        action_type=ACTION_APPROVE,
        target_table="projects",
        target_id=project_id,
        target_name=project.name,
        old_value={"status": _prev_status, "safety_factor": _prev_factor},
        new_value={"status": "approved", "safety_factor": request.safety_factor,
                   "locked_member_count": lock_result["locked_count"],
                   "comment": request.comment, "calculation_scope_review": scope_record},
    )])

    return {
        "status": "approved",
        "safety_factor": request.safety_factor,
        "locked_member_count": lock_result["locked_count"],
        "approved_at": project.settings["approved_at"],
        "approved_by": current_user.email,
        "message": "プロジェクトを承認しました"
    }


@router.post("/{project_id}/revoke-approval")
@_translate_concurrent_update
async def revoke_approval(
    project_id: UUID,
    body: RevokeRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    プロジェクトの承認を取り消す（管理者のみ）

    承認時に退避した元値を**代入で書き戻す**（除算で戻さない・2026-08-03 段階4-3）。
    承認由来のロックだけを解除し、**人が個別に掛けたロック（is_locked）は残す**（段階4-4）。
    旧実装は条件なしで全部材の is_locked を false にしていたため、人が確定させた値の
    ロックまで外れ、次の再計算でその値が黙って上書きされていた。
    """
    from sqlalchemy import func

    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    # IDOR対策 ＋ 承認との直列化（承認と取消が同時に走っても順番に評価される）
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
        .with_for_update()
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

    settings_now = project.settings or {}
    applied_factor = settings_now.get("safety_factor", 1.0) or 1.0
    body = body or RevokeRequest()

    # 旧方式（2026-08-03 段階4-3 以前）の承認は元値を退避していない。
    # 割り戻しは float の往復で元値に戻らないうえ、掛かっていない部材まで縮める。
    # **推測で金額を動かさない**ため、代入で戻せない承認は自動では戻さない。
    frozen_count = (await db.execute(
        select(func.count()).select_from(Member).join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == project_id)
        .where(Member.is_locked_by_approval.is_(True))
    )).scalar_one()

    # 2026-08-03 段階4 是正: 部材が1件も無い案件を安全率≠1.0 で承認すると
    # frozen_count は必然的に 0 になる（凍結する行が無い）。旧判定はこれを
    # 「不変性対応より前の承認」と誤認し、**新しい承認なのに**事実と違う理由で
    # 409 を返していた。承認済みのため PUT も DELETE もスナップショット復元も
    # 409 になり、API から draft に戻す経路が1本も無い袋小路になっていた（実測）。
    # 部材が0件なら安全率が乗った数量はそもそも存在しない＝そのまま解除してよい。
    member_count = (await db.execute(
        select(func.count()).select_from(Member).join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == project_id)
    )).scalar_one()

    is_legacy_approval = (
        settings_now.get("status") == "approved"
        and frozen_count == 0
        and member_count > 0
        and applied_factor != 1.0
    )
    if is_legacy_approval and not body.keep_quantities_as_is:
        # 2026-08-03 段階4 是正: 旧実装はここで「提出版スナップショットから
        # 復元してください」と案内していたが、その復元
        # （POST /api/snapshots/{id}/restore）は require_snapshot_project_editable が
        # 承認済みを 409 で弾くため**実行できない**。案内された手順が構造的に
        # 不可能なままだと、利用者は出口の無い 409 を読み続けることになる。
        # 実行できる出口を名指しする。
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"この承認は不変性対応（2026-08-03）より前に行われたため、"
                f"承認直前の元値が部材ごとに記録されていません。"
                f"安全率 {applied_factor} を推測で割り戻すと数量が壊れるため、"
                f"自動では元に戻せません。"
                f"数量を現在の値（安全率 {applied_factor} が乗ったまま）で据え置いて"
                f"確定だけ解除する場合は、この API を "
                f'{{"keep_quantities_as_is": true}} を付けて再実行してください。'
                f"解除後に積算を再実行すれば、保存値は係数のかかっていない値へ戻ります"
            ),
        )

    release_result = await SpatialCalculationServiceV2.release_approval_lock(db, project_id)

    # settings を更新（safety_factor は 1.0 に戻す＝保存値からも係数が消えているため）
    new_settings = {
        **settings_now,
        "status": "draft",
        "safety_factor": 1.0,
        "revoked_by": str(current_user.id),
        "revoked_at": datetime.utcnow().isoformat()
    }
    if is_legacy_approval:
        # 「割り戻していない」事実を settings にも残す（黙って 1.0 にしない）。
        # この案件の保存値には旧安全率が乗ったままである、という申し送り。
        new_settings["legacy_safety_factor_left_in_quantities"] = applied_factor
    project.settings = new_settings

    # 承認取消も監査対象（2026-08-03 段階4 是正）。
    # 部材1本の幅の変更は記録されるのに、全体に効く安全率の解除が記録されないのは
    # 監査として筋が通らない。log_operations が同じトランザクションで commit する。
    await db.flush()
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=project_id,
        action_type=ACTION_REVOKE_APPROVAL,
        target_table="projects",
        target_id=project_id,
        target_name=project.name,
        old_value={"status": settings_now.get("status"), "safety_factor": applied_factor},
        new_value={"status": "draft", "safety_factor": 1.0,
                   "released_member_count": release_result["released_count"],
                   "quantities_left_as_is": bool(is_legacy_approval)},
    )])

    return {
        "status": "draft",
        "released_member_count": release_result["released_count"],
        "quantities_left_as_is": bool(is_legacy_approval),
        "message": (
            "承認を取り消しました（旧承認のため数量は据え置きです。"
            "積算を再実行すると係数のかかっていない値へ戻ります）"
            if is_legacy_approval else "承認を取り消しました"
        ),
    }
