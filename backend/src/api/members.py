"""
部材 API (認証・IDOR対策済み)
"""
import asyncio
import json
import math
import functools
import random
import time
import weakref
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any, Literal, TypeVar, get_args
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from geoalchemy2 import WKTElement
from geoalchemy2.shape import to_shape
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from shapely import wkt as shapely_wkt
from shapely.affinity import translate
from shapely.geometry import box
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import (
    assert_project_editable,
    get_current_org_id,
    get_current_user,
    get_db,
    require_floor_editable,
    require_member_editable,
)
from src.config import settings
from src.core.error_handlers import is_concurrent_db_error
from src.core.permissions import Role, has_permission
from src.db.models import Drawing, Floor, Grid, Member, Project, User
from src.db.queries.spatial_queries import (
    MEMBER_WRITABLE_PREDICATE,
    UPDATE_MEMBER_FOOTPRINT_FROM_PARAMS,
)
from src.services.member_geometry_refresh import schedule_geometry_refresh
from src.services.formwork_classification_service import (
    DEFAULT_FORMWORK_TYPE,
    FormworkClassificationService,
)
from src.services.calculation_staleness import FACE_CLASS_FIELDS, FACE_CLASS_ONLY_KEY
from src.services.calculation_constants import BASE_SLAB_POLICY, base_slab_policy_error
from src.services.base_slab_defaults import without_default
from src.services.face_classes import CODE_PATTERN, FaceClassError, class_catalog, validate_member_class
from src.services.member_change_rules import changed_values, client_property_changes, find_conflicts, merge_properties
from src.services.member_evidence_review import (
    RESOLUTIONS_KEY, REVISION_KEY, attach_evidence_source_contexts, clear_reviewer_checks, evidence_issues,
    invalidate_evidence_resolutions, invalidate_source_input, reviewer_checks_sent,
    register_evidence_resolutions, reject_evidence_property_write,
)
from src.services.member_input_requirements import dimension_issue_message, missing_required_dimensions
from src.services.member_input_review import (
    build_input_status, confirm_input, follow_dxf_floor_z, human_properties, input_fingerprint,
    requires_input_review, review_center_z,
)
from src.services.operation_log_service import (
    build_entry,
    log_operations,
    member_snapshot,
    plain_value,
)

router = APIRouter()


def _has_concurrent_db_error(exc: BaseException) -> bool:
    """例外の原因をたどり、DB の競合が元なら真を返す（HTTPException へ変えられた経路も拾う）"""
    error: BaseException | None = exc
    for _ in range(8):
        if error is None:
            return False
        if is_concurrent_db_error(error):
            return True
        error = error.__cause__ or error.__context__
    return False


def _translate_member_conflict(fn):
    """保存直後の背景計算等との競合は、500ではなく再読込可能な409にする。

    他の利用者の編集か背景の派生値かを区別できないため、古いPUTを自動再適用しない。
    """
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except Exception as exc:
            if _has_concurrent_db_error(exc):
                raise HTTPException(status_code=409, detail=(
                    "別の計算・編集と処理が重なりました。現在の保存状態を読み直し、"
                    "入力を確認してから再試行してください。古い入力を自動で上書きしていません"
                )) from exc
            raise
    return wrapper


_T = TypeVar("_T")

# PATCH の再試行の間隔（秒）。実際の待ちは 1〜2 倍に散らす
_RETRY_DELAYS = (0.05, 0.15, 0.4)
# 行ロック待ち（lock_timeout 15 秒）が続く時に、利用者を何十秒も待たせない
_RETRY_DEADLINE_SECONDS = 20.0


# 案件ごとの書き込みの順番。部材の保存は同じ取引で案件行（要再計算の印）を UPDATE するので、
# REPEATABLE READ では後から確定する側が別の部材でも 40001 になる。再試行だけでは 4 並列 348 件で
# 利用者に見える 409 が 7 件残った（b4-parallel.txt）。1 プロセス内の順番待ちで競合そのものを
# 減らす。uvicorn は 1 プロセスで動かしている。複数プロセスにしたらプロセス間では効かず、再試行が
# 残りの防御になる。印の時刻を毎回上書きする契約（clear_stale の条件）は変えない。
_project_write_locks: "weakref.WeakValueDictionary[UUID, asyncio.Lock]" = weakref.WeakValueDictionary()


def _project_write_lock(project_id: UUID) -> asyncio.Lock:
    lock = _project_write_locks.get(project_id)
    if lock is None:
        lock = asyncio.Lock()
        _project_write_locks[project_id] = lock
    return lock


async def _run_member_write(db: AsyncSession, work: Callable[[], Awaitable[_T]]) -> _T:
    """DB の競合なら読み取りからやり直して work を実行する。

    再試行してよい理由: 古い全項目 PUT は再適用できないが、PATCH は再試行のたびに新しい
    読み取り時点で expected を照合し直す。他の人が同じ項目を変えていれば再試行は項目の競合になり、
    要再計算の印の案件行や裏の派生列だけの衝突なら成功する。人の値を黙って上書きしない。

    他の例外でも rollback する。一括の途中で弾いた時に、代入済みの部材を残さないため。
    work の中で ORM の値を読み直すこと（rollback で全部失効する）。
    """
    started = time.monotonic()
    attempt = 0
    while True:
        try:
            return await work()
        except Exception as exc:
            await db.rollback()
            if not _has_concurrent_db_error(exc) or attempt >= len(_RETRY_DELAYS) \
                    or time.monotonic() - started > _RETRY_DEADLINE_SECONDS:
                raise
        await asyncio.sleep(_RETRY_DELAYS[attempt] * (1 + random.random()))
        attempt += 1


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
_DEFORM_FIELDS = ("name", "width", "depth", "pos_x", "pos_y", "properties", "is_confirmed")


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


_FACE_CLASS_FIELDS = {"side_class": "側面の区分", "bottom_class": "底面の区分"}


async def _verify_member_classes(db: AsyncSession, project_id: UUID, values: dict) -> None:
    """面ごとの区分（side_class・bottom_class）が、この案件の区分の一覧にあること。空は「指定なし」。

    一覧は案件の設定にあるので、形の検査（MemberCreate）と分けて、保存の直前に確かめる。
    """
    wanted = {key: value for key, value in values.items() if key in _FACE_CLASS_FIELDS and value}
    if not wanted:
        return
    settings = (await db.execute(select(Project.settings).where(Project.id == project_id))).scalar_one_or_none()
    catalog = class_catalog(settings)
    for key, value in wanted.items():
        try:
            validate_member_class(value, catalog, _FACE_CLASS_FIELDS[key])
        except FaceClassError as exc:
            raise HTTPException(status_code=422, detail=str(exc))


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
# 下限は常に 0 ＝ 負の寸法を拒否する。0 自体は「未入力」として保存できる。
#   必要寸法は部材型ごとに検証し、参考マスターから黙って補完しない。
#   YDS の width / JTK の height 等、式に不要な寸法の0は許容する。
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

    None はこの範囲検査を通す。更新での省略と明示nullの扱いは呼出元で区別する。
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


def _reject_base_slab_on_non_slab(member_type, policy) -> None:
    """「底盤」（'base'）は床板（SLB・SLA）だけ（判定は calculation_constants.base_slab_policy_error の 1 か所）"""
    message = base_slab_policy_error(member_type, policy)
    if message:
        raise HTTPException(status_code=422, detail=message)


