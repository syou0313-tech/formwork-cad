"""
公共建築数量積算基準 準拠 型枠面積計算エンジン

国土交通省「公共建築数量積算基準（令和5年改定）」に基づく。

基本原則:
- 型枠 = コンクリート各部分の側面＋底面の面積
- 接続部は「さきの部分」の接触面を控除
- 梁と床板・同幅の柱と梁等を除き、接続部面積が1.0m²以下の場合は控除しない

参照: https://www.mlit.go.jp/common/001178206.pdf
"""
import logging
import math
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation
from uuid import UUID

from shapely.geometry import box
from shapely import wkt as shapely_wkt
from shapely.ops import transform as shapely_transform, unary_union
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.breakdown_axes import (
    FORMWORK_TYPE_LABELS,   # noqa: F401  既存の import 元を壊さないための再エクスポート
    LOCATION_TYPE_LABELS,   # noqa: F401  （実体は breakdown_axes・2026-08-03 移設）
    axes_for_member,
    build_breakdown_context,
    classification_label as _classification_label,
    core_item_key,
    core_item_key_candidates,
    row_group_key,
    row_sort_key,
)
from src.services.face_classes import load_context as load_face_context
from src.services.calculation_constants import (
    BASE_SLAB_POLICY,
    BOTTOM_FACE_EXCLUDED_POLICIES,
    CONNECTION_THRESHOLD,
    FOUNDATION_BEAM_COLUMN_THROUGH,
    HYBRID_B_TYPES,
    OPENING_AWARE_TYPES,
    SMALL_OPENING_THRESHOLD,
    STRUCTURE_TYPE_WALL,
    WALL_STRUCTURE_SLAB_TYPES,
    WALL_STRUCTURE_WALL_TYPES,
    opening_deduction_area,
    resolve_foundation_beam_column,
    resolve_small_opening_threshold,
    resolve_structure_type,
)
from src.services.wall_carried_beam_top import load_wall_carried_beam_tops
from src.services.slope_formwork import (
    SLOPE_AWARE_TYPES,
    resolve_slope_n,
    slope_top_area,
)
from src.db.queries.spatial_queries import (
    HUMAN_REVIEW_PREDICATE,
    INPUT_REVIEW_PREDICATE,
    MEMBER_WRITABLE_PREDICATE,
    SCHEDULE_GAP_PREDICATE,
    SCHEDULE_GAP_REASON,
)
from src.services.formwork_result import FormworkResult
from src.services.quantity_validation import EXTENT_COLUMNS, stored_quantity_errors, valid_quantity_value
from src.services.member_input_requirements import (
    calculation_completion,
    dimension_issue_message,
    missing_required_dimensions,
)
from src.services.bottom_formwork import bottom_formwork
from src.services.opening_service import OpeningProcessingService
from src.services.opening_voids import load_large_opening_voids, without_voids
from src.services.special_formwork_service import SpecialFormworkService, SPECIAL_TYPES, SPECIAL_LABELS
from src.services.auxiliary_items_service import AuxiliaryItemsService
from src.utils.jis_round import jis_round


def _exceeds_connection_threshold(area: float) -> bool:
    """接続部が「1.0㎡を超える」か（公共建築数量積算基準の控除判定）。

    契約精度（小数2位）へ丸めてから比べる。生の float で比べると、図面上は
    ちょうど 1.0 ㎡ の接続部（例: 貫入0.500 × 断面周長2.000）が
    1.0000000000000036 になり、3.6e-15 の計算誤差だけで「1.0㎡を超える」側へ
    落ちて控除が発生する。根拠の文面（jis_round 済み）は「1.0 m²/面 ≤ 1.0m² →
    控除なし」と表示しながら実際は控除する、という説明不能な状態になるため、
    判定と表示を同じ丸めに揃える。
    実測（2026-08-02 dev DB 全件）: 柱側・スラブ側でこの丸めにより判定が
    変わる接続部は 0 件（境界±1e-6 に載る行が 0 件）。
    """
    return jis_round(area, 2) > CONNECTION_THRESHOLD


# B 式の接触の候補と同じ。階段は箱でしか形を持たないので相手にしない。特殊型枠（面積や延長だけの部材）と「その他」は躯体の接続部ではない
_NOT_CONNECTION_TYPES = frozenset(SPECIAL_TYPES) | {"OPN", "OTH", "STR"}
_CONTACT_NUDGE = 0.001  # 面を法線方向へ 1mm 押し込む（B 式の fast_contact_area と同じ）
_EPS = 1e-9


def _member_box(m, w=None, h=None, d=None) -> tuple[float, float, float, float, float, float]:
    """部材の矩形範囲 (x0, x1, y0, y1, z0, z1)。pos_z は階内の部材中心。"""
    w, d, h = (float((m.width if w is None else w) or 0), float((m.depth if d is None else d) or 0),
               float((m.height if h is None else h) or 0))
    x, y, z = (float(getattr(m, "pos_x", 0) or 0), float(getattr(m, "pos_y", 0) or 0),
               float(getattr(m, "pos_z", 0) or 0))
    return x - w / 2, x + w / 2, y - d / 2, y + d / 2, z - h / 2, z + h / 2


def _side_contacts(mine, other) -> dict:
    """側面ごとに相手が接する矩形を返す。キーは ('X'|'Y', '-'|'+')、矩形は面内の（横, 高さ）。"""
    x0, x1, y0, y1, z0, z1 = mine
    ox0, ox1, oy0, oy1, oz0, oz1 = other
    zlow, zhigh = max(z0, oz0), min(z1, oz1)
    if zhigh - zlow <= _EPS:
        return {}
    faces = {}
    ylow, yhigh = max(y0, oy0), min(y1, oy1)
    if yhigh - ylow > _EPS:
        if ox0 <= x0 - _CONTACT_NUDGE <= ox1:
            faces[('X', '-')] = box(ylow, zlow, yhigh, zhigh)
        if ox0 <= x1 + _CONTACT_NUDGE <= ox1:
            faces[('X', '+')] = box(ylow, zlow, yhigh, zhigh)
    xlow, xhigh = max(x0, ox0), min(x1, ox1)
    if xhigh - xlow > _EPS:
        if oy0 <= y0 - _CONTACT_NUDGE <= oy1:
            faces[('Y', '-')] = box(xlow, zlow, xhigh, zhigh)
        if oy0 <= y1 + _CONTACT_NUDGE <= oy1:
            faces[('Y', '+')] = box(xlow, zlow, xhigh, zhigh)
    return faces


def _bottom_contact(mine, other):
    """底面に相手が接する（または横切る）矩形（x, y）。接していなければ None。"""
    x0, x1, y0, y1, z0, _ = mine
    ox0, ox1, oy0, oy1, oz0, oz1 = other
    if not (oz0 <= z0 - _CONTACT_NUDGE <= oz1):
        return None
    xlow, xhigh, ylow, yhigh = max(x0, ox0), min(x1, ox1), max(y0, oy0), min(y1, oy1)
    if xhigh - xlow <= _EPS or yhigh - ylow <= _EPS:
        return None
    return box(xlow, ylow, xhigh, yhigh)


# 壁の開口の空き（下限を超える開口・壁の中心からの相対の箱）。計算の処理の間だけ置く（2026-11-19・opening_voids.py）
_OPENING_VOIDS: ContextVar[dict] = ContextVar("estimation_opening_voids", default={})


@contextmanager
def opening_voids_scope(voids: dict):
    """{壁の id: [壁の中心からの相対の箱 (x0, x1, y0, y1, z0, z1)]} をこの中の計算に置く"""
    token = _OPENING_VOIDS.set(voids or {})
    try:
        yield
    finally:
        _OPENING_VOIDS.reset(token)


def _relative_voids(loaded: dict) -> dict:
    """load_large_opening_voids の絶対座標の空きを、壁の中心（pos_x, pos_y, 階内の pos_z＋階の高さ）からの相対へ直す"""
    out = {}
    for wall_id, entry in loaded.items():
        cx, cy, cz = entry["center"]
        out[wall_id] = [(x0 - cx, x1 - cx, y0 - cy, y1 - cy, z0 - cz, z1 - cz)
                        for x0, x1, y0, y1, z0, z1 in entry["voids"]]
    return out


def _voids_of(adj) -> list:
    """相手の壁の空きを、相手の箱と同じ座標（pos_x, pos_y, pos_z の枠）の箱で返す"""
    relative = _OPENING_VOIDS.get().get(str(getattr(adj, "id", "")))
    if not relative:
        return []
    x, y, z = (float(getattr(adj, "pos_x", 0) or 0), float(getattr(adj, "pos_y", 0) or 0),
               float(getattr(adj, "pos_z", 0) or 0))
    return [(x + a, x + b, y + c, y + d, z + e, z + f) for a, b, c, d, e, f in relative]


def _side_contacts_of(mine, adj) -> dict:
    """_side_contacts を相手の部材で測り、相手の壁の開口の空きを除く（空きは接していない・opening_voids.py）"""
    faces = _side_contacts(mine, _member_box(adj))
    voids = _voids_of(adj)
    if not voids:
        return faces
    x0, x1, y0, y1, _z0, _z1 = mine
    planes = {('X', '-'): x0, ('X', '+'): x1, ('Y', '-'): y0, ('Y', '+'): y1}
    out = {}
    for face, rect in faces.items():
        rest, _removed = without_voids(rect, face[0].lower(), planes[face], voids)
        if not rest.is_empty and rest.area > _EPS:
            out[face] = rest
    return out


def _bottom_contact_of(mine, adj):
    """_bottom_contact を相手の部材で測り、相手の壁の開口の空きを除く（空きは接していない）"""
    rect = _bottom_contact(mine, _member_box(adj))
    voids = _voids_of(adj)
    if rect is None or not voids:
        return rect
    rest, _removed = without_voids(rect, 'z', mine[4], voids)
    return rest if not rest.is_empty and rest.area > _EPS else None


def _connection_neighbors(m, adjacent):
    """同じ階の接続相手（自分自身と、躯体でない部材を除く）。"""
    return [adj for adj in (adjacent or ())
            if adj.id != m.id and adj.type not in _NOT_CONNECTION_TYPES]


def _free_end_area(m, w, h, d, along_x: bool, adjacent) -> tuple[float, list[str]]:
    """長手の両端のうち、他の部材に接していない部分の面積（基準 通則(2)1)、(3)2)、(5)2)）。

    接している部分は接続部なので面積によらず拾わない。階段は壁の端の接続部に数えない
    （基準 (5)2)「階段スラブによる壁の型枠の欠除はないものとする」）。
    """
    mine = _member_box(m, w, h, d)
    x0, x1, y0, y1, z0, z1 = mine
    axis = 'X' if along_x else 'Y'
    end = box(y0, z0, y1, z1) if along_x else box(x0, z0, x1, z1)
    total = 0.0
    reasons = []
    for side in ('-', '+'):
        covered = []
        for adj in _connection_neighbors(m, adjacent):
            if getattr(m, "type", None) == 'WAL' and adj.type == 'STR':
                continue
            rect = _side_contacts_of(mine, adj).get((axis, side))
            if rect is not None:
                covered.append(rect)
        hidden = unary_union(covered).area if covered else 0.0
        free = max(end.area - hidden, 0.0)
        total += free
        reasons.append(
            f"端({side}側) {jis_round(end.area, 2)} m² − 接続部 {jis_round(hidden, 2)} m²"
            f" = 計上 {jis_round(free, 2)} m²"
        )
    return total, reasons


def _threshold_side_deductions(m, w, h, d, adjacent, skip_types=frozenset(),
                               always_types=frozenset(), always_label="") -> tuple[dict, list[str]]:
    """長手の側面への接続を 1 か所（面×相手）ごとに 1.0㎡ で判定し、引く矩形を面ごとに返す。

    端の面は _free_end_area が扱うので、ここでは長手に沿う 2 面だけを見る。
    always_types の相手は通則(2)2) の面積によらず引く接続部（壁式構造の壁と床板など）。
    """
    mine = _member_box(m, w, h, d)
    long_x = w > d
    long_faces = (('Y', '-'), ('Y', '+')) if long_x else (('X', '-'), ('X', '+'))
    deducted: dict = {}
    reasons = []
    for adj in _connection_neighbors(m, adjacent):
        if adj.type in skip_types:
            continue
        contacts = _side_contacts_of(mine, adj)
        for face in long_faces:
            rect = contacts.get(face)
            if rect is None:
                continue
            label = f"{adj.type}({adj.name})接続({face[0]}{face[1]}面) {jis_round(rect.area, 2)} m²"
            # 底盤（'base'）は床板ではないので、面積によらず引く相手にしない（1.0㎡ の判定・2026-11-12）
            if adj.type in always_types and getattr(adj, "bottom_face_policy", None) != BASE_SLAB_POLICY:
                deducted.setdefault(face, []).append(rect)
                reasons.append(f"{label} → {always_label}（面積閾値なし）→ 控除対象")
            elif _exceeds_connection_threshold(rect.area):
                deducted.setdefault(face, []).append(rect)
                reasons.append(f"{label} > {CONNECTION_THRESHOLD}m² → 控除対象")
            else:
                reasons.append(f"{label} ≤ {CONNECTION_THRESHOLD}m² → 控除なし")
    return deducted, reasons

logger = logging.getLogger(__name__)


def _decimal_prism_volume(plan_wkt: str, height: float) -> Decimal:
    """Finite plan coordinates use the shoelace formula before any binary products."""
    shape = shapely_wkt.loads(plan_wkt)
    def ring_area(ring):
        points = [(Decimal(str(x)), Decimal(str(y))) for x, y in ring.coords]
        return abs(sum(x1*y2-x2*y1 for (x1,y1),(x2,y2) in zip(points, points[1:]))) / 2
    area = ring_area(shape.exterior) - sum(ring_area(r) for r in shape.interiors)
    return area * Decimal(str(height))


