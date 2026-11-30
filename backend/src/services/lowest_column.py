"""最下階の柱の下端と基礎柱の区間を、柱・基礎梁・独立基礎・底盤の置かれ方で決める（純な関数・DB に触れない）。

2026-11-14・翔さんの承認（plan mode）・壁打ちの照合 15:1x〜16:5x・反省の台帳 19。
基準（公共建築数量積算基準 令和 5 年改定）第 4 編第 1 章第 2 節:
- (1) 基礎「１）独立基礎 ２）布基礎 ３）基礎梁 ４）底盤（基礎スラブ）底盤とは、独立基礎、布基礎、基礎梁等に囲まれた内法部分」。
- (2) 柱「基礎上面から屋上階床板上面までの部分を、下部から基礎柱、各階柱及び最上階柱に区分する。基礎柱は、独立基礎上面から
  基礎梁上面までとし、各階柱は各階床板上面間の柱とする。各階柱のうち最下階の柱は、基礎梁上面から直上階床板上面までとする」。
今までの製品は 1 階の柱を階の床（1FL）から立てていて、基礎梁上面から床までと、基礎梁の高さの中の柱（基礎柱）が無かった。

決め方（柱ごと・上から順に当てる。数は接する幅 CONTACT_REACH_M＝2.25mm だけ・仕様 docs/formwork_calculation_explanation.md 2.4）:
平面の「接する」「重なる」は、軸に平行な部材は箱で、回転した部材・長方形でない部材は輪郭の多角形で見る（2026-11-14 壁打ち）。
1. 平面が重なり、この柱の下端より下から始まる柱がある → 最下階でない（各階柱）。上端は問わない（上下の柱が重なった読み）。
2. 基礎の部材（基礎梁〈見張りで作った増打ちを除く〉・独立基礎は平面が接する／底盤と答えた床板は平面が重なる）がある → 最下階。
   組の順は 基礎梁 → 独立基礎 → 答えた底盤。前の組に、柱の下端と同じか下の天端があれば、後の組は見ない。
   天端は接する幅の中をまとめてから数える（読取の誤差の 0.5〜2mm を 2 通りにしない・代表は高い方）。
   基礎の天端と柱の下端の間に、ほかの柱のある階（階の高さ）が挟まる基礎は、この柱の基礎にしない（上の階の柱）。ただし黙らず、
   延ばさなかった柱は「下に離れた基礎」として聞く（挟まる階・延ばす長さ・量つき。答え far_foundation で延ばす）。
   a. 天端が柱の下端と同じ → もう基礎の上に立つ。b. 下 → 一番高い天端まで延ばす（天端が 2 通り以上なら聞く）。
   c. どの組の天端も柱の下端より上 → 短くしない・聞く。
3. 基礎の部材が無く、未回答の底盤の候補が柱の下にある → 延ばさずに聞く（底盤と答えると延びる量）。
4. 足元の部材（数でなく階で決める・2026-11-14 壁打ち）: 天端が柱の下端と同じか下で、柱のある下の階の高さより上（同じ階の
   中）の梁・床板・土間。上の階の梁と床板は平面が重なる物、一番低い階の梁は接する物。天端が FL−10 で少し離れていても足元。
   - 上の階: 梁があれば受け梁（最下階でない・聞かない）。床板・土間だけなら聞く（下の柱の読み落とし・基礎の入力漏れの恐れ。
     下に離れた基礎があれば 2 の問い）。
5. 一番低い階: 梁があれば延ばさずに聞く「この柱の下の梁は基礎梁ですか」（梁の上に立つのと梁が下に離れてあるのを 1 つの決め方に
   まとめた。量は離れ × 周長・離れが接する幅の中なら 0）。床板・土間だけなら聞く。
6. どれにも当たらない → 今のまま・聞く（下に離れた基礎があれば 2 の問い。無ければ、同じ階の名前のほかの柱の延びた高さの幅
   × 周長。それも無ければ量の分からない疑い）。
基礎柱（基礎梁で決まった柱だけ・案件の設定が基準どおりの時）:
a. 平面に重なる独立基礎があれば、その上面まで（上面が基礎梁上面と同じか上なら基礎柱なし）。
b. 無ければ、柱に接する基礎梁の一番低い下端まで。答えた底盤が平面に重なる（べた基礎）なら聞かない。基礎が何も無ければ聞く。
c. 答えた底盤だけで基礎梁の無い柱は、底盤の天端から最下階の柱で、基礎柱なし。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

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
CHOICE_FAR = "far_foundation"                    # 間に柱のある階が挟まる基礎（下に離れた基礎）まで延ばす（2026-11-14 壁打ち）
COLUMN_CHOICES = (CHOICE_HIGHEST, CHOICE_LOWEST, CHOICE_FLOOR, CHOICE_SHORTEN, CHOICE_NO_FOUNDATION_COLUMN, CHOICE_FAR)

_UPPER_BEAMS = ("GIR", "BEM")
_STAND_SLABS = ("SLB", "SLA", "DOM")
_BASE_SLAB_TYPES = ("SLB", "SLA")


def resolve_lowest_column_setting(settings) -> str:
    """案件の設定（未設定・不正値は基準どおり・calculation_constants.resolve_lowest_column_bottom と同じ）"""
    return resolve_lowest_column_bottom(settings)


@dataclass(frozen=True)
class PlacementMember:
    """置かれ方を見る部材の箱（絶対座標・m）。

    軸に平行な長方形の部材は x0〜y1 の箱だけで見る。回転した部材・長方形でない輪郭の部材は、footprint に輪郭の
    多角形（形の計算の立体と同じ輪郭・shapely）を持ち、x0〜y1 はその外接矩形にする。平面の「接する」「重なる」は
    輪郭で見る（箱で見ると斜めの基礎梁で黙って外れる・2026-11-14 壁打ち）。
    """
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
    is_equipment: bool = False        # 設備基礎（区分 EQUIPMENT_FOUNDATION）。柱の下の基礎にしない（2026-11-22）
    is_pedestal: bool = False         # 鉄骨の柱の下の RC の台（部材の properties.column_role＝pedestal・ER-DRW-39）
    footprint: Any = field(default=None, compare=False, hash=False, repr=False)

    @property
    def perimeter(self) -> float:
        if self.footprint is not None:
            return float(self.footprint.length)
        return 2 * ((self.x1 - self.x0) + (self.y1 - self.y0))

    @property
    def plan_area(self) -> float:
        if self.footprint is not None:
            return float(self.footprint.area)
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
    kind: str             # column_below・lowest・candidate・on_upper・on_upper_slab・beam_lowest・slab_lowest・far・
                          # nothing・other
    state: str            # not_lowest・same・extend・mixed・above・short・floor・candidate・beam_below・far_foundation・none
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


def _shape(m: PlacementMember):
    """平面の形（輪郭があれば輪郭、無ければ箱）"""
    return m.footprint if m.footprint is not None else _rect(m.x0, m.y0, m.x1, m.y1)


def _plan_touch(a: PlacementMember, b: PlacementMember) -> bool:
    """平面で接するか重なる（すき間 REACH まで）。どちらも軸に平行な箱なら箱で、斜めの部材が入れば輪郭で見る"""
    if min(a.x1, b.x1) - max(a.x0, b.x0) < -REACH or min(a.y1, b.y1) - max(a.y0, b.y0) < -REACH:
        return False
    if a.footprint is None and b.footprint is None:
        return True
    return _shape(a).distance(_shape(b)) <= REACH


def _plan_overlap(a: PlacementMember, b: PlacementMember) -> bool:
    """平面で重なる（面積がある）。どちらも軸に平行な箱なら箱で、斜めの部材が入れば輪郭で見る"""
    if _overlap(a.x0, a.x1, b.x0, b.x1) <= 0 or _overlap(a.y0, a.y1, b.y0, b.y1) <= 0:
        return False
    if a.footprint is None and b.footprint is None:
        return True
    return _shape(a).intersection(_shape(b)).area > 1e-9


def _levels(values: Iterable[float]) -> list[float]:
    """天端をまとめる（接する幅 REACH の中は同じ天端・代表は高い方）。低い順に返す。

    読取の誤差で 0.5〜2mm だけ違う天端（描き方の知識 16）を「2 通り」にしない（答えても数量が変わらない問いを
    出さない・2026-11-14 壁打ち）
    """
    representatives: list[float] = []
    for value in sorted(values, reverse=True):
        if representatives and representatives[-1] - value <= REACH:
            continue
        representatives.append(value)
    return sorted(representatives)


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


def _far_question(c: PlacementMember, far: list, between) -> dict:
    """下に離れた基礎（間に柱のある階が挟まるので延ばさない基礎）の問い。延ばす長さ・挟まる階の名前・量を添える"""
    nearest = max(far, key=lambda m: m.z1)
    top = nearest.z1
    length = c.z0 - top
    height = c.z1 - c.z0
    return {"kind": "far_foundation", "side": "shortfall",
            "text": "下に離れた基礎があります（間に柱のある階が挟まるので延ばしていません）",
            "foundations": sorted({m.name for m in far}), "top": round(top, 4),
            "floors": [name for _e, name in between(nearest)], "length_m": round(length, 3),
            # 柱の高さ（ほぼ階高）。延ばす長さがこれを超える答えには推奨を付けない（見張り・壁打ち 2026-11-14）
            "story_m": round(height, 3) if height > REACH else None,
            **_amount(c, length)}


def _decide_one(column, columns, others, setting, choice, lowest_floors, column_floors) -> ColumnDecision:
    c = column
    chosen = _chosen(choice)
    option = (CHOICE_FLOOR if CHOICE_FLOOR in chosen else CHOICE_SHORTEN if CHOICE_SHORTEN in chosen
              else CHOICE_LOWEST if CHOICE_LOWEST in chosen else CHOICE_HIGHEST)
    if setting == LOWEST_COLUMN_FLOOR:
        option = CHOICE_FLOOR

    def done(kind, state, reason, bottom=None, question=None, foundation=None):
        return ColumnDecision(c.id, kind, state, c.z0, c.z0 if bottom is None else bottom, reason, question, foundation)

    # 1. 下の柱: 平面が重なり、この柱の下端より下から始まる柱があれば各階柱（上端は問わない。下の階の柱を梁の天端まで
    #    立てた読みで上下の柱が重なっても延ばさない。高さ 0 の柱が同じ高さで重なっても各階柱にしない・2026-11-14 レビュー）
    if any(o.id != c.id and o.z0 < c.z0 - REACH and _plan_overlap(c, o) for o in columns):
        return done("column_below", "not_lowest", "下に柱がある（各階柱）")

    def between(m):
        """基礎の天端と柱の下端の間に挟まる、柱のある階（高さの低い順の (高さ, 名前)）"""
        return sorted((e, name) for e, name in column_floors if m.z1 + REACH < e < c.z0 - REACH)

    # 間に柱のある階が挟まる基礎は、この柱の基礎にしない（上の階の柱を何階分も下の基礎へ延ばさない）。ただし黙らない:
    # 延ばさなかった柱は「下に離れた基礎」として延ばした時の量つきで聞き、答え（far_foundation）があれば延ばす
    allow_far = CHOICE_FAR in chosen
    fgb_all = [m for m in others if m.type == "FGB" and not m.is_upstand and _plan_touch(c, m)]
    # 独立基礎は柱の下にある物だけ（上面が柱の下端と同じか下）。設備基礎は柱の下の基礎ではない（2026-11-22・上の階の
    # 設備基礎が下の階の柱の平面に重なって、基礎柱が消えた）
    ftg_all = [m for m in others if m.type == "FND" and not m.is_equipment and m.z1 <= c.z0 + REACH
               and _plan_touch(c, m)]
    base_all = [m for m in others if m.type in _BASE_SLAB_TYPES and m.bottom_face_policy == BASE_SLAB_POLICY
                and _plan_overlap(c, m)]
    fgb = [m for m in fgb_all if allow_far or not between(m)]
    ftg = [m for m in ftg_all if allow_far or not between(m)]
    base = [m for m in base_all if allow_far or not between(m)]
    far = [m for m in fgb_all + ftg_all + base_all if between(m) and m.z1 <= c.z0 + REACH]
    found = fgb + ftg + base
    if found and option == CHOICE_FLOOR:
        return done("lowest", "floor", "階の床から（案件の設定か柱の答え）")
    if found:
        for group, source in ((fgb, "基礎梁上面"), (ftg, "独立基礎の上面"), (base, "答えた底盤の天端")):
            # 天端は接する幅の中をまとめてから数える（読取の誤差の 0.5〜2mm を 2 通りにしない）
            tops = _levels(round(m.z1, 6) for m in group if m.z1 <= c.z0 + REACH)
            if not tops:
                continue
            target = tops[0] if option == CHOICE_LOWEST else tops[-1]
            foundation = None
            if (group is fgb and setting == LOWEST_COLUMN_STANDARD and option in (CHOICE_HIGHEST, CHOICE_LOWEST)
                    and CHOICE_NO_FOUNDATION_COLUMN not in chosen):
                foundation = _foundation_column(c, min(target, c.z0), fgb, ftg, base)
            if target >= c.z0 - REACH:
                return done("lowest", "same", f"もう基礎の上に立つ（{source}が下端と同じ）", foundation=foundation)
            # 聞くのは、選べる天端（柱の下端と同じか下）が 2 通り以上の時だけ。量は既定（一番高い天端）で延ばした分と、
            # 答えで立体の下端がどれだけ動くか（答えると何㎡ 変わるかを画面に出す・2026-11-14 壁打ち）。基準どおりの設定で
            # 基礎柱が基礎梁の下端まで下がる柱は、どちらの天端でも立体の下端が同じで、合計は変わらない（分け方だけ変わる）
            question = None
            if len(tops) > 1:
                def solid_bottom_for(top):
                    if group is fgb and setting == LOWEST_COLUMN_STANDARD and CHOICE_NO_FOUNDATION_COLUMN not in chosen:
                        column_below_top = _foundation_column(c, min(top, c.z0), fgb, ftg, base)
                        if column_below_top is not None:
                            return column_below_top.bottom
                    return top
                deeper = solid_bottom_for(tops[-1]) - solid_bottom_for(tops[0])
                question = {"kind": "mixed_tops", "tops": tops,
                            "text": f"柱のまわりの{source}が {len(tops)} 通りあります（既定は一番高い天端）",
                            **_amount(c, c.z0 - tops[-1]),
                            "lowest_extra_m2": round(deeper * c.perimeter + 1e-9, 2),
                            "lowest_extra_m3": round(deeper * c.plan_area + 1e-9, 3),
                            "floor_less_m2": round((c.z0 - solid_bottom_for(tops[-1])) * c.perimeter + 1e-9, 2)}
            reason = f"{source}から（基準 第4編第1章第2節(2)）"
            if allow_far and any(between(m) for m in group):
                reason += "・間の階を越えて下の基礎まで延ばす（柱の答え）"
            return done("lowest", "mixed" if question else "extend", reason,
                        bottom=target, question=question, foundation=foundation)
        if option == CHOICE_SHORTEN:
            target = max(m.z1 for m in (fgb or found))
            return done("lowest", "short", "基礎梁上面まで短くした（柱の答え）", bottom=target)
        # 「短くする」と答えた時に柱から外れる分（問いの選択肢に効き目を出す・2026-11-14 壁打ち）。指紋に入る "top" の
        # 名前は使わない（問いの鍵と指紋は今のまま）
        shorten_to = max(m.z1 for m in (fgb or found))
        shorten = _amount(c, max(0.0, min(shorten_to, c.z1) - c.z0))
        return done("lowest", "above", "基礎の天端がどれも柱の下端より上（短くしない）",
                    question={"kind": "foundation_above", "text": "基礎の天端が柱の下端より上にあります（短くしていません）",
                              "shorten_to": round(shorten_to, 4), "shorten_m2": shorten["area_m2"],
                              "shorten_m3": shorten["volume_m3"]})
    if option == CHOICE_FLOOR:
        return done("other", "floor", "階の床から（案件の設定か柱の答え）")
    candidates = [m for m in others if m.type in _BASE_SLAB_TYPES and m.bottom_face_policy is None and m.is_base_candidate
                  and _plan_overlap(c, m) and m.z1 <= c.z0 + REACH and not between(m)]
    if candidates:
        top = max(m.z1 for m in candidates)
        gap = c.z0 - top
        amount = _amount(c, gap) if gap > REACH else {"area_m2": 0.0, "volume_m3": 0.0, "note": "柱の量は変わらない"}
        return done("candidate", "candidate", "未回答の底盤の候補の上（延ばさない）",
                    question={"kind": "base_candidate", "side": "shortfall", "slabs": sorted({m.name for m in candidates}),
                              "text": "底盤と答えると延びます（今は少なく数えている恐れ）", **amount})
    lowest_floor = c.floor_name in lowest_floors
    far_question = _far_question(c, far, between) if far else None
    # 4・5. 足元の部材（数でなく階で決める・2026-11-14 壁打ち）: 天端が柱の下端と同じか下で、柱のある下の階の高さより上
    #    （同じ階の中）の梁・床板・土間。上の階の梁と床板は平面が重なる物、一番低い階の梁は接する物（基礎梁と同じ）。
    #    天端が FL−10 のように柱の下端から少し離れていても、同じ階の中なら足元とみなす（接する幅 2.25mm の数で決めると、
    #    受け梁の上の柱まで聞いてしまう）。下の階の高さの梁（1 階分下の梁）は足元にしない（受け梁と取り違えて黙らない）
    story_floor = max((e for e, _name in column_floors if e < c.z0 - REACH), default=None)

    def in_story(m):
        return m.z1 <= c.z0 + REACH and (story_floor is None or m.z1 > story_floor + REACH)

    feet_beams = [m for m in others if m.type in _UPPER_BEAMS and in_story(m)
                  and (_plan_touch(c, m) if lowest_floor else _plan_overlap(c, m))]
    feet_slabs = [m for m in others if m.type in _STAND_SLABS and in_story(m) and _plan_overlap(c, m)]
    if not lowest_floor:
        if feet_beams:
            # 受け梁の上の柱（塔屋・セットバック）は最下階でない。聞かない（梁の上に床板があっても受け梁がある）
            return done("on_upper", "not_lowest", "上の階の梁の上に立つ（受け梁・最下階でない）")
        if feet_slabs and not far_question:
            # 床板だけの上に立つ上の階の柱は、下の柱の読み落としか、間の階で外した基礎の恐れ。黙って通さない（壁打ち）。
            # 下に離れた基礎があれば、下の「離れた基礎」の問いで聞く
            return done("on_upper_slab", "none", "上の階で床板だけの上に立つ（延ばさない）",
                        question={"kind": "peers", "text": "上の階で床板だけの上に立ち、下に柱・梁・基礎がありません"
                                                           "（下の階の柱の読み落とし・基礎の入力漏れの恐れ）"})
    elif feet_beams:
        # 一番低い階で、梁の上に立つか梁が下に離れてある（1 つの決め方・量は離れ × 周長。離れが接する幅の中なら 0）
        top = max(m.z1 for m in feet_beams)
        gap = c.z0 - top
        beams = sorted({m.name for m in feet_beams})
        if gap > REACH:
            return done("beam_lowest", "beam_below", "一番低い階で梁が下に離れてある（延ばさない）",
                        question={"kind": "beam_below", "side": "shortfall", "beams": beams,
                                  "text": "この柱の下の梁は基礎梁ですか（基礎梁と答えると延びる）", **_amount(c, gap)})
        return done("beam_lowest", "beam_below", "一番低い階で梁の上に立つ（延ばさない）",
                    question={"kind": "beam_below", "beams": beams, "text": "この柱の下の梁は基礎梁ですか",
                              "area_m2": 0.0, "volume_m3": 0.0, "note": "柱の量は変わらない"})
    elif feet_slabs:
        return done("slab_lowest", "none", "一番低い階で床板・土間だけの上に立つ（延ばさない）",
                    question={"kind": "peers", "text": "下は床板・土間だけで、基礎梁・基礎が接していません"})
    if far_question:
        return done("far", "far_foundation", "下に離れた基礎がある（間に柱のある階が挟まるので延ばさない）",
                    question=far_question)
    return done("nothing", "none", "下に何も接しない（今のまま）",
                question={"kind": "peers", "text": "基礎梁・基礎・梁・床板のどれも接していません"})


def _decide_pedestal(c: PlacementMember, others: list, setting: str) -> ColumnDecision:
    """鉄骨の柱の下の RC の台（ER-DRW-39）。上に RC の柱が無いので、最下階の柱の分は無く、台の全部が基礎柱。

    台の上端は取込で決めた天端（取り付く基礎梁の一番高い天端）。下端は基礎柱と同じ決め（独立基礎があればその上面・
    無ければ接する基礎梁の一番低い下端・_foundation_column）。基礎梁が接しない台と、基礎柱を数えない設定では基礎柱を作らず、
    台そのものの高さのまま（下端を動かさない）。"""
    def done(state, reason, foundation=None):
        return ColumnDecision(c.id, "pedestal", state, c.z0, c.z0, reason, None, foundation)

    fgb = [m for m in others if m.type == "FGB" and not m.is_upstand and _plan_touch(c, m)]
    if not fgb:
        return done("none", "鉄骨の柱の下の台（取り付く基礎梁が無い・台の高さのまま）")
    if setting != LOWEST_COLUMN_STANDARD:
        return done("same", "鉄骨の柱の下の台（基礎柱を数えない設定・台の高さのまま）")
    ftg = [m for m in others if m.type == "FND" and not m.is_equipment and m.z1 <= c.z1 + REACH and _plan_touch(c, m)]
    base = [m for m in others if m.type in _BASE_SLAB_TYPES and m.bottom_face_policy == BASE_SLAB_POLICY
            and _plan_overlap(c, m)]
    foundation = _foundation_column(c, c.z1, fgb, ftg, base)
    if foundation is None:
        return done("same", "鉄骨の柱の下の台（基礎柱の区間が無い・台の高さのまま）")
    # 最下階の柱の分は 0（下端＝台の上端）。立体の下端は基礎柱の下端（solid_bottom）
    return ColumnDecision(c.id, "pedestal", "same", c.z0, c.z1,
                          "鉄骨の柱の下の RC の台（全部を基礎柱・ER-DRW-39）", foundation.question, foundation)


def decide_columns(members: Iterable[PlacementMember], setting: str | None = None,
                   choices: Mapping[str, str | Iterable[str]] | None = None) -> dict[str, ColumnDecision]:
    """案件の部材から、柱ごとの決めを返す（柱でない部材は返さない）。

    setting: 案件の設定（resolve_lowest_column_setting の値）。choices: 柱の id → 柱ごとの答え（1 つか組み合わせ）。
    """
    members = list(members)
    setting = setting if setting in LOWEST_COLUMN_CHOICES else LOWEST_COLUMN_STANDARD
    choices = choices or {}
    pedestals = [m for m in members if m.type == "COL" and m.is_pedestal]
    columns = [m for m in members if m.type == "COL" and not m.is_pedestal]
    others = [m for m in members if m.type != "COL"]
    # 台は柱の階の数え（一番低い階・柱のある階）に入れない（基礎の階に柱があると、基礎梁が「間に柱のある階」の向こうに
    # なり、1 階の柱が延びなくなる）。台の決めは台だけで決まる（_decide_pedestal）
    pedestal_decisions = {p.id: _decide_pedestal(p, others, setting) for p in pedestals}
    if not columns:
        return pedestal_decisions
    low = min(c.floor_elevation for c in columns)
    lowest_floors = {c.floor_name for c in columns if c.floor_elevation == low}
    column_floors = {(c.floor_elevation, c.floor_name) for c in columns}
    decisions = {c.id: _decide_one(c, columns, others, setting, choices.get(c.id), lowest_floors, column_floors)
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
    decisions.update(pedestal_decisions)
    return decisions


def _covered_volume(column: PlacementMember, z0: float, z1: float, members: Iterable[PlacementMember]) -> float:
    """柱の平面 × [z0, z1] のうち、members が覆う体積（重なりは 1 回だけ・斜めの部材は輪郭で）"""
    members = [m for m in members if m.z1 > z0 and m.z0 < z1 and _plan_overlap(column, m)]
    cuts = sorted({z0, z1} | {m.z0 for m in members if z0 < m.z0 < z1} | {m.z1 for m in members if z0 < m.z1 < z1})
    own = _shape(column)
    total = 0.0
    for low, high in zip(cuts, cuts[1:]):
        pieces = [own.intersection(_shape(m)) for m in members if m.z0 <= low + 1e-9 and m.z1 >= high - 1e-9]
        if pieces:
            total += unary_union(pieces).area * (high - low)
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