class MemberCreate(BaseModel):
    """部材作成リクエスト"""
    model_config = ConfigDict(allow_inf_nan=False)

    @field_validator("geometry")
    @classmethod
    def validate_plan_outline(cls, value):
        if value is None:
            return value
        try:
            shape = shapely_wkt.loads(value)
            finite = all(math.isfinite(v) for ring in (shape.exterior, *shape.interiors)
                         for point in ring.coords for v in point)
            valid = (shape.geom_type == "Polygon" and not shape.has_z and not shape.is_empty
                     and finite and shape.is_valid and shape.area > 0)
        except Exception as exc:
            raise ValueError("輪郭は交差のない有効な平面POLYGONで指定してください") from exc
        if not valid:
            raise ValueError("輪郭は交差のない有効な平面POLYGONで指定してください")
        return value

    @field_validator("width", "height", "depth", "pos_x", "pos_y", "pos_z",
                     "offset_x", "offset_y", "offset_z", mode="before")
    @classmethod
    def reject_boolean_dimension(cls, value):
        if isinstance(value, bool):
            raise ValueError("寸法と位置は数値で指定してください")
        return value

    @field_validator("side_class", "bottom_class", mode="before")
    @classmethod
    def normalize_face_class(cls, value):
        # 空文字は「指定なし」。区分のコードの形でないものは、案件の一覧を見る前に断る
        if value is None or value == "":
            return None
        if not isinstance(value, str) or not CODE_PATTERN.fullmatch(value):
            raise ValueError("型枠の区分は、この案件の区分の一覧から選んでください")
        return value

    @field_validator("properties")
    @classmethod
    def validate_calculation_properties(cls, value):
        if value is None:
            return value
        review = value.get("input_review")
        if review is not None:
            if not isinstance(review, dict):
                raise ValueError("入力確認の内容は項目別に指定してください")
            raw = review.get("level_value_m")
            if raw is not None and (isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw)):
                raise ValueError("確認する標高は有限の数値で指定してください")
            for key in ("dimensions_checked", "position_checked"):
                if key in review and not isinstance(review[key], bool):
                    raise ValueError("照合チェックはtrue / falseで指定してください")
            for key in ("note", "shape_note"):
                if key in review and not isinstance(review[key], str):
                    raise ValueError("採用根拠・形状の補足は文字列で指定してください")
        # 未知の拡張属性は保持し、数量に直結する既知の数値だけ検証する。
        for key in ("slope_rise", "slope_run", "slope_faces", "step_count", "riser", "tread", "count", "pitch_mm"):
            raw = value.get(key)
            if raw is None:
                continue
            try:
                number = float(raw)
            except (ValueError, TypeError, OverflowError):
                raise ValueError(f"{key} は有限の数値で指定してください")
            if isinstance(raw, bool) or not math.isfinite(number) or number < 0:
                raise ValueError(f"{key} は0以上の有限の数値で指定してください")
            if key in ("slope_faces", "step_count", "count") and (not number.is_integer() or number <= 0):
                raise ValueError(f"{key} は1以上の整数で指定してください")
        return value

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
    # 明示確認は保存操作と別。全体PUTで戻るis_confirmedを承認操作とみなさない。
    confirm_input: bool = False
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
    # 'include'=底面の型枠を計上する（基礎梁は既定で拾わないので、必要な部材だけ指定する。
    # 基準 第4編第2章第2節 (1)3)②）。自動へ戻す操作は一括更新API（bottom_face_policy: null）で行う
    # 'base'=底盤（2026-11-12）。底面の型枠を計上せず、区分の順序で基礎として先に計る。床板（SLB・SLA）だけ
    bottom_face_policy: Literal['exclude', 'include', 'base'] | None = None
    # 面ごとの型枠の区分（2026-11-11）。案件の区分の一覧のコード。None＝指定なし
    # （側面は今までどおり formwork_type、底面は側面と同じ）。一覧にあるかは保存の時に確かめる。
    # 面積は変えないので、入力の確認は外さず、要再計算の印も付けない
    side_class: str | None = Field(default=None, max_length=32)
    bottom_class: str | None = Field(default=None, max_length=32)
    source_drawing_id: UUID | None = None
    source_page: int | None = None
    source_bbox: list[float] | None = None

    @field_validator("source_page")
    @classmethod
    def validate_source_page(cls, value):
        if value is not None and value < 1:
            raise ValueError("図面頁は1以上を指定してください")
        return value

    @field_validator("source_bbox")
    @classmethod
    def validate_source_bbox(cls, value):
        if value is not None and (len(value) != 4 or any(not math.isfinite(v) or v < 0 or v > 1 for v in value)
                                  or value[0] >= value[2] or value[1] >= value[3]):
            raise ValueError("図面範囲は0〜1の [左,上,右,下] で指定してください")
        return value

    @model_validator(mode="after")
    def base_slab_only_for_slabs(self):
        # 種類を送った時だけ見る（部分更新で種類を送らない時は、保存の時に部材の種類で見る）
        message = base_slab_policy_error(self.type, self.bottom_face_policy) if self.type is not None else None
        if message:
            raise ValueError(message)
        return self


class MemberChanges(MemberCreate):
    """部分更新で変える項目。送った項目だけが変わる（寸法・輪郭・属性の検査は MemberCreate と同じ）。

    明示の null の意味: width・depth・height は未入力（0.0 で保存）、properties のキーは削除、
    geometry は寸法から作り直す、bottom_face_policy は自動。他の項目の null は受けない。
    """
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    type: MemberType | None = None
    name: str | None = None

    @model_validator(mode="after")
    def reject_unusable_values(self):
        sent = self.model_fields_set
        if "confirm_input" in sent:
            raise ValueError("入力確認は changes の外の confirm_input で指定してください")
        if "is_confirmed" in sent and self.is_confirmed:
            raise ValueError("確認済みにするには confirm_input を使ってください")
        for name in ("type", "name", "formwork_type", "location_type", "needs_review"):
            if name in sent and getattr(self, name) is None:
                raise ValueError(f"{_CHANGE_LABELS_JA[name]}は空にできません")
        if "name" in sent and not (self.name or "").strip():
            raise ValueError("名称を入力してください")
        return self


_CHANGE_LABELS_JA = {
    "type": "部材種別", "name": "名称", "formwork_type": "型枠区分",
    "location_type": "部位区分", "needs_review": "要確認の印",
}


class EvidenceResolutionRequest(BaseModel):
    """A human observation for one issue in an already saved drawing context."""
    model_config = ConfigDict(extra="forbid")

    issue_id: str = Field(min_length=1, max_length=100)
    note: str = Field(min_length=1, max_length=4000)
    source_drawing_id: UUID
    source_page: int = Field(ge=1, strict=True)


class _MemberPatchFields(BaseModel):
    """1 部材ぶんの要求。expected は変更する項目について画面が見ていた値。"""
    model_config = ConfigDict(extra="forbid")

    changes: MemberChanges
    expected: dict
    confirm_input: bool = False
    expected_input_fingerprint: str | None = None
    evidence_resolutions: list[EvidenceResolutionRequest] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def require_expected_for_every_change(self):
        missing = [name for name in self.changes.model_fields_set
                   if name != "properties" and name not in self.expected]
        if "properties" in self.changes.model_fields_set:
            seen = self.expected.get("properties")
            if not isinstance(seen, dict):
                missing.append("properties")
            else:
                missing += [f"properties.{key}" for key in (self.changes.properties or {}) if key not in seen]
        if missing:
            raise ValueError("変更する項目の元の値（expected）を送ってください")
        if self.evidence_resolutions and self.changes.model_fields_set:
            raise ValueError("先に入力を保存してください。根拠登録と入力変更は同時にできません")
        if (self.confirm_input or self.evidence_resolutions) and not self.expected_input_fingerprint:
            raise ValueError("入力確認には確認した時点の指紋（expected_input_fingerprint）が必要です")
        return self


class MemberPatchRequest(_MemberPatchFields):
    """PATCH /members/{id}"""


class MemberBatchPatchItem(_MemberPatchFields):
    member_id: UUID


class MemberBatchPatchRequest(BaseModel):
    """PATCH /floors/{id}/members/batch。全部か無か。"""
    model_config = ConfigDict(extra="forbid")

    items: list[MemberBatchPatchItem] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def reject_duplicates(self):
        ids = [item.member_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("同じ部材が重複しています")
        return self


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
    concrete_volume: float | None = None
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
    # 面ごとの型枠の区分（部材ごとの指定。None＝指定なし）
    side_class: str | None = None
    bottom_class: str | None = None
    # 図面出所（2026-07-30 フェーズ3-3 視覚トレーサビリティ）
    # 「この部材はどの図面の何頁のどこから読んだか」＋取込時のAI読取値。
    # 手入力・DXF取込は None＝辿れないことをそのまま返す
    source_drawing_id: UUID | None = None
    source_page: int | None = None
    source_bbox: list[float] | None = None
    ai_extracted: dict | None = None
    # 部材固有の属性（階段の段数・蹴上・踏面等）
    properties: dict | None = None
    input_status: dict | None = None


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

    await attach_evidence_source_contexts(db, [member], member.floor.project_id, include_unresolved=True)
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


def _member_to_response(m: Member, quantity_basis=None) -> MemberResponse:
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
        concrete_volume=m.concrete_volume,
        effective_area=m.effective_area,
        geometry=get_wkt(m.geometry),
        rebar_size=m.rebar_size,
        is_confirmed=build_input_status(m, quantity_basis)["is_confirmed"],
        is_locked=m.is_locked or False,
        is_deleted=m.is_deleted or False,
        needs_review=m.needs_review or False,
        review_reason=m.review_reason,
        bottom_face_policy=m.bottom_face_policy,
        formwork_type=(m.formwork_type.value if hasattr(m.formwork_type, 'value') else (m.formwork_type or 'NORMAL')),
        location_type=(m.location_type.value if hasattr(m.location_type, 'value') else (m.location_type or 'ABOVE_GROUND')),
        side_class=m.side_class,
        bottom_class=m.bottom_class,
        source_drawing_id=m.source_drawing_id,
        source_page=m.source_page,
        source_bbox=m.source_bbox,
        ai_extracted=m.ai_extracted,
        properties=m.properties,
        input_status=build_input_status(m, quantity_basis),
    )


