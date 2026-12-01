"""伏図の実寸を使う段で、受付の原線から破線の連続した範囲を作る。"""
from collections import defaultdict

from . import s0_intake as intake


def fragment_patterns(raw):
    axial = intake.fragment_dash_patterns(raw.segments, extend_ends=True)
    diagonal = intake.fragment_dash_patterns(raw.segments, diagonal_only=True, extend_ends=True)
    return {**diagonal, **axial}


def fragment_groups(raw, *, patterns=None):
    groups = defaultdict(list)
    for index, (_, first) in (fragment_patterns(raw) if patterns is None else patterns).items():
        groups[first].append(index)
    return groups


def join_plan_strokes(raw, owned, groups, to_mm, *, include_pieces=False):
    """所属する連続部分をつなぎ、両端は原図の線片の端を使う。"""
    grouped = {index for group in groups.values() for index in group}
    lines, evidence = {}, {}
    for index in owned - grouped:
        stroke = raw.segments[index]
        lines[index] = (*to_mm(stroke[:2]), *to_mm(stroke[2:4]), *stroke[4:])
        pattern = raw.line_dashes.get(index)
        if pattern and intake.stroke_kind(pattern) == "破線":
            evidence[index] = {"原線": [index], "種類": "破線", "出どころ": "原図の線種",
                               "線の端_mm": [lines[index][:2], lines[index][2:4]]}
    for first, group in groups.items():
        if owned.isdisjoint(group):
            continue
        stroke = raw.segments[first]
        axis = int(abs(stroke[3] - stroke[1]) > abs(stroke[2] - stroke[0]))
        ends = {i: sorted((raw.segments[i][:2], raw.segments[i][2:4]), key=lambda p: p[axis])
                for i in group}
        ordered = sorted(group, key=lambda i: ends[i][0][axis])
        run = []
        for index in [*ordered, None]:
            if index in owned:
                run.append(index)
                continue
            if not run:
                continue
            start, stop = to_mm(ends[run[0]][0]), to_mm(ends[run[-1]][1])
            held = len(run) == 1
            boundary = held and len(group) > 1
            reason = None
            if held:
                reason = ("図の境界で同じ並びの線片が一片だけ残った" if boundary
                          else "複数の破線の並びに続く線片")
            evidence[run[0]] = {"原線": run, "種類": "破線", "出どころ": "等間隔の線片",
                                "線の端_mm": [start, stop], "図の境界で保留": boundary,
                                "保留の理由": reason}
            if include_pieces:
                evidence[run[0]]["線片ごとの端_mm"] = [[to_mm(a), to_mm(b)] for a, b in (ends[i] for i in run)]
            if not held:
                lines[run[0]] = (*start, *stop, stroke[4], True, stroke[6])
            run = []
    return sorted(lines.items()), evidence