def _apply_concrete_geometry(member, result: FormworkResult) -> dict | None:
    """体積の外接矩形代用をやめ、開口前の実形状から基準上の開口だけ控除する。"""
    if result.has_error or member.type not in HYBRID_B_TYPES:
        return None
    rectangle_volume = float(member.width or 0) * float(member.depth or 0) * float(member.height or 0)
    opening_volume = (max(0.0, rectangle_volume - result.concrete_volume)
                      if member.type in OPENING_AWARE_TYPES else 0.0)
    # A's subtraction may leave binary cancellation noise (for example 3-2.8).
    # Keep twelve decimal places, far below the 0.001 m3 output unit.
    opening_volume = round(opening_volume, 12)
    proof = getattr(member, "b_inputs", None)
    proof = proof if isinstance(proof, dict) else {}
    gross = proof.get("gross_solid_volume_m3")
    remaining = proof.get("remaining_volume_before_openings_m3")
    source = "geometry_before_openings"
    exact_gross = proof.get("gross_solid_volume_exact_m3")
    exact_remaining = proof.get("remaining_volume_before_openings_exact_m3")
    if exact_gross is not None and exact_remaining is not None:
        # The box CSG path records decimal interval arithmetic tied to its saved geometry.
        # Keep the decimal value through final subtraction; ST_Volume alone can fall
        # just below a half-up boundary such as 0.1785.
        gross, remaining = exact_gross, exact_remaining
        source = "decimal_orthogonal_difference"
    if gross is None or remaining is None:
        # Aのみの経路でも、明示輪郭を外接矩形へ置き換えない。
        footprint = getattr(member, "footprint_area", None)
        if footprint is None:
            return None
        gross = remaining = float(footprint) * float(member.height or 0)
        source = "plan_outline_prism"
    try:
        remaining_decimal = Decimal(str(remaining))
        if source == "decimal_orthogonal_difference":
            gross_decimal = Decimal(str(gross))
            if (not gross_decimal.is_finite() or not remaining_decimal.is_finite()
                    or not Decimal(0) <= remaining_decimal <= gross_decimal):
                raise ValueError("直交差分の十進体積根拠が不正です")
        gross, remaining = float(gross), float(remaining)
        if not all(math.isfinite(value) and value >= 0 for value in (gross, remaining)) or remaining > gross + 1e-8:
            raise ValueError("立体体積の計算根拠が不正です")
        removed = max(0.0, gross - remaining)
        plan_wkt = getattr(member, "plan_wkt", None)
        if plan_wkt and (opening_volume > 0 or getattr(member, "opening_count", 0)):
            plan = shapely_wkt.loads(plan_wkt)
            if plan.interiors:
                raise ValueError(
                    "輪郭の内孔と開口が併存しています。同じ空隙の二重控除を避けるため、"
                    "輪郭または開口へ表現を統一して再計算してください"
                )
            if opening_volume > 0 and not plan.equals(box(*plan.bounds)):
                raise ValueError(
                    "矩形でない輪郭と開口の体積控除が併存しています。開口位置の厚さや"
                    "輪郭との重なりを確認し、重ならない部材へ分割して再計算してください"
                )
        no_member_overlap = (gross_decimal == remaining_decimal
                             if source == "decimal_orthogonal_difference" else removed == 0)
        if no_member_overlap and plan_wkt:
            exact_gross = _decimal_prism_volume(plan_wkt, member.height)
            # Only use the exact prism when the saved solid has the same dimensions.
            # A precision-grid alteration remains visible through the geometry proof.
            if abs(float(exact_gross) - gross) <= 1e-8:
                gross = remaining = float(exact_gross)
                remaining_decimal = exact_gross
                removed = 0.0
                source = "decimal_plan_outline_prism"
        overlap_inside_openings = None
        if removed > 0 and opening_volume > 0:
            # 重なりと開口が交わると、同じ空きを 2 回引く。形の計算 B が箱の差で「開口の立体」と
            # 「重なりと開口を両方引いた残り」を 10 進で測れていて、開口の立体が A の開口控除と一致する
            # 時だけ、交わりを重なりの側から戻す（1 回だけ引く）。測れない・合わない時は今までどおり止める
            # （2026-11-19。岐阜の壁 1 枚が、角の重なりと腰壁の上の開口の併存で 0.00 になっていた）
            overlap_inside_openings = _overlap_inside_openings(
                proof, source, remaining_decimal,
                gross_decimal if source == "decimal_orthogonal_difference" else None, opening_volume)
            if overlap_inside_openings is None:
                raise ValueError(
                    "部材重複と開口の体積控除が併存しています。二重控除を避けるため、"
                    "重ならない部材へ分割して再計算してください"
                )
            remaining_decimal += overlap_inside_openings
            removed = float(Decimal(str(gross)) - remaining_decimal)
            remaining = float(remaining_decimal)
            source = "decimal_orthogonal_difference_with_openings"
        if opening_volume > remaining + 1e-8:
            raise ValueError("基準上の開口控除体積が実輪郭の体積を超えています。開口を確認してください")
    except (TypeError, ValueError, OverflowError, InvalidOperation) as exc:
        result.has_error = True
        result.reasons.append(f"コンクリート計算エラー: {exc}")
        return {"source": source, "error": str(exc)}
    result.concrete_volume = max(0.0, float(remaining_decimal - Decimal(str(opening_volume))))
    result.reasons.append(
        f"コンクリート = 実輪郭体積{gross:.6f} − 部材重複{removed:.6f}"
        f" − 基準上の開口{opening_volume:.6f} = {result.concrete_volume:.6f} m³"
        "（小開口の体積は基準設定に従う）"
    )
    if overlap_inside_openings is not None:
        result.reasons.append(
            f"部材重複のうち開口の中の {float(overlap_inside_openings):.6f} m³ は開口控除と同じ空きなので、"
            "重なりの側から除いた（形の計算の箱の差で測定）"
        )
    proof_out = {"source": source, "gross_volume_m3": gross, "member_overlap_deduction_m3": removed,
                 "standard_opening_deduction_m3": opening_volume, "adopted_volume_m3": result.concrete_volume}
    if overlap_inside_openings is not None:
        proof_out["member_overlap_inside_openings_m3"] = float(overlap_inside_openings)
    return proof_out


def _overlap_inside_openings(proof: dict, source: str, remaining: Decimal, gross: Decimal | None,
                             opening_volume: float) -> Decimal | None:
    """重なり（先の部材に引かれた部分）と開口が交わる体積。測れない・根拠が合わない時は None。

    交わり = 両方引いた残り −（重なりだけ引いた残り − 開口の立体）。0 以上で、開口の立体と重なりの体積を
    超えないこと。開口の立体は A の開口控除の体積（1 か所の見付×壁厚の合計）と 1e-9 m³ で一致すること
    （小さい開口を A が引かない・開口どうしが重なる・円形などで合わない時は使わない）。"""
    if source != "decimal_orthogonal_difference" or gross is None:
        return None
    solid_text = proof.get("opening_solid_volume_exact_m3")
    after_text = proof.get("remaining_volume_after_openings_exact_m3")
    if solid_text is None or after_text is None:
        return None
    opening_solid, after_both = Decimal(str(solid_text)), Decimal(str(after_text))
    if not (opening_solid.is_finite() and after_both.is_finite()):
        return None
    if abs(opening_solid - Decimal(str(opening_volume))) > Decimal("1e-9"):
        return None
    inside = after_both - (remaining - opening_solid)
    if inside < 0 or inside > opening_solid or inside > gross - remaining:
        return None
    return inside


# ============================================================
# 型枠区分の日本語ラベル（S1-B 追加・社内フォーマット出力用）
# ============================================================
#
# FORMWORK_TYPE_LABELS / LOCATION_TYPE_LABELS / _classification_label の実体は
# breakdown_axes.py へ移設（2026-08-03 段階3-1）。
# 単価カタログ（unit_price_service）も同じ定数を読むようにして二重定義を無くした。
# 上の import は、既存の import 元（tests / 他サービス）を壊さないための再エクスポート。


def _horizontal_length(m) -> float:
    """壁系部材（WAL/FND/FGB）の水平延長（m）。

    長手の判定は _calc_wall / _calc_foundation_beam と同一契約の max(width, depth)。
    AI取込の Y 方向部材はスパンが depth に格納されるため、width 固定は壁厚を
    延長と誤認して補助項目（目地棒・止水板）が桁違いに過小になる（2026-07-28 敵対レビュー検出）。
    """
    return max(float(m.width or 0), float(m.depth or 0))


# ============================================================
# 階段の段情報（2026-08-01 段階1-2）
# ============================================================
#
# 出典: 基準 第4編第2章第2節 (6)2)「底面、他の部分に接続しない側面、踏面及び蹴上げの面積」。
#   各面の算式は図面から一意に決まる寸法だけで組み、決まらない寸法は入力として人に出させる。
#   段数・蹴上・踏面は必須（不足は計算対象外）。側板のせいと踊り場は入力が無ければ計上しない。
#   （踏面・蹴上から側板のせいを導く等、寸法どうしの流用はしない）

# member.properties に入れるキー名。画面（StairSection.tsx）と AI 抽出プロンプト
# （ai_vision_service STEP11）が書き込む名前と一致させること。
# 片方だけ変えると人が入れた段数が数量に届かず、階段だけ静かに過小になる。
STAIR_STEP_COUNT_KEY = "step_count"        # 段数（個数）
STAIR_RISER_KEY = "riser"                  # 蹴上（mm）
STAIR_TREAD_KEY = "tread"                  # 踏面（mm）
STAIR_SIDE_DEPTH_KEY = "side_depth"        # 側板（ささら）のせい＝見付け高さ（mm）
STAIR_LANDING_WIDTH_KEY = "landing_width"  # 踊り場の幅（m）
STAIR_LANDING_DEPTH_KEY = "landing_depth"  # 踊り場の奥行（m）

# 段数×蹴上（踏面）と部材寸法の食い違いを根拠文に書き始める幅。
# 図面の丸めや段鼻の有無ではここまで開かない＝超えたら入力の取り違えを疑う
STAIR_DIMENSION_TOLERANCE = 0.05

# mm で受ける欄（蹴上・踏面・側板のせい）に m の値が入ったことを疑う下限（mm）。
# 建築の蹴上・踏面・ささらせいが 10mm を下回ることはない。0.15 のような値が来たら
# 単位の取り違えで、面積がほぼ 0 になったまま黙って過小になる＝根拠文で知らせる。
STAIR_MM_MIN_PLAUSIBLE = 10.0

# 踊り場（m で受ける欄）の受け入れ上限と、mm 取り違えを疑う下限（m）。
#
# 2026-08-03 段階4 是正: 同じ「階段詳細」パネルに mm 欄（蹴上・踏面・側板のせい）と
# m 欄（踊り場の幅・奥行）が隣り合っており、mm 感覚で 1200 と打つと
# 1200 × 1200 ＝ 1,440,000 m² が gross にそのまま乗っていた（上限も警告も無し）。
# mm 側3項目には STAIR_MM_MIN_PLAUSIBLE の疑い警告があるのに、m 側だけ無検査だった。
#   上限 30 m … 建築の踊り場が1辺 30m を超えることはない（超えたら計上せず理由を出す）
#   下限 0.5 m … 人が通れない大きさ＝単位取り違えを疑う（値は使うが警告する）
STAIR_LANDING_MAX_M = 30.0
STAIR_LANDING_MM_SUSPECT = 0.5


def _positive(value) -> float | None:
    """正の数として読めれば float、読めなければ None（＝未入力扱い）

    properties は人と AI の両方が書く JSONB で、None・空文字・0・文字列が普通に来る。
    「入っていない」と「0 が入っている」を同じ未入力として扱い、
    根拠のない 0 を数量へ流さない（0 段の階段は存在しない）。
    """
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if num > 0 else None


# ============================================================
# 内訳書の行を組む（2026-08-03 段階3-1）
# ============================================================


def build_breakdown_rows(
    results,
    member_by_id: dict,
    adopted_by_member: dict,
    excluded_types=(),
    context: dict | None = None,
) -> list[dict]:
    """採用値を「部位グループ × 階 × 型枠区分」の行へ積み上げる唯一の関数

    ここが内訳書（Excel・画面プレビュー・単価の引き当て）の共通の出所になる。
    出力側でもう一度集計し直すと、画面と Excel で数字が食い違う。

    ## 総量は動かない
    1部材の採用値は、区分ごとの分（側面の分・底面の分）に分かれて、最大 2 行に入る
    （面ごとの区分・2026-11-11。底面の区分が側面と同じ部材は今までどおり 1 行）。
    分けた分の和は必ずその部材の採用値なので、軸を増やしても採用値の合計は変わらない。
    `tests/test_internal_breakdown_export.py::test_row_quantities_sum_to_total` が固定。
    行の count は「その行に面積が入っている部材の数」（2 行に分かれた部材は両方で数える）。

    ## 軸を足す側へ
    この関数は直さない。`breakdown_axes.py` の
    `BREAKDOWN_ROW_AXES` / `CORE_PRICE_AXES` / `axes_for_member` を直す。

    Args:
        results: FormworkResult のリスト（member_type / formwork_type / location_type を持つ）
        member_by_id: member_id(str) → members×floors の行（floor_id/floor_name/elevation）
        adopted_by_member: member_id(str) → (採用面積, 採用体積, 出所)。採用値のSSoT
        excluded_types: コア型枠から外す部材種別（特殊型枠7種）。
            内訳書では別セクションで掲げるため、ここで二重計上しない
        context: プロジェクト単位の前計算（build_breakdown_context の戻り値）

    Returns:
        行の list（内訳書に並べる順）。各行は軸・ラベル・数量・member_ids・単価キーを持つ
    """
    grouped: dict[tuple, dict] = {}
    face = (context or {}).get("face")
    for r in results:
        if r.member_type in excluded_types:
            continue
        adopted = adopted_by_member.get(r.member_id)
        if adopted is None:
            # 採用値が無い＝集計の対象外。数量を勝手に 0 で作らない
            continue
        fw_sum, cv_sum = adopted[0], adopted[1]

        member_row = member_by_id.get(r.member_id)
        if face is None or member_row is None:
            parts = [{"class": r.formwork_type, "area": fw_sum, "volume": cv_sum}]
        else:
            # 面ごとの区分（face_classes）。底面の区分が側面と違う部材だけ 2 つの分に分かれる
            parts = face.parts(member_row, r.formwork_type, adopted)
        for part in parts:
            axes = axes_for_member(
                member_row,
                formwork_type=part["class"],
                location_type=r.location_type,
                member_type=r.member_type,
                context=context,
            )
            key = row_group_key(axes)
            row = grouped.get(key)
            if row is None:
                row = {
                    **axes,
                    "count": 0,
                    "formwork_area": 0.0,
                    "concrete_volume": 0.0,
                    "member_ids": [],
                    # 単価キー（現行の全軸）と、旧キーへ落ちる候補列。
                    # 候補の順に引いて最初に当たった単価を使う（unit_price 側で解決）
                    "item_key": core_item_key(axes),
                    "item_key_candidates": core_item_key_candidates(axes),
                }
                grouped[key] = row
            row["count"] += 1
            row["formwork_area"] += part["area"]
            row["concrete_volume"] += part["volume"]
            row["member_ids"].append(str(r.member_id))

    rows = sorted(grouped.values(), key=row_sort_key)
    for row in rows:
        # 丸めは「部材単位で jis_round(2) 済みの値の単純和」を最後に一度だけ整える。
        # 部材値がすでに小数2位なので、この丸めで値は変わらない（浮動小数の桁ゴミ落とし）
        row["formwork_area"] = jis_round(row["formwork_area"], 2)
        row["concrete_volume"] = jis_round(row["concrete_volume"], 3)
    return rows


def rollup_classification(rows: list[dict]) -> list[dict]:
    """内訳書の行を旧来の6区分（型枠種別 × 部位区分）へ畳む

    by_classification は accuracy.py / audit_report_service.py / 旧テストが読む。
    別集計で作り直すと畳んだ値と行の値がずれるため、**必ず行から畳む**。
    畳む前後で合計が変わらないことは
    tests/test_internal_breakdown_export.py::test_classification_is_rollup_of_rows が固定。
    """
    merged: dict[tuple[str, str], dict] = {}
    for row in rows:
        ck = (row["formwork_type"], row["location_type"])
        item = merged.get(ck)
        if item is None:
            item = {
                "formwork_type": row["formwork_type"],
                "location_type": row["location_type"],
                # 行が持つ区分の名前を使う（案件で足した区分は、名前が行にしか無い）
                "label": row.get("class_label") or _classification_label(*ck),
                "count": 0,
                "formwork_area": 0.0,
                "concrete_volume": 0.0,
                "member_ids": [],
            }
            merged[ck] = item
        item["count"] += row["count"]
        item["formwork_area"] += row["formwork_area"]
        item["concrete_volume"] += row["concrete_volume"]
        item["member_ids"].extend(row["member_ids"])

    out = []
    for ck in sorted(merged):
        item = merged[ck]
        item["formwork_area"] = jis_round(item["formwork_area"], 2)
        item["concrete_volume"] = jis_round(item["concrete_volume"], 3)
        out.append(item)
    return out


def rollup_classes(rows: list[dict], catalog_order: list[str] | None = None) -> list[dict]:
    """内訳書の行を、型枠の区分ごとに畳む（面ごとの区分・2026-11-11）

    「在来型枠の合計」と「別の行にする区分ごとの合計」を分けて出すための材料。必ず行から畳む。
    count は、その区分に面積が入っている部材の数（同じ部材を 2 回数えない）。
    """
    merged: dict[str, dict] = {}
    members: dict[str, set] = {}
    for row in rows:
        code = row["formwork_type"]
        item = merged.setdefault(code, {
            "code": code, "name": row.get("class_name") or code,
            "total": row.get("class_total") or "conventional", "formwork_area": 0.0,
        })
        item["formwork_area"] += row["formwork_area"]
        members.setdefault(code, set()).update(row["member_ids"])
    order = {code: index for index, code in enumerate(catalog_order or [])}
    out = []
    for code in sorted(merged, key=lambda c: (order.get(c, len(order)), c)):
        item = merged[code]
        item["formwork_area"] = jis_round(item["formwork_area"], 2)
        item["count"] = len(members[code])
        out.append(item)
    return out


