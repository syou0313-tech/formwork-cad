"""
部材 API (認証・IDOR対策済み)
"""
import json
from typing import Literal, get_args
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from geoalchemy2 import WKTElement
from geoalchemy2.shape import to_shape
from pydantic import BaseModel
from shapely.geometry import box
from sqlalchemy import or_, select, text
from sqlalchemy import update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_floor_editable,
    require_member_editable,
)
from src.config import settings
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Grid, Member, User
from src.db.queries.spatial_queries import MEMBER_WRITABLE_PREDICATE
from src.services.formwork_classification_service import (
    DEFAULT_FORMWORK_TYPE,
    FormworkClassificationService,
)
from src.services.master_data_service import MasterDataService
from src.services.operation_log_service import (
    build_entry,
    log_operations,
    member_snapshot,
    plain_value,
)
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

router = APIRouter()

# 監査ログ（operation_logs）の target_table / action_type。
# 人が数量を直した記録が残らない経路を作らないため、部材の書き込みは
# すべて log_operations() で記録してから commit する（2026-08-03 段階4-5）
AUDIT_TABLE = "members"
ACTION_INSERT = "INSERT"
ACTION_UPDATE = "UPDATE"
ACTION_DELETE = "DELETE"
# 部材を1本動かすと、接続している梁・大梁の幅と位置が自動で追随する
# （update_member の Parametric Deformation）。人が触っていない部材の寸法が
# 変わる以上、これも記録に残す。人の操作(UPDATE)と区別できるよう別の action_type にする
ACTION_AUTO_ADJUST = "AUTO_ADJUST"

# 自動追随で書き換わり得る列。前後の値を同じ列集合で取る
_DEFORM_FIELDS = ("name", "width", "depth", "pos_x", "pos_y")


# 全部材型（計算エンジン estimation_service の14部材型 + 特殊型枠7種と完全一致させる。
# ここに無い型は API の作成/更新/レスポンス検証で 422/500 になり「編集できない部材」が生まれる）
MemberType = Literal[
    # コア14部材型
    'COL', 'GIR', 'BEM', 'WAL', 'SLB', 'STR', 'FND', 'FGB', 'RWL', 'PAR', 'PIT',
    'DOM', 'EVE', 'HRW',
    # 特殊型枠7種（檀社長社内フォーマットの特殊型枠セクション）
    'MIZ', 'KMB', 'JTK', 'YDS', 'LAS', 'UCH', 'SUC',
    # その他・開口
    'OTH', 'OPN',
]

# 型枠区分（檀社長社内フォーマット用・2026-05-12 追加）
FormworkTypeLiteral = Literal['NORMAL', 'EXPOSED']
LocationTypeLiteral = Literal['FOUNDATION', 'ABOVE_GROUND', 'EQUIPMENT_FOUNDATION']


def _resolved_location_type(member_type: str, requested: str | None) -> str:
    """新規部材の部位区分。未指定なら部材型から機械判定する（正典は1箇所）

    区分の判定規則を members.py に書き写すと、取込経路（import_pipeline_service）と
    手入力経路で「同じ FND なのに区分が違う」が起きる。判定は
    FormworkClassificationService だけが持ち、ここは呼ぶだけにする。
    """
    if requested is not None:
        return requested
    return FormworkClassificationService.location_type_for(member_type).value


def _resolved_formwork_type(requested: str | None) -> str:
    """新規部材の仕上げ区分。打放（EXPOSED）は判定根拠が未確定なので自動判定しない"""
    return requested if requested is not None else DEFAULT_FORMWORK_TYPE.value


# ============================================================
# 寸法の受け入れ範囲（2026-08-03 段階4-7）
# ============================================================
# ⚠ **暫定値（仮）**。これは積算基準ではない。
#
# 何を弾くためのものか:
#   「建物の部材として物理的にあり得ない値」だけ。実際に起きるのは
#   (a) 単位の取り違え ── 画面が mm 表記だった頃の癖で 900 と打つ（＝幅 900 m）
#   (b) 桁の打ち間違い ── 0.8 のつもりで 80
#   のどちらか。どちらも黙って通すと、面積が 1000 倍になった数字が
#   そのまま内訳書と提出金額に乗る。
#
# 何を弾かないか:
#   「この部材型にこの断面は妥当か」という積算・構造上の判断はしていない。
#   上限を下回っていることは正しさの保証ではない。
#
# 単位は m（DB・API・画面すべて m。2026-08-03 に画面の mm 表記を廃止）。
# 下限は常に 0 ＝ 負の寸法を拒否する。0 自体は「未入力」として通す
#   （MasterDataService.resolve_dimensions がマスター値で補完する既存挙動。
#    dev DB にも YDS の width=0 / JTK の height=0 が実在する）。
#
# 上限の根拠は dev DB の実測最大に十分な余裕を足した値:
#   実測 COL 高 28.0m / GIR 幅 9.1m / SLB 厚 0.18m / WAL 高 3.0m（2026-08-03 実測）
# 現場ごとに合わなければ環境変数 MEMBER_DIMENSION_MAX_M（JSON）で上書きする。
_DIMENSION_FIELDS = ("width", "depth", "height")

_DIMENSION_LABELS_JA = {"width": "幅", "depth": "奥行", "height": "高さ"}

# 既定の上限（m）。"*" が全部材型の既定、部材型キーはその型だけの上書き。
# width / depth は平面のバウンディングボックスの寸法（梁ならスパンが入る）ため
# 断面寸法として狭く縛らない。height だけは部材型ごとに意味が決まるので絞れる。
_DEFAULT_DIMENSION_MAX_M: dict[str, dict[str, float]] = {
    # 建物の平面・高さとして取り得ない値だけを切る既定
    "*": {"width": 200.0, "depth": 200.0, "height": 100.0},
    # 柱: 断面 5m 超・階高 50m 超は建物ではない
    "COL": {"width": 5.0, "depth": 5.0, "height": 50.0},
    # 大梁・小梁: height は梁せい
    "GIR": {"height": 5.0},
    "BEM": {"height": 5.0},
    # スラブ: height はスラブ厚
    "SLB": {"height": 2.0},
    # 壁・擁壁: height は1層ぶんの壁高さ
    "WAL": {"height": 30.0},
    "RWL": {"height": 30.0},
    # 基礎・基礎梁
    "FND": {"height": 10.0},
    "FGB": {"height": 10.0},
    # 階段・パラペット
    "STR": {"height": 20.0},
    "PAR": {"height": 5.0},
}


