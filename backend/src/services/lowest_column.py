"""最下階の柱の下端と基礎柱の区間を、柱・基礎梁・独立基礎・底盤の置かれ方で決める（純な関数・DB に触れない）。

2026-11-14・翔さんの承認（plan mode）・壁打ちの照合 15:1x〜16:5x・反省の台帳 19。
基準（公共建築数量積算基準 令和 5 年改定）第 4 編第 1 章第 2 節:
- (1) 基礎「１）独立基礎 ２）布基礎 ３）基礎梁 ４）底盤（基礎スラブ）底盤とは、独立基礎、布基礎、基礎梁等に囲まれた内法部分」。
- (2) 柱「基礎上面から屋上階床板上面までの部分を、下部から基礎柱、各階柱及び最上階柱に区分する。基礎柱は、独立基礎上面から
  基礎梁上面までとし、各階柱は各階床板上面間の柱とする。各階柱のうち最下階の柱は、基礎梁上面から直上階床板上面までとする」。
今までの製品は 1 階の柱を階の床（1FL）から立てていて、基礎梁上面から床までと、基礎梁の高さの中の柱（基礎柱）が無かった。

決め方（柱ごと・上から順に当てる。数は接する幅 CONTACT_REACH_M＝2.25mm だけ・仕様 docs/formwork_calculation_explanation.md 2.4）:
1. 平面の下に重なる柱がある → 最下階でない（各階柱）。
2. 基礎の部材（基礎梁〈見張りで作った増打ちを除く〉・独立基礎は平面が接する／底盤と答えた床板は平面が重なる）がある → 最下階。
   組の順は 基礎梁 → 独立基礎 → 答えた底盤。前の組に、柱の下端と同じか下の天端があれば、後の組は見ない。
   基礎の天端と柱の下端の間に、ほかの柱のある階（階の高さ）が挟まる基礎は、この柱の基礎にしない（上の階の柱）。
   a. 天端が柱の下端と同じ → もう基礎の上に立つ。b. 下 → 一番高い天端まで延ばす（天端が 2 通り以上なら聞く）。
   c. どの組の天端も柱の下端より上 → 短くしない・聞く。
3. 基礎の部材が無く、未回答の底盤の候補が柱の下にある → 延ばさずに聞く（底盤と答えると延びる量）。
4. 大梁・小梁・床板・土間の上に立つ → 柱のある階のうち一番低い階でなければ最下階でない（聞かない）。一番低い階なら聞く。
5. 一番低い階で、梁が下に離れてある → 延ばさずに聞く（基礎梁と答えると延びる量）。
6. どれにも当たらない → 今のまま・聞く（同じ階の名前のほかの柱の延びた高さの幅 × 周長。無ければ量の分からない疑い）。
基礎柱（基礎梁で決まった柱だけ・案件の設定が基準どおりの時）:
a. 平面に重なる独立基礎があれば、その上面まで（上面が基礎梁上面と同じか上なら基礎柱なし）。
b. 無ければ、柱に接する基礎梁の一番低い下端まで。答えた底盤が平面に重なる（べた基礎）なら聞かない。基礎が何も無ければ聞く。
c. 答えた底盤だけで基礎梁の無い柱は、底盤の天端から最下階の柱で、基礎柱なし。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Mapping

from shapely.geometry import box as _rect
from shapely.ops import unary_union

from src.services.calculation_constants import (  # noqa: F401 （設定の値はここから使う）
    BASE_SLAB_POLICY,
    CONTACT_REACH_M,
    LOWEST_COLUMN_BEAM_TOP,
    LOWEST_COLUMN_CHOICES,
    LOWEST_COLUMN_FLOOR,
    LOWEST_COLUMN_STANDARD,
    resolve_lowest_column_bottom,
)

REACH = CONTACT_REACH_M

# 案件の設定（Project.settings.lowest_column_bottom・1 つの選択。値の定義は calculation_constants）
#   standard＝基準どおり: 最下階の柱は基礎梁上面から＋基礎柱を数える（既定）・beam_top＝基礎柱は数えない・
#   floor＝階の床から（2026-11-14 までの数え方）
LOWEST_COLUMN_SETTING_KEY = "lowest_column_bottom"

# 柱ごとの答え（部材の properties.lowest_column_choice・見張りの「直す」の道で残す）
COLUMN_CHOICE_KEY = "lowest_column_choice"
CHOICE_HIGHEST = "highest"                       # 一番高い天端（既定）
CHOICE_LOWEST = "lowest"                         # 一番低い天端まで延ばす
CHOICE_FLOOR = "floor"                           # 階の床から（この柱だけ延ばさない）
CHOICE_SHORTEN = "shorten"                       # 基礎の天端が柱の下端より上の時、基礎梁上面まで短くする
CHOICE_NO_FOUNDATION_COLUMN = "no_foundation_column"   # この柱は基礎柱を数えない
COLUMN_CHOICES = (CHOICE_HIGHEST, CHOICE_LOWEST, CHOICE_FLOOR, CHOICE_SHORTEN, CHOICE_NO_FOUNDATION_COLUMN)

_UPPER_BEAMS = ("GIR", "BEM")
_STAND_SLABS = ("SLB", "SLA", "DOM")
_BASE_SLAB_TYPES = ("SLB", "SLA")


def resolve_lowest_column_setting(settings) -> str:
    """案件の設定（未設定・不正値は基準どおり・calculation_constants.resolve_lowest_column_bottom と同じ）"""
    return resolve_lowest_column_bottom(settings)


@dataclass(frozen=True)
class PlacementMember:
    """置かれ方を見る部材の箱（絶対座標・m・軸に平行）"""
    id: str
    type: str
    name: str
    floor_name: str
    floor_elevation: float
    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    z1: float
    bottom_face_policy: str | None = None
    is_upstand: bool = False          # 見張りで作った増打ち（基礎梁の種類）。基礎梁上面を上げない
    is_base_candidate: bool = False   # 未回答の底盤の候補（base_slab_candidates と同じ条件）

    @property
    def perimeter(self) -> float:
        return 2 * ((self.x1 - self.x0) + (self.y1 - self.y0))

    @property
    def plan_area(self) -> float:
        return (self.x1 - self.x0) * (self.y1 - self.y0)


@dataclass(frozen=True)
class FoundationColumn:
    """基礎柱の区間（基礎梁上面 top から下端 bottom まで）"""
    top: float
    bottom: float
    state: str            # footing（独立基礎の上面まで）・mat（べた基礎）・no_foundation（基礎が入力に無い）
    reason: str
    question: dict | None


@dataclass(frozen=True)
class ColumnDecision:
    member_id: str
    kind: str             # column_below・lowest・candidate・on_upper・beam_lowest・slab_lowest・beam_gap・nothing・other
    state: str            # not_lowest・same・extend・mixed・above・short・floor・candidate・beam_below・none
    original_bottom: float
    bottom: float         # 最下階の柱の下端（延ばした先）
    reason: str
    question: dict | None
    foundation_column: FoundationColumn | None = None

    @property
    def solid_bottom(self) -> float:
        """計算の立体の下端（基礎柱があればその下端）"""
        return self.foundation_column.bottom if self.foundation_column else self.bottom

    @property
    def extension(self) -> float:
        """最下階の柱の延びた高さ（m）"""
        return max(0.0, self.original_bottom - self.bottom)


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _plan_touch(a: PlacementMember, b: PlacementMember) -> bool:
    return min(a.x1, b.x1) - max(a.x0, b.x0) >= -REACH and min(a.y1, b.y1) - max(a.y0, b.y0) >= -REACH


def _plan_overlap(a: PlacementMember, b: PlacementMember) -> bool:
    return _overlap(a.x0, a.x1, b.x0, b.x1) > 0 and _overlap(a.y0, a.y1, b.y0, b.y1) > 0


def _amount(column: PlacementMember, height: float) -> dict:
    return {"area_m2": round(height * column.perimeter + 1e-9, 2),
            "volume_m3": round(height * column.plan_area + 1e-9, 3)}


def _foundation_column(column: PlacementMember, top: float, fgb: list, ftg: list, base: list) -> FoundationColumn | None:
    feet = [m.z1 for m in ftg if _plan_overlap(column, m)]
    if feet:
        below = [t for t in feet if t < top - REACH]
        if not below:
            return None
        return FoundationColumn(top, max(below), "footing", "独立基礎の上面から基礎梁上面まで（基準の基礎柱）", None)
    low = min(m.z0 for m in fgb)
    if low >= top - REACH:
        return None
    if any(m.z1 <= top + REACH for m in base):
        return FoundationColumn(top, low, "mat", "べた基礎（答えた底盤）・柱に接する基礎梁の一番低い下端まで", None)
    question = {"kind": "no_foundation",
                "text": "基礎（独立基礎・杭の頭の基礎）が入力にありません。基礎があれば、基礎柱の下端は基礎の上面になります",
                "note": "量は基礎の高さで変わる", **_amount(column, top - low)}
    return FoundationColumn(top, low, "no_foundation", "基礎が入力に無い（柱に接する基礎梁の一番低い下端まで）", question)


def _chosen(choice) -> set[str]:
    """柱ごとの答え（1 つの文字列か、組み合わせ）を集合にする（天端の選び方と基礎柱を数えないかは別の問いの答え）"""
    if choice is None:
        return set()
    if isinstance(choice, str):
        return {choice}
    return {item for item in choice if isinstance(item, str)}


def _decide_one(column, columns, others, setting, choice, lowest_floors, column_floor_elevations) -> ColumnDecision:
    c = column
    chosen = _chosen(choice)
    option = (CHOICE_FLOOR if CHOICE_FLOOR in chosen else CHOICE_SHORTEN if CHOICE_SHORTEN in chosen
              else CHOICE_LOWEST if CHOICE_LOWEST in chosen else CHOICE_HIGHEST)
    if setting == LOWEST_COLUMN_FLOOR:
        option = CHOICE_FLOOR

    def done(kind, state, reason, bottom=None, question=None, foundation=None):
        return ColumnDecision(c.id, kind, state, c.z0, c.z0 if bottom is None else bottom, reason, question, foundation)

    # 下の柱は、この柱の下端より下から始まる柱だけ。高さ 0 の柱（未計算の候補・下端だけ読む）が同じ高さで平面に重なっても
    # 各階柱にしない（2026-11-14 レビュー）
    if any(o.id != c.id and o.z1 <= c.z0 + REACH and o.z0 < c.z0 - REACH and _plan_overlap(c, o) for o in columns):
        return done("column_below", "not_lowest", "下に柱がある（各階柱）")

    def reachable(m):
        return not any(m.z1 + REACH < e < c.z0 - REACH for e in column_floor_elevations)

    fgb = [m for m in others if m.type == "FGB" and not m.is_upstand and _plan_touch(c, m) and reachable(m)]
    ftg = [m for m in others if m.type == "FND" and _plan_touch(c, m) and reachable(m)]
    base = [m for m in others if m.type in _BASE_SLAB_TYPES and m.bottom_face_policy == BASE_SLAB_POLICY
            and _plan_overlap(c, m) and reachable(m)]
    found = fgb + ftg + base
    if found and option == CHOICE_FLOOR:
        return done("lowest", "floor", "階の床から（案件の設定か柱の答え）")
    if found:
        for group, source in ((fgb, "基礎梁上面"), (ftg, "独立基礎の上面"), (base, "答えた底盤の天端")):
            tops = sorted({round(m.z1, 6) for m in group if m.z1 <= c.z0 + REACH})
            if not tops:
                continue
            target = tops[0] if option == CHOICE_LOWEST else tops[-1]
            foundation = None
            if (group is fgb and setting == LOWEST_COLUMN_STANDARD and option in (CHOICE_HIGHEST, CHOICE_LOWEST)
                    and CHOICE_NO_FOUNDATION_COLUMN not in chosen):
                foundation = _foundation_column(c, min(target, c.z0), fgb, ftg, base)
            if target >= c.z0 - REACH:
                return done("lowest", "same", f"もう基礎の上に立つ（{source}が下端と同じ）", foundation=foundation)
            # 聞くのは、選べる天端（柱の下端と同じか下）が 2 通り以上の時だけ。柱の下端より上の天端は選べないので数えない
            # （答えても数量が変わらない問いと、要らない再計算を出さない・2026-11-14 レビュー）
            question = None
            if len(tops) > 1:
                question = {"kind": "mixed_tops", "tops": tops,
                            "text": f"柱のまわりの{source}が {len(tops)} 通りあります（既定は一番高い天端）",
                            **_amount(c, c.z0 - target)}
            return done("lowest", "mixed" if question else "extend", f"{source}から（基準 第4編第1章第2節(2)）",
                        bottom=target, question=question, foundation=foundation)
        if option == CHOICE_SHORTEN:
            target = max(m.z1 for m in (fgb or found))
            return done("lowest", "short", "基礎梁上面まで短くした（柱の答え）", bottom=target)
        return done("lowest", "above", "基礎の天端がどれも柱の下端より上（短くしない）",
                    question={"kind": "foundation_above", "text": "基礎の天端が柱の下端より上にあります（短くしていません）"})
    if option == CHOICE_FLOOR:
        return done("other", "floor", "階の床から（案件の設定か柱の答え）")
    candidates = [m for m in others if m.type in _BASE_SLAB_TYPES and m.bottom_face_policy is None and m.is_base_candidate
                  and _plan_overlap(c, m) and m.z1 <= c.z0 + REACH and reachable(m)]
    if candidates:
        top = max(m.z1 for m in candidates)
        gap = c.z0 - top
        amount = _amount(c, gap) if gap > REACH else {"area_m2": 0.0, "volume_m3": 0.0, "note": "柱の量は変わらない"}
        return done("candidate", "candidate", "未回答の底盤の候補の上（延ばさない）",
                    question={"kind": "base_candidate", "side": "shortfall", "slabs": sorted({m.name for m in candidates}),
                              "text": "底盤と答えると延びます（今は少なく数えている恐れ）", **amount})
    lowest_floor = c.floor_name in lowest_floors
    on_beam = [m for m in others if m.type in _UPPER_BEAMS and abs(m.z1 - c.z0) <= REACH and _plan_overlap(c, m)]
    on_slab = [m for m in others if m.type in _STAND_SLABS and abs(m.z1 - c.z0) <= REACH and _plan_overlap(c, m)]
    if on_beam or on_slab:
        if not lowest_floor:
            return done("on_upper", "not_lowest", "上の階の梁・床板の上に立つ（最下階でない）")
        if on_beam:
            return done("beam_lowest", "beam_below", "一番低い階で梁の上に立つ（延ばさない）",
                        question={"kind": "beam_below", "beams": sorted({m.name for m in on_beam}),
                                  "text": "この柱の下の梁は基礎梁ですか", "area_m2": 0.0, "volume_m3": 0.0,
                                  "note": "柱の量は変わらない"})
        return done("slab_lowest", "none", "一番低い階で床板・土間だけの上に立つ（延ばさない）",
                    question={"kind": "peers", "text": "下は床板・土間だけで、基礎梁・基礎が接していません"})
    beams_below = [m for m in others if m.type in _UPPER_BEAMS and _plan_touch(c, m) and m.z1 < c.z0 - REACH]
    if beams_below and lowest_floor:
        top = max(m.z1 for m in beams_below)
        return done("beam_gap", "beam_below", "一番低い階で梁が下に離れてある（延ばさない）",
                    question={"kind": "beam_below", "side": "shortfall", "beams": sorted({m.name for m in beams_below}),
                              "text": "この柱の下の梁は基礎梁ですか（基礎梁と答えると延びる）", **_amount(c, c.z0 - top)})
    return done("nothing", "none", "下に何も接しない（今のまま）",
                question={"kind": "peers", "text": "基礎梁・基礎・梁・床板のどれも接していません"})


def decide_columns(members: Iterable[PlacementMember], setting: str | None = None,
                   choices: Mapping[str, str | Iterable[str]] | None = None) -> dict[str, ColumnDecision]:
    """案件の部材から、柱ごとの決めを返す（柱でない部材は返さない）。

    setting: 案件の設定（resolve_lowest_column_setting の値）。choices: 柱の id → 柱ごとの答え（1 つか組み合わせ）。
    """
    members = list(members)
    setting = setting if setting in LOWEST_COLUMN_CHOICES else LOWEST_COLUMN_STANDARD
    choices = choices or {}
    columns = [m for m in members if m.type == "COL"]
    if not columns:
        return {}
    others = [m for m in members if m.type != "COL"]
    low = min(c.floor_elevation for c in columns)
    lowest_floors = {c.floor_name for c in columns if c.floor_elevation == low}
    column_floor_elevations = {c.floor_elevation for c in columns}
    decisions = {c.id: _decide_one(c, columns, others, setting, choices.get(c.id), lowest_floors, column_floor_elevations)
                 for c in columns}
    # 何も接しない柱の量: 同じ階の名前のほかの柱の延びた高さの幅 × その柱の周長
    extended = defaultdict(list)
    by_id = {c.id: c for c in columns}
    for decision in decisions.values():
        if decision.state in ("extend", "mixed") and decision.extension > REACH:
            extended[by_id[decision.member_id].floor_name].append(decision.extension)
    for member_id, decision in decisions.items():
        question = decision.question
        if not question or question.get("kind") != "peers":
            continue
        column = by_id[member_id]
        heights = extended.get(column.floor_name) or []
        if heights:
            question = {**question,
                        "area_low_m2": round(min(heights) * column.perimeter + 1e-9, 2),
                        "area_high_m2": round(max(heights) * column.perimeter + 1e-9, 2),
                        "volume_low_m3": round(min(heights) * column.plan_area + 1e-9, 3),
                        "volume_high_m3": round(max(heights) * column.plan_area + 1e-9, 3)}
        else:
            question = {**question, "note": "量の分からない疑い（同じ階に延ばした柱が無い）"}
        decisions[member_id] = ColumnDecision(decision.member_id, decision.kind, decision.state, decision.original_bottom,
                                              decision.bottom, decision.reason, question, decision.foundation_column)
    return decisions


def _covered_volume(column: PlacementMember, z0: float, z1: float, members: Iterable[PlacementMember]) -> float:
    """柱の平面 × [z0, z1] のうち、members の箱が覆う体積（重なりは 1 回だけ）"""
    members = [m for m in members if m.z1 > z0 and m.z0 < z1 and _plan_overlap(column, m)]
    cuts = sorted({z0, z1} | {m.z0 for m in members if z0 < m.z0 < z1} | {m.z1 for m in members if z0 < m.z1 < z1})
    total = 0.0
    for low, high in zip(cuts, cuts[1:]):
        rects = [_rect(max(column.x0, m.x0), max(column.y0, m.y0), min(column.x1, m.x1), min(column.y1, m.y1))
                 for m in members if m.z0 <= low + 1e-9 and m.z1 >= high - 1e-9]
        if rects:
            total += unary_union(rects).area * (high - low)
    return total


def zone_volumes(decision: ColumnDecision, column: PlacementMember, members: Iterable[PlacementMember],
                 column_through: bool = True) -> dict:
    """延びた分・基礎柱の分のコンクリート（m³）と、底盤と柱の両方に入る体積（基準 4)①）。

    柱が先（column_through・既定）なら基礎梁と重なる分も柱の体積（基礎梁から引かれる）。基礎梁が先（beam_through）なら
    柱から基礎梁の分を引く。独立基礎は柱より先（区分の順序）。底盤（答えた床板）は柱の分を引かないので、重なりは両方に入る。
    """
    members = list(members)
    first = [m for m in members if m.type == "FND" or (not column_through and m.type == "FGB" and not m.is_upstand)]
    base = [m for m in members if m.type in _BASE_SLAB_TYPES and m.bottom_face_policy == BASE_SLAB_POLICY]
    out = {}
    zones = []
    if decision.extension > 1e-9:
        zones.append(("lowest_column_extension", decision.bottom, decision.original_bottom))
    if decision.foundation_column is not None:
        zones.append(("foundation_column", decision.foundation_column.bottom, decision.foundation_column.top))
    for name, z0, z1 in zones:
        gross = column.plan_area * (z1 - z0)
        out[name] = round(gross - _covered_volume(column, z0, z1, first) + 1e-12, 4)
    solid_top = column.z1 if column.z1 > column.z0 else decision.original_bottom
    out["base_slab_overlap"] = round(_covered_volume(column, decision.solid_bottom, solid_top, base) + 1e-12, 4)
    return out