async def build_summary(
    db: AsyncSession,
    project_id: UUID,
    members,
    member_by_id: dict,
    results,
    adopted_by_member: dict,
    zone_parts: dict | None = None,
) -> dict:
    """採用値から summary（集計ブロック）を組む唯一の関数

    2026-08-03 段階4-2 で `calculate_project` の後半から切り出した。
    切り出した理由: 帳票（PDF・内訳書）は **保存値を読むだけ** の経路
    （`quantity_read_service`）へ移した。両者が別々に集計を書くと、
    「画面の合計と提出帳票の合計が違う」が必ず起きる。集計は1本にする。

    **この関数は DB を書き換えない**（読むのは補助項目の上書きと
    projects.settings だけ）。書込は呼び出し側（calculate_project）の責任。

    Args:
        members: members×floors の行（階高・階名まで含む。軸の前計算に使う）
        member_by_id: member_id(str) → 上記の行
        results: FormworkResult 相当（member_type / formwork_type / location_type / reasons）
        adopted_by_member: member_id(str) → (採用面積, 採用体積, 出所)。採用値のSSoT
        zone_parts: 拾う工区で按分した部材の member_id(str) → (1 つ目の工区の側の割合, 1 つ目の側を拾うか,
            按分の前の面積)（板 T-K0）。面の区分は按分の前の面積で分けてから底面を按分する

    Returns:
        dict: by_type / by_breakdown / by_classification / special_formwork /
              auxiliary_items / embedded_hardware / total_formwork / total_concrete
    """
    by_type: dict = {}
    member_ids_by_type: dict[str, list] = {}
    total_fw = 0
    total_cv = 0

    for r in results:
        fw_sum, cv_sum, _ = adopted_by_member[r.member_id]

        # By type
        t = r.member_type
        if t not in by_type:
            by_type[t] = {"count": 0, "formwork": 0, "concrete": 0}
        by_type[t]["count"] += 1
        by_type[t]["formwork"] += fw_sum
        by_type[t]["concrete"] += cv_sum
        member_ids_by_type.setdefault(t, []).append(str(r.member_id))

        total_fw += fw_sum
        total_cv += cv_sum

    # 内訳書の行（部位グループ × 階 × 型枠区分・2026-08-03 段階3-1）。
    # 特殊型枠7種は「特殊型枠」セクションで別掲するためコア型枠から除外する
    # （旧実装は両方に計上され、内訳書の総合計が特殊型枠分だけ過大だった）
    # 面ごとの区分（2026-11-11）: 案件の区分の一覧・決まり・保存済みの底受けの内訳を読む（読むだけ）
    face = await load_face_context(db, project_id)
    face.zone_parts = dict(zone_parts or {})
    by_breakdown = build_breakdown_rows(
        results,
        member_by_id=member_by_id,
        adopted_by_member=adopted_by_member,
        excluded_types=SPECIAL_TYPES,
        context={**build_breakdown_context(members), "face": face},
    )
    # 旧来の6区分は **行から畳んで作る**（別集計を書くと行と合計がずれる）
    by_classification_list = rollup_classification(by_breakdown)
    # 区分ごとの合計も行から畳む。在来型枠の合計は、「別の行にする」区分でない区分の行の合計
    # （内訳書・根拠書の「うち 在来型枠の合計」と同じ作り方。全体から引く作り方では、特殊型枠のある案件で
    # 特殊型枠の分だけ画面と帳票が食い違った。2026-11-11 レビュー）
    by_class = rollup_classes(by_breakdown, list(face.catalog))
    separate_classes = [item for item in by_class if item["total"] == "separate"]
    conventional_total = jis_round(sum(item["formwork_area"] for item in by_class if item["total"] != "separate"), 2)
    # 前書きの決まりの文に出す階の名前は、階の表から引く（部材の無い階の決まりも、階の名前で出す）
    floor_names = {str(row.id): row.name or "" for row in (await db.execute(
        text("SELECT id, name FROM floors WHERE project_id = :pid"), {"pid": project_id})).fetchall()}

    # S1-C: 特殊型枠の集計
    special_formwork = [
        {
            "type": t,
            "label": SPECIAL_LABELS[t],
            "count": by_type[t]["count"],
            "formwork_area": jis_round(by_type[t]["formwork"], 2),
            "member_ids": member_ids_by_type.get(t, []),
        }
        for t in SPECIAL_TYPES if t in by_type
    ]

    # S1-D: 補助項目の算出
    # 目地棒・止水板の母数=壁/基礎壁の水平延長（m）。
    # 長手の判定は _calc_wall / _calc_foundation_beam と同じ契約 max(width, depth)
    # （Y方向部材はスパンが depth に入るため width 固定だと壁厚を延長と誤認し桁違いに過小）
    # 拾う工区で境をまたぐ壁は、延長も面積と同じ割合・同じ丸めで拾う側だけにする（板 T-K0 の 4 まとまり目）
    from src.services.work_zones import selected_length
    wall_length = sum(
        selected_length(_horizontal_length(m), face.zone_parts.get(str(m.id))) for m in member_by_id.values()
        if m.type == "WAL" and not getattr(m, "is_deleted", False)
    )
    foundation_length = sum(
        selected_length(_horizontal_length(m), face.zone_parts.get(str(m.id))) for m in member_by_id.values()
        if m.type in ("FND", "FGB") and not getattr(m, "is_deleted", False)
    )
    summary_for_aux = {
        "total_formwork": jis_round(total_fw, 2),
        "by_type": by_type,
        "wall_length": jis_round(wall_length, 2),
        "foundation_length": jis_round(foundation_length, 2),
    }
    # 人による上書き（2026-08-03 段階3-3）。
    # quantity は **実効値**（上書きがあれば上書き値・無ければ自動算出値）で、
    # 自動算出値は auto_quantity に必ず残す。
    # 上書きは別テーブルに持つので、再計算しても消えない
    # （自動算出値だけが最新の部材構成に追従する）
    aux_overrides = await AuxiliaryItemsService.get_overrides(db, project_id)
    auxiliary_items = [
        {
            "name": item.name,
            "quantity": jis_round(item.quantity, 2),
            "unit": item.unit,
            "basis": item.basis,
            # --- 自動算出値（上書きされても消さない。上書きの妥当性を検算する材料）---
            "auto_quantity": jis_round(item.auto_quantity, 2),
            "auto_basis": item.auto_basis,
            # 係数が暫定 1.0 のままであることの明示（確定値と誤読させない）
            "provisional": item.provisional,
            "provisional_note": item.provisional_note,
            # --- 上書きの出所 ---
            "is_overridden": item.is_overridden,
            "override_reason": item.override_reason,
            "overridden_by_name": item.overridden_by_name,
            "overridden_at": item.overridden_at,
        }
        for item in AuxiliaryItemsService.calculate(summary_for_aux, aux_overrides)
    ]

    # S1-E: 打込み金物手間（Project.settings から読み取り）
    project_result = await db.execute(
        text("SELECT settings FROM projects WHERE id = :pid"),
        {"pid": project_id},
    )
    project_row = project_result.fetchone()
    embedded_hardware = []
    additional_items = []
    if project_row and project_row.settings:
        embedded_hardware = project_row.settings.get("embedded_hardware", [])
        # 別途計上（2026-08-12 G-2）。日本型枠工事業協会の標準見積内訳書は
        # ㎡建ての本体が 9 行に対し、別途計上（補正割増・雑型枠・型枠関連雑）が
        # 約 58 行あり、単位も m / ヶ所 / 本 が混在する。品目を製品側で固定すると
        # 必ず「この現場だけの割増」が入る場所を失い、利用者は別 Excel へ
        # 転記して作り直す＝拾い漏れゼロと根拠の追跡がそこで切れる。
        # よって **品目を固定せず、行を人が足せる器** として持つ
        additional_items = project_row.settings.get("additional_items", [])

    return {
        "by_type": {k: {kk: jis_round(vv, 2) for kk, vv in v.items()} for k, v in by_type.items()},
        # 内訳書の行（部位グループ × 階 × 型枠区分・2026-08-03 段階3-1）。
        # by_classification はこれを畳んだもの＝両者の合計は常に一致する
        "by_breakdown": by_breakdown,
        "by_classification": by_classification_list,  # S1-B 追加
        "special_formwork": special_formwork,          # S1-C 追加
        "auxiliary_items": auxiliary_items,             # S1-D 追加
        "embedded_hardware": embedded_hardware,        # S1-E 追加
        "additional_items": additional_items,           # 別途計上（2026-08-12 G-2）
        "total_formwork": jis_round(total_fw, 2),
        "total_concrete": jis_round(total_cv, 3),
        # 面ごとの区分（2026-11-11）。total_formwork は今までどおり全部の合計。
        # 「別の行にする」区分を使っていない案件では、separate_classes は空で、conventional_total は型枠工事の行の合計
        # （特殊型枠の無い案件では total_formwork と同じ）
        "by_class": by_class,
        "separate_classes": separate_classes,
        "conventional_total": conventional_total,
        # 特殊型枠（溝・釜場など。内訳書では別の節）の合計。在来型枠の合計 ＋ 別の行の区分 ＋ これ ＝ total_formwork
        "special_total": jis_round(sum(item["formwork_area"] for item in special_formwork), 2),
        "face_classes": {
            "split_members": len(face.split_members),
            "unsplit_members": len(face.unsplit_members),
            "unsplit_member_ids": face.unsplit_members[:200],
            "undecided_rule_members": len(face.resolver.undecided_members),
            # 帳票の前提に印字する文（区分の一覧と決まり）。足した区分も決まりも無ければ空
            "notes": face.notes(floor_names),
        },
    }


class _ColumnView:
    """柱の行の写し。計算の時だけ中心の高さ（階内相対）と高さを差し替える（部材の値は書き換えない）"""

    def __init__(self, row, pos_z: float, height: float):
        self._row = row
        self.pos_z = pos_z
        self.height = height

    def __getattr__(self, name):
        return getattr(self._row, name)


class _CandidateView:
    """候補の場合の写し（2026-11-29 第 171 回）。幅・奥行・高さと、高さを替えた時の中心の高さ（今の天端を保つ）だけを
    差し替える（部材の値は書き換えない・_ColumnView と同じ作り）"""

    def __init__(self, row, **values):
        self._row = row
        self.__dict__.update(values)

    def __getattr__(self, name):
        return getattr(self._row, name)


def _with_candidate(row, change: dict):
    values = dict(change)
    if "height" in change and row.pos_z is not None:
        values["pos_z"] = float(row.pos_z) + float(row.height or 0) / 2 - change["height"] / 2
    return _CandidateView(row, **values)


def _swap_neighbor(adjacent: list, source_id: str, view) -> list:
    """隣の一覧の、割れている部材の所だけを候補の写しに替える（別の階の写しは同じ高さの差で写し直す）"""
    out = []
    for adj in adjacent:
        if str(adj.id) != source_id:
            out.append(adj)
        elif isinstance(adj, _ColumnView):
            shift = float(adj.pos_z) - float(adj._row.pos_z or 0)
            out.append(_ColumnView(view, float(view.pos_z or 0) + shift, float(view.height or 0)))
        else:
            out.append(view)
    return out


def _candidate_ranges(results, rows_by_id: dict, inputs_by_id: dict, provisional_ids: set, causes: dict,
                      formula, column_views: dict, neighbors) -> dict[str, dict]:
    """仮の部材ごとの候補の幅（calculation_reasons.input_values の candidate_range）。

    値だけが割れている部材 C（quantity_validation.RANGE_VALUE の元）ごとに候補の場合（candidate_scenarios）を作り、C と、
    C の候補の箱に接して待つ部材を、今と同じ式（formula）・同じ隣（neighbors。C の所だけ写し）で計算し直す。幅は、
    {今の値}∪{場合ごとの値} の最小と最大を部材ごとに丸めた値（面積 0.01㎡・体積 0.001m³）。採用値が形の計算 B の部材は
    採用値＋（積算式の場合の値 − 積算式の今の値）。効く C が複数なら C ごとに独立に変え、差の最小どうし・最大どうしを足す。
    ほかの理由で待つ部材は {"unavailable": 理由}（0 や今の値で埋めない）"""
    from src.services.member_evidence_review import candidate_scenarios
    from src.services.quantity_validation import (
        COLUMN_BOTTOM_TYPES, RANGE_COLUMN, RANGE_FAILED, RANGE_FIXED, RANGE_NO_CANDIDATE, RANGE_POSITION,
        RANGE_UNREADABLE, RANGE_VALUE,
    )

    by_id = {r.member_id: r for r in results}
    scenarios: dict[str, tuple[list, list]] = {}

    def scenarios_of(source):
        if source not in scenarios:
            scenarios[source] = candidate_scenarios(inputs_by_id.get(source) or {})
        return scenarios[source]

    out: dict[str, dict] = {}
    for mid in sorted(provisional_ids):
        r, row = by_id.get(mid), rows_by_id.get(mid)
        if r is None or row is None or r.has_error:
            continue
        if row.is_locked or row.is_locked_by_approval:
            out[mid] = {"unavailable": RANGE_FIXED}
            continue
        found = causes.get(mid, set())
        unreadable = sorted(value for kind, value in found if kind == RANGE_UNREADABLE)
        sources = sorted(value for kind, value in found if kind == RANGE_VALUE)
        if unreadable or not sources:
            out[mid] = {"unavailable": unreadable[0] if unreadable else RANGE_POSITION}
            continue
        if any(source not in provisional_ids or source not in rows_by_id for source in sources):
            out[mid] = {"unavailable": RANGE_POSITION}     # 割れている部材自身が値を持たない（隣に入らない）
            continue
        # 下端を決めで延ばした柱は、候補の値で決めが変わり得るが、決めは今のままでしか測れない
        if any(source in column_views for source in sources) or (row.type == 'COL' and mid in column_views and any(
                rows_by_id[source].type in COLUMN_BOTTOM_TYPES for source in sources)):
            out[mid] = {"unavailable": RANGE_COLUMN}
            continue
        empty = [source for source in sources if not scenarios_of(source)[0]]
        if empty:
            notes = [note for source in empty for note in scenarios_of(source)[1]]
            out[mid] = {"unavailable": notes[0] if notes else RANGE_NO_CANDIDATE}
            continue
        base = formula(row, neighbors(row))
        low_area = high_area = low_volume = high_volume = 0.0
        count, notes, failed, height_changed = 0, [], False, False
        for source in sources:
            changes, source_notes = scenarios_of(source)
            notes.extend(note for note in source_notes if note not in notes)
            area_deltas, volume_deltas = [0.0], [0.0]
            for change in changes:
                view = _with_candidate(rows_by_id[source], change)
                height_changed |= "height" in change
                own = view if source == mid else row
                trial = formula(own, _swap_neighbor(neighbors(row), source, view))
                if trial.has_error:
                    failed = True
                    break
                area_deltas.append(trial.net_area - base.net_area)
                volume_deltas.append(trial.concrete_volume - base.concrete_volume)
            if failed:
                break
            count += len(changes)
            low_area += min(area_deltas)
            high_area += max(area_deltas)
            low_volume += min(volume_deltas)
            high_volume += max(volume_deltas)
        if failed:
            out[mid] = {"unavailable": RANGE_FAILED}
            continue
        sfcgal = getattr(row, "formwork_area_sfcgal", None)
        geometry = row.type in HYBRID_B_TYPES and sfcgal is not None
        area = float(sfcgal) if geometry else r.net_area
        volume = r.concrete_volume
        if geometry:
            notes.append("面積は形の計算の採用値に、積算式の候補の値と今の値の差を足して示した（積算式の差で示した）")
        if abs(volume - base.concrete_volume) > 1e-9:
            notes.append("体積は保存の体積に、積算式の候補の値と今の値の差を足して示した（積算式の差で示した）")
        if height_changed:
            notes.append("高さの候補は今の天端を保って当てた")
        if len(sources) > 1:
            notes.append("割れている部材が複数あるので、部材ごとに独立に変えた差の最小どうし・最大どうしを足した"
                         "（控えめな近似）")
        out[mid] = {
            "area_min": jis_round(area + low_area, 2), "area_max": jis_round(area + high_area, 2),
            "volume_min": jis_round(volume + low_volume, 3), "volume_max": jis_round(volume + high_volume, 3),
            "area_current": jis_round(area, 2), "volume_current": jis_round(volume, 3),
            "sources": sorted({str(rows_by_id[source].name or "符号なし") for source in sources}),
            "scenarios": count, "note": "。".join(notes),
        }
    return out


def _column_with_decided_bottom(m, h: float, decision):
    """決めの下端で柱を延ばした写しと高さ。変わらなければ元の行と高さを返す。

    決めは 0.5mm 格子・1mm に丸めた箱（lowest_column_records の読み）で作るので、丸めていない部材の値とは比べない。
    決めの中の「元の下端 − 決めた下端」（下へ延ばす長さ・短くする答えは負）だけを部材の下端に当てる。延ばさない柱は
    差が 0 で元の行のまま（pos_z が格子に乗らない柱に、意味の無い写しを作らない・2026-11-14 レビュー）
    """
    if decision is None or h <= 0 or m.pos_z is None:
        return m, h
    shift = float(decision.original_bottom) - float(decision.solid_bottom)
    if abs(shift) <= 1e-6:
        return m, h
    new_h = h + shift
    if new_h <= 0.001:
        return m, h
    top = float(m.pos_z) + h / 2
    return _ColumnView(m, top - new_h / 2, new_h), new_h


def _absolute_box(m, h: float | None = None) -> tuple[float, float, float, float, float, float]:
    """部材の絶対座標の箱（階の高さを足す）。h を渡すとその高さで（延ばした柱の写し）"""
    x0, x1, y0, y1, z0, z1 = _member_box(m, h=h)
    elevation = float(getattr(m, "elevation", 0) or 0)
    return x0, x1, y0, y1, z0 + elevation, z1 + elevation


