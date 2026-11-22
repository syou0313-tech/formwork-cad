"""最下階の柱（基礎梁上面から）の独立の手計算と、合成の試験の期待値（製品のコードを使わない・2026-11-14）。

15:10 の版（lowest_column_handcalc-1510.py）からの変え: 壁打ちの 15:2x の指示（2 が 3 より先・一番下の階の柱が梁の上に
立つ時は聞く・答えた底盤を独立基礎と同じに扱う・未回答の底盤の候補）と、退避の部材に当てて分かった直し（もう基礎の上に立つ柱は
聞かない・JWW 積算検証の基礎柱 95 本）。

基準（公共建築数量積算基準 令和 5 年改定 第 4 編第 1 章第 2 節・原文は mlit-std.txt 577〜596 行）:
- （1）基礎: 1）独立基礎 2）布基礎 3）基礎梁 4）底盤（基礎スラブ）「底盤とは、独立基礎、布基礎、基礎梁等に囲まれた内法部分」。
- （2）柱「基礎上面から屋上階床板上面までの部分を、下部から基礎柱、各階柱及び最上階柱に区分する。基礎柱は、独立基礎上面から
  基礎梁上面までとし、各階柱は各階床板上面間の柱とする。各階柱のうち最下階の柱は、基礎梁上面から直上階床板上面までとする。」
- 第 2 章第 2 節 2（1）4）① 底盤のコンクリート「…ただし、柱との取合部分の底盤の欠除はないものとする」。
- 第 2 章第 2 節 1（2）2）型枠の接続部「梁と床板、基礎梁等と底盤、同一幅の柱と梁等及び壁式構造における壁と床板の接続部は…
  「さきの部分」の接続部の型枠を差し引く。これ以外の接続部の面積が１．０㎡以下の箇所の型枠の欠除はないものとする」。
前提（手計算の決まり）:
- 部材は軸に平行な箱（m）。柱は側面の 4 面だけを数える（上面・下面は型枠でない）。1FL＝0.000。
- 基礎の部材: 基礎梁（見張りで作った増打ちを除く）・独立基礎（製品の FND・ここでは FTG）・底盤と答えた床板（policy="base"）。
  基礎梁と独立基礎は平面が接する（2.25mm の中）物、底盤は平面が重なる物。
- 置かれ方（上から順に当てる。数は接する幅 2.25mm だけ）:
  1. 平面の下に重なる柱がある → 最下階でない（今のまま・聞かない）。
  2. 基礎の部材がある → 最下階。ただし基礎の天端と柱の下端の間に、ほかの柱のある階（階の高さ）が挟まる基礎は、この柱の基礎と
     しない（上の階の柱・3 の候補も同じ）。
     組の順は 基礎梁 → 独立基礎 → 答えた底盤（壁打ち 15:5x。独立基礎と土間の現場で土間を「底盤」と答えても、柱は独立基礎の
     上面から）。前の組に、柱の下端と同じか下の天端があれば、後の組は見ない。
     a. その組の天端（既定は一番高い所）が柱の下端と同じ（2.25mm の中）→ もう基礎の上に立つ。今のまま・聞かない。
     b. 柱の下端より下 → その天端まで延ばす（選べる形: 一番低い天端）。その組の天端が 2 通り以上なら聞く。
     c. どの組の天端も柱の下端より上 → 短くしない・聞く（選べる形: 短くする）。
  3. 基礎の部材が無く、未回答の底盤の候補が平面に重なって柱の下にある → 延ばさずに聞く。量は底盤と答えると延びる量
     （柱の下端 − 候補の天端）× 周長。0 なら「柱の量は変わらない」。少なく数えている恐れ（不足の側）。
  4. 大梁・小梁・床板・土間の天端が柱の下端と同じで平面が重なる（その上に立つ）:
     - 柱のある階のうち一番低い階でない → 最下階でない（塔屋・セットバック）・聞かない。
     - 一番低い階 → 延ばさずに聞く。梁なら「この柱の下の梁は基礎梁ですか」（柱の量は変わらない）。床板・土間だけなら 6 と同じ量。
  5. 一番低い階で、大梁・小梁が平面に接して柱の下端より下に離れてある → 延ばさずに聞く「この柱の下の梁は基礎梁ですか」。
     量は基礎梁と答えると延びる量（柱の下端 − 梁の一番高い天端）× 周長。
  6. どれにも当たらない → 今のまま・聞く。量は「同じ階（階の名前）のほかの最下階の柱の延ばした高さの幅 × その柱の周長」。
     同じ階に延ばした柱が無ければ量の分からない疑い。
- 案件の設定「階の床」は、延ばさず聞かない（今の数え方）。
- 接して引く面: 柱の側面に接する部材（面に端が接する物・面をまたいで外へ出る物）の重なりを 1 か所として、1.0㎡ を超えるか、
  同一幅の梁（梁の幅＝その面の柱の幅・2.25mm の中）なら引く。柱と床板・土間・底盤は 1.0㎡ を超える時だけ引く。
- 体積: 柱の箱の体積から、先の部分（独立基礎・基礎梁）と重なる体積を引く。床板・底盤は柱の分を引かない（柱が先・底盤は
  「柱との取合部分の欠除はない」）ので柱の体積は減らない。丸めは部材ごとに面積 0.01㎡・体積 0.001m³。
- 基礎梁と柱の先後は案件の設定 foundation_beam_column の既定 column_through（柱が先）で、同一幅なら柱の面を引く。
"""
from __future__ import annotations