async def _verify_source(db, project_id, member_in, saved=None):
    """手追加・訂正の原図も同じ案件だけ参照できる。"""
    def adopted(field):
        return getattr(member_in, field) if field in member_in.model_fields_set else getattr(saved, field, None)
    drawing_id, page = adopted("source_drawing_id"), adopted("source_page")
    if drawing_id is None:
        if page is not None or adopted("source_bbox") is not None:
            raise HTTPException(status_code=422, detail="頁・範囲を指定するには原図を選択してください")
        return
    drawing = (await db.execute(select(Drawing).where(
        Drawing.id == drawing_id, Drawing.project_id == project_id
    ))).scalar_one_or_none()
    if drawing is None:
        raise HTTPException(status_code=404, detail="指定の図面はこの案件にありません")
    if (type(page) is not int or type(drawing.page_count) is not int
            or page < 1 or page > drawing.page_count):
        raise HTTPException(status_code=422, detail=f"原図の頁は1〜{drawing.page_count}で指定してください")


async def _finish_input_edit(db, member, request, user_id, project_id, previous_fingerprint=None, checks_sent=False):
    """採用標高を中心へ換算し、確認/失効を保存前に一貫して判定する。

    checks_sent: この要求が照合の印（input_review の dimensions_checked・position_checked）を明示して送ったか。
    送らずに値を変えた時は、従来の読み方の部材の照合の印を外す（clear_reviewer_checks。2026-11-12 確認 C）
    """
    review = (member.properties or {}).get("input_review")
    if isinstance(review, dict):
        center = review_center_z(review, member.height)
        if center is not None and (request.confirm_input or "properties" in request.model_fields_set):
            member.pos_z = center
            # DBの通り芯トリガでZがoffset_zへ戻されても同じ中心を保つ。
            member.offset_z = center
    await attach_evidence_source_contexts(db, [member], project_id, include_unresolved=True)
    changed = previous_fingerprint is not None and previous_fingerprint != input_fingerprint(member)
    if changed:
        invalidate_evidence_resolutions(member)
        if not checks_sent:
            clear_reviewer_checks(member)
    if changed or ("is_confirmed" in request.model_fields_set and not request.is_confirmed):
        member.is_confirmed = False
    explicit = request.confirm_input or (not requires_input_review(member) and request.is_confirmed and not changed)
    if explicit:
        if changed and any(issue["resolution_kind"] == "drawing_evidence" for issue in evidence_issues(member)):
            raise HTTPException(status_code=422, detail="寸法・配置・根拠を先に保存し、保存済みの原図を確認してから確定してください")
        basis = (await db.execute(select(Project.quantity_basis).where(Project.id == project_id))).scalar_one()
        # 通り芯のDBトリガが導出した座標に確認を結び付ける。
        # 確認に失敗すれば呼出元のトランザクション全体がロールバックされる。
        db.add(member)
        await db.flush()
        await db.refresh(member, attribute_names=["pos_x", "pos_y", "pos_z"])
        await attach_evidence_source_contexts(db, [member], project_id, include_unresolved=True)
        if previous_fingerprint is not None and previous_fingerprint != input_fingerprint(member) and any(
                issue["resolution_kind"] == "drawing_evidence" for issue in evidence_issues(member)):
            raise HTTPException(status_code=422, detail="保存済みの寸法・配置が変わりました。保存してから原図を再確認してください")
        confirm_input(member, user_id, basis)
    elif requires_input_review(member) and not build_input_status(member)["is_confirmed"]:
        member.is_confirmed = False
        if member.review_source != "human":
            member.needs_review = True
            member.review_reason = "原図と採用寸法・配置の確認が必要です"


def _verify_outline_bounds(shape, member) -> None:
    """入力した寸法と実際に押し出す輪郭が異なる状態を確定させない。"""
    expected = (member.pos_x - member.width / 2, member.pos_y - member.depth / 2,
                member.pos_x + member.width / 2, member.pos_y + member.depth / 2)
    if any(abs(actual - target) > 1e-7 for actual, target in zip(shape.bounds, expected)):
        raise HTTPException(status_code=422, detail=(
            "輪郭の外寸・中心位置と入力値が一致しません。形状と幅・奥行・配置を合わせてください"
        ))


async def _apply_created_outline(db, member, request) -> None:
    if not request.geometry:
        return
    if member.grid_id_x or member.grid_id_y:
        # 通り芯の入力では、利用者が送った仮のposではなくDB解決後の位置と照合する。
        db.add(member)
        await db.flush()
        await db.refresh(member, attribute_names=["pos_x", "pos_y", "pos_z"])
    shape = shapely_wkt.loads(request.geometry)
    _verify_outline_bounds(shape, member)
    member.geometry = WKTElement(shape.wkt, srid=0)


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
    floor = await verify_floor_access(db, floor_id, org_id)

    result = await db.execute(select(Member).where(Member.floor_id == floor_id))
    members = result.scalars().all()
    await attach_evidence_source_contexts(db, members, floor.project_id, include_unresolved=True)

    return {
        "members": [_member_to_response(m, floor.project.quantity_basis) for m in members],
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
    await _verify_source(db, floor.project_id, member_in)
    await _verify_member_classes(db, floor.project_id, {
        "side_class": member_in.side_class, "bottom_class": member_in.bottom_class})

    # 人が打った値をそのまま検証する（マスター補完前）。補完後に見ると
    # 「打った 900 が補完値に置き換わって通る／メッセージが打った値と違う」が起きる
    _validate_dimensions(
        member_in.type, member_in.width, member_in.depth, member_in.height
    )

    width, depth, height = (member_in.width or 0.0, member_in.depth or 0.0, member_in.height or 0.0)

    # 人が採用したXY寸法を、隣接部材から推測した向きで入れ替えない。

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
        is_confirmed=False,
        is_locked=member_in.is_locked,
        is_deleted=member_in.is_deleted,
        formwork_type=_resolved_formwork_type(member_in.formwork_type),
        location_type=_resolved_location_type(member_in.type, member_in.location_type),
        properties=human_properties(member_in.properties),
        bottom_face_policy=member_in.bottom_face_policy,
        side_class=member_in.side_class or None,
        bottom_class=member_in.bottom_class or None,
        source_drawing_id=member_in.source_drawing_id,
        source_page=member_in.source_page,
        source_bbox=member_in.source_bbox,
    )

    await _finish_input_edit(db, member, member_in, current_user.id, floor.project_id)
    await _apply_created_outline(db, member, member_in)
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

    schedule_geometry_refresh(background_tasks, floor.project_id, {member.id})

    return _member_to_response(member, floor.project.quantity_basis)


async def build_created_member(db: AsyncSession, floor_id: UUID, project_id: UUID, m_in: MemberCreate, actor_id: UUID,
                               index: int | None = None) -> Member:
    """部材を作る時の検証と組み立て（一括追加と、見張りの床の候補の「直す」で同じ道・2026-11-13）。
    保存（add・flush）・操作の記録・形状の予約は呼び出し側"""
    _validate_dimensions(m_in.type, m_in.width, m_in.depth, m_in.height, index=index)
    await verify_grid_refs(db, floor_id, m_in.grid_id_x, m_in.grid_id_y)
    await _verify_source(db, project_id, m_in)
    await _verify_member_classes(db, project_id, {"side_class": m_in.side_class, "bottom_class": m_in.bottom_class})
    width, depth, height = (m_in.width or 0.0, m_in.depth or 0.0, m_in.height or 0.0)
    new_member = Member(
        floor_id=floor_id,
        type=m_in.type,
        name=m_in.name,
        width=width,
        height=height,
        depth=depth,
        grid_id_x=m_in.grid_id_x,
        grid_id_y=m_in.grid_id_y,
        offset_x=m_in.offset_x,
        offset_y=m_in.offset_y,
        offset_z=m_in.offset_z,
        pos_x=m_in.pos_x,
        pos_y=m_in.pos_y,
        pos_z=m_in.pos_z,
        is_confirmed=False,
        is_locked=m_in.is_locked,
        is_deleted=m_in.is_deleted,
        formwork_type=_resolved_formwork_type(m_in.formwork_type),
        location_type=_resolved_location_type(m_in.type, m_in.location_type),
        properties=human_properties(m_in.properties),
        bottom_face_policy=m_in.bottom_face_policy,
        side_class=m_in.side_class or None,
        bottom_class=m_in.bottom_class or None,
        source_drawing_id=m_in.source_drawing_id,
        source_page=m_in.source_page,
        source_bbox=m_in.source_bbox,
    )
    if not m_in.grid_id_x and not m_in.grid_id_y:
        new_member.geometry = WKTElement(box(
            m_in.pos_x - width / 2, m_in.pos_y - depth / 2,
            m_in.pos_x + width / 2, m_in.pos_y + depth / 2,
        ).wkt, srid=0)
    await _finish_input_edit(db, new_member, m_in, actor_id, project_id)
    await _apply_created_outline(db, new_member, m_in)
    return new_member