def _load_dimension_max() -> dict[str, dict[str, float]]:
    """既定表に MEMBER_DIMENSION_MAX_M（JSON）を重ねた上限表を作る

    書式が壊れていれば起動時に落とす。黙って既定値へ戻すと
    「設定したつもりの上限が効いていない」状態が誰にも見えなくなる。
    """
    merged = {t: dict(limits) for t, limits in _DEFAULT_DIMENSION_MAX_M.items()}
    raw = (settings.MEMBER_DIMENSION_MAX_M or "").strip()
    if not raw:
        return merged
    try:
        override = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"MEMBER_DIMENSION_MAX_M は JSON で指定してください: {e}") from e
    if not isinstance(override, dict):
        raise ValueError('MEMBER_DIMENSION_MAX_M は {"部材型": {"列名": 上限}} の形で指定してください')
    for member_type, limits in override.items():
        if not isinstance(limits, dict):
            raise ValueError(f"MEMBER_DIMENSION_MAX_M['{member_type}'] は列名→上限の辞書にしてください")
        for field, value in limits.items():
            if field not in _DIMENSION_FIELDS:
                raise ValueError(
                    f"MEMBER_DIMENSION_MAX_M で指定できる列は "
                    f"{', '.join(_DIMENSION_FIELDS)} のみです（受信: {field}）"
                )
            if not isinstance(value, int | float) or isinstance(value, bool) or value <= 0:
                raise ValueError(
                    f"MEMBER_DIMENSION_MAX_M['{member_type}']['{field}'] は正の数にしてください"
                    f"（受信: {value}）"
                )
            merged.setdefault(member_type, {})[field] = float(value)
    return merged


DIMENSION_MAX_M = _load_dimension_max()


def dimension_max_for(member_type: str, field: str) -> float:
    """部材型 × 列の上限(m)。型別の指定が無ければ全体の既定を使う"""
    return DIMENSION_MAX_M.get(member_type, {}).get(
        field, DIMENSION_MAX_M["*"][field]
    )


def _validate_dimensions(
    member_type: str,
    width: float | None,
    depth: float | None,
    height: float | None,
    *, index: int | None = None,
) -> None:
    """寸法が受け入れ範囲に収まっているか確かめる（範囲外は 400 で拒否）

    None は「指定なし」として通す（更新でも既存値を消さない既存挙動）。
    拒否するときは必ず「なぜ拒否したか・正しい単位は何か」を本文に書く。
    黙って丸めたり切り捨てたりはしない（推測で数量を動かさないため）。
    """
    where = f"{index + 1} 件目の部材: " if index is not None else ""
    for field, value in zip(_DIMENSION_FIELDS, (width, depth, height), strict=True):
        if value is None:
            continue
        label = _DIMENSION_LABELS_JA[field]
        if value < 0:
            raise HTTPException(
                status_code=400,
                detail=f"{where}{label} に負の値は指定できません（受信値: {value} m）",
            )
        limit = dimension_max_for(member_type, field)
        if value > limit:
            hint = ""
            # mm のつもりで打った値なら、そうと分かるように正解を添える。
            # 100 未満（例: スラブ厚 5）は mm 取り違えではなく単なる桁間違いなので、
            # 「5 mm なら 0.005」のような意味のない助言を出さない
            if value >= 100 and value / 1000.0 <= limit:
                hint = f" mm で入力していませんか（{value} mm なら {value / 1000.0:g} と入力）。"
            raise HTTPException(
                status_code=400,
                detail=(
                    f"{where}{label} は 0〜{limit:g} m の範囲で指定してください"
                    f"（受信値: {value} m / 部材型 {member_type}）。"
                    f"寸法の単位は m です。{hint}"
                    "この範囲は物理的にあり得ない値を弾くための暫定値であり、"
                    "積算基準ではありません（MEMBER_DIMENSION_MAX_M で変更できます）"
                ),
            )


class MemberCreate(BaseModel):
    """部材作成リクエスト"""
    type: MemberType
    name: str
    width: float | None = None
    height: float | None = None
    depth: float | None = None
    # Parametric Inputs
    grid_id_x: UUID | None = None
    grid_id_y: UUID | None = None
    offset_x: float = 0.0
    offset_y: float = 0.0
    offset_z: float = 0.0
    # Absolute Inputs (Fallback/Result)
    pos_x: float = 0
    pos_y: float = 0
    pos_z: float = 0
    geometry: str | None = None # WKT Polygon (Optional)
    is_confirmed: bool = False
    is_locked: bool = False
    is_deleted: bool = False
    # 型枠区分（檀社長社内フォーマット用）
    # 未指定(None)の扱いは経路で分かれる。
    #   新規作成 → FormworkClassificationService で部材型から機械判定する。
    #             固定既定 'ABOVE_GROUND' のままだと、手で足した FND が
    #             取込由来の FND と別区分になり、同じ基礎部材に別単価が当たる
    #             （location_type は内訳書の単価キー CORE:{formwork_type}:{location_type}）
    #   更新     → 保存済みの値を残す（指定漏れで人が決めた区分を消さない）
    formwork_type: FormworkTypeLiteral | None = None
    location_type: LocationTypeLiteral | None = None
    # 部材固有の属性（2026-08-01 段階1-2）。階段の step_count / riser / tread 等。
    # 未指定(None)は「変更しない」＝既存値を消さない。空にするなら明示的に {} を送る
    # （画面は部材全体を PUT で送り返すため、指定漏れで段数が消えると数量が黙って減る）
    properties: dict | None = None
    # 要レビュー（2026-08-06）。未指定(None)=「今回は触っていない」＝既存値を残す。
    # 人がこの経路で立てた/書いた場合は review_source='human' が刻まれ、積算が消さない。
    # False で閉じると理由と出所も消える（システム管理へ返す）
    needs_review: bool | None = None
    review_reason: str | None = None
    # 耐圧盤・土間の底面型枠ポリシー（2026-08-06 S3）。
    # 'exclude'=底面の型枠を計上しない（捨てコン直打ち・人間の判断）。
    # 未指定(None)は「今回は触っていない」＝既存値を残す（更新経路）／NULL=自動（新規作成）。
    # 自動へ戻す操作は一括更新API（bottom_face_policy: null）で行う
    bottom_face_policy: Literal['exclude'] | None = None