from dataclasses import dataclass, field

REACH = 0.00225
BEAMS = ("FGB", "GIR", "BEM")
UPPER_BEAMS = ("GIR", "BEM")
STAND_SLABS = ("SLB", "SLA", "DOM")


@dataclass
class Box:
    kind: str
    name: str
    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    z1: float
    extra: dict = field(default_factory=dict)


def _overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def _plan_touch(a, b):
    return min(a.x1, b.x1) - max(a.x0, b.x0) >= -REACH and min(a.y1, b.y1) - max(a.y0, b.y0) >= -REACH


def _plan_overlap(a, b):
    return _overlap(a.x0, a.x1, b.x0, b.x1) > 0 and _overlap(a.y0, a.y1, b.y0, b.y1) > 0


def is_base(m):
    return m.kind in ("SLB", "SLA") and m.extra.get("policy") == "base"


def is_candidate(m):
    return m.kind in ("SLB", "SLA") and m.extra.get("policy") is None and bool(m.extra.get("candidate"))


def perimeter(c):
    return 2 * ((c.x1 - c.x0) + (c.y1 - c.y0))


def plan_area(c):
    return (c.x1 - c.x0) * (c.y1 - c.y0)


def lowest_column_floors(columns):
    """柱のある階のうち一番低い階（階の高さ）の名前"""
    low = min(c.extra.get("floor_elev", 0.0) for c in columns)
    return {c.extra.get("floor") for c in columns if c.extra.get("floor_elev", 0.0) == low}


def _amount(c, height):
    return dict(area=round(height * perimeter(c) + 1e-9, 2), volume=round(height * plan_area(c) + 1e-9, 3))


def _kiso(c, top, fgb, ftg, base):
    """基礎柱の区間（基礎梁上面 top から下）の下端 → dict(bottom, state, why, ask) か None（壁打ち 16:0x の決め）。

    a. 平面に重なる独立基礎があれば、その上面まで（基準「基礎柱は、独立基礎上面から基礎梁上面まで」）。上面が基礎梁上面と同じか
       上なら基礎柱なし。
    b. 独立基礎が無ければ、柱に接する基礎梁の一番低い下端まで（柱と基礎梁の取り合いの部分は必ずコンクリート）。
       - 答えた底盤が柱の平面に重なる（べた基礎）なら聞かない。底盤は柱の所の厚みを持ったまま（基準 4)①「柱との取合部分の
         底盤の欠除はない」・床板と柱の重なりと同じく、柱と底盤の両方に入る）。
       - 基礎が何も無ければ聞く（基礎〈独立基礎・杭の頭の基礎〉が入力に無い・量は基礎の高さで変わる）。
    （答えた底盤だけで基礎梁の無い柱は、place の底盤の組で決まり、基礎柱なし＝壁打ちの c）
    """
    feet = [m.z1 for m in ftg if _plan_overlap(c, m)]
    if feet:
        below = [t for t in feet if t < top - REACH]
        if not below:
            return None
        return dict(bottom=max(below), state="footing", why="独立基礎の上面から基礎梁上面まで（基準の基礎柱）", ask=None)
    low = min(m.z0 for m in fgb)
    if low >= top - REACH:
        return None
    if any(m.z1 <= top + REACH for m in base):
        return dict(bottom=low, state="mat", why="べた基礎（答えた底盤）・接する基礎梁の一番低い下端まで", ask=None)
    return dict(bottom=low, state="no_foundation", why="基礎が入力に無い（接する基礎梁の一番低い下端まで）",
                ask=dict(kind="no_foundation", text="基礎（独立基礎・杭の頭の基礎）が入力にありません。基礎があれば、"
                         "基礎柱の下端は基礎の上面になります（量は基礎の高さで変わる）"))


def _levels(values):
    """天端をまとめる（2.25mm の中は同じ天端・代表は高い方）。低い順"""
    out = []
    for v in sorted(values, reverse=True):
        if out and out[-1] - v <= REACH:
            continue
        out.append(v)
    return sorted(out)


