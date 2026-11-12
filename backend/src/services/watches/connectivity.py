"""つながりの見張り（計画の追記 9 の段 3・2026-11-12）。

AI が読んだ位置の誤りや読み落としは、部材のつながりの切れ目に出る。読むだけで、部材は書き換えない
（手で動かす道具だった structural_validator.validate_load_path は、型の値に無い 'IGNORED' と比べて部材を書き換えて
いたので、この見張りに置き換えて消した）。
- 梁の端: 梁（大梁・小梁・基礎梁）の両端が、柱・壁・梁（基礎梁は基礎・ピットも）に乗っているか。読取確認の検査
  （reading_checks の DANGLING）と同じ見方を、高さも見て、床板は支えに数えずに行う。両端とも乗っていない梁は
  読取の誤りの疑い（聞く）、片方の端だけの梁は片持ちでなければ誤りの疑い（知らせる）
- 柱の上下: 上の階のある高さで終わるのに、その上に柱・壁・梁が続かない柱（知らせる）
"""
from __future__ import annotations

from .core import Option, Suspicion, fingerprint_of
from .floor_coverage import Box

LABEL = "つながり"
BEAM_TYPES = ("GIR", "BEM", "FGB")
SUPPORTS = {
    "GIR": ("COL", "WAL", "RWL", "GIR", "FGB", "PIT"),
    "BEM": ("COL", "WAL", "RWL", "GIR", "BEM", "FGB"),
    "FGB": ("COL", "WAL", "RWL", "FGB", "FND", "PIT"),
}
END_TOUCH_M = 0.02      # 端が支えに届いているとみなす幅（読取確認の DANGLING と同じ 20mm）
CONTINUE_TYPES = ("COL", "WAL", "GIR", "BEM")   # 柱の上端から上へ続く部材（柱の上に載る梁＝持ち替えの梁も含む）
UPPER_REACH_M = 0.5      # 柱の上の階の部材を探す、柱の外形からの広さ
UPPER_TYPES = ("COL", "WAL", "GIR", "BEM", "SLB", "SLA")   # 上の階の骨組み
UPPER_GAP_M = 1.0        # 上の階の部材とみなす、柱の上端からの高さ（柱の上端に載る屋根の床板・梁は上の階ではない）
MAX_LISTED = 10


def _ends(beam: Box) -> list[tuple[str, float]]:
    """梁の通る向きと、両端の座標（通る向きは長い辺の向き）"""
    if beam.x1 - beam.x0 >= beam.y1 - beam.y0:
        return [("x", beam.x0), ("x", beam.x1)]
    return [("y", beam.y0), ("y", beam.y1)]


def _supported(beam: Box, axis: str, end: float, others: list[Box]) -> bool:
    for s in others:
        if s.id == beam.id or s.type not in SUPPORTS[beam.type]:
            continue
        lo, hi = (s.x0, s.x1) if axis == "x" else (s.y0, s.y1)
        if not lo - END_TOUCH_M <= end <= hi + END_TOUCH_M:
            continue
        cross = (min(beam.y1, s.y1) - max(beam.y0, s.y0)) if axis == "x" else (min(beam.x1, s.x1) - max(beam.x0, s.x0))
        height = min(beam.z1, s.z1) - max(beam.z0, s.z0)
        # 端が柱・壁・梁の仕口にある（高さが重なるか、上下に接する。柱を階ごとに入れた案件では、梁の端に下の階の柱の
        # 上端か、上の階の柱の下端が来る）。平面だけで見る読取確認の DANGLING と違い、離れた高さの部材は数えない
        if cross > 0 and height >= -END_TOUCH_M:
            return True
    return False


def _names(boxes: list[Box], names: dict[str, str]) -> str:
    shown = sorted({names.get(b.id, b.type) for b in boxes})
    return "・".join(shown[:MAX_LISTED]) + (" ほか" if len(shown) > MAX_LISTED else "")