@router.post("/floors/{floor_id}/members/bulk", response_model=list[MemberResponse])
async def bulk_create_members(
    floor_id: UUID,
    members_in: list[MemberCreate],
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
    source_id: str | None = None,
    source_sha256: str | None = None,
    candidates_sha256: str | None = None,
):
    """部材を一括追加 (AI解析結果用)"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を追加する権限がありません"
        )

    floor = await verify_floor_access(db, floor_id, org_id)

    if any(value is not None for value in (source_id, source_sha256, candidates_sha256)):
        # 読取確認の「足す」だけ、原図と未登録候補を検証する。通常の一括登録の契約は維持する。
        from src.api.reading_review import verify_unplaced_additions
        await verify_unplaced_additions(db, floor, members_in, source_id, source_sha256, candidates_sha256)

    new_members_db = []
    for i, m_in in enumerate(members_in):
        # 何件目が範囲外かを本文に出す（まとめて拒否する以上、直す場所が分からないと
        # 呼び出し側は全件を捨てるしかなくなる）
        new_members_db.append(await build_created_member(db, floor_id, floor.project_id, m_in, current_user.id, index=i))

    # 手入力された寸法の向きは変更しない。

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

    # 全体計算は API 内で走らせない。数量は積算実行で確定する。
    schedule_geometry_refresh(background_tasks, floor.project_id, {m.id for m in new_members_db})

    return [_member_to_response(m, floor.project.quantity_basis) for m in new_members_db]


@router.get("/members/{member_id}", response_model=MemberResponse)
async def get_member(
    member_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材詳細を取得"""
    member = await verify_member_access(db, member_id, org_id)

    return _member_to_response(member, member.floor.project.quantity_basis)


@router.put("/members/{member_id}", response_model=MemberResponse, deprecated=True)
@_translate_member_conflict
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
    await _verify_source(db, member.floor.project_id, member_in, member)
    await _verify_member_classes(db, member.floor.project_id, {
        name: getattr(member_in, name) for name in _FACE_CLASS_FIELDS if name in member_in.model_fields_set})
    quantity_basis = member.floor.project.quantity_basis
    member_project_id = member.floor.project_id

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
                project_id=member_project_id,
                action_type=ACTION_UPDATE,
                target_table=AUDIT_TABLE,
                target_id=member.id,
                target_name=member.name,
                old_value=before,
                new_value=member_snapshot(member),
            )])
            await db.refresh(member)
            return _member_to_response(member, quantity_basis)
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
    previous_fingerprint = input_fingerprint(member)
    saved_properties = member.properties
    explicit_outline = False
    original_shape = None
    if member.geometry is not None:
        try:
            original_shape = shapely_wkt.loads(get_wkt(member.geometry))
            explicit_outline = not original_shape.equals(box(*original_shape.bounds))
        except Exception:
            # 解釈できない輪郭も、保存だけで勝手に矩形へ置き換えない。
            explicit_outline = True

    # 画面の全体PUTは旧輪郭も送り返す。輪郭文字列があるだけでは形状訂正としない。
    outline_changed = False
    submitted_shape = None
    if member_in.geometry:
        try:
            submitted_shape = shapely_wkt.loads(member_in.geometry)
            outline_changed = original_shape is None or not submitted_shape.equals(original_shape)
        except Exception as exc:
            raise HTTPException(status_code=422, detail="部材の輪郭を読み取れません。形状を確認してください") from exc
    if explicit_outline and not outline_changed:
        bounds = original_shape.bounds if original_shape is not None else None
        mismatched_dimensions = False
        for index, field in enumerate(("width", "depth")):
            requested = (getattr(member_in, field) if field in member_in.model_fields_set
                         else getattr(member, field)) or 0.0
            # 未入力へ戻す訂正は保存できる。確認・積算は必要寸法検査で止まる。
            if requested <= 0:
                continue
            shape_extent = bounds[index + 2] - bounds[index] if bounds and len(bounds) == 4 else getattr(member, field)
            if abs(float(requested) - float(shape_extent or 0)) > 1e-7:
                mismatched_dimensions = True
        if mismatched_dimensions:
            raise HTTPException(status_code=422, detail=(
                "L字形・穴付き・回転形状の幅と奥行は、数値だけでは輪郭を変更できません。"
                "輪郭を編集するか、対応する矩形部材へ分割してから寸法を確認してください"
            ))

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
    
    # 確認は入力に結び付く。全体PUTに含まれる確認印をそのまま採用しない。
    if member_in.is_locked:
        _reject_premature_lock(member, member.floor.project, _put_changes_quantity_input(member, member_in, outline_changed))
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
    # 再取込からの保護はproperties.human_modified。保存と入力確認を分ける。
    _old_ft = str(getattr(member.formwork_type, "value", member.formwork_type) or "")
    _old_lt = str(getattr(member.location_type, "value", member.location_type) or "")
    _new_ft = member_in.formwork_type if member_in.formwork_type is not None else _old_ft
    _new_lt = member_in.location_type if member_in.location_type is not None else _old_lt
    member.formwork_type = _new_ft
    member.location_type = _new_lt

    # 底面型枠ポリシー（2026-08-06 S3）。None=触っていない＝保存値を残す。
    # 自動へ戻す操作（NULL 化）は一括更新 API だけが持つ（この経路の None と衝突するため）
    policy_chosen = (member_in.bottom_face_policy is not None
                     and member_in.bottom_face_policy != member.bottom_face_policy)
    if policy_chosen:
        member.bottom_face_policy = member_in.bottom_face_policy
    # 種類だけを変えて保存済みの「底盤」が床板以外に残らないようにする（2026-11-12）
    _reject_base_slab_on_non_slab(member.type, member.bottom_face_policy)

    # 面ごとの型枠の区分。明示的に送られた時だけ反映する（null＝指定なしへ戻す）
    for _class_field in ("side_class", "bottom_class"):
        if _class_field in member_in.model_fields_set:
            setattr(member, _class_field, getattr(member_in, _class_field) or None)

    # 部材固有の属性（階段の段数・蹴上・踏面等）。
    # None は「今回は触っていない」＝保存済みの値を残す。金額に効く入力を
    # リクエストの指定漏れで黙って消さないため、消去は明示的な {} だけを受ける
    member.properties = human_properties(
        member_in.properties if member_in.properties is not None else saved_properties,
        saved_properties,
    )
    if policy_chosen:
        # 人が底面の扱いを選んだら、底盤の既定の出どころを外す（答えになる・base_slab_defaults・2026-11-30）
        member.properties = without_default(member.properties)
    for field in ("source_drawing_id", "source_page", "source_bbox"):
        if field in member_in.model_fields_set:
            setattr(member, field, getattr(member_in, field))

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

    # 未指定は保存値を維持し、明示null/0は未入力として保存する。
    # 0をマスター値や3mへ戻すと、訂正したつもりの値が別の数字になる。
    width, depth, height = tuple(
        (getattr(member_in, field) or 0.0) if field in member_in.model_fields_set
        else getattr(member, field)
        for field in ("width", "depth", "height")
    )
    member.width = width
    member.depth = depth
    member.height = height
    if outline_changed and evidence_issues(member):
        if member_in.confirm_input:
            raise HTTPException(status_code=422, detail="輪郭の変更を先に保存し、原図を再確認してください")
        invalidate_evidence_resolutions(member, bump_revision=True)
    await _finish_input_edit(db, member, member_in, current_user.id, member_project_id, previous_fingerprint,
                             checks_sent="properties" in member_in.model_fields_set
                             and reviewer_checks_sent(member_in.properties))

    if explicit_outline or outline_changed:
        # 偏心/通り芯のDBトリガで解決した実座標に合わせて輪郭も移動する。
        await db.flush()
        await db.refresh(member, attribute_names=["pos_x", "pos_y", "pos_z"])
        if outline_changed:
            adopted_shape = submitted_shape
        else:
            if original_shape is None:
                raise HTTPException(status_code=422, detail="輪郭を解釈できないため移動できません。形状を確認してください")
            # 旧行のposが輪郭とずれていても、採用した位置に実際の輪郭を合わせる。
            minx, miny, maxx, maxy = original_shape.bounds
            dx = member.pos_x - (minx + maxx) / 2
            dy = member.pos_y - (miny + maxy) / 2
            adopted_shape = original_shape
            if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                adopted_shape = translate(original_shape, xoff=dx, yoff=dy)
                member.geometry = WKTElement(adopted_shape.wkt, srid=0)
        # 未入力への訂正は保存できるが、正寸法と輪郭の不一致は残さない。
        if member.width > 0 and member.depth > 0:
            _verify_outline_bounds(adopted_shape, member)

    # --- Parametric Deformation Logic (Auto-Connectivity) ---
    old_min_x = member.pos_x - (member.width or 0) / 2
    old_max_x = member.pos_x + (member.width or 0) / 2
    old_min_y = member.pos_y - (member.depth or 0) / 2
    old_max_y = member.pos_y + (member.depth or 0) / 2

    # Update Geometry
    if not member_in.grid_id_x and not member_in.grid_id_y and not member_in.geometry and not explicit_outline:
        minx = member.pos_x - (width or 0) / 2
        maxx = member.pos_x + (width or 0) / 2
        miny = member.pos_y - (depth or 0) / 2
        maxy = member.pos_y + (depth or 0) / 2
        polygon = box(minx, miny, maxx, maxy)
        member.geometry = WKTElement(polygon.wkt, srid=0)
    elif member_in.geometry and (not explicit_outline or outline_changed):
        if get_wkt(member.geometry) != member_in.geometry and not member_in.confirm_input:
            member.is_confirmed = False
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
    # 2D 輪郭は採用値の入力なので、寸法と同じ取引で確定させる。裏の処理の成否に任せると、
    # 格子に紐付く部材は再計算で古い輪郭から立体が作られる
    await db.execute(UPDATE_MEMBER_FOOTPRINT_FROM_PARAMS, {"ids": [str(member.id)]})
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=member_project_id,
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
            if rows:
                affected = list((await db.execute(select(Member).where(
                    Member.id.in_([r.id for r in rows])).execution_options(populate_existing=True))).scalars().all())
                for linked in affected:
                    if invalidate_source_input(linked):
                        deform_after[str(linked.id)].update(properties=linked.properties, is_confirmed=False)
                await db.flush()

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
                project_id=member_project_id,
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

    schedule_geometry_refresh(background_tasks, member_project_id, {member_id})

    return _member_to_response(member, quantity_basis)