def place(c, columns, members, option="highest", lowest_floors=None, setting="standard"):
    """柱 1 本の置かれ方 → dict(kind, bottom, state, why, ask, kiso)。ask は聞く時だけ（量は peers の前の形）。

    setting（案件の設定）: standard＝基準どおり（最下階の柱は基礎梁上面から＋基礎柱）・beam_top＝基礎柱は数えない・floor＝階の床。
    option: highest（既定）・lowest・floor・short・far（間に柱のある階が挟まる基礎まで延ばす答え）。
    2026-11-14 壁打ちの 7 点: 下の柱は上端を問わない／天端は 2.25mm の中をまとめる／間の階で外した基礎は黙らず聞く／
    上の階で床板だけの上に立つ柱は聞く。
    """
    if setting == "floor":
        option = "floor"
    lowest_floors = lowest_floors if lowest_floors is not None else lowest_column_floors(columns)
    # 下の柱: 平面が重なり、この柱の下端より下から始まる柱（上端は問わない・高さ 0 の柱が同じ高さで重なっても各階柱にしない）
    below = [o for o in columns if o is not c and o.z0 < c.z0 - REACH and _plan_overlap(c, o)]
    if below:
        return dict(kind="column_below", bottom=c.z0, state="not_lowest", why="下に柱がある（各階柱）", ask=None)
    # 間に柱のある階が挟まる基礎・候補は、この柱の基礎でない（上の階の柱。岐阜の 4 階の柱 6 本が 14.4m 下の基礎梁に当たった）。
    # ただし黙らない: 延ばさなかった柱は「下に離れた基礎」として聞く。答え far なら延ばす
    column_floors = {(o.extra.get("floor_elev", 0.0), o.extra.get("floor")) for o in columns}

    def between(m):
        return sorted((e, name) for e, name in column_floors if m.z1 + REACH < e < c.z0 - REACH)

    fgb_all = [m for m in members if m.kind == "FGB" and not m.extra.get("upstand") and _plan_touch(c, m)]
    # 独立基礎は柱の下の物（上面が柱の下端＋接する幅より上でない）。設備基礎は柱の基礎でない（2026-11-22・第 75 回）
    ftg_all = [m for m in members if m.kind == "FTG" and not m.extra.get("equipment") and m.z1 <= c.z0 + REACH
               and _plan_touch(c, m)]
    base_all = [m for m in members if is_base(m) and _plan_overlap(c, m)]
    use = (lambda m: True) if option == "far" else (lambda m: not between(m))
    fgb, ftg, base = [m for m in fgb_all if use(m)], [m for m in ftg_all if use(m)], [m for m in base_all if use(m)]
    far = [m for m in fgb_all + ftg_all + base_all if between(m) and m.z1 <= c.z0 + REACH]
    found = fgb + ftg + base
    if found and option == "floor":
        return dict(kind="lowest", bottom=c.z0, state="floor", why="案件の設定「階の床」", ask=None)
    if found:
        # 基礎梁 → 独立基礎 → 答えた底盤 の順（壁打ち 15:5x）。前の組に、柱の下端と同じか下の天端があれば、後の組は見ない。
        # 2a（もう基礎の上に立つ）も同じ順で見る: 答えた底盤の天端が下端と同じでも、下に独立基礎が接していれば独立基礎まで延ばす。
        for group, source in ((fgb, "基礎梁上面"), (ftg, "独立基礎の上面"), (base, "答えた底盤の天端")):
            tops = _levels({round(m.z1, 6) for m in group if m.z1 <= c.z0 + REACH})
            if not tops:
                continue
            target = tops[0] if option == "lowest" else tops[-1]
            kiso = None
            if group is fgb and setting == "standard" and option in ("highest", "lowest", "far"):
                kiso = _kiso(c, min(target, c.z0), fgb, ftg, base)
            if target >= c.z0 - REACH:
                return dict(kind="lowest", bottom=c.z0, state="same", why=f"もう基礎の上に立つ（{source}が下端と同じ）",
                            ask=None, kiso=kiso)
            # 聞くのは選べる天端（柱の下端と同じか下）が 2 通り以上の時だけ（下端より上の天端は選べない・2026-11-14 レビュー）
            mixed = len(tops) > 1
            return dict(kind="lowest", bottom=target, state="mixed" if mixed else "extend", why=source,
                        ask=dict(kind="mixed_tops", tops=tops) if mixed else None, kiso=kiso)
        if option == "short":
            target = max(m.z1 for m in fgb) if fgb else max(m.z1 for m in found)
            return dict(kind="lowest", bottom=target, state="short", why="選んだ形（基礎梁上面まで短くする）", ask=None)
        return dict(kind="lowest", bottom=c.z0, state="above", why="基礎の天端がどれも柱の下端より上（短くしない）",
                    ask=dict(kind="foundation_above"))
    if option == "floor":
        return dict(kind="other", bottom=c.z0, state="floor", why="案件の設定「階の床」", ask=None)
    cand = [m for m in members if is_candidate(m) and _plan_overlap(c, m) and m.z1 <= c.z0 + REACH and not between(m)]
    if cand:
        top = max(m.z1 for m in cand)
        gap = c.z0 - top
        amount = _amount(c, gap) if gap > REACH else dict(area=0.0, volume=0.0, note="柱の量は変わらない")
        return dict(kind="candidate", bottom=c.z0, state="candidate", why="未回答の底盤の候補の上（延ばさない）",
                    ask=dict(kind="base_candidate", side="shortfall", slab=[m.name for m in cand],
                             text="底盤と答えると延びる（今は少なく数えている恐れ）", **amount))

    def far_ask():
        nearest = max(far, key=lambda m: m.z1)
        return dict(kind="far_foundation", floors=[n for _e, n in between(nearest)], top=round(nearest.z1, 4),
                    length=round(c.z0 - nearest.z1, 3), **_amount(c, c.z0 - nearest.z1))

    lowest_floor = c.extra.get("floor") in lowest_floors
    # 足元の部材（数でなく階で決める・2026-11-14 壁打ち）: 天端が柱の下端と同じか下で、柱のある下の階の高さより上（同じ階の
    # 中）の梁・床板・土間。上の階は平面が重なる梁と床板、一番低い階の梁は接する物。FL−10 の受け梁・床板も足元。
    # 下の階の高さの梁（1 階分下）は足元にしない
    story_floor = max((e for e, _n in column_floors if e < c.z0 - REACH), default=None)

    def in_story(m):
        return m.z1 <= c.z0 + REACH and (story_floor is None or m.z1 > story_floor + REACH)

    feet_beams = [m for m in members if m.kind in UPPER_BEAMS and in_story(m)
                  and (_plan_touch(c, m) if lowest_floor else _plan_overlap(c, m))]
    feet_slabs = [m for m in members if m.kind in STAND_SLABS and in_story(m) and _plan_overlap(c, m)]
    if not lowest_floor:
        if feet_beams:
            return dict(kind="on_upper", bottom=c.z0, state="not_lowest",
                        why="上の階の梁の上に立つ（受け梁・最下階でない・聞かない）", ask=None)
        if feet_slabs and not far:
            return dict(kind="on_upper_slab", bottom=c.z0, state="none", why="上の階で床板だけの上に立つ（延ばさない・聞く）",
                        ask=dict(kind="peers", text="上の階で床板だけの上に立ち、下に柱・梁・基礎がありません"))
    elif feet_beams:
        top = max(m.z1 for m in feet_beams)
        gap = c.z0 - top
        if gap > REACH:
            return dict(kind="beam_lowest", bottom=c.z0, state="beam_below", why="一番低い階で梁が下に離れてある（延ばさない）",
                        ask=dict(kind="beam_below", beam=[m.name for m in feet_beams], side="shortfall",
                                 text="この柱の下の梁は基礎梁ですか（基礎梁と答えると延びる）", **_amount(c, gap)))
        return dict(kind="beam_lowest", bottom=c.z0, state="beam_below", why="一番低い階で梁の上に立つ（延ばさない）",
                    ask=dict(kind="beam_below", beam=[m.name for m in feet_beams], text="この柱の下の梁は基礎梁ですか",
                             area=0.0, volume=0.0, note="柱の量は変わらない"))
    elif feet_slabs:
        return dict(kind="slab_lowest", bottom=c.z0, state="none", why="一番低い階で床板・土間だけの上に立つ（延ばさない）",
                    ask=dict(kind="peers", text="下は床板・土間だけで、基礎梁・基礎が接していません"))
    if far:
        return dict(kind="far", bottom=c.z0, state="far_foundation", why="下に離れた基礎（延ばさない・聞く）", ask=far_ask())
    return dict(kind="nothing", bottom=c.z0, state="none", why="下に何も接しない（今のまま・聞く）",
                ask=dict(kind="peers", text="基礎梁・基礎・梁・床板のどれも接していません"))