def _cross_floor_neighbors(rows, column_views: dict) -> dict[str, list]:
    """延ばした柱 ⇔ 延ばした高さの範囲にある別の階の部材を、互いの隣（相手の階の高さに直した写し）として返す。

    延ばす前の柱の高さの範囲は今までどおり同じ階の部材だけを見る（延ばした区間だけを足す）。相手の写しは pos_z を
    相手の階から自分の階の高さへ直したもので、部材の値は書き換えない。
    """
    out: dict[str, list] = {}
    if not column_views:
        return out
    by_id = {str(m.id): m for m in rows}
    for column_id, (view, view_h) in column_views.items():
        column = by_id.get(column_id)
        if column is None:
            continue
        cx0, cx1, cy0, cy1, cz0, _cz1 = _absolute_box(view, view_h)
        original_bottom = _absolute_box(column)[4]
        if original_bottom - cz0 <= _EPS:
            continue   # 短くした柱（延びた区間が無い）
        column_elevation = float(getattr(column, "elevation", 0) or 0)
        for other in rows:
            if str(other.id) == column_id or str(other.floor_id) == str(column.floor_id):
                continue
            ox0, ox1, oy0, oy1, oz0, oz1 = _absolute_box(other)
            if (min(cx1, ox1) - max(cx0, ox0) < -2 * _CONTACT_NUDGE or min(cy1, oy1) - max(cy0, oy0) < -2 * _CONTACT_NUDGE
                    or min(original_bottom, oz1) - max(cz0, oz0) <= _EPS):
                continue
            other_elevation = float(getattr(other, "elevation", 0) or 0)
            shift = other_elevation - column_elevation
            out.setdefault(column_id, []).append(
                _ColumnView(other, float(other.pos_z or 0) + shift, float(other.height or 0)))
            out.setdefault(str(other.id), []).append(_ColumnView(view, float(view.pos_z) - shift, view_h))
    return out


def _column_decision_note(decision, h: float, new_h: float) -> str:
    foundation = decision.foundation_column
    parts = [f"柱の高さ {jis_round(h, 3)}m → {jis_round(new_h, 3)}m（{decision.reason}"]
    if decision.extension > 1e-9:
        parts.append(f"・最下階の柱の延びた分 {jis_round(decision.extension, 3)}m")
    if foundation is not None:
        parts.append(f"・基礎柱 {jis_round(foundation.top - foundation.bottom, 3)}m（{foundation.reason}）")
    return "".join(parts) + "）"