# ============================================================
# 部分更新（PATCH）
# ============================================================
# 項目単位の照合で別の人の値を守る。PUT の規則を移したものなので、PUT を消すまでは規則を
# 変える時に両方を直す。自動追随（PUT の Parametric Deformation）は移さない。old_* を寸法の
# 代入後に計算していて has_deformation が常に偽の死にコードで、直すと隣の梁の寸法が動き始める。

# 形に関わる入力。これ以外（名称・ロック・要確認・出所・型枠区分・属性など）だけの変更では
# 3D の形状更新を予約しない。数量の正は積算実行なので、予約しなくても数量は変わらない
_SHAPE_INPUT_FIELDS = frozenset({
    "type", "width", "depth", "height", "pos_x", "pos_y", "pos_z",
    "grid_id_x", "grid_id_y", "offset_x", "offset_y", "offset_z", "geometry", "is_deleted",
    # 床板の「底盤」は区分の順序を変え、隣の壁・梁の切り方が変わる（2026-11-12）
    "bottom_face_policy",
})
# 2D 輪郭に関わる入力（height は 3 寸法が揃ったかの判定に要る）
_OUTLINE_INPUT_FIELDS = frozenset({
    "width", "depth", "height", "pos_x", "pos_y", "grid_id_x", "grid_id_y", "offset_x", "offset_y", "geometry",
})
_OUTLINE_POSITION_FIELDS = frozenset({
    "width", "depth", "pos_x", "pos_y", "grid_id_x", "grid_id_y", "offset_x", "offset_y",
})
# そのまま代入する項目（寸法・属性・要確認・輪郭・確認は規則があるので別に扱う）
_DIRECT_FIELDS = (
    "type", "name", "grid_id_x", "grid_id_y", "offset_x", "offset_y", "offset_z", "pos_x", "pos_y", "pos_z",
    "is_locked", "is_deleted", "formwork_type", "location_type", "bottom_face_policy",
    "side_class", "bottom_class",
    "source_drawing_id", "source_page", "source_bbox",
)
_CONFLICT_MESSAGE = "他の変更と重なったため保存していません。値を確認してください"


class MemberChangeConflict(Exception):
    """expected と今の値が違う。何も保存していない状態で送出する。"""

    def __init__(self, conflicts: list[dict], members: list[MemberResponse]):
        super().__init__("member change conflict")
        self.conflicts = conflicts
        self.members = members


def _member_conflict_response(conflict: MemberChangeConflict) -> JSONResponse:
    # HTTPException は detail を文字列にする（core/error_handlers.py）ので直接返す
    return JSONResponse(status_code=409, content={
        "error": {
            "code": "MEMBER_CHANGE_CONFLICT",
            "message": _CONFLICT_MESSAGE,
            "details": {
                "conflicts": conflict.conflicts,
                "members": [m.model_dump(mode="json") for m in conflict.members],
            },
        },
    })


@dataclass
class _PatchIntent:
    """_finish_input_edit が読む項目だけを持つ。全項目送信の MemberCreate の代わり。"""
    confirm_input: bool
    is_confirmed: bool = False
    # 標高→中心の換算を毎回走らせる（今の画面は properties を常に送るので毎回走っている。
    # 省くと高さの変更で pos_z が古いまま残り、立体の高さ位置と接触判定がずれる）
    model_fields_set: set[str] = dataclass_field(default_factory=lambda: {"properties"})


@dataclass
class _AppliedPatch:
    member: Member
    before: dict
    shape_changed: bool
    outline_refresh: bool
    # 送られた変更が、面ごとの型枠の区分だけか（要再計算の印を付けない。calculation_staleness）
    face_class_only: bool = False


def _requested_changes(item: _MemberPatchFields) -> dict[str, Any]:
    """送られた項目の値。寸法の null は未入力として 0.0 に揃える（保存値と同じ形で比べる）"""
    requested = {name: getattr(item.changes, name) for name in item.changes.model_fields_set}
    for name in _DIMENSION_FIELDS:
        if name in requested and requested[name] is None:
            requested[name] = 0.0
    return requested


def _reject_locked(member: Member, requested: dict, confirm: bool) -> None:
    """ロックの判定。解除だけの要求はここを通して、競合の照合へ進める。"""
    if member.is_locked_by_approval:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="この部材は承認（確定）済みの案件に属するため変更できません。"
                   "変更するには先に承認を取り消してください",
        )
    if member.is_locked and not confirm and (not requested or set(requested) == {"is_locked"}):
        return
    if member.is_locked:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="この部材はロックされています（解除するにはロックを外してください）",
        )


def _reject_premature_lock(member: Member, project: Project, changes_input: bool) -> None:
    """古い数量や計算できていない数量をロックで確定させない。

    ロックした部材は再計算が書き換えないので、寸法を変えた直後にロックすると古い数量のまま残る
    （高さ 3.0→4.0 の直後のロックで 7.20㎡ のまま、正しくは 9.60㎡）。解除はいつでもできる。
    """
    if changes_input:
        reason = "入力の変更と同時にはロックできません。保存して再計算してからロックしてください"
    elif project.calculation_stale_at is not None:
        reason = "入力の変更がまだ数量に反映されていません。再計算してからロックしてください"
    else:
        missing = missing_required_dimensions(
            member.type, member.width, member.depth, member.height, member.properties)
        if missing:
            reason = f"{dimension_issue_message(missing)}のため計算できていません。入力して再計算してからロックしてください"
        elif member.formwork_area_sfcgal is None and not member.formwork_area:
            reason = "数量がまだ計算できていない部材です。再計算してからロックしてください"
        else:
            return
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)