def column_quantities(column, z0, members, column_through=True):
    """下端 z0 の柱の側面の型枠（引いた接続の内訳つき）と体積。体積は先の部分（独立基礎。beam_through なら基礎梁も）を引く"""
    faces = (("-x", "x", column.x0, (column.y0, column.y1)), ("+x", "x", column.x1, (column.y0, column.y1)),
             ("-y", "y", column.y0, (column.x0, column.x1)), ("+y", "y", column.y1, (column.x0, column.x1)))
    area, deducted, notes = 0.0, 0.0, []
    for name, axis, at, (a0, a1) in faces:
        width = a1 - a0
        area += width * (column.z1 - z0)
        for m in members:
            if m is column or m.kind == "COL":
                continue
            if axis == "x":
                lo, hi = m.x0, m.x1
                along = _overlap(a0, a1, m.y0, m.y1)
                member_width = m.y1 - m.y0
            else:
                lo, hi = m.y0, m.y1
                along = _overlap(a0, a1, m.x0, m.x1)
                member_width = m.x1 - m.x0
            near = hi if name.startswith("-") else lo
            crosses = lo < at - REACH and hi > at + REACH    # 面をまたいで外へ出る（芯まで入った床板など）
            if abs(near - at) > REACH and not crosses:
                continue
            contact = along * _overlap(z0, column.z1, m.z0, m.z1)
            if contact <= 0:
                continue
            same_width = m.kind in BEAMS and abs(member_width - width) <= REACH
            if contact > 1.0 or same_width:
                deducted += contact
                notes.append(f"{name} {m.name} {contact:.3f}㎡ 引く（{'同一幅' if same_width else '1.0㎡ 超'}）")
            else:
                notes.append(f"{name} {m.name} {contact:.3f}㎡ 引かない（1.0㎡ 以下）")
    volume = (column.x1 - column.x0) * (column.y1 - column.y0) * (column.z1 - z0)
    first = ("FTG",) if column_through else ("FTG", "FGB")
    volume -= _union_volume(column, z0, [m for m in members if m.kind in first])
    return round(area - deducted + 1e-9, 2), round(volume + 1e-9, 3), notes


def _union_area(rects):
    xs = sorted({r[0] for r in rects} | {r[2] for r in rects})
    total = 0.0
    for left, right in zip(xs, xs[1:]):
        spans = sorted((r[1], r[3]) for r in rects if r[0] <= left and r[2] >= right)
        covered, end = 0.0, None
        for low, high in spans:
            if end is None or low > end:
                covered, end = covered + high - low, high
            elif high > end:
                covered, end = covered + high - end, high
        total += covered * (right - left)
    return total


def _union_volume(column, z0, members):
    """柱の箱（下端 z0）の中で、members の箱が覆う体積（重なりは 1 回だけ）"""
    cuts = sorted({z0, column.z1} | {m.z0 for m in members if z0 < m.z0 < column.z1}
                  | {m.z1 for m in members if z0 < m.z1 < column.z1})
    total = 0.0
    for low, high in zip(cuts, cuts[1:]):
        rects = []
        for m in members:
            if m.z0 <= low + 1e-9 and m.z1 >= high - 1e-9:
                r = (max(column.x0, m.x0), max(column.y0, m.y0), min(column.x1, m.x1), min(column.y1, m.y1))
                if r[2] > r[0] and r[3] > r[1]:
                    rects.append(r)
        total += _union_area(rects) * (high - low)
    return total