def connectivity(boxes: list[Box], members: list[dict], tolerance: float,
                 min_span: float = 1.0) -> tuple[list[Suspicion], list[dict]]:
    """boxes: 床の網羅の measure_levels の部材の箱。tolerance: 柱の端が階の高さに届くとみなす幅。
    min_span: 端を確かめる梁の長さの下限（それより短い梁は、外周の端の細部・跳ね出しなどの小片が多いので確かめない）"""
    names = {str(m.get("id")): str(m.get("name") or m.get("type") or "") for m in members}
    suspicions: list[Suspicion] = []
    checks: list[dict] = []

    from shapely import STRtree, box as shape_box

    # 1. 梁の端（平面の近い部材だけを候補にする）

    all_beams = [b for b in boxes if b.type in BEAM_TYPES]
    beams = [b for b in all_beams if max(b.x1 - b.x0, b.y1 - b.y0) >= min_span]
    floating, one_end = [], []
    if beams:
        tree = STRtree([shape_box(b.x0 - END_TOUCH_M, b.y0 - END_TOUCH_M, b.x1 + END_TOUCH_M, b.y1 + END_TOUCH_M)
                        for b in boxes])
        for beam in beams:
            near = [boxes[i] for i in tree.query(shape_box(beam.x0, beam.y0, beam.x1, beam.y1)).tolist()]
            free = [end for axis, end in _ends(beam) if not _supported(beam, axis, end, near)]
            if len(free) == 2:
                floating.append(beam)
            elif len(free) == 1:
                one_end.append(beam)
    if not beams:
        checks.append(dict(watch="connectivity_beams", label=LABEL, target="梁の端", result="skipped",
                           detail=(f"梁 {len(all_beams)} 本はどれも {min_span:.1f}m に満たない小片なので確かめない（区切りの値）"
                                   if all_beams else "梁が無い")))
    elif not floating and not one_end:
        checks.append(dict(watch="connectivity_beams", label=LABEL, target="梁の端", result="ok",
                           detail=f"梁 {len(beams)} 本の両端が柱・壁・梁に乗っている"))
    else:
        checks.append(dict(watch="connectivity_beams", label=LABEL, target="梁の端", result="suspect",
                           detail=f"両端とも乗っていない梁 {len(floating)} 本・片方の端だけの梁 {len(one_end)} 本（梁 {len(beams)} 本のうち）"))
    if floating:
        suspicions.append(Suspicion(
            key="connectivity_floating", kind="connectivity", title=f"両端が柱・壁・梁に乗っていない梁 {len(floating)} 本",
            location={}, evidence=f"両端とも、柱・壁・梁（基礎梁は基礎・ピットも）に届いていない梁 {len(floating)} 本: "
                                  f"{_names(floating, names)}。位置の読み誤りか、支える柱・梁の読み落としの疑い",
            low_m2=None, high_m2=None, handling="ask",
            question="読取確認で、梁の位置と、支える柱・梁が図面にあるかを確かめてください",
            options=(Option("fix", "読取確認で直す（位置・支える部材）", resolves=False),
                     Option("as_is", "図面のとおり（このままでよい）", resolves=True)),
            recommended="fix", fingerprint=fingerprint_of(["connectivity_floating", sorted(b.id for b in floating)])))
    if one_end:
        suspicions.append(Suspicion(
            key="connectivity_one_end", kind="connectivity", title=f"片方の端が柱・壁・梁に乗っていない梁 {len(one_end)} 本",
            location={}, evidence=f"片方の端だけ支えに届いていない梁 {len(one_end)} 本: {_names(one_end, names)}。"
                                  "片持ち梁でなければ、位置の読み誤りの疑い",
            low_m2=None, high_m2=None, handling="notify",
            question="片持ち梁でなければ、読取確認で梁の端の位置を確かめてください",
            options=(Option("as_is", "片持ち梁など、図面のとおり", resolves=True),
                     Option("fix", "読取確認で直す", resolves=False)),
            recommended="as_is", fingerprint=fingerprint_of(["connectivity_one_end", sorted(b.id for b in one_end)])))

    # 2. 柱の上下: いちばん上でない高さで終わり、その位置の上に上の階の部材（次の階の梁・床板・柱）があるのに、柱の上端から
    # 上へ続く部材（上の階の柱・壁・柱の上に載る梁）が無い柱。上に何も無い位置（下屋・段違いの屋根）は比べない。
    # 柱の上端に載る床板・梁（屋根そのもの）は上の階ではない（上の階は、柱の上端より UPPER_GAP_M 以上上で始まる部材）
    columns = [b for b in boxes if b.type == "COL"]
    tops = sorted({round(c.z1, 3) for c in columns})
    highest = max((b.z1 for b in boxes if b.type in ("COL", "WAL")), default=0.0)
    cut: list[Box] = []
    if columns:
        grid = STRtree([shape_box(b.x0, b.y0, b.x1, b.y1) for b in boxes])
    for column in columns:
        if column.z1 >= highest - tolerance:
            continue   # いちばん上で終わる柱（屋上）
        top = column.z1
        near = [boxes[i] for i in grid.query(shape_box(column.x0 - UPPER_REACH_M, column.y0 - UPPER_REACH_M,
                                                       column.x1 + UPPER_REACH_M, column.y1 + UPPER_REACH_M)).tolist()]
        upper = [b for b in near if b.id != column.id and b.type in UPPER_TYPES and b.z0 >= top + UPPER_GAP_M]
        if not upper:
            continue   # この位置の上に上の階が無い（屋根の一部・下屋）
        continuing = [b for b in near if b.id != column.id and b.type in CONTINUE_TYPES
                      and b.z0 <= top + tolerance and b.z1 > top + tolerance
                      and min(column.x1, b.x1) - max(column.x0, b.x0) > 0
                      and min(column.y1, b.y1) - max(column.y0, b.y0) > 0]
        if not continuing:
            cut.append(column)
    if not columns:
        checks.append(dict(watch="connectivity_columns", label=LABEL, target="柱の上下", result="skipped", detail="柱が無い"))
    elif not cut:
        checks.append(dict(watch="connectivity_columns", label=LABEL, target="柱の上下", result="ok",
                           detail=f"柱 {len(columns)} 本（終わる高さ {len(tops)} 通り）の上に、柱・壁・梁・床板が続く"))
    else:
        checks.append(dict(watch="connectivity_columns", label=LABEL, target="柱の上下", result="suspect",
                           detail=f"上に何も続かない柱 {len(cut)} 本"))
        suspicions.append(Suspicion(
            key="connectivity_columns", kind="connectivity", title=f"上の階へ何も続かない柱 {len(cut)} 本",
            location={}, evidence=f"上の階のある高さで終わるのに、その位置の上に柱・壁・梁・床板が無い柱 {len(cut)} 本: "
                                  f"{_names(cut, names)}。上の階の柱・梁の読み落としか、柱の高さの読み誤りの疑い",
            low_m2=None, high_m2=None, handling="notify",
            question="上の階の伏図で、その位置に柱・梁があるかを確かめてください",
            options=(Option("as_is", "図面のとおり（下屋・吹抜など）", resolves=True),
                     Option("fix", "読取確認で直す", resolves=False)),
            recommended="as_is", fingerprint=fingerprint_of(["connectivity_columns", sorted(b.id for b in cut)])))
    return suspicions, checks