def _put_changes_quantity_input(member: Member, member_in: MemberCreate, outline_changed: bool) -> bool:
    """全体 PUT は値を送り返すので、送られた値が保存値と違う項目だけを変更として数える。"""
    if outline_changed or member_in.type != member.type:
        return True
    for field in ("width", "depth", "height", "pos_x", "pos_y", "pos_z", "offset_x", "offset_y", "offset_z"):
        if field in member_in.model_fields_set:
            sent, saved = getattr(member_in, field), getattr(member, field)
            if abs(float(sent or 0) - float(saved or 0)) > 1e-9:
                return True
    if str(member_in.grid_id_x or "") != str(member.grid_id_x or ""):
        return True
    if str(member_in.grid_id_y or "") != str(member.grid_id_y or ""):
        return True
    # サーバーだけが書く鍵（確認印・見張りの印・値の契約）は、送り返されなくても入力の変更ではない
    if member_in.properties is not None and (client_property_changes(member_in.properties)
                                             != client_property_changes(member.properties or {})):
        return True
    return (member_in.bottom_face_policy is not None
            and member_in.bottom_face_policy != member.bottom_face_policy)


def _member_patch_conflicts(member: Member, item: _MemberPatchFields, requested: dict) -> list[dict]:
    conflicts = find_conflicts(member, requested, item.expected)
    if item.expected_input_fingerprint is not None:
        current = input_fingerprint(member)
        if current != item.expected_input_fingerprint:
            conflicts.append({"field": "input_fingerprint", "property_key": None,
                              "expected": item.expected_input_fingerprint, "current": current, "requested": None})
    return [{"member_id": str(member.id), "member_name": member.name, **entry} for entry in conflicts]


def _read_saved_outline(member: Member) -> tuple[Any, bool]:
    """(保存済みの輪郭, 明示の輪郭か) を返す。

    面積 0 や空の輪郭は寸法なしで作った時の仮の形で、採用された形ではないので「輪郭なし」と同じに扱う。
    shapely の equals(box) は面積 0 で偽を返し、明示の輪郭と誤って判定する（実測）。読めない輪郭は
    保存だけで矩形へ置き換えない。
    """
    if member.geometry is None:
        return None, False
    try:
        shape = shapely_wkt.loads(get_wkt(member.geometry))
        if shape.is_empty or shape.area == 0:
            return None, False
        return shape, not shape.equals(box(*shape.bounds))
    except Exception:
        return None, True


def _reject_dimensions_mismatching_outline(shape, effective: dict) -> None:
    bounds = shape.bounds if shape is not None else None
    for index, name in enumerate(("width", "depth")):
        requested = effective.get(name)
        # 未入力へ戻す訂正は保存できる。確認・積算は必要寸法検査で止まる。
        if requested is None or requested <= 0:
            continue
        extent = bounds[index + 2] - bounds[index] if bounds else None
        if extent is None or abs(float(requested) - float(extent)) > 1e-7:
            raise HTTPException(status_code=422, detail=(
                "L字形・穴付き・回転形状の幅と奥行は、数値だけでは輪郭を変更できません。"
                "輪郭を編集するか、対応する矩形部材へ分割してから寸法を確認してください"
            ))


async def _apply_member_patch(
    db: AsyncSession, member: Member, item: _MemberPatchFields, requested: dict,
    *, actor_id: UUID, project_id: UUID, index: int | None,
) -> _AppliedPatch | None:
    """照合済みの 1 部材へ変更を代入する。変更がなければ何もせず None を返す。"""
    effective = changed_values(member, requested)
    confirm = item.confirm_input
    resolutions = item.evidence_resolutions
    reject_evidence_property_write(requested.get("properties"), member.properties)
    if not effective and not confirm and not resolutions:
        return None
    before = member_snapshot(member)

    if member.is_locked:
        # _reject_locked を通った解除だけの要求。PUT と同じく属性には触らない
        member.is_locked = False
        return _AppliedPatch(member, before, shape_changed=False, outline_refresh=False)

    # 変えた項目だけ検査する。保存済みの古い値で別の項目の編集を止めない（sec-input-04）
    if "grid_id_x" in effective or "grid_id_y" in effective:
        await verify_grid_refs(db, member.floor_id, effective.get("grid_id_x"), effective.get("grid_id_y"))
    if {"source_drawing_id", "source_page", "source_bbox"} & effective.keys():
        await _verify_source(db, project_id, item.changes, member)
    await _verify_member_classes(db, project_id, effective)
    kind = str(getattr(effective.get("type", member.type), "value", effective.get("type", member.type)))
    if {"type", "bottom_face_policy"} & effective.keys():
        _reject_base_slab_on_non_slab(kind, effective.get("bottom_face_policy", member.bottom_face_policy))
    if "type" in effective:
        _validate_dimensions(kind, *(effective.get(name, getattr(member, name)) for name in _DIMENSION_FIELDS),
                             index=index)
    elif effective.keys() & set(_DIMENSION_FIELDS):
        _validate_dimensions(kind, *(effective.get(name) for name in _DIMENSION_FIELDS), index=index)

    saved_shape, explicit_outline = _read_saved_outline(member)
    outline_changed = "geometry" in effective
    if explicit_outline and not outline_changed:
        _reject_dimensions_mismatching_outline(saved_shape, effective)

    previous_fingerprint = input_fingerprint(member)
    saved_properties = member.properties
    previous_z = (member.pos_z, member.offset_z)
    if resolutions:
        await _verify_source(db, project_id, item.changes, member)
        register_evidence_resolutions(member, [entry.model_dump() for entry in resolutions],
                                      item.expected_input_fingerprint, actor_id)
        saved_properties = member.properties

    for name in _DIRECT_FIELDS:
        if name in effective:
            setattr(member, name, effective[name])
    for name in _DIMENSION_FIELDS:
        if name in effective:
            setattr(member, name, effective[name])
    member.properties = human_properties(
        merge_properties(saved_properties, effective["properties"]) if "properties" in effective
        else saved_properties,
        saved_properties,
    )
    if "bottom_face_policy" in effective:
        # 人が底面の扱いを選んだら、底盤の既定の出どころを外す（答えになる・base_slab_defaults・2026-11-30）
        member.properties = without_default(member.properties)

    # 要確認。人がこの経路で立てた/書いたら出所 'human' を刻み、閉じたら理由と出所を下ろす（PUT と同じ規則）。
    # 変えていない要確認を送り返しても 'human' にしない（システム由来の要確認が消えなくなるため）
    if "needs_review" in effective:
        member.needs_review = effective["needs_review"]
        if effective["needs_review"]:
            member.review_source = "human"
        else:
            member.review_source = None
            member.review_reason = None
    if "review_reason" in effective and requested.get("needs_review") is not False:
        member.review_reason = effective["review_reason"]
        if effective["review_reason"] is not None:
            member.review_source = "human"

    follow_dxf_floor_z(member, explicit_z=bool({"pos_z", "offset_z"} & effective.keys()))

    if resolutions:
        review = (member.properties or {}).get("input_review")
        center = review_center_z(review if isinstance(review, dict) else {}, member.height)
        if center is not None and (member.pos_z != center or member.offset_z != center):
            raise HTTPException(status_code=422, detail="標高・配置を先に保存してから根拠を登録してください")
    intent = _PatchIntent(confirm_input=confirm)
    if "is_confirmed" in effective:
        intent.model_fields_set = {"properties", "is_confirmed"}
    if outline_changed and evidence_issues(member):
        if confirm:
            raise HTTPException(status_code=422, detail="輪郭の変更を先に保存し、原図を再確認してください")
        invalidate_evidence_resolutions(member, bump_revision=True)
    await _finish_input_edit(db, member, intent, actor_id, project_id, previous_fingerprint,
                             checks_sent=reviewer_checks_sent(requested.get("properties")))

    if outline_changed or (explicit_outline and effective.keys() & _OUTLINE_POSITION_FIELDS):
        # 偏心/通り芯のDBトリガで解決した実座標に合わせて輪郭も移動する。
        await db.flush()
        await db.refresh(member, attribute_names=["pos_x", "pos_y", "pos_z"])
        if outline_changed:
            submitted = effective["geometry"]
            adopted_shape = shapely_wkt.loads(submitted) if submitted else None
            member.geometry = WKTElement(adopted_shape.wkt, srid=0) if adopted_shape is not None else None
            # 輪郭は入力の指紋に入らないので、ここで確認を外す
            if not confirm:
                member.is_confirmed = False
        else:
            if saved_shape is None:
                raise HTTPException(status_code=422, detail="輪郭を解釈できないため移動できません。形状を確認してください")
            minx, miny, maxx, maxy = saved_shape.bounds
            dx, dy = member.pos_x - (minx + maxx) / 2, member.pos_y - (miny + maxy) / 2
            adopted_shape = saved_shape
            if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                adopted_shape = translate(saved_shape, xoff=dx, yoff=dy)
                member.geometry = WKTElement(adopted_shape.wkt, srid=0)
        # 未入力への訂正は保存できるが、正寸法と輪郭の不一致は残さない。
        if adopted_shape is not None and (member.width or 0) > 0 and (member.depth or 0) > 0:
            _verify_outline_bounds(adopted_shape, member)
    elif (effective.keys() & _OUTLINE_POSITION_FIELDS and not explicit_outline
            and not member.grid_id_x and not member.grid_id_y
            and not all((getattr(member, name) or 0) > 0 for name in _DIMENSION_FIELDS)):
        # 3 寸法が揃わない間は輪郭 SQL の対象外。画面はこの輪郭で部材を描くので、位置と寸法に追随させる
        # （PUT と同じ。揃った時に SQL が作り直す）
        width, depth = member.width or 0, member.depth or 0
        member.geometry = WKTElement(box(
            member.pos_x - width / 2, member.pos_y - depth / 2,
            member.pos_x + width / 2, member.pos_y + depth / 2,
        ).wkt, srid=0)

    return _AppliedPatch(
        member, before,
        shape_changed=bool(effective.keys() & _SHAPE_INPUT_FIELDS) or previous_z != (member.pos_z, member.offset_z),
        outline_refresh=bool(effective.keys() & _OUTLINE_INPUT_FIELDS),
        # 実際に変わる項目が区分だけで、確認・根拠の登録を伴わない時だけ（輪郭などが一緒なら要再計算）。
        # 保存の処理は、高さの基準から中心の高さを計算し直すことがある（_finish_input_edit）。送っていないのに
        # 高さが動いた保存は、区分だけの変更に数えない
        face_class_only=(bool(effective) and effective.keys() <= FACE_CLASS_FIELDS and not confirm and not resolutions
                         and previous_z == (member.pos_z, member.offset_z)),
    )


async def _save_member_patches(
    db: AsyncSession,
    background_tasks: BackgroundTasks,
    *,
    project_id: UUID,
    org_id: UUID,
    actor_id: UUID,
    items: list[tuple[UUID, _MemberPatchFields, int | None]],
    floor_id: UUID | None = None,
    before_commit: Callable[[list[_AppliedPatch]], Awaitable[list[dict]]] | None = None,
) -> tuple[list[MemberResponse], int]:
    """部材の部分更新の本体。全部か無か。(応答, 実際に変えた件数) を返す。

    記録は N 行、要再計算の印は 1 回、確定も 1 回。単体も 1 件の一括として同じ処理を通す。
    before_commit: 部材を変えた後、記録と確定の前に、同じ取引の中で呼ぶ（変えた部材の一覧を渡す）。返した記録の行は
    部材の記録と一緒に確定する。見張りの「直す」が、直した記録（案件の設定）を部材の変更と同じ取引に入れるのに使う。
    何も変わらなかった時は呼ばない
    """
    prepared = {member_id: (item, _requested_changes(item), index) for member_id, item, index in items}
    # ID 順に書く。2 つの一括が互いを待ち合う並びを作らない
    ordered_ids = sorted(prepared, key=str)

    async def load_members() -> list[Member]:
        query = select(Member).where(Member.id.in_(ordered_ids)).order_by(Member.id)
        if floor_id is not None:
            query = query.where(Member.floor_id == floor_id)
        loaded = list((await db.execute(query.execution_options(populate_existing=True))).scalars().all())
        await attach_evidence_source_contexts(db, loaded, project_id, include_unresolved=True)
        return loaded

    async def work() -> tuple[list[MemberResponse], int, set[UUID]]:
        # 承認の確定を見落とさないように、再試行のたびに読み直す
        project = await assert_project_editable(db, project_id, org_id)
        quantity_basis = project.quantity_basis
        members = await load_members()
        if len(members) != len(ordered_ids):
            raise HTTPException(status_code=404, detail="指定の部材が見つかりません")

        conflicts: list[dict] = []
        conflicted: list[Member] = []
        for member in members:
            item, requested, _ = prepared[member.id]
            _reject_locked(member, requested, item.confirm_input or bool(item.evidence_resolutions))
            if requested.get("is_locked") is True and not member.is_locked:
                _reject_premature_lock(member, project, bool(set(changed_values(member, requested)) - {"is_locked"}))
            found = _member_patch_conflicts(member, item, requested)
            if found:
                conflicts.extend(found)
                conflicted.append(member)
        if conflicts:
            raise MemberChangeConflict(conflicts, [_member_to_response(m, quantity_basis) for m in conflicted])

        applied: list[_AppliedPatch] = []
        for member in members:
            item, requested, index = prepared[member.id]
            result = await _apply_member_patch(
                db, member, item, requested, actor_id=actor_id, project_id=project_id, index=index,
            )
            if result is not None:
                applied.append(result)

        if not applied:
            # 読むだけで終わる。記録も要再計算の印も作らない（rollback は値を失効させるので応答を先に作る）
            unchanged = [_member_to_response(m, quantity_basis) for m in members]
            await db.rollback()
            return unchanged, 0, set()

        await db.flush()
        outline_ids = [str(entry.member.id) for entry in applied if entry.outline_refresh]
        if outline_ids:
            # 2D 輪郭は採用値の入力なので寸法と同じ取引で確定する。応答も新しい輪郭を返す
            await db.execute(UPDATE_MEMBER_FOOTPRINT_FROM_PARAMS, {"ids": outline_ids})
        # 輪郭 SQL と DB 側の変更を読み直す（1 文にまとめ、部材ごとに refresh しない）
        members = await load_members()
        extra = await before_commit(applied) if before_commit is not None else []
        await log_operations(db, list(extra) + [{**build_entry(
            user_id=actor_id,
            project_id=project_id,
            action_type=ACTION_UPDATE,
            target_table=AUDIT_TABLE,
            target_id=entry.member.id,
            target_name=entry.member.name,
            old_value=entry.before,
            new_value=member_snapshot(entry.member),
        ), FACE_CLASS_ONLY_KEY: entry.face_class_only} for entry in applied])
        return (
            [_member_to_response(m, quantity_basis) for m in members],
            len(applied),
            {entry.member.id for entry in applied if entry.shape_changed},
        )

    # 待つ前に取引を閉じる。接続を持ったまま順番を待たず（接続枯渇を防ぐ）、順番が来てから
    # 新しい読み取り時点で照合する。認証などで読んだ ORM の値はここで失効する
    await db.rollback()
    async with _project_write_lock(project_id):
        responses, updated_count, shape_changed_ids = await _run_member_write(db, work)
    if shape_changed_ids:
        schedule_geometry_refresh(background_tasks, project_id, shape_changed_ids)
    return responses, updated_count


@router.patch("/members/{member_id}", response_model=MemberResponse)
@_translate_member_conflict
async def patch_member(
    member_id: UUID,
    body: MemberPatchRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable: Project = Depends(require_member_editable),
):
    """部材の変更した項目だけを保存する。expected と今の値が違う項目があれば 409 で何も保存しない。"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を編集する権限がありません",
        )
    # rollback で ORM の値が失効するので、再試行の外で控える
    actor_id, project_id = current_user.id, _editable.id
    try:
        responses, _ = await _save_member_patches(
            db, background_tasks, project_id=project_id, org_id=org_id, actor_id=actor_id,
            items=[(member_id, body, None)],
        )
    except MemberChangeConflict as conflict:
        return _member_conflict_response(conflict)
    return responses[0]


@router.patch("/floors/{floor_id}/members/batch")
@_translate_member_conflict
async def patch_members_batch(
    floor_id: UUID,
    body: MemberBatchPatchRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable: Project = Depends(require_floor_editable),
):
    """同じ階の複数の部材を 1 回で保存する。全部か無か。

    bulk-update を広げない理由: あちらは全部材に共通の値で expected を部材別に持てず、
    許可列に寸法がなく、ロック分を飛ばして成功を返す。型枠区分の一括用にそのまま残す。
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を編集する権限がありません",
        )
    actor_id, project_id = current_user.id, _editable.id
    try:
        responses, updated_count = await _save_member_patches(
            db, background_tasks, project_id=project_id, org_id=org_id, actor_id=actor_id, floor_id=floor_id,
            items=[(item.member_id, item, index) for index, item in enumerate(body.items)],
        )
    except MemberChangeConflict as conflict:
        return _member_conflict_response(conflict)
    return {
        "members": [response.model_dump(mode="json") for response in responses],
        "updated_count": updated_count,
        "no_change_count": len(responses) - updated_count,
    }