class MemberResponse(BaseModel):
    """部材レスポンス"""
    id: UUID
    type: MemberType
    name: str
    width: float | None = None
    height: float | None = None
    depth: float | None = None
    
    # Parametric Info
    grid_id_x: UUID | None = None
    grid_id_y: UUID | None = None
    offset_x: float = 0.0
    offset_y: float = 0.0
    offset_z: float = 0.0

    # Absolute Coordinates (Calculated by DB if parametric)
    pos_x: float
    pos_y: float
    pos_z: float

    # Anchor System
    is_anchor: bool = False
    relative_x: float | None = None
    relative_y: float | None = None
    pickup_order: int | None = None
    confidence_score: float | None = None

    formwork_area: float | None = None
    formwork_area_sfcgal: float | None = None
    effective_area: float | None = None
    geometry: str | None = None  # WKT
    rebar_size: str | None = None
    is_confirmed: bool
    is_locked: bool
    is_deleted: bool
    needs_review: bool = False
    review_reason: str | None = None
    # 耐圧盤・土間の底面型枠ポリシー（'exclude' | None=自動＝計上する）
    bottom_face_policy: str | None = None
    # 型枠区分（檀社長社内フォーマット用）
    formwork_type: FormworkTypeLiteral = 'NORMAL'
    location_type: LocationTypeLiteral = 'ABOVE_GROUND'
    # 図面出所（2026-07-30 フェーズ3-3 視覚トレーサビリティ）
    # 「この部材はどの図面の何頁のどこから読んだか」＋取込時のAI読取値。
    # 手入力・DXF取込は None＝辿れないことをそのまま返す
    source_drawing_id: UUID | None = None
    source_page: int | None = None
    source_bbox: list[float] | None = None
    ai_extracted: dict | None = None
    # 部材固有の属性（階段の段数・蹴上・踏面等）
    properties: dict | None = None


# ============================================================
# ヘルパー関数: IDOR対策用
# ============================================================

async def verify_floor_access(
    db: AsyncSession,
    floor_id: UUID,
    org_id: UUID
) -> Floor:
    """階へのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Floor)
        .options(selectinload(Floor.project))
        .where(Floor.id == floor_id)
    )
    floor = result.scalar_one_or_none()

    if not floor:
        raise HTTPException(status_code=404, detail="Floor not found")

    if floor.project.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Floor not found")

    return floor


async def verify_member_access(
    db: AsyncSession,
    member_id: UUID,
    org_id: UUID
) -> Member:
    """部材へのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Member)
        .options(selectinload(Member.floor).selectinload(Floor.project))
        .where(Member.id == member_id)
    )
    member = result.scalar_one_or_none()

    if not member:
        raise HTTPException(status_code=404, detail="Member not found")

    if member.floor.project.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Member not found")

    return member


async def verify_grid_refs(
    db: AsyncSession,
    floor_id: UUID,
    grid_id_x: UUID | None,
    grid_id_y: UUID | None,
) -> None:
    """部材が指す通り芯が**その部材と同じ階のもの**であることを確かめる

    ## なぜ要るか（2026-08-03 段階5 実測で発見）
    grid_id_x / grid_id_y は MemberCreate の任意項目で、着手時の実測では
    **どこでも検証していなかった**。他組織の通り芯IDをそのまま入れて
    POST /api/floors/{自社の階}/members が 200 で通り、DB には
    「B社の部材が A社の通り芯を FK で参照する」行が残った（実測 PLANT）。

    実害は参照そのものではなく、被害者側で起きること:
      - A社が自社の通り芯を消せない（DELETE /api/grids/{id} が 409
        「この通り芯を参照している部材があるため削除できません」を返すが、
        A社の画面にはその部材が存在しない＝原因が永久に見えない）
      - A社が自社の**案件を削除できない**（members_grid_id_x_fkey の
        ForeignKeyViolation で 500・案件が残る）
    どちらも A 社側の操作を B 社が黙って止められるということで、
    組織の境界が壊れている。

    ## 判定を「同じ階」にした理由
    組織一致だけを見ると、同一組織の**別案件**の通り芯を指す行が作れてしまい、
    上と同じ「消せない案件」が社内で起きる。通り芯は階に属する（Grid.floor_id）ので、
    ドメイン上の正しい不変条件は「同じ階」。組織一致はその帰結として満たされる。

    見つからない場合は 404（他組織の通り芯の存在を漏らさない・既存 IDOR 規約と同じ）。
    """
    wanted = {g for g in (grid_id_x, grid_id_y) if g is not None}
    if not wanted:
        return

    found = set((await db.execute(
        select(Grid.id)
        .where(Grid.id.in_(wanted))
        .where(Grid.floor_id == floor_id)
    )).scalars().all())

    missing = wanted - found
    if missing:
        raise HTTPException(
            status_code=404,
            detail=("指定の通り芯がこの階にありません"
                    f"（{', '.join(sorted(str(m) for m in missing))}）"),
        )


def get_wkt(geometry):
    if geometry is None:
        return None
    try:
        return to_shape(geometry).wkt
    except Exception:
        return str(geometry)


def _member_to_response(m: Member) -> MemberResponse:
    """Member ORM オブジェクトから MemberResponse を構築"""
    return MemberResponse(
        id=m.id,
        type=m.type,
        name=m.name,
        width=m.width,
        height=m.height,
        depth=m.depth,
        grid_id_x=m.grid_id_x,
        grid_id_y=m.grid_id_y,
        offset_x=m.offset_x,
        offset_y=m.offset_y,
        offset_z=m.offset_z,
        pos_x=m.pos_x,
        pos_y=m.pos_y,
        pos_z=m.pos_z,
        is_anchor=m.is_anchor or False,
        relative_x=m.relative_x,
        relative_y=m.relative_y,
        pickup_order=m.pickup_order,
        confidence_score=m.confidence_score,
        formwork_area=m.formwork_area,
        formwork_area_sfcgal=m.formwork_area_sfcgal,
        effective_area=m.effective_area,
        geometry=get_wkt(m.geometry),
        rebar_size=m.rebar_size,
        is_confirmed=m.is_confirmed or False,
        is_locked=m.is_locked or False,
        is_deleted=m.is_deleted or False,
        needs_review=m.needs_review or False,
        review_reason=m.review_reason,
        bottom_face_policy=m.bottom_face_policy,
        formwork_type=(m.formwork_type.value if hasattr(m.formwork_type, 'value') else (m.formwork_type or 'NORMAL')),
        location_type=(m.location_type.value if hasattr(m.location_type, 'value') else (m.location_type or 'ABOVE_GROUND')),
        source_drawing_id=m.source_drawing_id,
        source_page=m.source_page,
        source_bbox=m.source_bbox,
        ai_extracted=m.ai_extracted,
        properties=m.properties,
    )