class EstimationService:
    """公共建築数量積算基準に準拠した型枠面積計算"""

    @staticmethod
    async def calculate_project(db: AsyncSession, project_id: UUID) -> dict:
        """
        プロジェクト全体の型枠面積を積算基準に基づいて計算

        Returns:
            dict: {
                "results": [FormworkResult, ...],
                "summary": { by_type, by_breakdown, by_classification, total },
                "mode": "estimation_standard"
            }
        """
        # 全部材を取得（階・部材種別でソート）
        sql = text(f"""
            SELECT m.id, m.name, m.type, m.width, m.height, m.depth,
                   m.pos_x, m.pos_y, m.pos_z,
                   f.name as floor_name, f.elevation,
                   -- 階高（支保工の階高区分の材料・2026-08-03 段階3-2）。
                   -- 人が階の設定で入れる値で、NULL は「未入力」。
                   -- ここを落とすと breakdown_axes.axes_for_member が
                   -- 常に「階高未設定」になり、階高区分の単価が永久に引かれない
                   f.story_height,
                   m.floor_id,
                   m.formwork_type, m.location_type,
                   m.is_locked,
                   -- 承認による凍結（2026-08-03 段階4）。採用系統の選択には**使わない**が、
                   -- 凍結中は下の UPDATE が書込ガードで弾かれる＝保存値が正になるため、
                   -- 採用値を「その場の再計算値」から「保存値」へ切り替える判定に要る。
                   -- ここを落とすと承認済み案件で画面と提出帳票の合計が食い違う
                   m.is_locked_by_approval,
                   m.formwork_area, m.formwork_area_sfcgal,
                   m.concrete_volume,
                ST_Area(m.geometry) AS footprint_area,
                ST_AsText(m.geometry, 17) AS plan_wkt,
                (SELECT count(*) FROM openings o WHERE o.member_id=m.id) AS opening_count,
                   (SELECT r.input_values FROM calculation_reasons r
                    WHERE r.project_id = f.project_id AND r.member_id = m.id
                      AND r.calculation_type = 'formwork_b'
                    ORDER BY r.created_at DESC, r.id DESC LIMIT 1) AS b_inputs,
                   (SELECT r.reasoning FROM calculation_reasons r
                    WHERE r.project_id = f.project_id AND r.member_id = m.id
                      AND r.calculation_type = 'formwork_b_error'
                    ORDER BY r.created_at DESC, r.id DESC LIMIT 1) AS b_error_reason,
                   -- 部材固有の属性（階段の段数・蹴上・側板のせい・踊り場）。
                   -- ここに載せないと人が入れた値が計算関数まで届かず、
                   -- 階段が黙って過小のままになる。
                   -- 落ちたら tests/test_stair_properties_read_path.py が赤になる
                   m.properties,
                   -- 耐圧盤・土間の底面型枠ポリシー（2026-08-06 S3）。
                   -- ここを落とすと _calc_slab の getattr が既定 None を拾い、
                   -- 人が選んだ「底面不要」が A式だけ黙って無視される
                   -- （B式は効くため A/B が食い違う。実測で一度嵌った）
                   m.bottom_face_policy,
                   -- 面ごとの区分（2026-11-11）。内訳の行を組む所（build_breakdown_rows）が読む
                   m.side_class, m.bottom_class,
                   m.grid_id_x, m.grid_id_y, m.offset_x, m.offset_y, m.offset_z,
                   -- 位置を読めないまま仮に置いた部材の判定に使う（value_sources.unplaced_positions・2026-11-28）
                   m.relative_x, m.relative_y, m.is_anchor,
                   m.source_drawing_id, m.source_page, m.source_bbox,
                   m.ai_extracted, m.is_confirmed, m.needs_review,
                   m.review_reason, m.review_source, m.confidence_score,
                   -- 未解決の部材に依存する部材の判定に使う箱（quantity_validation.EXTENT_COLUMNS・2026-11-28）
                   {EXTENT_COLUMNS}
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND COALESCE(m.is_deleted, false) = false
            ORDER BY f.elevation, m.type, m.name
        """)
        result = await db.execute(sql, {"pid": project_id})
        members = result.fetchall()

        # 開口部を取得（S9: area=控除面積SSoT・shape/diameter=円形の表示用）
        opening_sql = text("""
            SELECT o.member_id, o.width, o.height, o.name, o.type,
                   o.area, o.shape, o.diameter
            FROM openings o
            JOIN members m ON o.member_id = m.id
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
        """)
        opening_result = await db.execute(opening_sql, {"pid": project_id})
        openings_by_member = {}
        for o in opening_result.fetchall():
            mid = str(o.member_id)
            if mid not in openings_by_member:
                openings_by_member[mid] = []
            openings_by_member[mid].append(o)

        # 小開口の控除下限（S9: 案件設定で上書き可・未設定=既定0.5m²）。
        # B式（spatial_calculation_service_v2）と同じ resolve を通す＝A/B対称
        settings_row = (await db.execute(
            text("SELECT settings, quantity_basis, calculation_stale_at FROM projects WHERE id = :pid"),
            {"pid": project_id})).fetchone()
        opening_threshold = resolve_small_opening_threshold(
            settings_row.settings if settings_row else None)
        # 積算の設定のうち、A 式の接続部の判定に効くもの（2026-11-11・B 式と同じ resolve）。
        #   構造の種類: 壁式構造なら壁と床板の接続部を面積によらず引く（通則(2)2)）
        #   基礎梁と柱: 柱を通すなら、同じ幅の基礎梁と柱の接続部を柱で面積によらず引く（同一幅の柱と梁等）
        # A 式は部材ごとの入力の箱で計算し、区分の順序による内法の切り取り（B 式の立体の減算）は
        # 持たない。同じ種類の順序・別の階の判定も A 式には無い（隣接は同じ階の部材だけ）
        wall_structure = resolve_structure_type(
            settings_row.settings if settings_row else None) == STRUCTURE_TYPE_WALL
        column_through = resolve_foundation_beam_column(
            settings_row.settings if settings_row else None) == FOUNDATION_BEAM_COLUMN_THROUGH
        # 傾斜上面の勾配閾値 n（n/10 超で上面型枠を計測・建築数量積算基準 n=3）。
        # 小開口と同じく案件設定で上書きでき、B式も同じ resolve を通す＝A/B対称
        slope_n = resolve_slope_n(settings_row.settings if settings_row else None)
        # 階の中間にある壁付きの梁の上面の型枠（通則(2)5)）。B 式と同じ 1 つの関数で読む
        wall_tops = await load_wall_carried_beam_tops(db, project_id)

        # 部材別計算
        results = []
        missing_by_member = {}
        saved_errors_by_member = {}
        input_status_by_member = {}
        volume_evidence_by_member = {}
        from src.services.member_input_review import build_input_status
        from src.services.member_evidence_review import attach_evidence_source_contexts
        from src.services.quantity_validation import evidence_quantity_errors

        inputs = [dict(m._mapping) for m in members]
        await attach_evidence_source_contexts(db, inputs, project_id)
        input_status_by_member = {
            str(item["id"]): build_input_status(
                item, quantity_basis=settings_row.quantity_basis if settings_row else None)
            for item in inputs
        }
        # 天端を読めないまま 0 で置いた部材（値の契約の「不明」）は、その部材だけ計算から外し、理由を残す
        # （2026-11-28・読取のハーネスの段 1 の (3)）。積算式 A の隣としても使わない（未解決の仮形状と同じ）
        from src.services.quantity_validation import UNKNOWN_TOP_PENDING
        from src.services.value_sources import placed_zero_tops
        unknown_tops = await placed_zero_tops(db, project_id, settings_row.settings if settings_row else None, inputs)
        # 未解決の部材と天端が不明の部材に依存する部材を見送る（2026-11-28・段 1 の (4)・quantity_validation の注記。
        # 未解決の部材は同じ階の全部と別の階で接する部材・柱、天端が不明の部材は平面で重なる部材。それまでは天端が
        # 不明な部材の隣は見送らず、未解決の部材の別の階の隣も見送らなかった）
        # 位置を読めないまま仮に置いた部材は、その部材を外し、原図との対応が未解決の部材と同じく同じ階と接する部材を
        # 見送る（2026-11-28・優先表 順 0 の ②。それまでは仮の位置〈原点〉の箱のまま数量と控除に入っていた）
        from src.services.value_sources import unplaced_positions
        unplaced = await unplaced_positions(db, project_id, settings_row.settings if settings_row else None, inputs)
        # 部材ごとの待つ理由（候補の幅を出せるか・2026-11-29 第 171 回）。見送りの文と数量は変えない
        range_causes: dict[str, set] = {}
        evidence_errors = evidence_quantity_errors(inputs, input_status_by_member, provisional=unknown_tops,
                                                   unplaced=unplaced, causes=range_causes)
        # 仮の形（隣の控除に使わない）は、未解決の部材と天端が不明の部材だけ。依存して見送る部材は隣に使う（外すと、
        # その先の部材の控除が抜けて多く出る）。延び方が未解決の部材で決まる柱の延びた所に接する部材は、上で見送り済み
        # 値の契約で不明の値がある部材（優先表 順 0 の ③・build_input_status の value_blocking）も、形が確かでないので隣に使わない
        provisional_shapes = {mid for mid, state in input_status_by_member.items()
                              if state.get("quantity_blocking") or state.get("value_blocking")}
        provisional_shapes |= set(unknown_tops) | set(unplaced)
        floor_pending = set(evidence_errors)
        for unknown_id in unknown_tops:
            evidence_errors.setdefault(unknown_id, []).append(UNKNOWN_TOP_PENDING)
        # 分からない値は仮で進める（2026-11-29 板 T-X0 の (2)・決定 22・quantity_validation の注記）。見送りの理由がある
        # 部材も、その部材自身が値を持たない種類（天端が 0 のまま・位置が仮のまま・値の契約で寸法が不明）でなければ、
        # 今の値で仮に計算して合計に入れる（仮の印を付け、確定にしない）
        from src.services.quantity_validation import PROVISIONAL_PENDING, no_value_members, quantity_status
        no_value_ids = no_value_members(input_status_by_member, unknown_tops, unplaced)
        provisional_ids = set(evidence_errors) - no_value_ids

        # 最下階の柱は基礎梁上面から、基礎柱は独立基礎上面か基礎梁の下端まで（2026-11-14・基準 第4編第1章第2節(2)）。
        # 形の計算（B）と同じ部品で柱の下端を決め、計算の時だけ高さを差し替えた写しで測る（部材の値は書き換えない）。
        # 隣の部材（基礎梁の端・側面の接続）も延ばした写しを見る（形の計算の柱の立体と同じ・2026-11-14 レビュー）。
        # 人が数量を固定した柱は、形の計算と同じく記録した決めを使う（壁打ち 2026-11-14）。柱が無ければ読まない
        column_views = {}
        column_decisions = {}
        if any(m.type == 'COL' for m in members):
            from src.services.lowest_column_records import project_decisions
            column_decisions, _setting, _choices = await project_decisions(
                db, project_id, settings_row.settings if settings_row else None, frozen_as_recorded=True)
            for m in members:
                if m.type == 'COL':
                    view, view_h = _column_with_decided_bottom(m, m.height or 0, column_decisions.get(str(m.id)))
                    if view is not m:
                        column_views[str(m.id)] = (view, view_h)

        # 未解決の仮形状を隣接部材の控除へ使わない（依存する部材の採用は上で保留した）。
        floor_members = {}
        usable_rows = []
        for m in members:
            if (str(m.id) in provisional_shapes or
                    missing_required_dimensions(m.type, m.width, m.depth, m.height, m.properties)):
                continue
            usable_rows.append(m)
            floor_members.setdefault(str(m.floor_id), []).append(column_views.get(str(m.id), (m, None))[0])
        # 延ばした柱と、延ばした高さの範囲にある別の階の部材（基礎の階の基礎梁・独立基礎・底盤など）は、互いを隣として
        # 見る（形の計算は別の階の立体とも接続を測る。A が同じ階だけを見ると、延ばした柱の側面の基礎梁との接続を引かず、
        # 参考の積算式の値が採用値より大きくずれた・岐阜の 1 階の柱 72 本で A − B 計 +385.78㎡・2026-11-14 壁打ち）
        cross_neighbors = _cross_floor_neighbors(usable_rows, column_views)
        # 仮に計算する部材の隣（2026-11-29 板 T-X0 の (2)）: 今の値の一番確からしい形として、原図との対応が未解決の部材の
        # 形も隣に含める（値を持たない種類の形は含めない）。仮でない部材は上の隣のままで計算する（値が変わらない）
        provisional_floor_members, provisional_cross = floor_members, cross_neighbors
        restored = {mid for mid, state in input_status_by_member.items()
                    if state.get("quantity_blocking")} - no_value_ids
        if provisional_ids and restored:
            provisional_floor_members, provisional_rows = {}, []
            for m in members:
                if ((str(m.id) in provisional_shapes and str(m.id) not in restored) or
                        missing_required_dimensions(m.type, m.width, m.depth, m.height, m.properties)):
                    continue
                provisional_rows.append(m)
                provisional_floor_members.setdefault(str(m.floor_id), []).append(
                    column_views.get(str(m.id), (m, None))[0])
            provisional_cross = _cross_floor_neighbors(provisional_rows, column_views)

        def formula(m, adjacent):
            """部材 1 つの積算式 A（種類ごとの振り分け・傾斜上面・階の中間にある壁付きの梁の上面）。今の値の計算と、候補の
            幅の場合ごとの計算（_candidate_ranges・2026-11-29 第 171 回）が同じ関数を通る。m は部材の行か候補の写し"""
            mid = str(m.id)
            w, h, d = m.width or 0, m.height or 0, m.depth or 0
            openings = openings_by_member.get(mid, [])
            if m.type == 'COL':
                column_view, column_h = column_views.get(mid, (m, h))
                r = EstimationService._calc_column(column_view, w, column_h, d, adjacent, column_through=column_through)
                if column_view is not m:
                    r.reasons.insert(0, _column_decision_note(column_decisions[mid], h, column_h))
            elif m.type in ('GIR', 'BEM'):
                r = EstimationService._calc_beam(m, w, h, d, adjacent)
            elif m.type == 'WAL':
                r = EstimationService._calc_wall(m, w, h, d, openings,
                                                 opening_threshold, adjacent,
                                                 wall_structure=wall_structure)
            elif m.type == 'SLB':
                r = EstimationService._calc_slab(m, w, h, d, openings,
                                                 opening_threshold, adjacent,
                                                 wall_structure=wall_structure)
            elif m.type in ('FND',):
                r = EstimationService._calc_foundation(m, w, h, d)
            elif m.type in ('FGB',):
                r = EstimationService._calc_foundation_beam(m, w, h, d, adjacent)
            elif m.type == 'PAR':
                r = EstimationService._calc_parapet(m, w, h, d)
            elif m.type == 'STR':
                r = EstimationService._calc_stairs(m, w, h, d)
            # S2: 追加5部材型
            elif m.type == 'RWL':
                r = EstimationService._calc_retaining_wall(m, w, h, d)
            elif m.type == 'PIT':
                r = EstimationService._calc_pit(m, w, h, d)
            elif m.type == 'DOM':
                r = EstimationService._calc_doma(m, w, h, d)
            elif m.type == 'EVE':
                r = EstimationService._calc_eave(m, w, h, d)
            elif m.type == 'HRW':
                r = EstimationService._calc_handrail_wall(m, w, h, d)
            # S1-C: 特殊型枠
            elif m.type == 'MIZ':
                r = SpecialFormworkService._calc_miz(m, w, h, d)
            elif m.type == 'KMB':
                r = SpecialFormworkService._calc_kmb(m, w, h, d)
            elif m.type == 'JTK':
                r = SpecialFormworkService._calc_jtk(m, w, h, d)
            elif m.type == 'YDS':
                r = SpecialFormworkService._calc_yds(m, w, h, d)
            elif m.type == 'LAS':
                r = SpecialFormworkService._calc_las(m, w, h, d)
            elif m.type == 'UCH':
                r = SpecialFormworkService._calc_uch(m, w, h, d)
            elif m.type == 'SUC':
                r = SpecialFormworkService._calc_suc(m, w, h, d)
            else:
                r = EstimationService._calc_generic(m, w, h, d)

            # 傾斜上面の型枠（勾配 n/10 超・ハンチ・2026-08-12）。
            # 部材ごとの _calc_* に散らさず **合流点で1回だけ** 足す。
            # 判定規則（H/L > n/10・建築数量積算基準 n=3）は slope_formwork が唯一の
            # 情報源で、幾何B側も同じ関数を通る（A/B で食い違わせない）。
            #
            # ⚠ 入力が無ければ 0 のまま。ただし対象部材型では **理由を必ず残す**
            #   （「勾配を入れていないから 0」と「勾配が基準以下だから 0」は意味が違う）。
            if m.type in SLOPE_AWARE_TYPES:
                slope_area, slope_reasons = slope_top_area(
                    m.type, getattr(m, "properties", None), w, h, d, slope_n)
                if slope_area > 0:
                    r.gross_area += slope_area
                    r.net_area += slope_area
                r.reasons.extend(slope_reasons)

            # 階の中間にある壁付きの梁の上面（通則(2)5)・2026-11-28・優先表 順 0 の ⑥）。傾斜上面と同じく合流点で
            # 1 回だけ足し、形の計算 B も同じ関数の値を足す（wall_carried_beam_top が唯一の情報源）
            if mid in wall_tops and not r.has_error:
                top_area, top_reasons = wall_tops[mid]
                if top_area > 0:
                    r.gross_area += top_area
                    r.net_area += top_area
                r.reasons.extend(top_reasons)
            return r

        # 相手の壁の開口の空き（下限を超える開口）。形の計算 B が先に開口の立体を作っている（opening_voids.py・2026-11-19）
        opening_voids = _relative_voids(await load_large_opening_voids(db, project_id, opening_threshold))
        with opening_voids_scope(opening_voids):
            for m in members:
                mid = str(m.id)
                fid = str(m.floor_id)
                w, h, d = m.width or 0, m.height or 0, m.depth or 0

                # S1-3: 寸法バリデーション
                missing = missing_required_dimensions(m.type, m.width, m.depth, m.height, m.properties)
                missing_by_member[mid] = missing
                saved_errors = []
                if m.is_locked or m.is_locked_by_approval:
                    held_area = (m.formwork_area if m.is_locked else
                                 m.formwork_area_sfcgal if m.type in HYBRID_B_TYPES and m.formwork_area_sfcgal is not None
                                 else m.formwork_area)
                    saved_errors = stored_quantity_errors(held_area, m.concrete_volume)
                elif (m.type in HYBRID_B_TYPES and m.formwork_area_sfcgal is not None
                      and not valid_quantity_value(m.formwork_area_sfcgal)):
                    # 再計算Aの応答でも保存Bを優先採用するため、未ロックのB不正値も止める。
                    saved_errors = ["保存された面積が不正です"]
                saved_errors_by_member[mid] = saved_errors
                if missing or saved_errors or (mid in evidence_errors and mid not in provisional_ids):
                    guidance = (dimension_issue_message(missing) + "。部材一覧表で寸法を入力してください"
                                if missing else " / ".join(evidence_errors.get(mid, []) + saved_errors))
                    r = FormworkResult(
                        member_id=str(m.id), member_name=m.name, member_type=m.type,
                        gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                        reasons=[f"計算スキップ: {guidance}"], has_error=True,
                        bottom_formwork=bottom_formwork('formula_a', unavailable=(
                            'DIMENSIONS_MISSING' if missing else
                            'INPUT_EVIDENCE_UNRESOLVED' if mid in floor_pending else 'CALCULATION_ERROR')),
                    )
                    # 型枠区分を反映
                    ft = getattr(m, "formwork_type", None)
                    lt = getattr(m, "location_type", None)
                    r.formwork_type = (ft.value if hasattr(ft, "value") else (ft or "NORMAL"))
                    r.location_type = (lt.value if hasattr(lt, "value") else (lt or "ABOVE_GROUND"))
                    results.append(r)
                    continue

                openings = openings_by_member.get(mid, [])
                if mid in provisional_ids:
                    adjacent = provisional_floor_members.get(fid, []) + provisional_cross.get(mid, [])
                else:
                    adjacent = floor_members.get(fid, []) + cross_neighbors.get(mid, [])
                r = formula(m, adjacent)

                # 開口を数量へ反映するのは壁・スラブだけ（積算A・幾何Bとも）。
                # それ以外の部材型に登録された開口を黙って捨てると、入力した人には
                # 「開口を入れたのに数量が変わらない」理由が一切見えない。
                # 数量は動かさず（根拠のない控除を入れない）、無視した事実だけを根拠文に残す。
                if openings and m.type not in OPENING_AWARE_TYPES:
                    ignored_area = sum(
                        opening_deduction_area(o.width, o.height,
                                               getattr(o, "area", None))
                        for o in openings
                    )
                    r.reasons.append(
                        f"開口{len(openings)}件（合計 {jis_round(ignored_area, 2)} m²）は"
                        f"{m.type}型枠では数量に反映していない"
                        f"（反映対象は壁(WAL)・スラブ(SLB)のみ）"
                    )

                # 型枠区分を結果に反映（S1-B 追加）
                if r.bottom_formwork is not None and (w <= 0 or d <= 0):
                    r.bottom_formwork = bottom_formwork('formula_a', unavailable='DIMENSIONS_MISSING')
                if r.bottom_formwork is None:
                    no_bottom_types = {'COL', 'WAL', 'FND', 'PAR', 'RWL', 'DOM', 'HRW', 'YDS', 'SUC'}
                    r.bottom_formwork = bottom_formwork(
                        'formula_a',
                        reason='NO_BOTTOM_IN_FORMULA' if m.type in no_bottom_types and not r.has_error else None,
                        unavailable=('CALCULATION_ERROR' if r.has_error else
                                     'UNSUPPORTED_MEMBER_TYPE' if m.type not in no_bottom_types else None),
                    )
                # 柱は、最下階の柱の決めで高さを差し替えた写しで体積も測る（形の計算の根拠が無い時の平面 × 高さ）
                measured = column_views.get(mid, (m, h))[0] if m.type == 'COL' else m
                volume_evidence_by_member[mid] = _apply_concrete_geometry(measured, r)
                if getattr(m, "b_error_reason", None) is not None and not (m.is_locked or m.is_locked_by_approval):
                    r.has_error = True
                    r.reasons.append(m.b_error_reason or "立体計算が失敗しています。形状を確認して再計算してください")

                # SA Enum / 文字列 / None の 3 ケースに対応（None 時は DB default の文字列）
                ft = getattr(m, "formwork_type", None)
                lt = getattr(m, "location_type", None)
                r.formwork_type = (ft.value if hasattr(ft, "value") else (ft or "NORMAL"))
                r.location_type = (lt.value if hasattr(lt, "value") else (lt or "ABOVE_GROUND"))
                # 仮に計算した部材は、今の見送りの文を根拠の先頭に残す（根拠なしで仮の値を保存しない）
                if mid in provisional_ids:
                    r.reasons.insert(0, PROVISIONAL_PENDING + " / ".join(evidence_errors[mid]))

                results.append(r)

            # 候補の幅（2026-11-29 第 171 回・判断表 ER-GEN-17）。値だけが割れている部材の候補の場合ごとに、その部材と、
            # その候補の箱に接して待つ部材を、同じ式・同じ隣（割れている部材の所だけ写しに替える）で計算し直す。保存する
            # 数量と合計は今の値のまま（幅は根拠の input_values と文にだけ残す）
            from src.services.quantity_validation import candidate_range_text
            candidate_ranges = _candidate_ranges(
                results, {str(m.id): m for m in members}, {str(item["id"]): item for item in inputs},
                provisional_ids, range_causes, formula, column_views,
                lambda m: provisional_floor_members.get(str(m.floor_id), []) + provisional_cross.get(str(m.id), []))
            for r in results:
                if r.member_id in candidate_ranges:
                    r.reasons.insert(1, candidate_range_text(candidate_ranges[r.member_id]))

        # 計算根拠の冪等化: 同一プロジェクトの A系統（積算式・calculation_type='formwork'）のみ削除。
        # B系統（幾何・'formwork_b'）の根拠は SpatialCalculationServiceV2 側が自系統で管理するため消さない
        await db.execute(
            text("""
                DELETE FROM calculation_reasons
                WHERE project_id = :pid
                  AND calculation_type IN ('formwork', 'error')
                  AND member_id IN (SELECT id FROM members WHERE
                      COALESCE(is_locked, false) = false
                      AND COALESCE(is_locked_by_approval, false) = false)
            """),
            {"pid": project_id},
        )

        # 計算根拠の input_values 生成用に部材行マップを作成
        member_by_id = {str(m.id): m for m in members}

        # DB更新: estimation_area カラム + needs_review + 計算根拠ログ
        for r in results:
            if r.has_error:
                # S1-3: エラー部材 → needs_review=TRUE + review_reason
                # 人が書いた理由文はエラー文で上書きしない（HUMAN_REVIEW_PREDICATE・2026-08-06）
                error_reason = "; ".join(r.reasons)
                unavailable_value = "NULL" if r.member_id in evidence_errors else "0"
                await db.execute(text(f"""
                    UPDATE members SET
                        formwork_area = {unavailable_value},
                        formwork_area_sfcgal = NULL,
                        concrete_volume = {unavailable_value},
                        effective_area = {unavailable_value},
                        needs_review = TRUE,
                        review_reason = CASE WHEN {HUMAN_REVIEW_PREDICATE}
                                             THEN review_reason ELSE :reason END
                    WHERE id = :mid
                      AND {MEMBER_WRITABLE_PREDICATE}
                """), {
                    "reason": error_reason[:255],  # members.review_reason の保存上限
                    "mid": r.member_id,
                })
            elif r.member_id in provisional_ids:
                # 仮に計算した部材（2026-11-29 板 T-X0 の (2)）: 値は保存し、確かめ待ちの印を立てる。人が書いた理由文は
                # 上書きしない（HUMAN_REVIEW_PREDICATE）。形の計算 B の値（formwork_area_sfcgal）は触らない（採用は adopt の決まり）
                await db.execute(text(f"""
                    UPDATE members SET
                        formwork_area = :fw,
                        concrete_volume = :cv,
                        effective_area = :ea,
                        needs_review = TRUE,
                        review_reason = CASE WHEN {HUMAN_REVIEW_PREDICATE}
                                             THEN review_reason ELSE :reason END
                    WHERE id = :mid
                      AND {MEMBER_WRITABLE_PREDICATE}
                """), {
                    "fw": jis_round(r.net_area, 2),
                    "cv": jis_round(r.concrete_volume, 3),
                    "ea": jis_round(r.net_area, 2),
                    "reason": r.reasons[0][:255],  # 仮の計算の文（上で先頭に入れた）。members.review_reason の保存上限
                    "mid": r.member_id,
                })
            else:
                # S2-8: effective_area = net_area（開口控除後の値）
                # needs_review は「積算が立てたフラグ」だけを消す。取込が立てた
                # 「符号表にこの階の断面が無い」（SCHEDULE_GAP_PREDICATE・2026-08-02）と
                # 人が立てた要レビュー（HUMAN_REVIEW_PREDICATE・2026-08-06）は消さない
                await db.execute(text(f"""
                    UPDATE members SET
                        formwork_area = :fw,
                        concrete_volume = :cv,
                        effective_area = :ea,
                        needs_review = CASE WHEN {HUMAN_REVIEW_PREDICATE}
                                                 OR {SCHEDULE_GAP_PREDICATE}
                                                 OR ({INPUT_REVIEW_PREDICATE})
                                            THEN TRUE ELSE FALSE END,
                        review_reason = CASE WHEN {HUMAN_REVIEW_PREDICATE} THEN review_reason
                                             WHEN {INPUT_REVIEW_PREDICATE}
                                             THEN ai_extracted->>'input_review_reason'
                                             WHEN {SCHEDULE_GAP_PREDICATE}
                                             THEN COALESCE(review_reason, '{SCHEDULE_GAP_REASON}')
                                             ELSE NULL END
                    WHERE id = :mid
                      AND {MEMBER_WRITABLE_PREDICATE}
                """), {
                    "fw": jis_round(r.net_area, 2),
                    "cv": jis_round(r.concrete_volume, 3),
                    "ea": jis_round(r.net_area, 2),
                    "mid": r.member_id,
                })

            # 計算根拠ログ（公共工事監査用・reason ごとに 1 行）
            member = member_by_id.get(r.member_id)
            if member is None:
                continue
            if bool(member.is_locked_by_approval):
                continue
            if bool(member.is_locked):
                existing_reason = (await db.execute(text("""
                    SELECT EXISTS (SELECT 1 FROM calculation_reasons
                        WHERE project_id=:pid AND member_id=:mid
                          AND calculation_type IN ('formwork', 'error'))
                """), {"pid": project_id, "mid": member.id})).scalar()
                if existing_reason:
                    continue
            input_values = {
                "width": float(member.width or 0),
                "depth": float(member.depth or 0),
                "height": float(member.height or 0),
                "gross_area": jis_round(r.gross_area, 2),
                "deduction": jis_round(r.deduction, 2),
                "net_area": jis_round(r.net_area, 2),
                "concrete_volume": jis_round(r.concrete_volume, 3),
                "concrete_volume_basis": volume_evidence_by_member.get(r.member_id),
                "bottom_formwork": r.bottom_formwork or bottom_formwork(
                    'formula_a', unavailable='CALCULATION_ERROR'),
            }
            if r.member_id in candidate_ranges:
                input_values["candidate_range"] = candidate_ranges[r.member_id]
            for reason_text in r.reasons:
                await OpeningProcessingService.log_calculation_reason(
                    db=db,
                    project_id=project_id,
                    member_id=member.id,
                    calculation_type="error" if r.has_error else "formwork",
                    rule_applied=f"{r.member_type}型枠計算",
                    input_values=input_values,
                    output_value=jis_round(r.net_area, 2),
                    reasoning=reason_text[:500],  # CalculationReason.reasoning VARCHAR(500)
                )

        await db.commit()

        # 採用値（契約数量のSSoT）を部材ごとに一度だけ確定し、明細行とサマリの両方で同一値を使う。
        # 採用規則は読込ハイブリッド（calculation_service.py の CASE）と完全一致:
        #   ロック部材        = DB保存済みの人間確定値（D1・P1ガードで再計算から保護）
        #   HYBRID_B_TYPES   = formwork_area_sfcgal（幾何×積算基準補正層・第2段）
        #   それ以外          = 積算式の新計算値（特殊型枠7種・形状特異型）
        # ロック/承認凍結の保存値が欠ける場合は対象外。新計算値で埋めない。
        # 丸めは「部材単位で jis_round(2) → 単純和」に統一（行合計と総合計の不一致防止）
        adopted_by_member: dict = {}
        excluded_ids = set()
        status_by_member: dict[str, str] = {}
        for r in results:
            _m = member_by_id.get(r.member_id)
            _locked = bool(getattr(_m, "is_locked", False)) if _m is not None else False
            # 承認による凍結。上の UPDATE は MEMBER_WRITABLE_PREDICATE で弾かれるので、
            # 凍結中の部材の保存値は「この関数が今計算した値」ではない
            _frozen = bool(getattr(_m, "is_locked_by_approval", False)) if _m is not None else False
            _sfcgal = getattr(_m, "formwork_area_sfcgal", None) if _m is not None else None
            # 合計に入るか・仮か・外すかは、読む側（calculation_service ほか）と同じ quantity_status で決める
            status_by_member[r.member_id] = quantity_status(
                evidence_errors.get(r.member_id), missing_by_member[r.member_id],
                saved_errors_by_member[r.member_id] + (
                    ["計算の失敗"] if r.has_error and not (_locked or _frozen) else []),
                no_value=r.member_id in no_value_ids)
            if status_by_member[r.member_id] == "excluded":
                # 不足入力や失敗結果を、前回のB数量で成功に見せない。手動保存値は変更しない。
                _fw, _cv, _src = 0.0, 0.0, "excluded"
                excluded_ids.add(r.member_id)
            elif _locked and _m is not None and _m.formwork_area is not None:
                _fw, _cv, _src = float(_m.formwork_area), float(_m.concrete_volume), "locked"
            elif r.member_type in HYBRID_B_TYPES and _sfcgal is not None:
                _fw, _cv, _src = (float(_sfcgal),
                                  float(_m.concrete_volume) if _frozen else r.concrete_volume,
                                  "geometry_b")
            elif _frozen and _m is not None and _m.formwork_area is not None:
                # 承認済み案件で画面と提出帳票が食い違っていた欠陥の是正（2026-08-03 段階4）。
                #
                # 安全率は承認時に formwork_area / formwork_area_sfcgal の**保存値**へ
                # 乗算する方式（段階4-3）。geometry_b は保存値（_sfcgal）を読むので
                # 係数が乗った値になるが、estimation_a だけは r.net_area＝
                # **この関数がその場で計算し直した係数適用前の値**を採っていた。
                # members への UPDATE は書込ガードで弾かれるため保存値は ×1.1 のまま。
                # 結果、承認後は画面（calculate_project）が帳票（QuantityReadService）より
                # 安全率の分だけ小さい数字を出していた（実測: 16.99 vs 17.37）。
                # 凍結中は保存値が正。ここを保存値にすると
                # quantity_read_service.adopt() と完全に同じ規則になる。
                _fw, _cv, _src = (float(_m.formwork_area),
                                  float(_m.concrete_volume), "estimation_a")
            else:
                _fw, _cv, _src = r.net_area, r.concrete_volume, "estimation_a"
            adopted_by_member[r.member_id] = (jis_round(_fw, 2), jis_round(_cv, 3), _src)

        # 拾う工区（板 T-K0・決定 24）。読む側（calculation_service）と同じ work_zones.Selection で、範囲外の部材は
        # 合計と未計算・未確認の数に入れず、またぐ部材は按分した拾う側だけを入れる（部材の保存値は上で書いたまま）
        from .work_zones import OUTSIDE as ZONE_OUTSIDE, STRADDLE as ZONE_STRADDLE
        from .work_zones import UNPLACED as ZONE_UNPLACED, load_selection
        selection, zone_info = await load_selection(db, project_id)
        outside_ids: set = set()
        zone_parts: dict = {}
        zone_by_member: dict = {}
        if selection is not None:
            for r in results:
                zone = selection.zone(r.member_id)
                zone_by_member[r.member_id] = zone
                area, volume, source = adopted_by_member[r.member_id]
                if zone == ZONE_OUTSIDE:
                    outside_ids.add(r.member_id)
                elif zone == ZONE_STRADDLE and r.member_id not in excluded_ids:
                    zone_parts[r.member_id] = (selection.shares[r.member_id], selection.take_first, area)
                elif zone == ZONE_UNPLACED and status_by_member[r.member_id] == "calculated":
                    status_by_member[r.member_id] = "provisional"
                part_area, part_volume, _ = selection.take(r.member_id, area, volume)
                adopted_by_member[r.member_id] = (part_area, part_volume, source)
        uncounted = excluded_ids | outside_ids

        # サマリー（集計は build_summary ただ1本。帳票の読み取り専用経路
        # （quantity_read_service）も同じ関数を通すため、画面と提出帳票で
        # 合計が食い違うことが構造的に起きない・2026-08-03 段階4-2）
        summary = await build_summary(
            db=db,
            project_id=project_id,
            members=[m for m in members if str(m.id) not in uncounted],
            member_by_id={mid: m for mid, m in member_by_id.items() if mid not in uncounted},
            results=[r for r in results if r.member_id not in uncounted],
            adopted_by_member=adopted_by_member,
            zone_parts=zone_parts,
        )

        response = {
            "results": [
                {
                    "member_id": r.member_id,
                    "member_name": r.member_name,
                    "member_type": r.member_type,
                    "formwork_type": r.formwork_type,       # S1-B 追加
                    "location_type": r.location_type,       # S1-B 追加
                    "gross_area": jis_round(r.gross_area, 2),
                    "deduction": jis_round(r.deduction, 2),
                    "net_area": jis_round(r.net_area, 2),
                    # 採用値（契約数量）と出所。明細行の合計が総合計と常に一致する唯一のカラム
                    "adopted_area": adopted_by_member[r.member_id][0],
                    "area_source": adopted_by_member[r.member_id][2],
                    "concrete_volume": adopted_by_member[r.member_id][1],
                    "reasons": r.reasons,
                    "has_error": r.has_error,
                    "calculation_status": status_by_member[r.member_id],
                    "missing_fields": missing_by_member[r.member_id],
                    "input_status": input_status_by_member[r.member_id],
                    **({"work_zone": zone_by_member[r.member_id]} if r.member_id in zone_by_member else {}),
                }
                # 拾う工区の外の部材は一覧に載せない（読む側と同じ・どれを外したかは work_zone.outside_ids）
                for r in results if r.member_id not in outside_ids
            ],
            "summary": summary,
            "completion": calculation_completion(
                len(results) - len(excluded_ids - outside_ids) - len(outside_ids),
                len(excluded_ids - outside_ids),
                sum(bool(s["confirmation_required"]) and not s["is_confirmed"]
                    for mid, s in input_status_by_member.items() if mid not in outside_ids),
                stale=bool(settings_row and settings_row.calculation_stale_at is not None),
                provisional_count=sum(status == "provisional" for mid, status in status_by_member.items()
                                      if mid not in outside_ids),
            ),
            "mode": "estimation_standard",
            "standard": "公共建築数量積算基準（令和5年改定）",
        }
        if zone_info is not None:
            response["work_zone"] = {**zone_info, "outside_count": len(outside_ids),
                                     "outside_ids": sorted(outside_ids)}
            if zone_info.get("errors"):
                response["completion"]["status"] = "partial"
        from .drawing_coverage_review import apply_project_coverage
        response["completion"] = await apply_project_coverage(db, project_id, response["completion"])
        return response

    # ================================================================
    # 部材別計算
    # ================================================================

    @staticmethod
    def _calc_column(m, w, h, d, adjacent, column_through: bool = True) -> FormworkResult:
        """
        柱: 周長 × 高さ

        - 高さ = 梁下まで（seed データでは既に梁下高さ）
        - 梁取付部は XYZ の実接触面積を評価し、同幅・同じ横断位置の柱梁は
          面積にかかわらず控除する（基準 第4編第2章第2節1(2)2）。
        - 基礎梁と柱の取り合いで柱を通す時（column_through・案件設定の既定）は、同じ幅で取り付く
          基礎梁も「同一幅の柱と梁等」として面積にかかわらず控除する（柱が基礎梁の「さきの部分」・
          2026-11-11）。幅の違う基礎梁と、基礎梁を通す時は従来どおり 1.0m² で判定する。
        - その他の接続（梁以外の壁・床板なども含む）は部材の順序に関係なく、
          1 か所（面×相手）あたり 1.0m² 以下なら控除しない。
          通し梁は2面を評価し、同一面の重複接続は一度だけ控除する。
        """
        try:
            perimeter = 2 * (w + d)
            gross = perimeter * h
            concrete_vol = w * d * h

            contact_faces = {}
            reasons = [f"柱型枠 = 周長({w:.3f}+{d:.3f})×2 × 高さ{h:.3f} = {jis_round(gross, 2)} m²"]

            TOL = 0.001  # 1mm: 「接して」配置された部材の数値誤差を吸収
            WIDTH_TOL = 1e-6  # 近接許容とは別。同幅・同位置だけを閾値の例外にする
            col_x0, col_x1 = m.pos_x - w / 2, m.pos_x + w / 2
            col_y0, col_y1 = m.pos_y - d / 2, m.pos_y + d / 2

            # 柱を通す時の同じ幅の基礎梁（下の 1.0㎡ 判定から外す面を覚える）
            same_width_foundation_faces = set()
            for adj in adjacent:
                if adj.type not in (('GIR', 'BEM', 'FGB') if column_through else ('GIR', 'BEM')) or adj.id == m.id:
                    continue
                bw, bh, bd = adj.width or 0, adj.height or 0, adj.depth or 0
                beam_x0, beam_x1 = adj.pos_x - bw / 2, adj.pos_x + bw / 2
                beam_y0, beam_y1 = adj.pos_y - bd / 2, adj.pos_y + bd / 2

                if bw >= bd:
                    axis = 'X'
                    run0, run1, col_run0, col_run1 = beam_x0, beam_x1, col_x0, col_x1
                    cross0, cross1, col_cross0, col_cross1 = beam_y0, beam_y1, col_y0, col_y1
                else:
                    axis = 'Y'
                    run0, run1, col_run0, col_run1 = beam_y0, beam_y1, col_y0, col_y1
                    cross0, cross1, col_cross0, col_cross1 = beam_x0, beam_x1, col_x0, col_x1

                contact0, contact1 = max(cross0, col_cross0), min(cross1, col_cross1)
                z0 = max(m.pos_z - h / 2, adj.pos_z - bh / 2)
                z1 = min(m.pos_z + h / 2, adj.pos_z + bh / 2)
                if contact1 <= contact0 or z1 <= z0:
                    continue
                equal_width = (
                    abs(cross0 - col_cross0) <= WIDTH_TOL
                    and abs(cross1 - col_cross1) <= WIDTH_TOL
                )
                if adj.type == 'FGB' and not equal_width:
                    continue  # 幅の違う基礎梁は従来どおり下の「梁以外の接続」で 1.0㎡ 判定する
                contact_area = (contact1 - contact0) * (z1 - z0)
                for side, covered in (
                    ('-', run0 < col_run0 - TOL and run1 >= col_run0 - TOL),
                    ('+', run1 > col_run1 + TOL and run0 <= col_run1 + TOL),
                ):
                    if not covered:
                        continue
                    if adj.type == 'FGB':
                        same_width_foundation_faces.add((adj.id, (axis, side)))
                    label = (f"{'基礎梁' if adj.type == 'FGB' else '梁'}({adj.name})接続({axis}{side}面)"
                             f" {jis_round(contact_area, 2)} m²")
                    if equal_width or _exceeds_connection_threshold(contact_area):
                        contact_faces.setdefault((axis, side), []).append(box(contact0, z0, contact1, z1))
                        rule = (
                            '同幅の柱と梁（基準 第4編第2章第2節1(2)2・面積閾値なし）'
                            if equal_width else f'> {CONNECTION_THRESHOLD}m²'
                        )
                        reasons.append(f"{label} → {rule} → 控除対象")
                    else:
                        reasons.append(f"{label} ≤ {CONNECTION_THRESHOLD}m² → 控除なし")

            # 梁以外の接続（壁・床板など）。柱の 4 面すべてを 1.0㎡ で判定する
            column_box = _member_box(m, w, h, d)
            for adj in _connection_neighbors(m, adjacent):
                if adj.type in ('GIR', 'BEM'):
                    continue
                for face, rectangle in _side_contacts_of(column_box, adj).items():
                    if (adj.id, face) in same_width_foundation_faces:
                        continue  # 上で同一幅の柱と梁等として引いた面
                    label = f"{adj.type}({adj.name})接続({face[0]}{face[1]}面) {jis_round(rectangle.area, 2)} m²"
                    if _exceeds_connection_threshold(rectangle.area):
                        contact_faces.setdefault(face, []).append(rectangle)
                        reasons.append(f"{label} > {CONNECTION_THRESHOLD}m² → 控除対象")
                    else:
                        reasons.append(f"{label} ≤ {CONNECTION_THRESHOLD}m² → 控除なし")

            deduction = sum(unary_union(rectangles).area for rectangles in contact_faces.values())
            if contact_faces:
                reasons.append(f"重複を除いた接続部控除 {jis_round(deduction, 2)} m²")

            net = max(gross - deduction, 0.0)
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='COL',
                gross_area=gross, deduction=deduction, net_area=net,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='COL',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_beam(m, w, h, d, adjacent) -> FormworkResult:
        """
        梁: (底面幅 + 両側面高さ×2) × スパン

        - スパン = 梁の長手方向長さ
        - 底面 = 梁幅 × スパン
        - 側面 = 梁せい × スパン × 2
        - スラブ接続部: 実際に取り付く側面の接触長さ × 共通高さを、面積に
          かかわらず控除（基準 第4編第2章第2節1(2)2）。同一面の重複は除く
        - 柱接続部: XYZの実被覆で切り取った側面と底面を控除する
          （柱1件の合計被覆が1.0m²以下なら控除しない）。同一面の重複は床板分と統合する
        - 旧実装は階内の最初のスラブを接触判定なしで両側面控除して break しており、
          端部梁（片側スラブ）の過大控除・離れたスラブの誤控除があったため是正
        - 旧実装は隣接ループが SLB 以外を弾いており、柱側（_calc_column）が梁との
          接続部を控除しているのに梁側は柱を見ない非対称があった

        柱側とは控除する面が違う（2026-08-02 是正）:
            柱側 _calc_column が引くのは「梁の端面（小口）が塞ぐ柱の側面」で、
            これは柱の gross（周長×高さ）に実在する面である。
            梁側の gross は 底面 + 側面×2 の3面だけで**端面を含まない**ため、
            同じ式（接触長×梁せい）を梁から引くと gross に一度も入っていない面を
            引くことになる。柱が全断面を覆う場合は貫入長×(梁幅+梁せい×2)となる。
            部分高さ・部分幅の場合は、各面で柱が覆う範囲だけを計測する。

        拾い基準: この控除は伏図の梁AABBが柱AABBへ実際に食い込んでいる分だけを引くので、
        梁が柱面で切られている図面（内法で入力された図面）では貫入長 0 ＝控除 0 になる。

        両端（基準 通則(2)1)、(3)2)）: 他の部材に接している部分は面積によらず拾わず、
        空いている部分（片持梁の先など）を足す。

        この是正が届く範囲（数量への経路）:
            GIR/BEM は HYBRID_B_TYPES のため、幾何Bの保存値があればそちらを採用する。
            A値は積算A欄へ反映し、B欠損時のフォールバックでは採用値にも反映する。
            手動・承認ロックの保存数量は calculate_project の既存ガードで保護する。
            幾何B側の接触控除は compute_formwork_breakdown が別系統で扱う。
        """
        try:
            # 梁の長手方向を判定（width > depth なら X方向）
            if w > d:
                span = w
                beam_width = d  # 梁幅
            else:
                span = d
                beam_width = w  # 梁幅

            bottom = beam_width * span
            sides = h * span * 2
            gross = bottom + sides
            concrete_vol = beam_width * h * span

            reasons = [
                f"梁型枠 = 底面({beam_width:.3f}×{span:.3f}) + 側面({h:.3f}×{span:.3f}×2)",
                f"  = {jis_round(bottom, 2)} + {jis_round(sides, 2)} = {jis_round(gross, 2)} m²",
            ]

            TOL = 0.001  # 1mm: 「接して」配置された部材の数値誤差を吸収
            bx0, bx1 = m.pos_x - w / 2, m.pos_x + w / 2
            by0, by1 = m.pos_y - d / 2, m.pos_y + d / 2
            if w > d:
                # X方向の梁: 長手=X・直交=Y
                run0, run1, cross0, cross1 = bx0, bx1, by0, by1
            else:
                run0, run1, cross0, cross1 = by0, by1, bx0, bx1

            slab_contact_faces = {}
            for adj in adjacent:
                if adj.type not in ('SLB', 'SLA') or adj.id == m.id:
                    continue
                sw, sd = adj.width or 0, adj.depth or 0
                sx0, sx1 = adj.pos_x - sw / 2, adj.pos_x + sw / 2
                sy0, sy1 = adj.pos_y - sd / 2, adj.pos_y + sd / 2
                if w > d:
                    s_run0, s_run1, s_cross0, s_cross1 = sx0, sx1, sy0, sy1
                else:
                    s_run0, s_run1, s_cross0, s_cross1 = sy0, sy1, sx0, sx1

                # 長手方向の重なり = 接触長さ（なければ取り付いていない）
                contact_len = min(run1, s_run1) - max(run0, s_run0)
                if contact_len <= TOL:
                    continue
                # 直交方向にも接触（または重なり）していること
                if min(cross1, s_cross1) - max(cross0, s_cross0) < -TOL:
                    continue

                slab_t = adj.height or 0.15
                z0 = max(m.pos_z - h / 2, adj.pos_z - slab_t / 2)
                z1 = min(m.pos_z + h / 2, adj.pos_z + slab_t / 2)
                if z1 <= z0:
                    continue
                for side_label, covered in (
                    ("+", s_cross1 > cross1 + TOL and s_cross0 <= cross1 + TOL),
                    ("-", s_cross0 < cross0 - TOL and s_cross1 >= cross0 - TOL),
                ):
                    if not covered:
                        continue
                    contact_area = (z1 - z0) * contact_len
                    slab_contact_faces.setdefault(side_label, []).append(
                        box(max(run0, s_run0), z0, min(run1, s_run1), z1)
                    )
                    reasons.append(
                        f"スラブ({adj.name})接続({side_label}側) {z1 - z0:.3f}×{contact_len:.3f}"
                        f"={jis_round(contact_area, 2)} m² → 梁と床板"
                        "（基準 第4編第2章第2節1(2)2・面積閾値なし）→ 控除対象"
                    )

            if slab_contact_faces:
                slab_deduction = sum(unary_union(rectangles).area for rectangles in slab_contact_faces.values())
                reasons.append(f"重複を除いたスラブ接続部控除 {jis_round(slab_deduction, 2)} m²")

            # 柱・床板が覆う同じ梁面を一度だけ控除する。側面は長手×高さ、
            # 底面は長手×幅の矩形で保持し、柱の部分高さ・部分幅も実寸で切り取る。
            contact_faces = {side: list(rectangles) for side, rectangles in slab_contact_faces.items()}
            beam_z0, beam_z1 = m.pos_z - h / 2, m.pos_z + h / 2
            for adj in adjacent:
                if adj.type != 'COL':
                    continue
                cw, cd = adj.width or 0, adj.depth or 0
                col_x0, col_x1 = adj.pos_x - cw / 2, adj.pos_x + cw / 2
                col_y0, col_y1 = adj.pos_y - cd / 2, adj.pos_y + cd / 2
                if w > d:
                    col_run0, col_run1 = col_x0, col_x1
                    col_cross0, col_cross1 = col_y0, col_y1
                else:
                    col_run0, col_run1 = col_y0, col_y1
                    col_cross0, col_cross1 = col_x0, col_x1

                # 直交方向に重なっていなければ、そもそも柱へ到達していない
                if min(cross1, col_cross1) - max(cross0, col_cross0) < -TOL:
                    continue

                # 長手方向の重なり ＝ 梁が柱に埋まっている長さ。
                # 通し梁（柱を貫通）なら柱の見付け幅がそのまま入り、端部梁なら
                # 通り芯から柱面までの半幅が入る。伏図の梁が柱面までで切られていれば 0。
                penetration = min(run1, col_run1) - max(run0, col_run0)
                if penetration < -TOL:
                    # 長手方向に離れている＝そもそも隣接していない。
                    # 同じ通りに並ぶ柱を全部「接続部を検討した」と記録すると
                    # 根拠ログが膨れて本当の判定が読めなくなるため、行を残さない
                    continue
                if penetration <= TOL:
                    # 柱面でちょうど止まっている（貫入0）。「見たが引かなかった」は残す
                    reasons.append(
                        f"柱({adj.name})接続 貫入なし（柱面で止まる）→ 控除なし"
                    )
                    continue

                col_z0 = adj.pos_z - (adj.height or 0) / 2
                col_z1 = adj.pos_z + (adj.height or 0) / 2
                start, stop = max(run0, col_run0), min(run1, col_run1)
                candidate_faces = {}
                z0, z1 = max(beam_z0, col_z0), min(beam_z1, col_z1)
                if z1 > z0:
                    for side, plane in (("-", cross0), ("+", cross1)):
                        if col_cross0 <= plane + TOL and col_cross1 >= plane - TOL:
                            candidate_faces[side] = box(start, z0, stop, z1)
                cross_start, cross_stop = max(cross0, col_cross0), min(cross1, col_cross1)
                if cross_stop > cross_start and col_z0 <= beam_z0 + TOL and col_z1 >= beam_z0 - TOL:
                    candidate_faces["bottom"] = box(start, cross_start, stop, cross_stop)
                contact_area = sum(rectangle.area for rectangle in candidate_faces.values())
                if contact_area <= 0:
                    continue

                # 既存の柱1件ごとの1㎡資格を保つ。資格を満たした面だけをunionする。
                # 柱側が控除する梁端面は、このgrossに含まない別の面。
                if _exceeds_connection_threshold(contact_area):
                    for side, rectangle in candidate_faces.items():
                        contact_faces.setdefault(side, []).append(rectangle)
                    reasons.append(
                        f"柱({adj.name})接続 貫入{penetration:.3f} mの実被覆面"
                        f" = {jis_round(contact_area, 2)} m²"
                        f" > {CONNECTION_THRESHOLD}m² → 控除対象"
                    )
                else:
                    reasons.append(
                        f"柱({adj.name})接続 貫入{penetration:.3f} mの実被覆面"
                        f" = {jis_round(contact_area, 2)} m²"
                        f" ≤ {CONNECTION_THRESHOLD}m² → 控除なし"
                    )

            # 床板・柱以外（壁など）の接続。底面と長手の側面を 1 か所ごとに 1.0㎡ で判定する。
            # 面の呼び名と矩形の座標は上の柱・床板の処理と同じ（長手, 高さ／長手, 幅）に揃える
            beam_box = _member_box(m, w, h, d)
            for adj in _connection_neighbors(m, adjacent):
                if adj.type in ('SLB', 'SLA', 'COL'):
                    continue
                contacts = _side_contacts_of(beam_box, adj)
                touched = {}
                for label, face in (("-", ('Y', '-') if w > d else ('X', '-')),
                                    ("+", ('Y', '+') if w > d else ('X', '+'))):
                    if face in contacts:
                        touched[label] = contacts[face]
                bottom_rect = _bottom_contact_of(beam_box, adj)
                if bottom_rect is not None:
                    # 底面の座標は（長手, 幅）に揃える。開口の空きを除いた形は矩形とは限らないので、座標を入れ替えて保つ
                    touched["bottom"] = (bottom_rect if w > d
                                         else shapely_transform(lambda x, y, z=None: (y, x), bottom_rect))
                for label, rectangle in touched.items():
                    text_ = f"{adj.type}({adj.name})接続({label}面) {jis_round(rectangle.area, 2)} m²"
                    if _exceeds_connection_threshold(rectangle.area):
                        contact_faces.setdefault(label, []).append(rectangle)
                        reasons.append(f"{text_} > {CONNECTION_THRESHOLD}m² → 控除対象")
                    else:
                        reasons.append(f"{text_} ≤ {CONNECTION_THRESHOLD}m² → 控除なし")

            free_ends, end_reasons = _free_end_area(m, w, h, d, w > d, adjacent)
            gross += free_ends
            reasons.extend(end_reasons)

            face_deductions = {side: unary_union(rectangles).area for side, rectangles in contact_faces.items()}
            deduction = sum(face_deductions.values())
            bottom_deduction = face_deductions.get("bottom", 0.0)
            net = max(gross - deduction, 0.0)
            # 控除前と控除後を必ず並べて残す（どちらか一方だけだと、
            # 控除が効いたのか式が変わったのかを後から追えない）
            reasons.append(
                f"控除前 {jis_round(gross, 2)} m² − 接続部控除 {jis_round(deduction, 2)} m²"
                f" = 控除後 {jis_round(net, 2)} m²"
            )
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type=m.type,
                gross_area=gross, deduction=deduction, net_area=net,
                concrete_volume=concrete_vol, reasons=reasons,
                bottom_formwork=bottom_formwork('formula_a', bottom, contact=bottom_deduction),
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type=m.type,
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_wall(m, w, h, d, openings,
                   opening_threshold: float = SMALL_OPENING_THRESHOLD,
                   adjacent=(), wall_structure: bool = False) -> FormworkResult:
        """
        壁: 両面 × 面積

        - 面積 = 壁長さ × 壁高さ × 2（両面）
        - 両端: 他の部材に接している部分は拾わず、空いている部分（袖壁の端など）を足す
        - 長手の面への接続は 1 か所 1.0m² を超えたら控除する。
          階段は引かない（基準 (5)2)「階段スラブによる壁の型枠の欠除はないものとする」）
        - 壁式構造（wall_structure・案件設定）では床板との接続部を面積によらず引く
          （通則(2)2)「壁式構造における壁と床板の接続部」・2026-11-11）
        - 開口: 閾値（既定 0.5m²・案件設定で上書き可）以下は控除しない。
          控除面積は opening_deduction_area（円形は area=π/4·d² が SSoT）
        """
        try:
            # 壁の長手方向を判定
            if w > d:
                wall_length = w
                wall_thickness = d
            else:
                wall_length = d
                wall_thickness = w

            one_side = wall_length * h
            gross = one_side * 2  # 両面
            concrete_vol = wall_length * h * wall_thickness

            deduction = 0
            reasons = [f"壁型枠 = 長さ{wall_length:.3f} × 高さ{h:.3f} × 2面 = {jis_round(gross, 2)} m²"]

            for o in openings:
                o_area = opening_deduction_area(
                    o.width, o.height, getattr(o, "area", None))
                label = (f"φ{o.diameter}" if getattr(o, "shape", None) == "circle"
                         else f"{o.width}×{o.height}")
                if o_area > opening_threshold:
                    deduction += o_area * 2  # 両面から控除
                    reasons.append(f"開口({o.name}) {label}={jis_round(o_area, 2)} m² > {opening_threshold}m² → 両面控除 {jis_round(o_area * 2, 2)} m²")
                else:
                    reasons.append(f"開口({o.name}) {label}={jis_round(o_area, 2)} m² ≤ {opening_threshold}m² → 控除なし")

            # 型枠は両面、コンクリートは開口1箇所の面積×壁厚を1回だけ控除する。
            # 基準 第4編第2章第2節1(1)4。開口は既存の箇所数入力と同じ契約で数え、
            # 同じoffsetで登録する一括countを勝手に幾何unionへ置き換えない。
            opening_area = deduction / 2.0
            # 0.9㎡×10等の加算誤差だけで、正当な全面開口をエラーにしない。
            opening_exceeds_area = opening_area > one_side + 1e-9
            if opening_area > 0:
                deducted_volume = min(opening_area, one_side) * wall_thickness
                concrete_vol = max(concrete_vol - deducted_volume, 0.0)
                reasons.append(
                    f"コンクリート開口控除 = {jis_round(min(opening_area, one_side), 3)} m²"
                    f" × 壁厚{wall_thickness:.3f} m = {jis_round(deducted_volume, 3)} m³"
                    "（第4編第2章第2節1(1)4）"
                )
                if opening_exceeds_area:
                    reasons.insert(0, "開口面積が部材面積を超えるため体積控除は総体積を上限とした。開口の寸法・箇所数を要確認")

            free_ends, end_reasons = _free_end_area(m, w, h, d, w > d, adjacent)
            gross += free_ends
            reasons.extend(end_reasons)
            side_deductions, side_reasons = _threshold_side_deductions(
                m, w, h, d, adjacent, skip_types={'STR'},
                always_types=frozenset(WALL_STRUCTURE_SLAB_TYPES) if wall_structure else frozenset(),
                always_label="壁式構造の壁と床板（基準 第4編第2章第2節1(2)2）")
            reasons.extend(side_reasons)
            deduction += sum(unary_union(rectangles).area for rectangles in side_deductions.values())

            net = gross - deduction
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='WAL',
                gross_area=gross, deduction=deduction, net_area=net,
                concrete_volume=concrete_vol, reasons=reasons,
                has_error=opening_exceeds_area,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='WAL',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_slab(m, w, h, d, openings,
                   opening_threshold: float = SMALL_OPENING_THRESHOLD,
                   adjacent=(), wall_structure: bool = False) -> FormworkResult:
        """
        スラブ: 底面のみ（基準 (4)2)「型枠の数量は、コンクリートの底面の面積とする」）

        - 面積 = 幅 × 奥行から、梁・基礎と重なる範囲を除いた内法
        - 柱・壁などとの取り合いは 1 か所 1.0m² を超えたら控除する（通則(2)2)）
        - 壁式構造（wall_structure・案件設定）では床板は壁の内法（(4)1) 但し書き）。壁との取り合いは
          面積によらず底面から除く（通則(2)2)「壁式構造における壁と床板の接続部」・2026-11-11）
        - 外周の厚みは拾わない
        - 開口（階段穴・マンホール等）: 1箇所あたり閾値（既定 0.5m²・案件設定で
          上書き可）以下は控除しない。控除面積は opening_deduction_area
          （円形は area=π/4·d² が SSoT）で底面1面分のみ控除する
        """
        try:
            area = w * d
            concrete_vol = w * d * h

            deduction = 0.0
            reasons = [f"スラブ型枠 = 底面のみ = {w:.3f} × {d:.3f} = {jis_round(area, 2)} m²"]

            for o in openings:
                o_area = opening_deduction_area(
                    o.width, o.height, getattr(o, "area", None))
                label = (f"φ{o.diameter}" if getattr(o, "shape", None) == "circle"
                         else f"{o.width}×{o.height}")
                if o_area > opening_threshold:
                    deduction += o_area
                    reasons.append(
                        f"開口({o.name}) {label}={jis_round(o_area, 2)} m²"
                        f" > {opening_threshold}m² → 底面控除"
                    )
                else:
                    reasons.append(
                        f"開口({o.name}) {label}={jis_round(o_area, 2)} m²"
                        f" ≤ {opening_threshold}m² → 控除なし"
                    )

            # 床板の開口体積は底面型枠の要否と独立。既存の開口閾値と面積SSoTを
            # 共用し、底面excludeの早期returnでも控除を飛ばさない。
            volume_reasons = []
            opening_exceeds_area = deduction > area + 1e-9
            if deduction > 0:
                deducted_volume = min(deduction, area) * h
                concrete_vol = max(concrete_vol - deducted_volume, 0.0)
                volume_reasons.append(
                    f"コンクリート開口控除 = {jis_round(min(deduction, area), 3)} m²"
                    f" × 板厚{h:.3f} m = {jis_round(deducted_volume, 3)} m³"
                    f"（1箇所{opening_threshold}m²超・第4編第2章第2節1(1)4）"
                )
                if opening_exceeds_area:
                    volume_reasons.insert(0, "開口面積が部材面積を超えるため体積控除は総体積を上限とした。開口の寸法・箇所数を要確認")

            # 底面型枠不要は型枠数量だけを0にする。開口の体積控除は上で完了済み。
            if getattr(m, "bottom_face_policy", None) in BOTTOM_FACE_EXCLUDED_POLICIES:
                return FormworkResult(
                    member_id=str(m.id), member_name=m.name, member_type='SLB',
                    gross_area=0, deduction=0, net_area=0,
                    concrete_volume=concrete_vol,
                    has_error=opening_exceeds_area,
                    bottom_formwork=bottom_formwork('formula_a', excluded=area, reason='BOTTOM_FACE_EXCLUDED'),
                    reasons=[
                        *volume_reasons,
                        ("底盤指定: 底面型枠不要（基準 (1)4)② 型枠は傾斜部分だけ）。"
                         if getattr(m, "bottom_face_policy", None) == BASE_SLAB_POLICY
                         else "耐圧盤指定: 底面型枠不要（捨てコン直打ち）。")
                        + f"底面 {w:.3f} × {d:.3f} = {jis_round(area, 2)} m² は計上しない",
                    ],
                )

            reasons = volume_reasons + reasons
            slab_box = _member_box(m, w, h, d)
            connected = []
            for adj in _connection_neighbors(m, adjacent):
                other_box = _member_box(adj)
                rectangle = _bottom_contact_of(slab_box, adj)
                if rectangle is None:
                    continue
                crosses = other_box[4] <= slab_box[4] + 1e-6 < other_box[5]
                label = f"{adj.type}({adj.name})取り合い {jis_round(rectangle.area, 2)} m²"
                if crosses and adj.type in ('GIR', 'BEM', 'FGB', 'FND'):
                    connected.append(rectangle)
                    reasons.append(f"{label} → 内法の外なので底面から除く")
                elif wall_structure and adj.type in WALL_STRUCTURE_WALL_TYPES:
                    connected.append(rectangle)
                    reasons.append(f"{label} → 壁式構造の床板は壁の内法なので底面から除く（面積閾値なし）")
                elif _exceeds_connection_threshold(rectangle.area):
                    connected.append(rectangle)
                    reasons.append(f"{label} > {CONNECTION_THRESHOLD}m² → 控除対象")
                else:
                    reasons.append(f"{label} ≤ {CONNECTION_THRESHOLD}m² → 控除なし")
            contact = unary_union(connected).area if connected else 0.0
            net = max(area - contact - deduction, 0.0)
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='SLB',
                gross_area=area, deduction=contact + deduction, net_area=net,
                concrete_volume=concrete_vol, reasons=reasons,
                has_error=opening_exceeds_area,
                bottom_formwork=bottom_formwork('formula_a', area, contact=contact, opening=deduction),
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='SLB',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_foundation(m, w, h, d) -> FormworkResult:
        """基礎: 側面のみ（周長×高さ）"""
        try:
            perimeter = 2 * (w + d)
            gross = perimeter * h
            concrete_vol = w * d * h
            reasons = [f"基礎型枠 = 周長({w:.3f}+{d:.3f})×2 × 高さ{h:.3f} = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='FND',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='FND',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_foundation_beam(m, w, h, d, adjacent=()) -> FormworkResult:
        """基礎梁: 両側面と、空いている端（基準 (1)3)②「型枠の数量は、コンクリートの側面の面積」）。

        底面は「必要があるとき」だけ対象なので、'include' を指定した部材だけ足す。
        """
        try:
            if w > d:
                span, beam_w = w, d
            else:
                span, beam_w = d, w
            bottom = beam_w * span
            sides = h * span * 2
            concrete_vol = beam_w * h * span
            include_bottom = getattr(m, "bottom_face_policy", None) == "include"
            reasons = [f"基礎梁型枠 = 両側面({h:.3f}×{span:.3f}×2) = {jis_round(sides, 2)} m²"]
            gross = sides
            if include_bottom:
                gross += bottom
                reasons.append(f"底面を計上する指定: 底面 {beam_w:.3f}×{span:.3f} = {jis_round(bottom, 2)} m²")
            else:
                reasons.append(
                    f"底面 {beam_w:.3f}×{span:.3f} = {jis_round(bottom, 2)} m² は基準により拾わない"
                    "（必要な部材は底面型枠を「計上する」に指定）")
            free_ends, end_reasons = _free_end_area(m, w, h, d, w > d, adjacent)
            gross += free_ends
            reasons.extend(end_reasons)
            side_deductions, side_reasons = _threshold_side_deductions(m, w, h, d, adjacent)
            reasons.extend(side_reasons)
            deduction = sum(unary_union(rectangles).area for rectangles in side_deductions.values())
            net = max(gross - deduction, 0.0)
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='FGB',
                gross_area=gross, deduction=deduction, net_area=net,
                concrete_volume=concrete_vol, reasons=reasons,
                bottom_formwork=(bottom_formwork('formula_a', bottom) if include_bottom else
                                 bottom_formwork('formula_a', excluded=bottom,
                                                 reason='FOUNDATION_BEAM_BOTTOM_NOT_COUNTED')),
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='FGB',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_parapet(m, w, h, d) -> FormworkResult:
        """パラペット: 両面（外面+内面）"""
        try:
            if w > d:
                length, thickness = w, d
            else:
                length, thickness = d, w
            gross = length * h * 2
            concrete_vol = length * h * thickness
            reasons = [f"パラペット型枠 = 長さ{length:.3f} × 高さ{h:.3f} × 2面 = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='PAR',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='PAR',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _stair_properties(m) -> dict:
        """階段の段情報を member.properties から取り出し、単位を m に揃える

        戻り値: step_count(int|None) / riser(m|None) / tread(m|None) /
                side_depth(m|None) / landing_width(m|None) / landing_depth(m|None)
                ＋ mm 欄に m の値が入った疑いのキー一覧 _mm_unit_suspects
        蹴上・踏面・側板のせいは画面も AI も mm で入れる契約（StairSection の
        placeholder と STEP11 の指示が mm）。ここで一度だけ m へ直し、
        計算側は m だけを見る。
        """
        props = getattr(m, "properties", None) or {}
        if not isinstance(props, dict):
            # 想定外の型（文字列等）は「読めない＝未入力」。推測で解釈しない
            return {}

        step_count = _positive(props.get(STAIR_STEP_COUNT_KEY))
        mm_values = {
            "riser": (STAIR_RISER_KEY, "蹴上"),
            "tread": (STAIR_TREAD_KEY, "踏面"),
            "side_depth": (STAIR_SIDE_DEPTH_KEY, "側板のせい"),
        }
        out: dict = {"step_count": int(step_count) if step_count else None}
        suspects: list[str] = []
        for out_key, (prop_key, label) in mm_values.items():
            mm = _positive(props.get(prop_key))
            out[out_key] = mm / 1000.0 if mm else None
            # 単位取り違え（m で入力）は面積がほぼ 0 になるだけで例外にならない。
            # 値は入力どおりに使い、疑いだけを根拠文へ回す（勝手に 1000 倍しない）
            if mm is not None and mm < STAIR_MM_MIN_PLAUSIBLE:
                suspects.append(f"{label}{mm:g}")
        out["landing_width"] = _positive(props.get(STAIR_LANDING_WIDTH_KEY))
        out["landing_depth"] = _positive(props.get(STAIR_LANDING_DEPTH_KEY))
        out["_mm_unit_suspects"] = suspects
        return out

    @staticmethod
    def _stair_input_warnings(step_count: int, riser: float, tread: float | None,
                              h: float, d: float) -> list[str]:
        """段情報と部材寸法の食い違いを根拠文として返す（数量は入力どおりのまま）

        段数×蹴上は階段の全高、段数×踏面は水平長と一致するのが図面上の常。
        ずれている＝どちらかの入力が誤っている可能性があるので人に見せる。
        こちらで勝手に補正すると、誤入力が正しい数量に化けて検算できなくなる。
        """
        warnings: list[str] = []
        total_rise = step_count * riser
        if h > 0 and abs(total_rise - h) > h * STAIR_DIMENSION_TOLERANCE:
            warnings.append(
                f"要確認: 段数×蹴上 = {total_rise:.3f} m が高さ {h:.3f} m と一致しない"
                "（入力値のまま計算）"
            )
        if tread:
            total_run = step_count * tread
            if d > 0 and abs(total_run - d) > d * STAIR_DIMENSION_TOLERANCE:
                warnings.append(
                    f"要確認: 段数×踏面 = {total_run:.3f} m が水平長 {d:.3f} m と一致しない"
                    "（入力値のまま計算）"
                )
        else:
            warnings.append("踏面が未入力のため踏面の型枠を計上していない")
        return warnings

    @staticmethod
    def _calc_stairs(m, w, h, d) -> FormworkResult:
        """階段: 底板斜面 ＋ 蹴上 ＋ 踏面 ＋ 側板（ささら）＋ 踊り場

        基準 (6)2)「型枠の数量は、コンクリートの底面、他の部分に接続しない側面、踏面及び
        蹴上げの面積とする」、通則(2)5)「階段の踏面…の上面型枠を計測・計算の対象とする」。
        段数・蹴上・踏面は必須の入力で、足りない階段は計算対象外になる
        （member_input_requirements。ここへは届かない）。側板のせいと踊り場は入力が無ければ
        計上せず、計上していない事実を根拠文と帳票の注記に残す＝黙って 0 にも、推測値にもしない。

        面ごとの根拠:
          底板斜面 = 幅 × 斜長。部材寸法（width/height/depth）だけで決まる
          蹴上     = 蹴上 × 幅 × 段数
          踏面     = 踏面 × 幅 × 段数
          側板     = 斜長 × 側板のせい × 2面。側板のせい（side_depth）の入力が要る。
                     ★蹴上をせいに流用しない。ささらのせいは蹴上とは別の寸法で、
                       踏面・蹴上から導く根拠はない（2026-08-01 是正。旧実装は
                       監査レポートの総額 8.2 m² に合わせるための逆算だった）
          踊り場   = 幅 × 奥行（底面のみ）。踊り場寸法の入力が要る

        段数・蹴上・踏面・側板のせい・踊り場寸法は寸法3列に入らないため
        member.properties から取る（人が画面 StairSection で入力／AI が STEP11 で読む）。
        """
        try:
            import math
            slope_length = math.sqrt(d ** 2 + h ** 2)
            soffit = w * slope_length
            bottom_area = soffit
            bottom_issue = 'LANDING_DIMENSIONS_MISSING'
            gross = soffit
            reasons = [
                f"底板斜面 = 幅{w:.3f} × 斜長{slope_length:.3f}"
                f"（水平{d:.3f}・高さ{h:.3f}） = {jis_round(soffit, 2)} m²"
            ]

            p = EstimationService._stair_properties(m)
            step_count, riser, tread = p.get("step_count"), p.get("riser"), p.get("tread")

            if step_count and riser:
                risers_area = riser * w * step_count
                gross += risers_area
                reasons.append(
                    f"蹴上（段型枠） = 蹴上{riser:.3f} × 幅{w:.3f} × {step_count}段 "
                    f"= {jis_round(risers_area, 2)} m²"
                )
                if tread:
                    treads_area = tread * w * step_count
                    gross += treads_area
                    reasons.append(
                        f"踏面 = 踏面{tread:.3f} × 幅{w:.3f} × {step_count}段 "
                        f"= {jis_round(treads_area, 2)} m²"
                    )
                reasons.extend(
                    EstimationService._stair_input_warnings(step_count, riser, tread, h, d)
                )
            else:
                reasons.append(
                    "段数未入力のため蹴上（段型枠）を計上していない"
                    "（部材の階段詳細で段数・蹴上・踏面を入力してください）"
                )

            # 側板（ささら）: せい（見付け高さ）は明示入力だけを使う。
            # 蹴上や踏面から推測すると、根拠のない値が黙って金額になる
            side_depth = p.get("side_depth")
            if side_depth:
                side_area = slope_length * side_depth * 2
                gross += side_area
                reasons.append(
                    f"側板（ささら） = 斜長{slope_length:.3f} × せい{side_depth:.3f} × 2面 "
                    f"= {jis_round(side_area, 2)} m²"
                )
            else:
                reasons.append(
                    "側板のせいが未入力のため側板（ささら）を計上していない"
                    "（部材の階段詳細で側板のせいを入力してください）"
                )

            landing_w, landing_d = p.get("landing_width"), p.get("landing_depth")
            if landing_w and landing_d:
                # 踊り場は水平スラブ。ここで計上するのは底面だけ。
                # 側面（立上り）は接する部材が図面ごとに違い、入力欄も無いため拾わない
                #
                # ## 単位取り違え（2026-08-03 段階4 是正）
                # 同じ「階段詳細」パネルで、蹴上・踏面・側板のせいは mm、
                # 踊り場の幅・奥行は m という**単位の違う入力欄が隣り合っている**。
                # mm 感覚で 1200 と打つと 1200 × 1200 ＝ 1,440,000 m² が
                # そのまま gross に乗っていた（上限も警告も無し）。
                # mm 側3項目には mm 疑いの警告があるのに、m 側の踊り場には
                # 対称の検査が無かった。**値は入力どおりに使い**（勝手に 1/1000 しない）、
                # あり得ない大きさなら計上せずに理由を残す。
                if (landing_w > STAIR_LANDING_MAX_M or landing_d > STAIR_LANDING_MAX_M):
                    reasons.append(
                        f"要確認: 踊り場 {landing_w:g} × {landing_d:g} は上限 "
                        f"{STAIR_LANDING_MAX_M:g} m を超えるため計上していません。"
                        f"単位は m です（mm で入力していませんか。"
                        f"{landing_w:g} mm なら {landing_w / 1000:g} と入力）"
                    )
                else:
                    landing_area = landing_w * landing_d
                    gross += landing_area
                    bottom_area += landing_area
                    bottom_issue = None
                    reasons.append(
                        f"踊り場（底面のみ・側面は未計上） = {landing_w:.3f} × {landing_d:.3f} "
                        f"= {jis_round(landing_area, 2)} m²"
                    )
                    if (landing_w < STAIR_LANDING_MM_SUSPECT
                            or landing_d < STAIR_LANDING_MM_SUSPECT):
                        reasons.append(
                            f"要確認: 踊り場 {landing_w:g} × {landing_d:g} m は"
                            f"人が通れない大きさです（単位は m。入力値のまま計算）"
                        )
            else:
                reasons.append(
                    "踊り場の寸法（幅・奥行）が未入力のため踊り場を計上していない"
                    "（部材の階段詳細で踊り場の幅・奥行を入力してください）"
                )

            for suspect in p.get("_mm_unit_suspects") or []:
                reasons.append(
                    f"要確認: {suspect} は mm で入力する欄です"
                    "（m の値に見えるため面積がほぼ 0 になっています。入力値のまま計算）"
                )

            reasons.append(f"階段型枠 合計 = {jis_round(gross, 2)} m²")

            # コンクリート体積は現行式（三角柱）のまま。踊り場の厚さを入れる欄が無く、
            # 型枠面積の是正のついでに体積を推測で動かすと検算できない数字が増える
            concrete_vol = w * d * h / 2
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='STR',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
                bottom_formwork=bottom_formwork(
                    'formula_a', bottom_area,
                    unavailable='DIMENSIONS_MISSING' if w <= 0 or d <= 0 or h <= 0 else bottom_issue),
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='STR',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_retaining_wall(m, w, h, d) -> FormworkResult:
        """擁壁(RWL): 片面（外面のみ）× 面積

        擁壁は片面が土に接するため、型枠は外面（見え面）のみ。
        - 面積 = 長さ × 高さ（片面）
        """
        try:
            if w > d:
                length, thickness = w, d
            else:
                length, thickness = d, w
            gross = length * h  # 片面のみ
            concrete_vol = length * h * thickness
            reasons = [f"擁壁型枠 = 長さ{length:.3f} × 高さ{h:.3f} × 1面 = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='RWL',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='RWL',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_pit(m, w, h, d) -> FormworkResult:
        """ピット(PIT): 内面（側面4面 + 底面）

        ピットは掘り込み構造。型枠は内面全面。
        - 側面 = (幅×2 + 奥行×2) × 深さ
        - 底面 = 幅 × 奥行
        """
        try:
            sides = (w * 2 + d * 2) * h
            bottom = w * d
            gross = sides + bottom
            concrete_vol = w * d * h
            reasons = [f"ピット型枠 = 側面({w:.3f}×2+{d:.3f}×2)×{h:.3f} + 底面{w:.3f}×{d:.3f} = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='PIT',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
                bottom_formwork=bottom_formwork('formula_a', bottom),
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='PIT',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_eave(m, w, h, d) -> FormworkResult:
        """庇(EVE): 底面のみ

        庇は張り出し構造。型枠は底面のみ（上面は仕上げ）。
        - 面積 = 幅(出) × 奥行(長さ)
        """
        try:
            area = w * d
            concrete_vol = w * d * (h if h > 0 else 0.15)
            reasons = [f"庇型枠 = 底面のみ = {w:.3f} × {d:.3f} = {jis_round(area, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='EVE',
                gross_area=area, deduction=0, net_area=area,
                concrete_volume=concrete_vol, reasons=reasons,
                bottom_formwork=bottom_formwork('formula_a', area),
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='EVE',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_doma(m, w, h, d) -> FormworkResult:
        """土間(DOM): 側面のみ（端部立上り）

        土間コンクリートは底面に型枠不要（捨てコン上に直打ち）。
        型枠は端部の立上り部分のみ。
        - 面積 = 周長 × 厚さ(高さ)
        """
        try:
            perimeter = 2 * (w + d)
            gross = perimeter * h
            concrete_vol = w * d * h
            reasons = [f"土間型枠 = 周長({w:.3f}+{d:.3f})×2 × 厚さ{h:.3f} = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='DOM',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='DOM',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_handrail_wall(m, w, h, d) -> FormworkResult:
        """手摺壁(HRW): 両面

        手摺壁はパラペットと同じ構造（両面型枠）。
        - 面積 = 長さ × 高さ × 2面
        """
        try:
            if w > d:
                length, thickness = w, d
            else:
                length, thickness = d, w
            gross = length * h * 2
            concrete_vol = length * h * thickness
            reasons = [f"手摺壁型枠 = 長さ{length:.3f} × 高さ{h:.3f} × 2面 = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='HRW',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='HRW',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_generic(m, w, h, d) -> FormworkResult:
        """その他: 周長 × 高さ"""
        try:
            perimeter = 2 * (w + d)
            gross = perimeter * h
            concrete_vol = w * d * h
            reasons = [f"汎用型枠 = 周長({w:.3f}+{d:.3f})×2 × 高さ{h:.3f} = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type=m.type,
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type=m.type,
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )
