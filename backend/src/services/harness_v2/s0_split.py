"""読取のハーネス v2・S0 の 0-4c「図の分け方（縮尺の前）」（D25・D56・板 T-V2-S0b）。

頁の生のデータ（線と文字・pt）だけで頁を図の領域に分ける。今の図の検出（reading/figures.py の画像の塊）には頼らない。
  ① 枠線があれば枠で分ける（枠の中は、枠の端から端まで通る線で升に分ける。表の細い行では割らない）
  ② 枠線が無ければ、線の無いすき間で線と文字のかたまりに切り、図名の文字を一番近い線のかたまりに付ける
     （小さな記号のかたまりは近い図の一部）
  枠もすき間も無く分けられない頁は、頁全体を 1 枚の図として仮に扱う（fb）。
領域を線の図と文・表の塊に分ける（③）のと、キープランを外す（④）のは s0_intake.page_figures が行う。
図名の文字の読み（語のつながりから「1階伏図」「A-A断面図」を拾う）は reading/figures.figure_titles を使う
（文字の読みだけで、図の範囲の検出は使わない）。AI は呼ばない。
"""
from __future__ import annotations

import math
from collections import deque
from typing import Any

SHEET_LINE_SHARE = 0.9       # 頁の幅（高さ）のこれ以上続く縦横の線は用紙の枠・表題欄の帯（かたまりを作る前に除く）
CELL_SHARE = 0.003           # すき間を測る升の大きさ（頁の短い辺に対する割合）
GAP_CELLS = 2                # この升の数より狭いすき間はつながる（頁の短い辺の約 0.6%。図と図の間の白はこれより広い）
FRAME_SIDE_COVER = 0.9       # かたまりの外の 4 辺がこの割合以上、線で覆われていれば枠
FRAME_EDGE_TOL_SHARE = 0.002  # 辺の上とみる線のずれ（頁の短い辺に対する割合）
FRAME_CELL_MIN_SHARE = 0.1   # 枠の中を割る升の短い辺の下限（頁の短い辺に対する割合）。これより細い行・列（表）では割らない
FRAME_CUT_DEPTH = 3          # 枠の中を割る深さ（縦→横→縦）
SMALL_SHARE = 0.003          # 頁の面積に対するこれ未満の、題の無い線のかたまりは記号（近い図の一部にする）
REACH_SHARE = 0.08           # 図名・小さな記号を付ける、線のかたまりまでの距離の上限（頁の短い辺に対する割合）
AXIS_SLOPE = 0.02
LABEL_WORDS = 4             # 図名と縮尺の表記の札とみる、線の無いかたまりの語の数の上限


def _axis(segment) -> str | None:
    dx, dy = abs(segment[2] - segment[0]), abs(segment[3] - segment[1])
    if dy <= AXIS_SLOPE * dx:
        return "h"
    if dx <= AXIS_SLOPE * dy:
        return "v"
    return None


def _box_distance(a, b) -> float:
    dx = max(b[0] - a[2], a[0] - b[2], 0.0)
    dy = max(b[1] - a[3], a[1] - b[3], 0.0)
    return math.hypot(dx, dy)


def _union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _inside(inner, outer, tol: float = 0.5) -> bool:
    return inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol


def _seg_box(s):
    return (min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3]))


def sheet_lines(segments, size) -> set[int]:
    """用紙の枠・表題欄の帯の線（頁の幅・高さの SHEET_LINE_SHARE 以上続く縦横の線）の番号"""
    width, height = size
    out = set()
    for i, s in enumerate(segments):
        axis = _axis(s)
        if axis == "h" and abs(s[2] - s[0]) >= SHEET_LINE_SHARE * width:
            out.add(i)
        elif axis == "v" and abs(s[3] - s[1]) >= SHEET_LINE_SHARE * height:
            out.add(i)
    return out


def components(raw, skip: set[int], seg_ids=None, word_ids=None) -> list[dict[str, Any]]:
    """線と文字を升に落とし、GAP_CELLS より狭いすき間でつながる物を 1 つのかたまりにする。
    戻り値 [{segments: [番号], words: [番号], bbox}]"""
    width, height = raw.size
    cell = max(CELL_SHARE * min(width, height), 0.5)
    nx, ny = int(width / cell) + 2, int(height / cell) + 2

    def key(x: float, y: float) -> tuple[int, int]:
        return (min(max(int(x / cell), 0), nx - 1), min(max(int(y / cell), 0), ny - 1))

    first: dict[tuple[int, int], list] = {}
    item_cells: list[tuple[str, int, tuple[int, int]]] = []
    for i in (range(len(raw.segments)) if seg_ids is None else seg_ids):
        s = raw.segments[i]
        if i in skip:
            continue
        length = math.hypot(s[2] - s[0], s[3] - s[1])
        steps = max(int(length / (cell * 0.5)), 1)
        cells = {key(s[0] + (s[2] - s[0]) * t / steps, s[1] + (s[3] - s[1]) * t / steps) for t in range(steps + 1)}
        for c in cells:
            first.setdefault(c, [])
        item_cells.append(("s", i, next(iter(cells))))
    for j in (range(len(raw.words)) if word_ids is None else word_ids):
        x0, y0, x1, y1 = raw.words[j]["bbox"]
        a, b = key(x0, y0), key(x1, y1)
        cells = [(cx, cy) for cx in range(a[0], b[0] + 1) for cy in range(a[1], b[1] + 1)]
        for c in cells:
            first.setdefault(c, [])
        item_cells.append(("w", j, cells[0]))
    label: dict[tuple[int, int], int] = {}
    count = 0
    offsets = [(dx, dy) for dx in range(-GAP_CELLS, GAP_CELLS + 1) for dy in range(-GAP_CELLS, GAP_CELLS + 1) if dx or dy]
    for start in first:
        if start in label:
            continue
        label[start] = count
        queue = deque([start])
        while queue:
            cx, cy = queue.popleft()
            for dx, dy in offsets:
                n = (cx + dx, cy + dy)
                if n in first and n not in label:
                    label[n] = count
                    queue.append(n)
        count += 1
    groups: list[dict[str, Any]] = [{"segments": [], "words": [], "bbox": None} for _ in range(count)]
    for kind, index, c in item_cells:
        g = groups[label[c]]
        if kind == "s":
            g["segments"].append(index)
            box = _seg_box(raw.segments[index])
        else:
            g["words"].append(index)
            box = tuple(raw.words[index]["bbox"])
        g["bbox"] = box if g["bbox"] is None else _union(g["bbox"], box)
    return [g for g in groups if g["bbox"] is not None]


def _cover(intervals: list[tuple[float, float]], start: float, end: float) -> float:
    """[start, end] のうち区間で覆われる割合"""
    if end <= start:
        return 0.0
    total, reach = 0.0, start
    for a, b in sorted(intervals):
        a, b = max(a, reach), min(b, end)
        if b > a:
            total += b - a
            reach = b
    return total / (end - start)


def _lines_on(raw, indices, axis: str, at: float, tol: float) -> list[tuple[float, float]]:
    out = []
    for i in indices:
        s = raw.segments[i]
        if _axis(s) != axis:
            continue
        if axis == "h" and abs((s[1] + s[3]) / 2 - at) <= tol:
            out.append((min(s[0], s[2]), max(s[0], s[2])))
        elif axis == "v" and abs((s[0] + s[2]) / 2 - at) <= tol:
            out.append((min(s[1], s[3]), max(s[1], s[3])))
    return out


def is_frame(raw, indices, box, tol: float) -> bool:
    """① かたまりの外の 4 辺が線で覆われている（枠）"""
    x0, y0, x1, y1 = box
    if x1 - x0 <= 0 or y1 - y0 <= 0:
        return False
    return (_cover(_lines_on(raw, indices, "h", y0, tol), x0, x1) >= FRAME_SIDE_COVER
            and _cover(_lines_on(raw, indices, "h", y1, tol), x0, x1) >= FRAME_SIDE_COVER
            and _cover(_lines_on(raw, indices, "v", x0, tol), y0, y1) >= FRAME_SIDE_COVER
            and _cover(_lines_on(raw, indices, "v", x1, tol), y0, y1) >= FRAME_SIDE_COVER)


def _dividers(raw, indices, box, axis: str, tol: float, cell_min: float) -> list[float]:
    """枠の中を端から端まで通る線の位置（升の幅が cell_min 未満になる位置は採らない）"""
    x0, y0, x1, y1 = box
    lo, hi = (x0, x1) if axis == "v" else (y0, y1)
    span = (y0, y1) if axis == "v" else (x0, x1)
    buckets: dict[int, list[tuple[float, float, float]]] = {}
    for i in indices:
        s = raw.segments[i]
        if _axis(s) != axis:
            continue
        at = (s[0] + s[2]) / 2 if axis == "v" else (s[1] + s[3]) / 2
        a, b = (min(s[1], s[3]), max(s[1], s[3])) if axis == "v" else (min(s[0], s[2]), max(s[0], s[2]))
        buckets.setdefault(int(at), []).append((at, a, b))

    def near(m: float) -> list[tuple[float, float]]:
        return [(a, b) for k in range(int(m - tol) - 1, int(m + tol) + 2) for at, a, b in buckets.get(k, ())
                if abs(at - m) <= tol]

    marks = sorted({round(at, 1) for items in buckets.values() for at, _a, _b in items})
    cuts = []
    for m in marks:
        if lo + tol < m < hi - tol and (not cuts or m - cuts[-1] > tol) and _cover(near(m), *span) >= FRAME_SIDE_COVER:
            cuts.append(m)
    edges = [lo, *cuts, hi]
    if any(b - a < cell_min for a, b in zip(edges, edges[1:])):
        return []                    # 細い行・列がある（表）。この向きでは割らない
    return cuts


def frame_cells(raw, indices, box, tol: float, cell_min: float, depth: int = 0, axis: str = "v") -> list[tuple]:
    """① 枠を、端から端まで通る線で升に分ける（縦の線 → 升ごとに横の線 → …）。細い行・列では割らない"""
    if depth >= FRAME_CUT_DEPTH:
        return [box]
    cuts = _dividers(raw, indices, box, axis, tol, cell_min)
    other = "h" if axis == "v" else "v"
    if not cuts:
        if depth == 0:
            return frame_cells(raw, indices, box, tol, cell_min, depth + 1, other)
        return [box]
    edges = [box[0] if axis == "v" else box[1], *cuts, box[2] if axis == "v" else box[3]]
    out = []
    for a, b in zip(edges, edges[1:]):
        part = (a, box[1], b, box[3]) if axis == "v" else (box[0], a, box[2], b)
        out += frame_cells(raw, indices, part, tol, cell_min, depth + 1, other)
    return out


def _titles(raw) -> list[dict[str, Any]]:
    from src.services.reading.figures import figure_titles

    width, height = raw.size
    words = [{"text": w["text"], "bbox_2d": [w["bbox"][0] / width, w["bbox"][1] / height,
                                             w["bbox"][2] / width, w["bbox"][3] / height]} for w in raw.words]
    return figure_titles(words, raw.size)


def _kind(title: str | None) -> str:
    from src.services.reading.figures import figure_kind

    return (figure_kind(title) if title else None) or "untitled"


def split_page(raw) -> dict[str, Any]:
    """0-4c ①② の 1 頁分。戻り値 {regions: [{bbox, kind, title, title_bbox, how}], how, reason, titles}。
    regions は page_figures に渡す形（線の図か文・表の塊かは page_figures が決める）"""
    width, height = raw.size
    short = min(width, height)
    tol = max(FRAME_EDGE_TOL_SHARE * short, 0.5)
    cell_min = FRAME_CELL_MIN_SHARE * short
    reach = REACH_SHARE * short
    skip = sheet_lines(raw.segments, raw.size)
    groups = components(raw, skip)
    whole = {"regions": [{"bbox": (0.0, 0.0, width, height), "kind": "page", "title": None, "title_bbox": None,
                          "how": "頁全体（仮）"}], "how": "頁全体（仮）", "titles": 0,
             "試した道": [{"道": "① 枠", "領域": 0}, {"道": "② 図名とすき間", "領域": 0}, {"道": "頁全体（仮）", "領域": 1}]}
    if not any(g["segments"] for g in groups):
        return {**whole, "reason": "用紙の枠のほかに線が無い（枠もすき間も無く分けられない・頁全体を 1 枚の図として仮に扱う）"}
    titles = _titles(raw)
    title_ids = [t for t in titles]
    # ① 枠: 枠の中にあるほかのかたまりは枠に入れ、枠を升に分ける。升の中に図名が 2 つ以上あれば、その升は図の枠でなく
    # 図を並べた枠（用紙の内枠など）なので、升の中を ② のすき間で分ける
    frames = [g for g in groups if g["segments"] and is_frame(raw, g["segments"], g["bbox"], tol)]
    frames.sort(key=lambda g: -((g["bbox"][2] - g["bbox"][0]) * (g["bbox"][3] - g["bbox"][1])))
    regions: list[dict[str, Any]] = []
    taken: set[int] = set()
    for frame in frames:
        if id(frame) in taken:
            continue
        taken.add(id(frame))
        members = [frame]
        for g in groups:
            if id(g) not in taken and _inside(g["bbox"], frame["bbox"]):
                taken.add(id(g))
                members.append(g)
        segs = [i for g in members for i in g["segments"]]
        words = [j for g in members for j in g["words"]]
        for cell in frame_cells(raw, frame["segments"], frame["bbox"], tol, cell_min):
            inner = [i for i in segs if _inside(_seg_box(raw.segments[i]), cell, tol)
                     and not (_axis(raw.segments[i]) and _on_edge(raw.segments[i], cell, tol))]
            mine = [j for j in words if _inside(tuple(raw.words[j]["bbox"]), cell, tol)]
            if not inner and not mine:
                continue
            if sum(1 for t in title_ids if _inside(t["bbox"], cell, tol)) >= 2:
                for g in components(raw, set(), inner, mine):
                    regions.append({"bbox": g["bbox"], "segments": g["segments"], "words": g["words"], "how": "すき間"})
                continue
            regions.append({"bbox": cell, "segments": inner, "words": mine, "how": "枠"})
    # ② すき間のかたまり（枠の外）
    rest = [g for g in groups if id(g) not in taken]
    for g in rest:
        regions.append({"bbox": g["bbox"], "segments": g["segments"], "words": g["words"], "how": "すき間"})
    area = width * height
    # 図名と縮尺の表記の組（D25 の目印）: 線の無い、LABEL_WORDS 語以下のかたまりで、図名か縮尺の表記を持つ物は、
    # 一番近い線のかたまりの札（その図の一部）にする
    from src.services.harness_v2.s0_intake import SCALE_TEXT

    def is_label(r) -> bool:
        if r["segments"] or not r["words"] or len(r["words"]) > LABEL_WORDS:
            return False
        texts = [str(raw.words[j]["text"]) for j in r["words"]]
        return any(SCALE_TEXT.search(t) for t in texts + ["".join(texts)]) or any(
            _inside(t["bbox"], r["bbox"], 2.0) for t in title_ids)

    gone: set[int] = set()
    for r in [r for r in regions if r["how"] == "すき間" and is_label(r)]:
        near = sorted(((_box_distance(r["bbox"], b["bbox"]), i) for i, b in enumerate(regions) if b["segments"]),
                      key=lambda x: x[0])
        if near and near[0][0] <= reach:
            target = regions[near[0][1]]
            if target["how"] == "すき間":
                target["bbox"] = _union(target["bbox"], r["bbox"])
                target["words"] += r["words"]
                gone.add(id(r))
    regions = [r for r in regions if id(r) not in gone]
    # 小さな記号（題の無い・線のある・頁の SMALL_SHARE 未満のかたまり）は、近い大きな線のかたまりの一部

    def has_title(r) -> bool:
        return any(_inside(t["bbox"], r["bbox"], 2.0) for t in title_ids)

    small = [r for r in regions if r["how"] == "すき間" and r["segments"]
             and (r["bbox"][2] - r["bbox"][0]) * (r["bbox"][3] - r["bbox"][1]) < SMALL_SHARE * area and not has_title(r)]
    small_ids = {id(r) for r in small}
    big = [r for r in regions if r["segments"] and id(r) not in small_ids]
    gone = set()
    for r in small:
        near = sorted(((_box_distance(r["bbox"], b["bbox"]), i) for i, b in enumerate(big)), key=lambda x: x[0])
        if near and near[0][0] <= reach:
            target = big[near[0][1]]
            if target["how"] == "すき間":
                target["bbox"] = _union(target["bbox"], r["bbox"])
            target["segments"] += r["segments"]
            target["words"] += r["words"]
            gone.add(id(r))
    regions = [r for r in regions if id(r) not in gone]
    # 図名を一番近い線のかたまりに付ける（中にあればそのかたまり）
    for r in regions:
        r.update(title=None, title_bbox=None)
    used = 0
    for t in titles:
        tb = t["bbox"]
        holder = [r for r in regions if r["segments"] and _inside(tb, r["bbox"], 2.0)]
        if not holder:
            near = sorted(((_box_distance(tb, r["bbox"]), i) for i, r in enumerate(regions) if r["segments"]),
                          key=lambda x: x[0])
            holder = [regions[near[0][1]]] if near and near[0][0] <= reach else []
        if not holder:
            continue
        target = min(holder, key=lambda r: (r["bbox"][2] - r["bbox"][0]) * (r["bbox"][3] - r["bbox"][1]))
        used += 1
        if target["title"] is None:
            target.update(title=t["title"], title_bbox=tuple(tb))
        else:
            target.setdefault("more_titles", []).append(t["title"])
    out = []
    for r in sorted(regions, key=lambda r: (round(r["bbox"][1]), r["bbox"][0])):
        out.append({"bbox": tuple(round(v, 2) for v in r["bbox"]), "kind": _kind(r["title"]), "title": r["title"],
                    "title_bbox": r["title_bbox"], "how": r["how"], "more_titles": r.get("more_titles", [])})
    hows = {r["how"] for r in out}
    how = "枠とすき間" if hows == {"枠", "すき間"} else ("枠" if hows == {"枠"} else "すき間と図名")
    # 設計の順に試した道と、それぞれで分けた領域の数（監査 T-V2-S0c-A 13: 分け方を文字列でなく形で渡す）
    tried = [{"道": "① 枠", "領域": sum(1 for r in out if r["how"] == "枠"), "枠": len(frames)},
             {"道": "② 図名とすき間", "領域": sum(1 for r in out if r["how"] == "すき間")}]
    return {"regions": out, "how": how, "reason": None, "titles": used, "試した道": tried}


def _on_edge(segment, box, tol: float) -> bool:
    """縦横の線が升の辺の上にある（枠・升の境の線は図の中身に数えない）"""
    sx, sy = (segment[0] + segment[2]) / 2, (segment[1] + segment[3]) / 2
    if _axis(segment) == "h":
        return abs(sy - box[1]) <= tol or abs(sy - box[3]) <= tol
    return abs(sx - box[0]) <= tol or abs(sx - box[2]) <= tol