@router.delete("/members/{member_id}")
@_translate_member_conflict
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
    # rollback で ORM の値が失効するので、再試行の外で控える
    actor_id, editable_project_id = current_user.id, _editable.id

    async def work():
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
            user_id=actor_id,
            project_id=project_id,
            action_type=ACTION_DELETE,
            target_table=AUDIT_TABLE,
            target_id=member_id,
            target_name=member_name,
            old_value=removed,
            new_value=None,
        )])

    # 編集の直後は裏の形状更新と重なる。部材の保存と同じ順番待ちと再試行で、
    # DB の競合（40001）を利用者の失敗にしない（編集してすぐ消すと 409 になっていた）
    await db.rollback()
    async with _project_write_lock(editable_project_id):
        await _run_member_write(db, work)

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
_BULK_BOOL_FIELDS = ("is_confirmed", "confirm_input", "is_deleted", "is_locked", "needs_review")
_BULK_ENUM_FIELDS: dict[str, tuple[str, ...]] = {
    "formwork_type": get_args(FormworkTypeLiteral),
    "location_type": get_args(LocationTypeLiteral),
    # 底面型枠の指定。'exclude'=計上しない（土間など地面に打つ床）、'include'=計上する（基礎梁）、
    # 'base'=底盤（計上せず、区分の順序で基礎として先に計る・床板だけ・2026-11-12）
    "bottom_face_policy": ("exclude", "include", "base"),
}
# NULL（=自動へ戻す）を受け付ける列。formwork_type/location_type は NOT NULL 列なので
# None を通すと DB エラーになる＝nullable な列だけを明示的に列挙する
_BULK_NULLABLE_ENUM_FIELDS = frozenset({"bottom_face_policy"})
# 面ごとの型枠の区分（2026-11-11）。値は案件の区分の一覧のコードか null（指定なし）。
# 一覧は案件ごとなので、ここでは形だけを見て、一覧にあるかは保存の直前に確かめる（_verify_member_classes）
_BULK_CLASS_FIELDS = tuple(_FACE_CLASS_FIELDS)
_BULK_ALLOWED_FIELDS = (set(_BULK_BOOL_FIELDS) | set(_BULK_ENUM_FIELDS) | set(_BULK_CLASS_FIELDS)
                        | {"review_reason"})

# 人が値を決め直した列。ここが変わったら「人間が確定させた部材」として印を付ける。
# AI 再取込（replace）の DELETE 条件は is_locked / is_confirmed が両方 false の部材だけを
# 消すので、印が付かないと人が直した型枠区分が再取込で自動判定値へ黙って戻る
# （単価が 1.3〜2 倍変わる値なので、戻ったことに金額で気づく＝手遅れになる）
_HUMAN_DECISION_FIELDS = frozenset(_BULK_ENUM_FIELDS)


def _validate_bulk_updates(updates: dict) -> dict:
    """許可列だけを取り出し、値が列の型に合うことを確かめる"""
    safe: dict = {}
    for key, value in updates.items():
        if key in (RESOLUTIONS_KEY, REVISION_KEY, "evidence_resolutions") or (
                key == "properties" and isinstance(value, dict) and {RESOLUTIONS_KEY, REVISION_KEY} & value.keys()):
            raise HTTPException(status_code=422, detail="項目別根拠は部材ごとの根拠登録操作を使用してください")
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
        elif key in _BULK_CLASS_FIELDS:
            if value == "":
                value = None
            if value is not None and (not isinstance(value, str) or not CODE_PATTERN.fullmatch(value)):
                raise HTTPException(status_code=422, detail="型枠の区分は、この案件の区分の一覧から選んでください")
        elif key in _BULK_BOOL_FIELDS and not isinstance(value, bool):
            raise HTTPException(
                status_code=422, detail=f"{key} には true / false を指定してください（受信値: {value}）",
            )
        elif key == "review_reason" and value is not None and not isinstance(value, str):
            raise HTTPException(status_code=422, detail="review_reason には文字列を指定してください")
        safe[key] = value
    return safe


@router.patch("/floors/{floor_id}/members/bulk-update")
@_translate_member_conflict
async def bulk_update_members(
    floor_id: UUID,
    body: BulkUpdateRequest,
    background_tasks: BackgroundTasks,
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
    await _verify_member_classes(db, floor.project_id, safe_updates)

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
    before_rows = (await db.execute(
        select(Member).where(
            Member.floor_id == floor_id, Member.id.in_(body.member_ids)
        )
    )).scalars().all()
    await attach_evidence_source_contexts(db, before_rows, floor.project_id, include_unresolved=True)
    before_by_id = {m.id: member_snapshot(m) for m in before_rows}
    basis = (await db.execute(select(Project.quantity_basis).where(Project.id == floor.project_id))).scalar_one()
    editable = [m for m in before_rows if not m.is_locked and not m.is_locked_by_approval]
    if safe_updates.get("bottom_face_policy") == BASE_SLAB_POLICY:
        for member in editable:
            _reject_base_slab_on_non_slab(member.type, BASE_SLAB_POLICY)
    if safe_updates.get("is_locked") is True:
        project = await db.get(Project, floor.project_id)
        for member in editable:
            _reject_premature_lock(member, project, False)
    explicit = safe_updates.get("confirm_input") is True or safe_updates.get("is_confirmed") is True
    # 検証を含む変更を同じトランザクションに収める。一部だけ確認済みにしない。
    for member in editable:
        previous = input_fingerprint(member)
        for key, value in safe_updates.items():
            if key not in ("confirm_input", "is_confirmed"):
                setattr(member, key, value)
        member.properties = human_properties(member.properties, member.properties)
        if "bottom_face_policy" in safe_updates:
            # 人が底面の扱いを選んだ（自動へ戻すも含む）。底盤の既定の出どころを外す（2026-11-30）
            member.properties = without_default(member.properties)
        if previous != input_fingerprint(member):
            invalidate_evidence_resolutions(member)
            # 一括更新は照合の印を送れない。値が変わった従来の読み方の部材は、照合の印を外す（確認 C）
            clear_reviewer_checks(member)
        if previous != input_fingerprint(member) or safe_updates.get("is_confirmed") is False:
            member.is_confirmed = False
        if explicit:
            if previous != input_fingerprint(member) and any(
                    issue["resolution_kind"] == "drawing_evidence" for issue in evidence_issues(member)):
                raise HTTPException(status_code=422, detail="入力変更を先に保存し、原図を再確認してから確定してください")
            confirm_input(member, current_user.id, basis)
    await db.flush()
    updated_ids = [m.id for m in editable]
    # 送られた項目が区分だけなら、要再計算の印を付けない（値が変わらなかった部材が混ざっていても同じ）
    class_only = bool(safe_updates) and safe_updates.keys() <= FACE_CLASS_FIELDS
    await log_operations(db, [{**build_entry(
            user_id=current_user.id,
            project_id=floor.project_id,
            action_type=ACTION_UPDATE,
            target_table=AUDIT_TABLE,
            target_id=m.id,
            target_name=m.name,
            old_value=before_by_id[m.id],
            new_value=member_snapshot(m),
        ), FACE_CLASS_ONLY_KEY: class_only} for m in editable])

    # 床板の「底盤」は区分の順序を変え、隣の壁・梁の切り方が変わる。部分更新と同じく形の作り直しを予約する
    # （積算準備・読取確認の「底盤として扱う」はこの経路・2026-11-12）
    if "bottom_face_policy" in safe_updates and updated_ids:
        schedule_geometry_refresh(background_tasks, floor.project_id, set(updated_ids))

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
        # 実際に書き換えた部材（積算準備の「底盤の可能性」から計上しないを付けた時など、
        # 画面がどの部材に効いたかを応答だけで確かめられるようにする・2026-11-11）
        "updated_ids": [str(member_id) for member_id in updated_ids],
    }