# ============================================================
# エンドポイント
# ============================================================

@router.get("/floors/{floor_id}/members", response_model=dict)
async def list_members(
    floor_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """階の部材一覧を取得"""
    await verify_floor_access(db, floor_id, org_id)

    result = await db.execute(select(Member).where(Member.floor_id == floor_id))
    members = result.scalars().all()

    return {
        "members": [_member_to_response(m) for m in members],
        "total": len(members)
    }


@router.post("/floors/{floor_id}/members", response_model=MemberResponse)
async def create_member(
    floor_id: UUID,
    member_in: MemberCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
):
    """部材を追加"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を追加する権限がありません"
        )

    floor = await verify_floor_access(db, floor_id, org_id)
    await verify_grid_refs(db, floor_id, member_in.grid_id_x, member_in.grid_id_y)

    # 人が打った値をそのまま検証する（マスター補完前）。補完後に見ると
    # 「打った 900 が補完値に置き換わって通る／メッセージが打った値と違う」が起きる
    _validate_dimensions(
        member_in.type, member_in.width, member_in.depth, member_in.height
    )

    width, depth, height = MasterDataService.resolve_dimensions(
        member_in.name, member_in.type, member_in.width, member_in.depth, member_in.height
    )

    from src.services.orientation_service import OrientationService

    temp_member = Member(
        floor_id=floor_id,
        type=member_in.type,
        name=member_in.name,
        width=width,
        height=height,
        depth=depth,
        pos_x=member_in.pos_x,
        pos_y=member_in.pos_y,
        pos_z=member_in.pos_z
    )

    result = await db.execute(select(Member).where(Member.floor_id == floor_id))
    existing_members = result.scalars().all()

    OrientationService.fix_orientations([temp_member], list(existing_members))

    width = temp_member.width
    height = temp_member.height
    depth = temp_member.depth

    if not member_in.grid_id_x and not member_in.grid_id_y:
        minx = member_in.pos_x - (width or 0) / 2
        maxx = member_in.pos_x + (width or 0) / 2
        miny = member_in.pos_y - (depth or 0) / 2
        maxy = member_in.pos_y + (depth or 0) / 2
        polygon = box(minx, miny, maxx, maxy)
        geometry_element = WKTElement(polygon.wkt, srid=0)
    else:
        geometry_element = None

    member = Member(
        floor_id=floor_id,
        type=member_in.type,
        name=member_in.name,
        width=width,
        height=height,
        depth=depth,
        grid_id_x=member_in.grid_id_x,
        grid_id_y=member_in.grid_id_y,
        offset_x=member_in.offset_x,
        offset_y=member_in.offset_y,
        offset_z=member_in.offset_z,
        pos_x=member_in.pos_x,
        pos_y=member_in.pos_y,
        pos_z=member_in.pos_z,
        geometry=geometry_element,
        is_confirmed=member_in.is_confirmed,
        is_locked=member_in.is_locked,
        is_deleted=member_in.is_deleted,
        formwork_type=_resolved_formwork_type(member_in.formwork_type),
        location_type=_resolved_location_type(member_in.type, member_in.location_type),
        properties=member_in.properties,
        bottom_face_policy=member_in.bottom_face_policy,
    )

    db.add(member)
    # 部材が1本増えれば数量が増える。追加も記録に残す（追加と記録は同じトランザクション）
    await db.flush()
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=floor.project_id,
        action_type=ACTION_INSERT,
        target_table=AUDIT_TABLE,
        target_id=member.id,
        target_name=member.name,
        old_value=None,
        new_value=member_snapshot(member),
    )])
    await db.refresh(member)

    background_tasks.add_task(SpatialCalculationServiceV2.recalculate_member_cluster, db, member.id)

    return _member_to_response(member)


@router.post("/floors/{floor_id}/members/bulk", response_model=list[MemberResponse])
async def bulk_create_members(
    floor_id: UUID,
    members_in: list[MemberCreate],
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
):
    """部材を一括追加 (AI解析結果用)"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を追加する権限がありません"
        )

    floor = await verify_floor_access(db, floor_id, org_id)

    from src.services.orientation_service import OrientationService

    result = await db.execute(select(Member).where(Member.floor_id == floor_id))
    existing_members = result.scalars().all()

    new_members_db = []
    for i, m_in in enumerate(members_in):
        # 何件目が範囲外かを本文に出す（まとめて拒否する以上、直す場所が分からないと
        # 呼び出し側は全件を捨てるしかなくなる）
        _validate_dimensions(
            m_in.type, m_in.width, m_in.depth, m_in.height, index=i
        )
        width, depth, height = MasterDataService.resolve_dimensions(
            m_in.name, m_in.type, m_in.width, m_in.depth, m_in.height
        )

        new_member = Member(
            floor_id=floor_id,
            type=m_in.type,
            name=m_in.name,
            width=width,
            height=height,
            depth=depth,
            pos_x=m_in.pos_x,
            pos_y=m_in.pos_y,
            pos_z=m_in.pos_z,
            is_confirmed=m_in.is_confirmed,
            is_locked=m_in.is_locked,
            is_deleted=m_in.is_deleted,
            formwork_type=_resolved_formwork_type(m_in.formwork_type),
            location_type=_resolved_location_type(m_in.type, m_in.location_type),
            properties=m_in.properties,
            bottom_face_policy=m_in.bottom_face_policy,
        )
        new_members_db.append(new_member)

    OrientationService.fix_orientations(new_members_db, list(existing_members))

    for m in new_members_db:
        minx = m.pos_x - (m.width or 0) / 2
        maxx = m.pos_x + (m.width or 0) / 2
        miny = m.pos_y - (m.depth or 0) / 2
        maxy = m.pos_y + (m.depth or 0) / 2
        polygon = box(minx, miny, maxx, maxy)
        m.geometry = WKTElement(polygon.wkt, srid=0)

    db.add_all(new_members_db)
    await db.flush()
    # 一括追加も1本ごとに記録する（まとめて1行にすると、後から
    # 「どの部材がこの取込で入ったか」を追えなくなる）
    await log_operations(db, [
        build_entry(
            user_id=current_user.id,
            project_id=floor.project_id,
            action_type=ACTION_INSERT,
            target_table=AUDIT_TABLE,
            target_id=m.id,
            target_name=m.name,
            old_value=None,
            new_value=member_snapshot(m),
        )
        for m in new_members_db
    ])

    stmt = select(Floor).where(Floor.id == floor_id)
    result_list = (await db.execute(stmt)).scalar_one_or_none()
    if result_list:
        background_tasks.add_task(
            SpatialCalculationServiceV2.run_full_pipeline,
            db, result_list.project_id
        )

    return [_member_to_response(m) for m in new_members_db]