def fgb_quantities(m, column, z0):
    """軸に平行な基礎梁 1 本の型枠（長い側面 2 つ＋接続していない小口・底面は数えない）と体積。

    柱の箱（下端 z0）が基礎梁の高さに入っていれば、柱が先（column_through）で基礎梁を切る:
    - 柱の平面の中（柱の面と同じ平面を含む）にある長い側面は、柱の範囲の分が無くなる。
    - 柱の面で切られた小口・柱に接する小口は数えない（接続していない端だけ数える・仕様 2.2）。
    - 柱の面が基礎梁の中を通る所（片寄った基礎梁の切り欠きの壁）は柱との接続で、1.0㎡ を超えれば数えない。
    柱が基礎梁の高さに無い時（z0 が基礎梁の天端以上）は、今の製品の形（柱の無い所の基礎梁）。
    """
    along_x = (m.x1 - m.x0) >= (m.y1 - m.y0)
    a0, a1 = (m.x0, m.x1) if along_x else (m.y0, m.y1)            # 長さの向き
    b0, b1 = (m.y0, m.y1) if along_x else (m.x0, m.x1)            # 幅の向き
    c_a0, c_a1 = (column.x0, column.x1) if along_x else (column.y0, column.y1)
    c_b0, c_b1 = (column.y0, column.y1) if along_x else (column.x0, column.x1)
    zc0, zc1 = max(m.z0, z0), min(m.z1, column.z1)               # 柱の箱と重なる高さ
    h = m.z1 - m.z0
    hz = max(0.0, zc1 - zc0)
    inside_a = _overlap(a0, a1, c_a0, c_a1)                        # 柱の範囲に入る長さ
    area = 0.0
    for plane in (b0, b1):                                         # 長い側面
        area += (a1 - a0) * h
        if hz and c_b0 - REACH <= plane <= c_b1 + REACH:
            area -= inside_a * hz
    for end in (a0, a1):                                           # 小口
        at_column = c_a0 - REACH <= end <= c_a1 + REACH and _overlap(b0, b1, c_b0, c_b1) > 0
        if not (hz and at_column):
            area += (b1 - b0) * h
        else:
            area += (b1 - b0) * (h - hz)                           # 柱の高さに無い部分だけ空いた小口
    for plane in (c_b0, c_b1):                                     # 柱の面が基礎梁の中を通る（切り欠きの壁）
        if hz and b0 + REACH < plane < b1 - REACH:
            wall = inside_a * hz
            if wall <= 1.0:
                area += wall
    overlap = (_overlap(m.x0, m.x1, column.x0, column.x1) * _overlap(m.y0, m.y1, column.y0, column.y1) * hz)
    volume = (m.x1 - m.x0) * (m.y1 - m.y0) * h - overlap
    return round(area + 1e-9, 2), round(volume + 1e-9, 3)


FLOOR_ELEV = {"基礎": -0.4, "1F": 0.0, "2F": 4.0, "3F": 8.0, "PH": 16.0}


def foundation_beams(top, width=0.5, depth=1.5, length=3.0, tops=None, cx=0.0, prefix="FG", half=0.5):
    """柱（2×half 角・芯 cx,0。既定は 1.0×1.0）の 4 面で終わる基礎梁。tops で向きごとの天端を変える"""
    tops = tops or {}
    out = []
    for name, (x0, x1, y0, y1) in {"E": (half, half + length, -width / 2, width / 2),
                                   "W": (-half - length, -half, -width / 2, width / 2),
                                   "N": (-width / 2, width / 2, half, half + length),
                                   "S": (-width / 2, width / 2, -half - length, -half)}.items():
        t = tops.get(name, top)
        out.append(Box("FGB", f"{prefix}-{name}", x0 + cx, x1 + cx, y0, y1, t - depth, t))
    return out


def column(name="C1", x=0.0, y=0.0, size=1.0, z0=0.0, z1=4.0, floor="1F"):
    return Box("COL", name, x - size / 2, x + size / 2, y - size / 2, y + size / 2, z0, z1,
               {"floor": floor, "floor_elev": FLOOR_ELEV[floor]})


