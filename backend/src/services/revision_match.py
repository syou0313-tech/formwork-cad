"""新旧の図面の梁の対応づけ（HTTP にも DB にも依存しない純関数・2026-11-29 翔さん承認の試し）。

なぜ要るか:
    新しい版の図面を取り込むと部材は新しく作られ、前の版の梁とのつながりが残らない。
    答えの棚の比べは「階・種類・符号・位置・寸法を 1mm に丸めた鍵」で当てるので、
    改訂で寸法が変わった梁（いちばん知りたい梁）ほど別の部材になってしまう。

決まり（Claude と Codex の壁打ちで合意・2026-11-29）:
    1. 鍵は「階・種類・符号・通り芯の区間（沿う通り・始まりの通り・終わりの通り）」。
       寸法・高さ・細かい位置は鍵に入れない（改訂で変わる物だから）。
    2. 高さ（天端）は鍵にも決め手にも使わない。候補を並べる時の手がかりとして返すだけ。
       高さが変わっても、別の梁に結びつかない。
    3. 鍵が新旧どちらかで 2 本以上に当たる（上下に重なる梁など）時は、推測で決めず
       「対応不明」にして人に聞く。
    4. 当たらない梁は「前の版だけ」「新しい版だけ」。分割・統合の疑い（同じ階・種類・符号・
       沿う通りで、区間がつながって前の区間を覆う）は「分割・統合の疑い」として未確定にする。
    5. 通り芯から外れた梁（小梁など）は、近い通り芯の記号で作る「弱い鍵」で当て、
       当て方を「近い通り芯で当てた」と分けて返す（通り芯の上で当てた物と混ぜない）。

入力:
    members: [{"id", "floor", "type", "name", "pos_x", "pos_y", "pos_z", "width", "depth", "height"}]
             width は X 方向の寸法、depth は Y 方向の寸法（部材の表と同じ）。
    grids:   {階の名前: [{"axis": "X" | "Y", "label", "coordinate"}]}
             X の通り芯は x = coordinate の縦の線、Y の通り芯は y = coordinate の横の線。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

BEAM_TYPES = frozenset({"GIR", "BEM", "FGB"})
ON_GRID_M = 0.25      # 芯が通り芯からこれ以内なら「通り芯の上」（寄りの寸法の 150〜200mm を含む）
END_GRID_M = 0.80     # 梁の端がこれ以内の通り芯を「その端の通り」とする（柱の面で止まる分を含む）
COMPARED = ("width", "depth", "height", "pos_z", "pos_x", "pos_y")

STATUS_LABEL = {
    "matched_grid": "通り芯の区間で当てた",
    "matched_near": "近い通り芯で当てた（弱い）",
    "ambiguous": "対応不明（候補が 2 本以上）",
    "split_merge": "分割・統合の疑い（未確定）",
    "old_only": "前の版だけ",
    "new_only": "新しい版だけ",
    "no_key": "鍵が作れない（通り芯が無い・寸法が無い）",
}


@dataclass(frozen=True)
class Span:
    along: str | None        # 沿う通り芯（芯が乗っている通り）。外れていれば None
    near_along: str | None   # いちばん近い沿う向きの通り芯（弱い鍵用）
    start: str | None
    end: str | None
    direction: str           # "X"（東西に長い）か "Y"（南北に長い）
    lo: float                # 長さの向きの端（小さい方）
    hi: float                # 長さの向きの端（大きい方）


@dataclass
class Match:
    status: str
    old: list[str] = field(default_factory=list)
    new: list[str] = field(default_factory=list)
    key: tuple | None = None
    changes: dict[str, tuple[Any, Any]] = field(default_factory=dict)
    hints: list[dict[str, Any]] = field(default_factory=list)

    @property
    def label(self) -> str:
        return STATUS_LABEL[self.status]


def _num(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _nearest(lines: list[tuple[str, float]], at: float, limit: float | None) -> str | None:
    best = None
    for label, coord in lines:
        gap = abs(coord - at)
        if (limit is None or gap <= limit + 1e-9) and (best is None or gap < best[0] - 1e-9):
            best = (gap, label)
        elif best is not None and abs(gap - best[0]) <= 1e-9 and label != best[1]:
            return None  # 同じ近さの通りが 2 本 → 決めない
    return best[1] if best else None


def beam_span(member: Mapping[str, Any], grids: Iterable[Mapping[str, Any]]) -> Span | None:
    x, y = _num(member.get("pos_x")), _num(member.get("pos_y"))
    w, d = _num(member.get("width")), _num(member.get("depth"))
    if None in (x, y, w, d) or w <= 0 or d <= 0:
        return None
    xs = [(g["label"], float(g["coordinate"])) for g in grids if g.get("axis") == "X"]
    ys = [(g["label"], float(g["coordinate"])) for g in grids if g.get("axis") == "Y"]
    if w >= d:  # 東西に長い梁: Y の通りに沿い、端は X の通り
        along_lines, end_lines, centre, half, mid, direction = ys, xs, y, w / 2, x, "X"
    else:
        along_lines, end_lines, centre, half, mid, direction = xs, ys, x, d / 2, y, "Y"
    if not along_lines or not end_lines:
        return None
    lo, hi = mid - half, mid + half
    return Span(along=_nearest(along_lines, centre, ON_GRID_M),
                near_along=_nearest(along_lines, centre, None),
                start=_nearest(end_lines, lo, END_GRID_M),
                end=_nearest(end_lines, hi, END_GRID_M),
                direction=direction, lo=lo, hi=hi)


def _keys(member: Mapping[str, Any], span: Span) -> tuple[tuple | None, tuple | None]:
    base = (member.get("floor"), member.get("type"), member.get("name"), span.direction)
    strong = base + (span.along, span.start, span.end) if span.along and span.start and span.end else None
    # 弱い鍵: 近い通り芯の記号と、端は近い通り芯（距離の制限なし）を使わず、区間の端の通りが分からなければ作らない
    weak = base + ("~" + str(span.near_along), span.start, span.end) if span.near_along and span.start and span.end else None
    return strong, weak


def _changes(old: Mapping[str, Any], new: Mapping[str, Any]) -> dict[str, tuple[Any, Any]]:
    out = {}
    for key in COMPARED:
        a, b = _num(old.get(key)), _num(new.get(key))
        if a is None and b is None:
            continue
        if a is None or b is None or abs(a - b) > 0.0005:
            out[key] = (a, b)
    return out


def _hint(member: Mapping[str, Any], version: str) -> dict[str, Any]:
    return {"version": version, "id": member["id"], "pos_z": _num(member.get("pos_z")),
            "height": _num(member.get("height")), "pos_x": _num(member.get("pos_x")), "pos_y": _num(member.get("pos_y"))}


def match_beams(old_members: Iterable[Mapping[str, Any]], new_members: Iterable[Mapping[str, Any]],
                old_grids: Mapping[str, list], new_grids: Mapping[str, list]) -> list[Match]:
    """前の版と新しい版の梁を対応づける。返す順は 当てた → 対応不明 → 分割・統合の疑い → 片方だけ → 鍵なし"""
    def prepare(members, grids):
        rows, spans, no_key = {}, {}, []
        for m in members:
            if m.get("type") not in BEAM_TYPES:
                continue
            span = beam_span(m, grids.get(m.get("floor"), []))
            if span is None:
                no_key.append(m)
                continue
            rows[m["id"]], spans[m["id"]] = m, span
        return rows, spans, no_key

    old_rows, old_spans, old_nokey = prepare(old_members, old_grids)
    new_rows, new_spans, new_nokey = prepare(new_members, new_grids)
    results: list[Match] = []
    used_old: set[str] = set()
    used_new: set[str] = set()

    for tier, status in ((0, "matched_grid"), (1, "matched_near")):
        old_by, new_by = defaultdict(list), defaultdict(list)
        for mid, span in old_spans.items():
            if mid not in used_old and (k := _keys(old_rows[mid], span)[tier]):
                old_by[k].append(mid)
        for mid, span in new_spans.items():
            if mid not in used_new and (k := _keys(new_rows[mid], span)[tier]):
                new_by[k].append(mid)
        for key in sorted(set(old_by) & set(new_by), key=str):
            olds, news = old_by[key], new_by[key]
            if len(olds) == 1 and len(news) == 1:
                o, n = olds[0], news[0]
                results.append(Match(status, [o], [n], key, _changes(old_rows[o], new_rows[n])))
            else:
                results.append(Match("ambiguous", sorted(olds), sorted(news), key,
                                     hints=[_hint(old_rows[i], "old") for i in sorted(olds)] +
                                           [_hint(new_rows[i], "new") for i in sorted(news)]))
            used_old.update(olds)
            used_new.update(news)
        # 同じ鍵が片側でだけ 2 本以上ある物も、強い鍵の段で対応不明に止める（弱い鍵で片方だけ当てない）
        if tier == 0:
            for by, used, rows, version in ((old_by, used_old, old_rows, "old"), (new_by, used_new, new_rows, "new")):
                other = new_by if version == "old" else old_by
                for key, ids in by.items():
                    if key not in other and len(ids) > 1:
                        results.append(Match("ambiguous", sorted(ids) if version == "old" else [],
                                             sorted(ids) if version == "new" else [], key,
                                             hints=[_hint(rows[i], version) for i in sorted(ids)]))
                        used.update(ids)

    rest_old = [i for i in old_spans if i not in used_old]
    rest_new = [i for i in new_spans if i not in used_new]
    results += _split_merge(rest_old, rest_new, old_rows, new_rows, old_spans, new_spans, used_old, used_new)
    results += [Match("old_only", [i]) for i in sorted(rest_old) if i not in used_old]
    results += [Match("new_only", [], [i]) for i in sorted(rest_new) if i not in used_new]
    results += [Match("no_key", [m["id"]]) for m in old_nokey] + [Match("no_key", [], [m["id"]]) for m in new_nokey]
    return results


def _split_merge(rest_old, rest_new, old_rows, new_rows, old_spans, new_spans, used_old, used_new) -> list[Match]:
    """同じ階・種類・符号・沿う通りで、片方の 1 本の区間を、もう片方の 2 本以上がつながって覆う物"""
    def line(rows, spans, mid):
        m, s = rows[mid], spans[mid]
        return (m.get("floor"), m.get("type"), m.get("name"), s.direction, s.along or "~" + str(s.near_along))

    def covers(one, parts, spans_one, spans_parts):
        a = spans_one[one]
        segs = sorted((spans_parts[p].lo, spans_parts[p].hi) for p in parts)
        if len(segs) < 2 or abs(segs[0][0] - a.lo) > END_GRID_M or abs(segs[-1][1] - a.hi) > END_GRID_M:
            return False
        return all(nxt[0] - cur[1] <= 2 * END_GRID_M for cur, nxt in zip(segs, segs[1:]))  # 間の柱の幅を含む

    out = []
    new_by_line, old_by_line = defaultdict(list), defaultdict(list)
    for n in rest_new:
        new_by_line[line(new_rows, new_spans, n)].append(n)
    for o in rest_old:
        old_by_line[line(old_rows, old_spans, o)].append(o)
    for o in rest_old:  # 分割（前の 1 本 → 新しい 2 本以上）
        parts = [n for n in new_by_line.get(line(old_rows, old_spans, o), []) if n not in used_new
                 and new_spans[n].lo >= old_spans[o].lo - END_GRID_M and new_spans[n].hi <= old_spans[o].hi + END_GRID_M]
        if covers(o, parts, old_spans, new_spans):
            out.append(Match("split_merge", [o], sorted(parts)))
            used_old.add(o)
            used_new.update(parts)
    for n in rest_new:  # 統合（前の 2 本以上 → 新しい 1 本）
        if n in used_new:
            continue
        parts = [o for o in old_by_line.get(line(new_rows, new_spans, n), []) if o not in used_old
                 and old_spans[o].lo >= new_spans[n].lo - END_GRID_M and old_spans[o].hi <= new_spans[n].hi + END_GRID_M]
        if covers(n, parts, new_spans, old_spans):
            out.append(Match("split_merge", sorted(parts), [n]))
            used_new.add(n)
            used_old.update(parts)
    return out


def summarize(results: list[Match]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for r in results:
        counts[r.status] += 1
    return dict(counts)