@router.get("/members/{member_id}", response_model=MemberResponse)
async def get_member(
    member_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材詳細を取得"""
    member = await verify_member_access(db, member_id, org_id)

    return _member_to_response(member)


@router.put("/members/{member_id}", response_model=MemberResponse)
async def update_member(
    member_id: UUID,
    member_in: MemberCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_member_editable),
):
    """部材を更新"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を編集する権限がありません"
        )

    member = await verify_member_access(db, member_id, org_id)
    # 通り芯の参照先は、この部材が居る階のものに限る（create と同じ不変条件）。
    # PUT は部材全体を送り返す経路なので、ここを抜くと更新1回で他階・他組織の
    # 通り芯を指す行が作れてしまう
    await verify_grid_refs(db, member.floor_id, member_in.grid_id_x, member_in.grid_id_y)

    if member.is_locked_by_approval:
        # 承認由来のロックは個別には外せない（案件単位の確定なので revoke-approval で外す）。
        # 入口の require_member_editable が承認済み案件を 409 で止めるため通常は到達しないが、
        # 「承認ロックが人手ロックと同じ手順で外れる」誤解を残さないために明示する
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="この部材は承認（確定）済みの案件に属するため変更できません。"
                   "変更するには先に承認を取り消してください",
        )

    if member.is_locked:
        # ロック解除（is_locked: true→false）だけは許可する。
        # 旧実装は解除リクエストも 403 で拒否する「片道ロック」になっており、
        # 誤ロック時に管理者の全部材一括解除しか戻す手段が無かった。
        if member_in.is_locked is False:
            before = member_snapshot(member)
            member.is_locked = False
            await db.flush()
            # ロック解除も「人が確定を外した」記録として残す
            # （解除した瞬間から他の経路が値を書き換えられるようになるため）
            await log_operations(db, [build_entry(
                user_id=current_user.id,
                project_id=member.floor.project_id,
                action_type=ACTION_UPDATE,
                target_table=AUDIT_TABLE,
                target_id=member.id,
                target_name=member.name,
                old_value=before,
                new_value=member_snapshot(member),
            )])
            await db.refresh(member)
            return _member_to_response(member)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="この部材はロックされています（解除するにはロックを外してください）"
        )

    # 寸法の受け入れ範囲は、部材に触る前に確かめる。
    # 途中まで書き換えてから弾くと、名称だけ変わって寸法が変わらない中途半端な
    # 状態が残る（PUT は部材全体を送り返す経路なので特に起きやすい）
    _validate_dimensions(
        member_in.type, member_in.width, member_in.depth, member_in.height
    )

    # 変更前の値（監査ログ）。書き換える前に取らないと「いくつから」が残らない
    before = member_snapshot(member)

    member.type = member_in.type
    member.name = member_in.name

    member.grid_id_x = member_in.grid_id_x
    member.grid_id_y = member_in.grid_id_y
    member.offset_x = member_in.offset_x
    member.offset_y = member_in.offset_y
    member.offset_z = member_in.offset_z

    member.pos_x = member_in.pos_x
    member.pos_y = member_in.pos_y
    member.pos_z = member_in.pos_z
    
    member.is_confirmed = member_in.is_confirmed
    member.is_locked = member_in.is_locked

    # ソフト削除（2026-08-11 是正）。旧実装はこの列を**一度も代入していなかった**ため、
    # 画面の🗑️（useProjectStore の deleteMember → PUT /api/members/{id} に
    # is_deleted=true を積む経路）が保存されず、「部材をゴミ箱に移動しました」と
    # 出るのにリロードで復活していた。削除したはずの部材は積算にも残り続けるため、
    # 数量は消したつもりの分だけ多いまま元請へ出る（実機で再現確認済み）。
    # **明示的に送られた時だけ**反映する（MemberCreate の既定 False をそのまま
    # 代入すると、削除済み部材の別目的の更新1回で黙って復活する）
    if "is_deleted" in member_in.model_fields_set:
        member.is_deleted = bool(member_in.is_deleted)

    # 型枠区分（檀社長社内フォーマット用）
    # 未指定(None)は「今回は触っていない」＝保存済みの値を残す。
    # 人が区分を変えたら確定印を立てる。立てないと AI 再取込（replace）の
    # DELETE 条件（is_locked=false かつ is_confirmed=false）に引っかかって
    # 削除され、自動判定の既定値で作り直される＝人の判断が黙って消える。
    # 「値が変わったときだけ」に絞る（画面は部材全体を PUT で送り返すため、
    # 寸法だけ直した部材まで確定扱いにすると確定の意味が薄れる）
    _old_ft = str(getattr(member.formwork_type, "value", member.formwork_type) or "")
    _old_lt = str(getattr(member.location_type, "value", member.location_type) or "")
    _new_ft = member_in.formwork_type if member_in.formwork_type is not None else _old_ft
    _new_lt = member_in.location_type if member_in.location_type is not None else _old_lt
    member.formwork_type = _new_ft
    member.location_type = _new_lt
    if (_new_ft != _old_ft or _new_lt != _old_lt) and not member_in.is_confirmed:
        member.is_confirmed = True

    # 底面型枠ポリシー（2026-08-06 S3）。None=触っていない＝保存値を残す。
    # 変えたら確定印を立てる（型枠区分と同じ理由: 再取込の DELETE 条件から
    # 人の判断を守る。立てないと 'exclude' が自動判定値で黙って作り直される）。
    # 自動へ戻す操作（NULL 化）は一括更新 API だけが持つ（この経路の None と衝突するため）
    if (member_in.bottom_face_policy is not None
            and member_in.bottom_face_policy != member.bottom_face_policy):
        member.bottom_face_policy = member_in.bottom_face_policy
        if not member_in.is_confirmed:
            member.is_confirmed = True

    # 部材固有の属性（階段の段数・蹴上・踏面等）。
    # None は「今回は触っていない」＝保存済みの値を残す。金額に効く入力を
    # リクエストの指定漏れで黙って消さないため、消去は明示的な {} だけを受ける
    if member_in.properties is not None:
        member.properties = member_in.properties

    # 要レビュー（2026-08-06）。None=触っていない。人がこの経路で立てた/書いたら
    # 出所 'human' を刻む（積算の HUMAN_REVIEW_PREDICATE が守る）。
    # False で閉じたら理由・出所も下ろす（放置される恒久フラグを作らない）
    if member_in.needs_review is not None:
        member.needs_review = member_in.needs_review
        if member_in.needs_review:
            member.review_source = "human"
        else:
            member.review_source = None
            member.review_reason = None
    # needs_review=False（閉じる）と同時の review_reason は無視する。
    # 適用すると「閉じたのに出所human＋理由あり」の矛盾状態になり、
    # 次の積算で HUMAN_REVIEW_PREDICATE がフラグを立て直してしまう
    if member_in.review_reason is not None and member_in.needs_review is not False:
        member.review_reason = member_in.review_reason
        member.review_source = "human"

    width, depth, height = MasterDataService.resolve_dimensions(
        member_in.name, member_in.type, member_in.width, member_in.depth, member_in.height
    )
    member.width = width
    member.depth = depth
    member.height = height

    # --- Parametric Deformation Logic (Auto-Connectivity) ---
    old_min_x = member.pos_x - (member.width or 0) / 2
    old_max_x = member.pos_x + (member.width or 0) / 2
    old_min_y = member.pos_y - (member.depth or 0) / 2
    old_max_y = member.pos_y + (member.depth or 0) / 2

    # Update Geometry
    if not member_in.grid_id_x and not member_in.grid_id_y and not member_in.geometry:
        minx = member.pos_x - (width or 0) / 2
        maxx = member.pos_x + (width or 0) / 2
        miny = member.pos_y - (depth or 0) / 2
        maxy = member.pos_y + (depth or 0) / 2
        polygon = box(minx, miny, maxx, maxy)
        member.geometry = WKTElement(polygon.wkt, srid=0)
    elif member_in.geometry:
        member.geometry = WKTElement(member_in.geometry, srid=0)
    
    # Check for deformation
    new_min_x = member.pos_x - (member.width or 0) / 2
    new_max_x = member.pos_x + (member.width or 0) / 2
    new_min_y = member.pos_y - (member.depth or 0) / 2
    new_max_y = member.pos_y + (member.depth or 0) / 2

    dx_left = new_min_x - old_min_x
    dx_right = new_max_x - old_max_x
    dy_top = new_min_y - old_min_y 
    dy_bottom = new_max_y - old_max_y

    has_deformation = abs(dx_left) > 1e-4 or abs(dx_right) > 1e-4 or abs(dy_top) > 1e-4 or abs(dy_bottom) > 1e-4

    # 変更と監査ログを同じトランザクションで確定させる（log_operations が commit する）。
    # 記録できなければ 500 とともに寸法変更ごと巻き戻る＝記録の無い変更を残さない
    await db.flush()
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=member.floor.project_id,
        action_type=ACTION_UPDATE,
        target_table=AUDIT_TABLE,
        target_id=member.id,
        target_name=member.name,
        old_value=before,
        new_value=member_snapshot(member),
    )])
    await db.refresh(member)

    if has_deformation and not member_in.geometry:
        eps = 0.05
        # 自動追随で書き換わる前の値を先に控える（後から前後の値を突き合わせるため）。
        # 追随対象は同じ階の梁・大梁だけなので、その範囲を1回の SELECT で取る
        deform_before = {
            str(r.id): {f: plain_value(getattr(r, f)) for f in _DEFORM_FIELDS}
            for r in (await db.execute(text(f"""
                SELECT id, {', '.join(_DEFORM_FIELDS)} FROM members
                WHERE floor_id = :floor AND id != :me AND (type = 'GIR' OR type = 'BEM')
                  AND {MEMBER_WRITABLE_PREDICATE}
            """), {"floor": member.floor_id, "me": member.id})).fetchall()
        }
        deform_after: dict[str, dict] = {}

        async def _deform(sql: str, params: dict) -> None:
            """自動追随を1方向ぶん実行し、書き換わった行を控える

            RETURNING で「実際に書き換わった行」だけを拾う。件数を数えるだけでは
            どの部材が動いたか分からず、監査ログに前後の値を残せない。
            """
            rows = (await db.execute(text(sql), params)).fetchall()
            for r in rows:
                deform_after[str(r.id)] = {
                    f: plain_value(getattr(r, f)) for f in _DEFORM_FIELDS
                }

        # 追随先の部材も **人手ロック / 承認ロック** を尊重する（2026-08-03 段階4-5）。
        # ここだけガードが無く、確定済み・承認済みの梁の幅が
        # 隣の柱を動かしただけで黙って書き換わっていた
        # （書込ガードは常に「人手ロック OR 承認ロック」の OR・段階4-4 の契約）
        _lock_guard = f"AND {MEMBER_WRITABLE_PREDICATE}"
        _returning = f"RETURNING id, {', '.join(_DEFORM_FIELDS)}"

        # RIGHT
        if abs(dx_right) > 1e-4:
            await _deform(f"""
                UPDATE members
                SET
                    width = (pos_x + width/2) - :new_bound,
                    pos_x = (:new_bound + (pos_x + width/2)) / 2,
                    geometry = ST_MakeEnvelope(:new_bound, pos_y - depth/2, pos_x + width/2, pos_y + depth/2, 0)
                WHERE
                    id != :me
                    AND floor_id = :floor
                    AND (type = 'GIR' OR type = 'BEM')
                    AND abs((pos_x - width/2) - :old_bound) < :eps
                    {_lock_guard}
                {_returning}
            """, {"new_bound": new_max_x, "old_bound": old_max_x, "me": member.id, "floor": member.floor_id, "eps": eps})

        # LEFT
        if abs(dx_left) > 1e-4:
            await _deform(f"""
                UPDATE members
                SET
                    width = :new_bound - (pos_x - width/2),
                    pos_x = ((pos_x - width/2) + :new_bound) / 2,
                    geometry = ST_MakeEnvelope(pos_x - width/2, pos_y - depth/2, :new_bound, pos_y + depth/2, 0)
                WHERE
                    id != :me
                    AND floor_id = :floor
                    AND (type = 'GIR' OR type = 'BEM')
                    AND abs((pos_x + width/2) - :old_bound) < :eps
                    {_lock_guard}
                {_returning}
            """, {"new_bound": new_min_x, "old_bound": old_min_x, "me": member.id, "floor": member.floor_id, "eps": eps})

        # BOTTOM
        if abs(dy_bottom) > 1e-4:
            await _deform(f"""
                UPDATE members
                SET
                    depth = (pos_y + depth/2) - :new_bound,
                    pos_y = (:new_bound + (pos_y + depth/2)) / 2,
                    geometry = ST_MakeEnvelope(pos_x - width/2, :new_bound, pos_x + width/2, pos_y + depth/2, 0)
                WHERE
                    id != :me
                    AND floor_id = :floor
                    AND (type = 'GIR' OR type = 'BEM')
                    AND abs((pos_y - depth/2) - :old_bound) < :eps
                    {_lock_guard}
                {_returning}
            """, {"new_bound": new_max_y, "old_bound": old_max_y, "me": member.id, "floor": member.floor_id, "eps": eps})

        # TOP
        if abs(dy_top) > 1e-4:
            await _deform(f"""
                UPDATE members
                SET
                    depth = :new_bound - (pos_y - depth/2),
                    pos_y = ((pos_y - depth/2) + :new_bound) / 2,
                    geometry = ST_MakeEnvelope(pos_x - width/2, pos_y - depth/2, pos_x + width/2, :new_bound, 0)
                WHERE
                    id != :me
                    AND floor_id = :floor
                    AND (type = 'GIR' OR type = 'BEM')
                    AND abs((pos_y + depth/2) - :old_bound) < :eps
                    {_lock_guard}
                {_returning}
            """, {"new_bound": new_min_y, "old_bound": old_min_y, "me": member.id, "floor": member.floor_id, "eps": eps})

        # 自動追随で動いた部材ぶんの記録（人の操作とは別行・別 action_type）。
        # 追随が0件なら entries は空で、commit だけが行われる
        await log_operations(db, [
            build_entry(
                user_id=current_user.id,
                project_id=member.floor.project_id,
                action_type=ACTION_AUTO_ADJUST,
                target_table=AUDIT_TABLE,
                target_id=UUID(mid),
                target_name=(after or {}).get("name"),
                old_value=deform_before.get(mid),
                new_value=after,
                ai_instruction=f"部材 {member.name} の寸法変更に追随して自動調整",
            )
            for mid, after in deform_after.items()
        ])

    background_tasks.add_task(SpatialCalculationServiceV2.recalculate_member_cluster, db, member_id)

    return _member_to_response(member)