def case(title, columns, others, option="highest", targets=None, setting="beam_top", column_through=True, fgb_rows=False):
    """1 つの形の期待値。setting の既定は beam_top（試験 1〜13 は最下階の柱の決まりだけを見る・基礎柱は K の試験）"""
    members = columns + others
    floors = lowest_column_floors(columns)
    placed = {c.name: place(c, columns, others, option, floors, setting) for c in columns}
    # 同じ階の名前ごとの、延ばした高さ（6 と 4 の床板だけの柱の量の幅に使う）
    missing = {}
    for c in columns:
        p = placed[c.name]
        if p["state"] in ("extend", "mixed") and p["bottom"] < c.z0 - REACH:
            missing.setdefault(c.extra.get("floor"), []).append(c.z0 - p["bottom"])
    rows = []
    for c in (targets or columns):
        now_area, now_volume, _ = column_quantities(c, c.z0, members)
        p = placed[c.name]
        ask = p["ask"]
        if ask and ask.get("kind") == "peers":
            heights = missing.get(c.extra.get("floor")) or []
            ask = dict(ask, **(dict(area_low=round(min(heights) * perimeter(c), 2),
                                    area_high=round(max(heights) * perimeter(c), 2),
                                    volume_low=round(min(heights) * plan_area(c), 3),
                                    volume_high=round(max(heights) * plan_area(c), 3))
                               if heights else dict(note="量の分からない疑い（同じ階に延ばした柱が無い）")))
        area, volume, notes = column_quantities(c, p["bottom"], members, column_through)
        kiso = p.get("kiso")
        row = dict(case=title, column=c.name, option=option, setting=setting, kind=p["kind"], now_area=now_area,
                   now_volume=now_volume, bottom=round(p["bottom"], 4), state=p["state"], why=p["why"],
                   lowest_area=round(area - now_area, 2), lowest_volume=round(volume - now_volume, 3),
                   area=area, volume=volume, ask=ask, notes=notes, kiso=None)
        if kiso:
            k_area, k_volume, k_notes = column_quantities(c, kiso["bottom"], members, column_through)
            k_ask = kiso["ask"]
            if k_ask:
                k_ask = dict(k_ask, area=round(k_area - area, 2), volume=round(k_volume - volume, 3))
            row.update(kiso=dict(bottom=round(kiso["bottom"], 4), state=kiso["state"], why=kiso["why"],
                                 area=round(k_area - area, 2), volume=round(k_volume - volume, 3), ask=k_ask),
                       area=k_area, volume=k_volume, notes=k_notes)
        row.update(d_area=round(row["area"] - now_area, 2), d_volume=round(row["volume"] - now_volume, 3))
        if fgb_rows:
            bottom = kiso["bottom"] if kiso else p["bottom"]
            fg = [m for m in others if m.kind == "FGB"]
            before = [fgb_quantities(m, c, c.z0) for m in fg]
            after = [fgb_quantities(m, c, bottom) for m in fg]
            row.update(fgb_before=[round(sum(x[0] for x in before), 2), round(sum(x[1] for x in before), 3)],
                       fgb_after=[round(sum(x[0] for x in after), 2), round(sum(x[1] for x in after), 3)])
        rows.append(row)
    return rows