@router.delete("/members/{member_id}")
async def delete_member(
    member_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_member_editable),
):
    """部材を削除"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を削除する権限がありません"
        )

    member = await verify_member_access(db, member_id, org_id)

    # 人手ロック・承認由来ロックのどちらでも削除させない（2026-08-03 段階4-4）
    if member.is_locked or member.is_locked_by_approval:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="この部材はロックされています（確定済みの数量は削除できません）"
        )

    # 削除も「消えた事実」と消えた値を残す。削除された部材は後から参照できないので、
    # ここで前の値を残さないと「何本あったはずか」を誰も確かめられなくなる
    removed = member_snapshot(member)
    project_id = member.floor.project_id
    member_name = member.name

    await db.delete(member)
    await db.flush()
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=project_id,
        action_type=ACTION_DELETE,
        target_table=AUDIT_TABLE,
        target_id=member_id,
        target_name=member_name,
        old_value=removed,
        new_value=None,
    )])

    return {"message": "削除しました"}


# ============================================================
# 一括更新
# ============================================================

class BulkUpdateRequest(BaseModel):
    """一括更新リクエスト"""
    member_ids: list[UUID]
    updates: dict  # is_confirmed, is_deleted, needs_review, formwork_type, etc.


# 一括更新で書き換えてよい列と、その値の検証規則。
# 型枠区分は単価が 1.3〜2 倍変わる金額直結の値なので、綴り違い（'FOUNDAION' 等）を
# DB エラー(500)に落とさず 422 で「何が正しいか」を返す
_BULK_BOOL_FIELDS = ("is_confirmed", "is_deleted", "is_locked", "needs_review")
_BULK_ENUM_FIELDS: dict[str, tuple[str, ...]] = {
    "formwork_type": get_args(FormworkTypeLiteral),
    "location_type": get_args(LocationTypeLiteral),
    # 耐圧盤・土間の底面型枠ポリシー（2026-08-06 S3）。数量が減る方向にだけ効く
    "bottom_face_policy": ("exclude",),
}
# NULL（=自動へ戻す）を受け付ける列。formwork_type/location_type は NOT NULL 列なので
# None を通すと DB エラーになる＝nullable な列だけを明示的に列挙する
_BULK_NULLABLE_ENUM_FIELDS = frozenset({"bottom_face_policy"})
_BULK_ALLOWED_FIELDS = set(_BULK_BOOL_FIELDS) | set(_BULK_ENUM_FIELDS) | {"review_reason"}

# 人が値を決め直した列。ここが変わったら「人間が確定させた部材」として印を付ける。
# AI 再取込（replace）の DELETE 条件は is_locked / is_confirmed が両方 false の部材だけを
# 消すので、印が付かないと人が直した型枠区分が再取込で自動判定値へ黙って戻る
# （単価が 1.3〜2 倍変わる値なので、戻ったことに金額で気づく＝手遅れになる）
_HUMAN_DECISION_FIELDS = frozenset(_BULK_ENUM_FIELDS)


def _validate_bulk_updates(updates: dict) -> dict:
    """許可列だけを取り出し、値が列の型に合うことを確かめる"""
    safe: dict = {}
    for key, value in updates.items():
        if key not in _BULK_ALLOWED_FIELDS:
            continue  # 未知のキーは黙って捨てる（既存挙動）
        if key in _BULK_ENUM_FIELDS:
            allowed = _BULK_ENUM_FIELDS[key]
            if value is None and key in _BULK_NULLABLE_ENUM_FIELDS:
                pass  # 指定解除（自動へ戻す）。人が誤操作から戻れる道を残す
            elif value not in allowed:
                raise HTTPException(
                    status_code=422,
                    detail=f"{key} に指定できるのは {', '.join(allowed)} のみです（受信値: {value}）",
                )
        elif key in _BULK_BOOL_FIELDS and not isinstance(value, bool):
            raise HTTPException(
                status_code=422, detail=f"{key} には true / false を指定してください（受信値: {value}）",
            )
        elif key == "review_reason" and value is not None and not isinstance(value, str):
            raise HTTPException(status_code=422, detail="review_reason には文字列を指定してください")
        safe[key] = value
    return safe


@router.patch("/floors/{floor_id}/members/bulk-update")
async def bulk_update_members(
    floor_id: UUID,
    body: BulkUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
):
    """部材を一括更新（レビュー承認・型枠区分の一括変更等）

    型枠区分（普通/打放・基礎部/地上部/設備基礎）はAIが決めない値なので、
    部材表で複数選択して人間がまとめて確定させる導線がここに要る。
    ロック中（人間確定値）の部材は対象外＝黙って書き換えない。

    型枠区分を変えた部材には is_confirmed=true を同時に立てる。
    立てないと AI 再取込（replace）の DELETE 条件
    （is_locked=false かつ is_confirmed=false）に引っかかって削除され、
    人が決めた区分が自動判定値で作り直される＝黙って元に戻る。
    呼び出し側が is_confirmed を明示している場合はその指定を尊重する。
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を更新する権限がありません",
        )

    floor = await verify_floor_access(db, floor_id, org_id)

    safe_updates = _validate_bulk_updates(body.updates)
    if not safe_updates:
        raise HTTPException(status_code=422, detail="更新可能なフィールドがありません")
    if not body.member_ids:
        raise HTTPException(status_code=422, detail="対象の部材が指定されていません")

    # 人が決めた値を再取込から守る印。明示指定があるならそちらを優先する
    # （「確定を外す」という操作を潰さないため）
    if _HUMAN_DECISION_FIELDS & set(safe_updates) and "is_confirmed" not in safe_updates:
        safe_updates["is_confirmed"] = True

    # 要レビューの出所印（2026-08-06）。この経路は人間の操作卓なので、
    # 人が立てた要レビュー（または理由文の記入）には 'human' を刻む。
    # 積算は 'human' のフラグを消さない（spatial_queries.HUMAN_REVIEW_PREDICATE）。
    # 人が needs_review=false で閉じたら出所も NULL へ戻す（システム管理に返す）。
    if safe_updates.get("needs_review") is True or safe_updates.get("review_reason"):
        safe_updates["review_source"] = "human"
    elif safe_updates.get("needs_review") is False:
        safe_updates["review_source"] = None

    # 変更前の値（監査ログ）。ロック中で除外される部材も含めて引き、
    # 実際に書き換わった ID だけを後で突き合わせる
    # safe_updates のキーは _BULK_ALLOWED_FIELDS で検証済み＝実在する列だけ
    audit_fields = ("name",) + tuple(safe_updates.keys())
    before_rows = (await db.execute(
        select(Member).where(
            Member.floor_id == floor_id, Member.id.in_(body.member_ids)
        )
    )).scalars().all()
    before_by_id = {m.id: member_snapshot(m, audit_fields) for m in before_rows}

    # ORM の update を使う（Enum 列に文字列を渡しても型が解決される。
    # 生SQLの text() だと enum 列への代入で型キャストを自前で書く必要がある）
    result = await db.execute(
        sa_update(Member)
        .where(
            Member.floor_id == floor_id,
            Member.id.in_(body.member_ids),
            # ロック済みは人間確定値。一括操作で巻き込まない
            or_(Member.is_locked.is_(False), Member.is_locked.is_(None)),
            # 承認由来のロック（案件確定）も同じく巻き込まない。
            # ルート入口の require_floor_editable が承認済み案件を 409 で止めるので
            # 通常は到達しないが、ロックの意味を1箇所でしか守らない状態にしない
            # （書込ガードは常に「人手ロック OR 承認ロック」の OR・2026-08-03 段階4-4）
            or_(Member.is_locked_by_approval.is_(False),
                Member.is_locked_by_approval.is_(None)),
        )
        .values(**safe_updates)
        # 書き換わった部材を ID で受け取る（件数だけでは、どの部材を直したかの
        # 記録が残せない＝一括更新だけ監査ログに穴があく）
        .returning(Member.id)
        .execution_options(synchronize_session=False)
    )
    updated_ids = [row[0] for row in result.fetchall()]

    # 書き換わった部材ぶんの記録を N 件追記し、更新と同じトランザクションで確定させる
    changed = {k: plain_value(v) for k, v in safe_updates.items()}
    await log_operations(db, [
        build_entry(
            user_id=current_user.id,
            project_id=floor.project_id,
            action_type=ACTION_UPDATE,
            target_table=AUDIT_TABLE,
            target_id=mid,
            target_name=(before_by_id.get(mid) or {}).get("name"),
            old_value=before_by_id.get(mid),
            new_value={**(before_by_id.get(mid) or {}), **changed},
        )
        for mid in updated_ids
    ])

    # 実際に書き換わった件数を返す（指定件数を返すと、ロック済みで
    # 除外された分まで「更新しました」と嘘をつくことになる）
    updated = len(updated_ids)
    skipped = len(body.member_ids) - updated
    message = f"{updated} 件の部材を更新しました"
    if skipped > 0:
        message += f"（{skipped} 件はロック中または対象外のため変更していません）"

    return {
        "message": message,
        "updated_count": updated,
        "skipped_count": skipped,
        "updated_fields": list(safe_updates.keys()),
    }