def all_cases():
    out = []
    out += case("1 四方の基礎梁の天端が同じ（1FL-400）", [column()], foundation_beams(-0.4))
    for option in ("highest", "lowest", "floor"):
        out += case("2a 東だけ下がった基礎梁（東 1FL-650・ほか 1FL-400・梁の幅 0.5）", [column()],
                    foundation_beams(-0.4, tops={"E": -0.65}), option)
    for option in ("highest", "lowest"):
        out += case("2b 2a で梁の幅 1.0（柱と同一幅）", [column()], foundation_beams(-0.4, width=1.0, tops={"E": -0.65}), option)
    out += case("3 基礎梁の天端が 1FL より上（1FL+200）", [column()], foundation_beams(0.2))
    out += case("3' 3 で「基礎梁上面から」を選ぶ（短くする）", [column()], foundation_beams(0.2), "short")
    out += case("4 基礎梁が無く独立基礎だけ（2.0×2.0×0.8・上面 1FL-600）", [column()],
                [Box("FTG", "F1", -1.0, 1.0, -1.0, 1.0, -1.4, -0.6)])
    out += case("5 基礎梁も独立基礎も接しない柱（C2）と、同じ階の C1（基礎梁 1FL-400）", [column("C1"), column("C2", x=10.0)],
                foundation_beams(-0.4))
    roof_slab = Box("SLB", "S-R", 18.0, 22.0, -2.0, 2.0, 15.85, 16.0)
    out += case("6 塔屋の柱（RF の床板の上に立つ・下に柱が無い）",
                [column(), column("CP", x=20.0, size=0.6, z0=16.0, z1=19.0, floor="PH")], foundation_beams(-0.4) + [roof_slab])
    out += case("6b 塔屋の柱の下に何も無い（床板も梁も無い・入力の抜け）",
                [column(), column("CP", x=20.0, size=0.6, z0=16.0, z1=19.0, floor="PH")], foundation_beams(-0.4))
    out += case("7 案件の設定「階の床」を選ぶ（1 と同じ形）", [column()], foundation_beams(-0.4), "floor")
    slabs = [Box("SLB", "S-E", 0.5, 4.0, -0.5, 0.5, -0.15, 0.0), Box("SLB", "S-W", -4.0, -0.5, -0.5, 0.5, -0.15, 0.0),
             Box("SLB", "S-N", -4.0, 4.0, 0.5, 4.0, -0.15, 0.0), Box("SLB", "S-S", -4.0, 4.0, -4.0, -0.5, -0.15, 0.0)]
    out += case("8 1 の形に 1F の床板（厚さ 0.15・1FL-150〜1FL）が四方に接する", [column()], foundation_beams(-0.4) + slabs)
    quads = [Box("SLB", "S-NE", 0.0, 4.0, 0.0, 4.0, -0.15, 0.0), Box("SLB", "S-NW", -4.0, 0.0, 0.0, 4.0, -0.15, 0.0),
             Box("SLB", "S-SW", -4.0, 0.0, -4.0, 0.0, -0.15, 0.0), Box("SLB", "S-SE", 0.0, 4.0, -4.0, 0.0, -0.15, 0.0)]
    out += case("8b 8 で床板の区画を柱の芯まで入れた（4 枚が柱の芯で会う・床板の天端＝柱の下端）", [column()],
                foundation_beams(-0.4) + quads)
    low_side = foundation_beams(-1.0, cx=10.0, prefix="FG3")
    out += case("9 段差のある基礎（高い側 C1・基礎梁 1FL-400／低い側 C3・下端 1FL-600・基礎梁 1FL-1000）",
                [column("C1"), column("C3", x=10.0, z0=-0.6)], foundation_beams(-0.4) + low_side)
    girder = Box("GIR", "G1", -4.0, 4.0, -0.25, 0.25, -0.7, 0.0)
    out += case("10a 一番低い階で柱の下が大梁 G1 だけ（天端＝柱の下端・基礎梁も基礎も無い）", [column()], [girder])
    girder_low = Box("GIR", "G1", -4.0, 4.0, -0.25, 0.25, -1.1, -0.4)
    out += case("10b 一番低い階で大梁 G1 が柱の下に離れてある（天端 1FL-400）", [column()], [girder_low])
    roof_girder = Box("GIR", "RG1", 18.0, 22.0, -0.3, 0.3, 15.3, 16.0)
    out += case("10c 塔屋の柱 CP が RF の大梁 RG1 の上に立つ（一番低い階でない・聞かない）",
                [column(), column("CP", x=20.0, size=0.6, z0=16.0, z1=19.0, floor="PH")],
                foundation_beams(-0.4) + [roof_girder])
    base = Box("SLB", "FS1", -4.0, 4.0, -4.0, 4.0, -1.1, -0.6, {"policy": "base"})
    out += case("11a 底盤と答えた床板 FS1（天端 1FL-600）だけの上方の柱", [column()], [base])
    cand = Box("SLB", "FS1", -4.0, 4.0, -4.0, 4.0, -1.1, -0.6, {"candidate": True})
    out += case("11b 11a で FS1 が未回答の底盤の候補", [column()], [cand])
    out += case("11c 基礎梁（天端 1FL-400）と底盤と答えた FS1（天端 1FL-600）の両方", [column()], foundation_beams(-0.4) + [base])
    doma = Box("SLB", "S-D", -4.0, 4.0, -4.0, 4.0, -0.15, 0.0, {"candidate": True})
    out += case("11d 独立基礎 F1（上面 1FL-600）と、未回答の底盤の候補 S-D（1FL-150〜1FL・土間の形）", [column()],
                [Box("FTG", "F1", -1.0, 1.0, -1.0, 1.0, -1.4, -0.6), doma])
    doma_base = Box("SLB", "S-D", -4.0, 4.0, -4.0, 4.0, -0.15, 0.0, {"policy": "base"})
    out += case("11e 11d で S-D を底盤と答えた後（独立基礎が先）", [column()],
                [Box("FTG", "F1", -1.0, 1.0, -1.0, 1.0, -1.4, -0.6), doma_base])
    out += case("12 もう基礎の上に立つ柱（下端＝独立基礎の上面 1FL-600・基礎梁の天端 1FL は柱の下端より上）",
                [column(z0=-0.6)], [Box("FTG", "F1", -1.0, 1.0, -1.0, 1.0, -1.4, -0.6)] + foundation_beams(0.0))
    under_cp = foundation_beams(-0.4, width=0.3, cx=20.0, prefix="FGP", half=0.3)
    out += case("13 10c の塔屋の柱 CP の平面の下に、基礎梁（天端 1FL-400）も接する（間に柱のある階 1F が挟まる）",
                [column(), column("CP", x=20.0, size=0.6, z0=16.0, z1=19.0, floor="PH")],
                foundation_beams(-0.4) + [roof_girder] + under_cp)
    # ---- 足元の部材（2026-11-14 壁打ち 20:4x・数でなく階で決める。延ばす・延ばさないは変えない）----
    c2 = column("C2", x=20.0, size=0.6, z0=4.0, z1=8.0, floor="2F")
    g2 = Box("GIR", "G2", 18.0, 22.0, -0.3, 0.3, 3.29, 3.99)      # 天端 2FL-10
    out += case("14a 2F の柱 C2 が天端 2FL-10 の受け梁 G2 の上に立つ（上の階・聞かない）", [column(), c2],
                foundation_beams(-0.4) + [g2], targets=[c2])
    s2 = Box("SLB", "S2", 18.0, 22.0, -2.0, 2.0, 3.84, 3.99)        # 天端 2FL-10
    out += case("14b 14a で受け梁が無く、天端 2FL-10 の床板 S2 だけの上（上の階・床板だけ・聞く）", [column(), c2],
                foundation_beams(-0.4) + [s2], targets=[c2])
    c2b = column("C2", x=10.0, size=0.6, z0=4.0, z1=8.0, floor="2F")
    c3 = column("C3", x=20.0, size=0.6, z0=8.0, z1=12.0, floor="3F")
    g2low = Box("GIR", "G2", 18.0, 22.0, -0.3, 0.3, 3.3, 4.0)        # 2F の梁（天端 2FL・C3 の 1 階分下）
    out += case("14c 3F の柱 C3 の下に 1 階分下の 2F の梁 G2（天端 2FL）だけ（受け梁と取り違えない・聞く）",
                [column(), c2b, c3], foundation_beams(-0.4) + [g2low], targets=[c3])
    s1 = Box("SLB", "S1", -4.0, 4.0, -4.0, 4.0, -0.15, 0.0)
    out += case("14d 一番低い階で柱の下が床板 S1（天端＝柱の下端）、その下に大梁 G1（天端 1FL-400）（梁を先に聞く）",
                [column()], [s1, girder_low])
    # ---- 基礎柱（壁打ち 16:0x の決め・案件の設定は既定の standard）----
    std = dict(setting="standard", fgb_rows=True)
    cross = [Box("FGB", "FG-E", 0.0, 3.5, -0.25, 0.25, -1.9, -0.4), Box("FGB", "FG-W", -3.5, 0.0, -0.25, 0.25, -1.9, -0.4),
             Box("FGB", "FG-N", -0.25, 0.25, 0.0, 3.5, -1.9, -0.4), Box("FGB", "FG-S", -0.25, 0.25, -3.5, 0.0, -1.9, -0.4)]
    out += case("K1 柱より細い基礎梁（幅 0.5）が四方から柱の芯へ入る・独立基礎なし", [column()], cross, **std)
    out += case("K2 柱と同じ幅（1.0）の基礎梁が柱を東西に通る・独立基礎なし", [column()],
                [Box("FGB", "FG-X", -3.5, 3.5, -0.5, 0.5, -1.9, -0.4)], **std)
    out += case("K3 基礎梁（幅 0.6）が柱の南の縁に片寄って通る（岐阜の C1 の形・柱に 0.3 入る）・独立基礎なし", [column()],
                [Box("FGB", "FG-S", -3.5, 3.5, -0.8, -0.2, -1.9, -0.4)], **std)
    out += case("K4 深さの違う基礎梁（東 成 1.5・西 成 1.9・柱の面で終わる）・独立基礎なし", [column()],
                [Box("FGB", "FG-E", 0.5, 3.5, -0.25, 0.25, -1.9, -0.4), Box("FGB", "FG-W", -3.5, -0.5, -0.25, 0.25, -2.3, -0.4)],
                **std)
    out += case("K5a 独立基礎 F1（1.0×1.0・上面 1FL-1400＝基礎梁の下端より上）と四方の基礎梁", [column()],
                foundation_beams(-0.4) + [Box("FTG", "F1", -0.5, 0.5, -0.5, 0.5, -2.6, -1.4)], setting="standard")
    out += case("K5b 独立基礎 F1（1.0×1.0・上面 1FL-2200＝基礎梁の下端より下）と四方の基礎梁", [column()],
                foundation_beams(-0.4) + [Box("FTG", "F1", -0.5, 0.5, -0.5, 0.5, -3.0, -2.2)], setting="standard")
    out += case("K12a K1 の形で、上の階（3F）の設備基礎 0.6 角が柱の平面に重なる（柱の基礎にしない）", [column()],
                cross + [Box("FTG", "EQ1", -0.3, 0.3, -0.3, 0.3, 8.0, 8.6, {"floor": "3F", "floor_elev": 8.0})], **std)
    out += case("K12b K1 の形で、柱の下の設備基礎（区分が設備基礎）は柱の基礎にしない", [column()],
                cross + [Box("FTG", "EQ2", -0.3, 0.3, -0.3, 0.3, -1.4, -0.8, {"equipment": True})], **std)
    out += case("K6 基礎梁の幅 0.8（柱の面に当たる端が 1.2㎡ ＞ 1.0㎡）・柱の面で終わる・独立基礎なし", [column()],
                foundation_beams(-0.4, width=0.8), **std)
    out += case("K7 答えた底盤 FS1（天端 1FL-600）だけ（基礎柱なし）", [column()], [base], setting="standard")
    out += case("K8 K1 の形で基礎梁と柱の先後を beam_through（基礎梁が先）", [column()], cross, setting="standard",
                column_through=False)
    out += case("K9 四方の基礎梁（1FL-400）と答えた底盤 FS1（天端 1FL-600）＝べた基礎 → 基礎柱は基礎梁の下端まで・聞かない", [column()],
                foundation_beams(-0.4) + [base], setting="standard")
    out += case("K10a K1 の形で案件の設定「基礎柱は数えない」", [column()], cross, setting="beam_top", fgb_rows=True)
    out += case("K10b K1 の形で案件の設定「階の床」", [column()], cross, setting="floor", fgb_rows=True)
    out += case("K11 もう基礎梁上面から立つ柱（下端 1FL-400）・四方の基礎梁・独立基礎なし", [column(z0=-0.4)],
                foundation_beams(-0.4), **std)
    out += case("境界 天端 1FL-2.2mm（延ばさない）", [column()], foundation_beams(-0.0022))
    out += case("境界 天端 1FL-3mm（延ばす）", [column()], foundation_beams(-0.003))
    return out


if __name__ == "__main__":
    import json
    import sys
    rows = all_cases()
    for r in rows:
        k = r.get("kiso")
        print(f"{r['case'][:46]} | {r['column']} | {r['option']}/{r['setting']} | {r['kind']}/{r['state']} | 今 {r['now_area']}㎡ "
              f"{r['now_volume']}m³ → 下端 {r['bottom']}（{r['lowest_area']:+}㎡ {r['lowest_volume']:+}m³）"
              + (f" ＋基礎柱 {k['bottom']}〜（{k['area']:+}㎡ {k['volume']:+}m³・{k['state']}"
                 + (f"・聞く {k['ask']['kind']}" if k['ask'] else "") + "）" if k else "")
              + f" → 柱 {r['area']}㎡ {r['volume']}m³" + (f" | 聞く {r['ask']}" if r['ask'] else "")
              + (f" | 基礎梁 前 {r['fgb_before']} 後 {r['fgb_after']}" if r.get('fgb_after') else ""))
    if len(sys.argv) > 1:
        json.dump(rows, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)
