"""リストの升目と断面の先回り部品（3-1〜3-5）。

表の座標は頁の左上を原点とした pt。断面寸法は升目の文字に書かれた mm。
伏図の寸法と詳細図の端部長さは呼び出し元が根拠を添えて渡す。
"""

from __future__ import annotations

import bisect
import json
import math
import re
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import s0_intake as s0
from . import s1_page_roles as s1

_SETTINGS = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
_LINE_TOL = _SETTINGS["line_tolerance_pt"]
_TEXT_TOL = _SETTINGS["text_tolerance_pt"]
_MIN_CELL = _SETTINGS["min_cell_pt"]
_MIN_MARKS = _SETTINGS["min_axis_marks"]
_Q5 = _SETTINGS["q5"]
Box = tuple[float, float, float, float]
Rail = tuple[float, float, float]


def _norm(text):
    return "".join(s1.norm(text).upper().split())


_HEADINGS = {_norm(word): key for key, words in _SETTINGS["headings"].items() for word in words}
_FLOORS = s1.load_synonyms()
_FLOOR_PATTERNS = [s1._floor_regex(r["言い回し"]) for r in _FLOORS if r["種類"] == "階"]


@dataclass(frozen=True)
class Cell:
    row: int
    column: int
    bbox_pt: Box
    text: str


@dataclass(frozen=True)
class Table:
    bbox_pt: Box
    method: str
    rows: int
    columns: int
    cells: tuple[Cell, ...]
    slots: tuple[int, ...]

    def at(self, row, column):
        return self.cells[self.slots[row * self.columns + column]]

    def physical_cells(self):
        return (self.cells[index] for index in sorted(set(self.slots)))


def _rails(raw, bounds=None):
    horizontal, vertical = [], []
    for x, y, u, v, _, dashed, _ in raw.segments:
        if dashed:
            continue
        if bounds is not None:
            left, top, right, bottom = bounds
            if (min(x, u) < left - _TEXT_TOL or max(x, u) > right + _TEXT_TOL
                    or min(y, v) < top - _TEXT_TOL or max(y, v) > bottom + _TEXT_TOL):
                continue
        if abs(y - v) <= _LINE_TOL and abs(u - x) >= _MIN_CELL:
            horizontal.append(((y + v) / 2, min(x, u), max(x, u)))
        if abs(x - u) <= _LINE_TOL and abs(v - y) >= _MIN_CELL:
            vertical.append(((x + u) / 2, min(y, v), max(y, v)))
    return _unite_rails(horizontal), _unite_rails(vertical)


def _unite_rails(rails):
    groups = defaultdict(list)
    marks = s0.merge_marks({r[0] for r in rails}, _LINE_TOL)
    for at, start, stop in rails:
        index = bisect.bisect_right(marks, at)
        nearby = marks[max(0, index - 1) : index + 1]
        groups[min(nearby, key=lambda mark: abs(mark - at))].append((start, stop))
    merged = []
    for at, intervals in sorted(groups.items()):
        for start, stop in sorted(intervals):
            if merged and merged[-1][0] == at and start <= merged[-1][2] + _LINE_TOL:
                merged[-1] = at, merged[-1][1], max(stop, merged[-1][2])
            else:
                merged.append((at, start, stop))
    return merged


def _covers(rail: Rail, at: float, start: float, stop: float):
    return (
        abs(rail[0] - at) <= _LINE_TOL
        and rail[1] <= start + _LINE_TOL
        and rail[2] >= stop - _LINE_TOL
    )


def _rule_groups(horizontal, vertical):
    """交点を二つ以上持つ罫線を、つながった表ごとに集める。"""
    graph = defaultdict(set)
    xs = [rail[0] for rail in vertical]
    for i, (y, left, right) in enumerate(horizontal):
        for j in range(
            bisect.bisect_left(xs, left - _LINE_TOL), bisect.bisect_right(xs, right + _LINE_TOL)
        ):
            x = xs[j]
            if _covers(vertical[j], x, y, y):
                node = len(horizontal) + j
                graph[i].add(node)
                graph[node].add(i)
    loose = [i for i, adjacent in graph.items() if len(adjacent) < 2]
    while loose:
        i = loose.pop()
        for j in graph.pop(i, ()):
            graph[j].remove(i)
            if len(graph[j]) == 1:
                loose.append(j)
    while graph:
        pending = [next(iter(graph))]
        component = set()
        while pending:
            i = pending.pop()
            if i not in component:
                component.add(i)
                pending.extend(graph.pop(i) - component)
        yield (
            [horizontal[i] for i in component if i < len(horizontal)],
            [vertical[i - len(horizontal)] for i in component if i >= len(horizontal)],
        )


def _centre(word):
    x, y, u, v = word["bbox"]
    return (x + u) / 2, (y + v) / 2


def _inside(box, x, y):
    return box[0] <= x < box[2] and box[1] <= y < box[3]


def _text(words):
    rows = []
    for word in sorted(words, key=lambda w: _centre(w)[1]):
        _, y = _centre(word)
        if not rows or y - rows[-1][0] > _TEXT_TOL:
            rows.append((y, []))
        rows[-1][1].append(word)
    return " ".join(w["text"] for _, row in rows for w in sorted(row, key=lambda w: w["bbox"][0]))


def _make_table(xs, ys, words, horizontal=None, vertical=None):
    rows, cols = len(ys) - 1, len(xs) - 1
    groups = list(range(rows * cols))

    def root(i):
        while groups[i] != i:
            i = groups[i]
        return i

    if horizontal is not None and vertical is not None:
        for r in range(rows):
            for c in range(cols):
                i = r * cols + c
                if c and not any(_covers(v, xs[c], ys[r], ys[r + 1]) for v in vertical):
                    groups[root(i)] = root(i - 1)
                if r and not any(_covers(h, ys[r], xs[c], xs[c + 1]) for h in horizontal):
                    groups[root(i)] = root(i - cols)

    members = defaultdict(list)
    for i in range(rows * cols):
        members[root(i)].append(i)
    if any(
        len(part)
        != (part[-1] // cols - part[0] // cols + 1)
        * (max(i % cols for i in part) - min(i % cols for i in part) + 1)
        for part in members.values()
    ):
        return None

    bbox = xs[0], ys[0], xs[-1], ys[-1]
    by_cell = defaultdict(list)
    for word in words:
        x, y = _centre(word)
        if _inside(bbox, x, y):
            index = (bisect.bisect_right(ys, y) - 1) * cols + bisect.bisect_right(xs, x) - 1
            by_cell[root(index)].append(word)

    cells = [
        Cell(r, c, (xs[c], ys[r], xs[c + 1], ys[r + 1]), "")
        for r in range(rows)
        for c in range(cols)
    ]
    slots = [0] * len(cells)
    for key, part in members.items():
        start, end = part[0], part[-1]
        r, c = divmod(start, cols)
        bottom, right = divmod(end, cols)
        cells[start] = Cell(
            r, c, (xs[c], ys[r], xs[right + 1], ys[bottom + 1]), _text(by_cell[key])
        )
        for i in part:
            slots[i] = start
    return Table(
        bbox, "線" if horizontal is not None else "文字", rows, cols, tuple(cells), tuple(slots)
    )


def _symbol_tokens(text):
    tokens = [t for t in re.split(_SETTINGS["symbol_separator"], s1.norm(text)) if t]
    return (
        tokens
        if tokens
        and all(re.fullmatch(_SETTINGS["symbol_pattern"], t, re.IGNORECASE) for t in tokens)
        else []
    )


def _has_heading(table):
    names = {_HEADINGS.get(_norm(c.text)) for c in table.physical_cells()}
    return "符号" in names or (
        "階" in names and any(_symbol_tokens(c.text) for c in table.physical_cells())
    )


def _aligned_table(words, has_heading=_has_heading):
    """行・列の中心または左端がそろう場合に、罫線で決められなかった表を復元する。"""
    if not words:
        return None
    rows = s0.merge_marks({_centre(w)[1] for w in words}, _TEXT_TOL)
    if len(rows) < _MIN_MARKS - 1:
        return None
    occupancy = _SETTINGS["min_text_row_occupancy"]
    for loc in (_centre, lambda word: (word["bbox"][0], _centre(word)[1])):
        by_x = defaultdict(set)
        marks = s0.merge_marks({loc(w)[0] for w in words}, _TEXT_TOL)
        for w in words:
            x, y = loc(w)
            mark = min(marks, key=lambda m: abs(x - m))
            by_x[mark].add(min(rows, key=lambda m: abs(y - m)))
        candidates = [x for x in marks if len(by_x[x]) >= occupancy]
        if len(candidates) < _MIN_MARKS - 1:
            continue
        aligned = [w for w in words if any(abs(loc(w)[0] - x) <= _TEXT_TOL for x in candidates)]
        # 列の境は、左寄せの文字でも文字そのものの箱を含める位置に置く。
        extents = [
            (
                min(w["bbox"][0] for w in aligned if abs(loc(w)[0] - x) <= _TEXT_TOL),
                max(w["bbox"][2] for w in aligned if abs(loc(w)[0] - x) <= _TEXT_TOL),
            )
            for x in candidates
        ]
        if any(a[1] > b[0] for a, b in zip(extents, extents[1:])):
            continue
        xs = [
            extents[0][0] - _TEXT_TOL,
            *((a[1] + b[0]) / 2 for a, b in zip(extents, extents[1:])),
            extents[-1][1] + _TEXT_TOL,
        ]
        ys = [
            min(w["bbox"][1] for w in aligned) - _TEXT_TOL,
            *((a + b) / 2 for a, b in zip(rows, rows[1:])),
            max(w["bbox"][3] for w in aligned) + _TEXT_TOL,
        ]
        if ys != sorted(ys):
            continue
        table = _make_table(xs, ys, words)
        if has_heading(table):
            return table
    return None


def find_tables(
    raw: s0.PageRaw, bounds: Box | None = None, *, problems: list[Box] | None = None,
    has_heading=_has_heading, keep_unknown_header=False,
) -> list[Table]:
    """3-1。閉じた罫線を優先し、升目を決められない候補表の範囲は problems に返す。"""
    horizontal, vertical = _rails(raw, bounds)
    words = [w for w in raw.words if bounds is None or _inside(bounds, *_centre(w))]
    tables = []
    unresolved = []
    for hs, vs in _rule_groups(horizontal, vertical):
        xs, ys = sorted({v[0] for v in vs}), sorted({h[0] for h in hs})
        left, right = xs[0], xs[-1]
        top, bottom = ys[0], ys[-1]
        region = left, top, right, bottom
        # 端の罫線が欠けると、内側の線を表の端と誤認できてしまう。
        ink = (
            min(h[1] for h in hs),
            min(v[1] for v in vs),
            max(h[2] for h in hs),
            max(v[2] for v in vs),
        )
        extends = any(abs(a - b) > _LINE_TOL for a, b in zip(region, ink))
        cropped = [w for w in words if _inside(ink if extends else region, *_centre(w))]
        if not cropped:
            continue
        closed = all(any(_covers(h, y, left, right) for h in hs) for y in (top, bottom)) and all(
            any(_covers(v, x, top, bottom) for v in vs) for x in (left, right)
        )
        enough_marks = min(len(xs), len(ys)) >= _MIN_MARKS
        table = (
            _make_table(xs, ys, cropped, hs, vs)
            if enough_marks and closed and not extends
            else None
        )
        if table and (has_heading(table) or (
            keep_unknown_header
            and any(_tag(c) in ("断面", "幅", "せい", "厚さ") for c in table.physical_cells())
            and any(_symbol_tokens(c.text) for c in table.physical_cells())
        )):
            tables.append(table)
        elif any(_HEADINGS.get(_norm(w["text"])) in ("符号", "階") for w in cropped):
            unresolved.append((ink, cropped))

    for box, words_in_box in unresolved:
        aligned = _aligned_table(words_in_box, has_heading)
        if aligned:
            tables.append(aligned)
        elif problems is not None and box not in problems:
            problems.append(box)
    occupied = [t.bbox_pt for t in tables] + [box for box, _ in unresolved]
    remaining = [w for w in words if not any(_inside(box, *_centre(w)) for box in occupied)]
    while remaining:
        aligned = _aligned_table(remaining, has_heading)
        if not aligned:
            if problems is not None and occupied and (bounds or (0, 0, *raw.size)) not in problems:
                for word in remaining:
                    if _HEADINGS.get(_norm(word["text"])) in ("符号", "階"):
                        problems.append(bounds or (0, 0, *raw.size))
                        break
            break
        tables.append(aligned)
        remaining = [w for w in remaining if not _inside(aligned.bbox_pt, *_centre(w))]
    return sorted(tables, key=lambda t: (t.bbox_pt[1], t.bbox_pt[0]))


def _kind(title, table):
    text = s1.norm(title)
    if text.startswith("鉄骨"):
        return "鉄骨"
    compounds = {kind for name, kind in _SETTINGS["compound_member_names"].items() if name in text}
    if len(compounds) == 1:
        return next(iter(compounds))
    names = [
        kind
        for kind, terms in _SETTINGS["member_names"].items()
        if any(term in text for term in terms)
    ]
    if len(names) == 1:
        return names[0]
    if any(_HEADINGS.get(_norm(cell.text)) == "厚さ" for cell in table.physical_cells()):
        return "厚さ"
    # 柱の表は階見出しを持つ。汎用の幅×せいを梁だと決めつけない。
    if any(_HEADINGS.get(_norm(cell.text)) == "階" for cell in table.physical_cells()):
        return "柱"
    return None


def _number(text):
    hit = re.fullmatch(_SETTINGS["dimension_pattern"], _norm(text))
    if not hit:
        return None
    values = tuple(int(part.replace(",", "")) for part in hit.groups() if part is not None)
    if not all(values):
        return None
    return values[0] if len(values) == 1 else values


def _floor(text):
    compact = _norm(text)
    if not any(regex.fullmatch(compact) for regex in _FLOOR_PATTERNS):
        return None
    floors = s1.floors_of(compact, _FLOORS)
    return floors[0] if len(floors) == 1 else None


def _column_symbol(symbol):
    hit = re.fullmatch(_SETTINGS["column_suffix_pattern"], symbol)
    return (hit[1], _floor(hit[2])) if hit else (symbol, None)


def beam_parts(end, middle, *, clear_span_mm=None, end_mm=None, detail_end_mm=None,
               middle_mm=None, detail_conflicts=()):
    """3-3。端部は両端で同じ長さ。既定の適用は内法が渡された時だけ。"""
    if end == middle:
        return {
            "区分": "共通",
            "断面": end,
            "状態": "確定",
            "確かめ": "通った",
            "確認が要る": False,
        }
    source = "リスト" if end_mm is not None else "詳細図" if detail_end_mm is not None else None
    length = end_mm if end_mm is not None else detail_end_mm
    mismatch = bool(detail_conflicts) or (end_mm is not None and detail_end_mm is not None and end_mm != detail_end_mm)
    invalid = any(
        v is not None and not _positive_number(v) for v in (clear_span_mm, end_mm, detail_end_mm, middle_mm)
    )
    inferred = length is None
    if inferred and not invalid and not mismatch and clear_span_mm is not None:
        length = clear_span_mm * _SETTINGS["end_span_share"]
        source = "判断表の既定"
    centre = (
        clear_span_mm - 2 * length
        if not invalid and length is not None and clear_span_mm is not None
        else None
    )
    invalid = invalid or (centre is not None and centre <= 0)
    mismatch = mismatch or (centre is not None and middle_mm is not None and centre != middle_mm)
    return {
        "区分": "端部・中央",
        "端部": end,
        "中央": middle,
        "端部の長さ": length,
        "中央の長さ": None if invalid else centre,
        "内法の長さ": clear_span_mm,
        "長さの出どころ": source,
        "状態": "不明" if invalid else "仮" if inferred or mismatch or centre is None else "確定",
        "確かめ": "通らない" if invalid or mismatch else "未" if centre is None else "通った",
        "確認が要る": invalid or inferred or mismatch or centre is None,
        "内法を照合する手": "4-4" if centre is None else None,
        "端部長さの候補_mm": list(detail_conflicts),
        "明記された中央の長さ_mm": middle_mm,
    }


def _tag(cell):
    return _HEADINGS.get(_norm(cell.text))


def _position(cell):
    tags = []
    for text in _norm(cell.text).split("・"):
        tag = _HEADINGS.get(text)
        if tag in ("左端", "右端", "外端", "連続端", "基端", "先端", "端部", "中央", "共通"):
            tags.append(tag)
        elif re.fullmatch(_SETTINGS["named_end_heading_pattern"], text):
            tags.append(text)
        else:
            return None
    return "・".join(tags)


def _position_slots(position):
    if not position:
        return [None]
    return [None if part == "共通" else part for part in position.split("・")]


def _header_axes(table):
    """符号の見出しに沿う行と列のうち、実際に符号が並ぶ側を選ぶ。"""
    for anchor in table.physical_cells():
        if _tag(anchor) not in ("符号", "階"):
            continue
        down = [(r, anchor.column) for r in range(anchor.row + 1, table.rows)]
        right = [(anchor.row, c) for c in range(anchor.column + 1, table.columns)]
        sides = [
            sum(
                bool(_symbol_tokens(c.text)) and not _floor(c.text)
                for c in {table.at(*pos) for pos in coordinates}
            )
            for coordinates in (down, right)
        ]
        if sides[0] and sides[0] == sides[1]:
            continue
        if any(sides):
            yield anchor, sides[1] > sides[0]


def _items(table, anchor, transposed, kind):
    """縦横を入れ替えて、符号、見出しの列、値の升目を対応づける。"""
    at = (lambda i, j: table.at(j, i)) if transposed else table.at
    row_index, col_index = (
        (anchor.column, anchor.row) if transposed else (anchor.row, anchor.column)
    )
    rows, cols = (table.columns, table.rows) if transposed else (table.rows, table.columns)
    header_stop = row_index
    while header_stop + 1 < rows:
        following = header_stop + 1
        label = at(following, col_index)
        subheads = [at(following, c) for c in range(col_index + 1, cols)]
        if label == anchor or (not label.text and any(_tag(h) for h in subheads)):
            header_stop = following
        else:
            break
    headings = []
    band = None
    position_column = None
    for col in range(col_index + 1, cols):
        headers = tuple(dict.fromkeys(at(r, col) for r in range(header_stop + 1)))
        if any(_tag(header) == "符号" for header in headers):
            break
        # 横長の表では符号・位置の行の下に「階名 → 寸法・配筋」の組が繰り返される。
        # 階名と同じ行の値は、寸法欄の見出しに混ぜない。
        marker = at(row_index, col)
        if transposed and _tag(anchor) == "符号" and _floor(marker.text):
            band = marker
            continue
        if _tag(marker) == "断面区分" and any(
            _position(at(r, col)) for r in range(header_stop + 1, rows)
        ):
            position_column = col
            continue
        if transposed and _tag(marker) == "断面区分":
            # 「断面」の行には断面図が載る。数値の行は B×D 等の見出しを使って読む。
            continue
        headings.append((col, headers, band, position_column))
    floor_headers = [h for _, headers, _, _ in headings for h in headers if _tag(h) == "階"]
    for row in range(header_stop + 1, rows):
        label = at(row, col_index)
        if _tag(label) == "符号":
            break
        if _floor(label.text):
            continue
        tokens = _symbol_tokens(label.text)
        floor_cells = [at(row, col) for col, headers, _, _ in headings
                       if any(_tag(h) == "階" for h in headers)]
        row_floors = {floor for cell in floor_cells if (floor := _floor(cell.text))}
        row_floor = next(iter(row_floors)) if len(row_floors) == 1 else None
        for col, headers, band, preceding_position in headings:
            if any(_tag(h) in ("階", "配筋等") or (
                not _tag(h) and any(word in _norm(h.text) for word in _SETTINGS["rebar_heading_words"])
            ) for h in headers):
                continue
            cell = at(row, col)
            if cell == label:
                continue
            floor = _floor(band.text) if band else next(
                (f for h in reversed(headers) if (f := _floor(h.text))), row_floor
            )
            position_index = preceding_position if transposed else position_column
            position_cells = (at(row, position_index),) if position_index is not None else ()
            position = next(
                (p for h in (*reversed(headers), *position_cells) if (p := _position(h))), None
            )
            field = next(
                (
                    _tag(h)
                    for h in reversed(headers)
                    if _tag(h) in ("幅", "せい", "厚さ", "断面", "端部長さ", "内法長さ", "中央長さ")
                ),
                None,
            )
            other_heading = any(
                not _tag(h) and not _position(h) and not _floor(h.text)
                and _norm(h.text) not in _SETTINGS["unread_headings"]
                for h in headers
            )
            if field is None and not other_heading and (position or (kind == "柱" and floor)):
                field = "断面"
            # 「階｜柱符号…」の形では、階の升目が空でも柱の寸法欄は失わない。
            if field is None and not other_heading and kind == "柱" and _tag(anchor) == "階" and transposed:
                field = "断面"
            if (
                field is None
                and kind == "柱"
                and isinstance(_number(cell.text), tuple)
                and all(_norm(h.text) in _SETTINGS["unread_headings"] for h in headers)
            ):
                # 階の見出しが読めない場合も、寸法は添え字や人の答えに結べるように残す。
                field = "断面"
            heading = "／".join(h.text for h in headers if h.text)
            evidence = tuple(dict.fromkeys(
                (*headers, *floor_cells, *floor_headers, *position_cells, *((band,) if band else ()))
            ))
            if not tokens and field and _number(cell.text):
                yield None, None, floor, None, field, position, heading, cell, label, evidence
            for token in tokens:
                symbol, suffix = (
                    _column_symbol(token.upper()) if kind == "柱" else (token.upper(), None)
                )
                yield symbol, token, floor, suffix, field, position, heading, cell, label, evidence


def _record(
    number,
    target,
    value,
    state,
    source,
    reason,
    page,
    *,
    bbox=None,
    check="未",
    depends=(),
    question=None,
    rules=("D16",),
):
    record = s0.make_record(
        number,
        target,
        value,
        state,
        source,
        rules,
        reason,
        page=page,
        check=check,
        depends=depends,
        question=question,
        bbox_pt=bbox,
    )
    record["段"] = "S3"
    if bbox is not None:
        record["根拠の位置"]["bbox_紙pt"] = list(bbox)
    return s0.complete_record(record)[0]


def _question(step, number, target, reason, page, bbox=None, *, stops="この符号", candidates=()):
    form, prompt = _SETTINGS["questions"][step]
    question = s0.question(number, target, target, prompt, reason, candidates, stops)
    question.update(
        {
            "段": "S3",
            "手": step,
            "入力の型": form,
            "見せる図": {"頁": page, "bbox_pt": list(bbox) if bbox is not None else None},
        }
    )
    return question


def q5_question(number, symbol, heading, page, bbox, *, field="断面", depends=()):
    """3-5。送信や画像化を行わず、呼び出し側が切り出せる位置と型を渡す。"""
    prompt = _Q5["prompt"].format(符号=symbol, 列の見出し=heading)
    q = s0.question(number, _Q5["name"], symbol, prompt, _Q5["when"], stops="この升目")
    q.update(
        {
            "段": "S3",
            "手": "3-5",
            "型": _Q5["id"],
            "役": _Q5["role"],
            "欄": field,
            "符号": [symbol],
            "反映先": [],
            "列の見出し": heading,
            "見せる物": _Q5["show"],
            "見せる図": {"頁": page, "bbox_pt": list(bbox)},
            "答えの型": dict(_Q5["answer"]),
            "選択肢": _Q5["choices"],
            "確かめ": _Q5["check"],
            "頼った値": list(depends),
        }
    )
    return q


def _positive_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def accept_q5(question, answer, *, plan_mm=None, previous=None):
    """問い番号の升目にだけ答えを結び、差し替えと流し直す対象を返す。

    plan_mm は別経路で得た mm の幅・せい。幅だけが測れる伏図では幅だけを照合する。
    """
    if question.get("型") != _Q5["id"] or question.get("状態") != "開いている":
        raise ValueError("開いている Q5 の問いが必要です")
    if not isinstance(answer, dict) or answer.keys() != _Q5["answer"].keys():
        raise ValueError("Q5 の答えの欄がそろっていません")
    dimensions = {k: answer[k] for k in ("幅", "せい")}
    field = question["欄"]
    if any(v is not None and (type(v) is not int or v <= 0) for v in dimensions.values()):
        raise ValueError("幅・せいは正の整数か null です")
    if not all(isinstance(answer[k], str) for k in ("見えた文字", "根拠")):
        raise ValueError("見えた文字と根拠は文字列です")
    if any(dimensions.values()) and (
        not answer["見えた文字"].strip() or not answer["根拠"].strip()
    ):
        raise ValueError("寸法を読めた時は見えた文字と根拠が必要です")

    written = _number(answer["見えた文字"])
    if field == "厚さ":
        dimensions["厚さ"] = written if type(written) is int else None
    elif isinstance(written, tuple):
        if any(v is not None and v != w for v, w in zip(dimensions.values(), written)):
            raise ValueError("寸法は升目の原文と同じ数字にしてください")
    elif any(dimensions.values()) and (field == "断面" or written != dimensions[field]):
        raise ValueError("寸法を升目の原文から確認できません")
    relevant = ("幅", "せい") if field == "断面" else (field,)
    # 複数符号の共通の升目を、符号の分からない一つの伏図寸法では確定しない。
    single_symbol = len(question["符号"]) == 1
    plan = {
        k: v
        for k, v in (plan_mm or {}).items()
        if single_symbol and k in relevant and _positive_number(v)
    }
    compared = {k for k, v in plan.items() if dimensions[k] is not None}
    conflict = any(abs(dimensions[k] - plan[k]) > _SETTINGS["plan_tolerance_mm"] for k in compared)
    fallback = any(dimensions[k] is None and k in plan for k in relevant)
    value = {k: dimensions[k] if dimensions[k] is not None else plan.get(k) for k in relevant}
    full = all(v is not None for v in value.values())
    state = (
        "確定"
        if full and compared == set(relevant) and not (conflict or fallback)
        else "仮"
        if any(value.values())
        else "不明"
    )
    reason = (
        "リストで読んだ寸法と伏図の線の間隔が食い違う（D8）"
        if conflict
        else "読めない寸法に伏図の線の間隔を仮に使った"
        if fallback
        else "リストで読んだ寸法を伏図の線の間隔と照らした"
        if state == "確定"
        else "伏図で照らす寸法か升目から読んだ寸法が足りない"
    )
    qid, symbol = question["番号"], question["対象"]
    location = question["見せる図"]
    review = (
        _question(
            "3-5",
            f"{qid}-review",
            symbol,
            reason,
            location["頁"],
            location["bbox_pt"],
            candidates=[dict(dimensions), plan],
        )
        if conflict
        else None
    )
    record = _record(
        f"{qid}-answer",
        symbol,
        value,
        state,
        "線" if fallback and not compared else "AI:Q5",
        reason,
        location["頁"],
        bbox=location["bbox_pt"],
        check="通らない" if conflict else "通った" if state == "確定" else "未",
        depends=question["頼った値"],
        question=qid,
        rules=("D8", "D14", "D16", "D54"),
    )
    record["AI の答え"] = dict(answer)
    record["寸法ごとの確かめ"] = {
        k: "通らない" if k in compared and abs(dimensions[k] - plan[k]) > _SETTINGS["plan_tolerance_mm"]
        else "通った" if k in compared else "未"
        for k in relevant
    }
    if previous is not None:
        record["差し替え"] = {
            "前の値": previous["値"],
            "時刻": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    symbols = question["符号"]
    return {
        "question": {**question, "状態": "閉じた", "答え": dict(answer)},
        "record": record,
        "review": review,
        "反映先": list(question["反映先"]),
        "recheck": {
            "符号": symbols[0] if len(symbols) == 1 else list(symbols),
            "続き": ["3-4", "3-6"],
        },
    }


def _read_table(table, prefix, page, title, details, records, questions, upstream, scope=None,
                role_wait=None, *, table_role=None, owner=None):
    scope = scope or {}
    title_cells = {
        match: cell for cell in table.physical_cells() if cell.row == 0
        for match in re.findall(_SETTINGS["list_title_pattern"], _norm(cell.text))
    }
    if len(title_cells) == 1:
        title = next(iter(title_cells))
    kind = _kind(title, table)
    table_number = f"{prefix}-grid"
    number_of_cells = table.rows * table.columns
    records.append(
        _record(
            table_number,
            "表の升目",
            {
                "行": table.rows,
                "列": table.columns,
                "升目": len(table.slots),
                "結合した升目": len(table.cells),
                "図": owner, "部材の種類": kind, "表の役目": table_role, **scope,
            },
            "仮" if role_wait else "確定",
            table.method,
            "行と列の積を升目の数と照らした",
            page,
            bbox=table.bbox_pt,
            check="通った" if len(table.slots) == number_of_cells else "通らない",
            depends=upstream,
            question=role_wait,
        )
    )
    cell_numbers = {}
    for cell in table.physical_cells():
        number = f"{prefix}-r{cell.row + 1}c{cell.column + 1}"
        cell_numbers[cell] = number
        records.append(
            _record(
                number,
                "升目の文字",
                cell.text,
                "確定" if cell.text else "不明",
                "文字",
                "升目にある文字" if cell.text else "升目に文字がない",
                page,
                bbox=cell.bbox_pt,
                depends=[table_number],
            )
        )
    if table_role == "使わない":
        return [], 0
    by_symbol = defaultdict(list)
    used, unread = set(), set()
    for anchor, transposed in _header_axes(table):
        used.add(anchor)
        for symbol, original, floor, suffix, field, position, heading, cell, label, headers in _items(
            table, anchor, transposed, kind
        ):
            if symbol is None:
                if label not in unread:
                    reason = "寸法のある行か列で符号が読めない"
                    qid = f"Q-{cell_numbers[label]}-3-2"
                    questions.append(
                        _question("3-2", qid, "部材の符号", reason, page, label.bbox_pt)
                    )
                    records.append(
                        _record(
                            f"{cell_numbers[label]}-symbol",
                            "部材の符号",
                            None,
                            "不明",
                            "文字",
                            reason,
                            page,
                            bbox=label.bbox_pt,
                            check="通らない",
                            depends=[cell_numbers[label], cell_numbers[cell]],
                            question=qid,
                        )
                    )
                    unread.add(label)
            else:
                by_symbol[symbol, original].append(
                    (floor, suffix, field, position, heading, cell, label, headers)
                )

    entries = []
    q5_by_cell = {}
    spellings = defaultdict(set)
    for symbol, original in by_symbol:
        spellings[symbol].add(original)
    for (symbol, original), items in by_symbol.items():
        by_floor = defaultdict(list)
        # 柱で空の欄があっても、階が明示された寸法列は必要な断面として残す。
        for floor, suffix, field, position, heading, cell, label, headers in items:
            if not cell.text and (
                field is None
                or (kind == "柱" and floor is None and all(not h.text for h in headers))
            ):
                continue
            actual_floor = (floor or suffix) if kind == "柱" else floor
            by_floor[actual_floor].append(
                (floor, suffix, field, position, heading, cell, label, headers)
            )
        if not by_floor:
            by_floor[None] = items
        if len(by_floor) > 1 and not any(item[2] for item in by_floor.get(None, ())):
            by_floor.pop(None, None)
        for index, (floor, values) in enumerate(by_floor.items(), 1):
            target = f"{symbol} {floor}" if floor else symbol
            marker = f"{symbol}-原文-{original}" if len(spellings[symbol]) > 1 else symbol
            number = f"{prefix}-{marker}-{index}"
            parts = defaultdict(lambda: defaultdict(set))
            depends, waiting = [cell_numbers[c] for c in title_cells.values()], {}
            incomplete_parts = defaultdict(set)
            floor_conflict = False
            floor_required = kind == "柱" or len(by_floor) > 1
            for explicit, suffix, field, position, heading, cell, label, headers in values:
                used.update((label, *headers))
                depends.extend(cell_numbers[x] for x in (label, *headers))
                floor_conflict |= bool(explicit and suffix and explicit != suffix)
                floor_required |= any(_tag(h) == "階" for h in headers)
                if kind == "鉄骨":
                    if cell.text:
                        depends.append(cell_numbers[cell])
                    continue
                if field is None:
                    continue
                used.add(cell)
                depends.append(cell_numbers[cell])
                slots = [None] if field in ("端部長さ", "内法長さ", "中央長さ") else _position_slots(position)
                value = _number(cell.text)
                if field == "断面" and isinstance(value, tuple):
                    for slot in slots:
                        parts[slot]["幅"].add(value[0])
                        parts[slot]["せい"].add(value[1])
                elif field != "断面" and isinstance(value, int):
                    for slot in slots:
                        parts[slot][field].add(value)
                else:
                    unread.add(cell)
                    fields = ("幅", "せい") if field == "断面" else (field,)
                    for slot in slots:
                        incomplete_parts[slot].update(fields)
                        parts[slot].setdefault(field, set())
                    if field in ("断面", "幅", "せい", "厚さ"):
                        if cell not in q5_by_cell:
                            q5_by_cell[cell] = q5_question(
                                f"Q5-{cell_numbers[cell]}",
                                symbol,
                                heading,
                                page,
                                cell.bbox_pt,
                                field=field,
                                depends=[cell_numbers[cell]],
                            )
                            questions.append(q5_by_cell[cell])
                        q = q5_by_cell[cell]
                        if symbol not in q["符号"]:
                            q["符号"].append(symbol)
                            q["対象"] = "・".join(q["符号"])
                            q["問い"] = _Q5["prompt"].format(
                                符号=q["対象"], 列の見出し=q["列の見出し"]
                            )
                        if number not in q["反映先"]:
                            q["反映先"].append(number)
                        q.setdefault("反映位置", {})[number] = None if position == "共通" else position
                        waiting.setdefault(q["番号"], set()).update(fields)

            conflict = any(
                len(candidates) > 1
                for dimensions in parts.values()
                for candidates in dimensions.values()
            )
            dimensions = {
                p: {k: next(iter(v)) for k, v in fields.items() if len(v) == 1}
                for p, fields in parts.items()
            }
            base = dimensions.get(None, {})
            section = {k: v for k, v in base.items() if k in ("幅", "せい", "厚さ")}
            required = {"厚さ"} if kind == "厚さ" else {"幅", "せい"}
            positions = {
                pos: {**section, **{k: v for k, v in fields.items() if k in required}}
                for pos, fields in dimensions.items() if pos is not None
            }
            ends = [p for p in positions if p != "中央"]
            value = {
                "符号": symbol,
                "原文の符号": original,
                "階": floor,
                "断面": section or None,
                "部材の種類": ("壁" if "壁" in str(title) else "スラブ")
                if kind == "厚さ"
                else kind,
            }
            state, check = "確定", "通った"
            reason, step = "リストの寸法欄から断面を読んだ", None
            if kind == "鉄骨":
                step, state, check = (None if table_role == "使う" else "3-2"), "不明", "未"
                reason = "鉄骨の仕様を型枠用の断面と区別する"
            elif floor_required and (floor is None or floor_conflict):
                step, state, check = "3-4", "不明", "通らない"
                reason = (
                    "階の欄と符号の添え字が食い違う"
                    if floor_conflict
                    else "階の欄と符号の添え字から階を読めない" if kind == "柱"
                    else "断面が使われる階を読めない"
                )
            elif conflict:
                step, state, check, reason = (
                    "3-2",
                    "不明",
                    "通らない",
                    "同じ断面の欄に違う寸法がある",
                )
            elif kind == "梁" and positions:
                end = positions[ends[0]] if ends else section
                middle = positions.get("中央", section)
                if any(p not in ("端部", "中央") for p in positions):
                    value["位置ごとの断面"] = positions
                unequal_ends = any(positions[p] != end for p in ends)
                if (
                    not unequal_ends
                    and required <= end.keys()
                    and required <= middle.keys()
                    and not required.intersection(
                        incomplete_parts[None].union(*(incomplete_parts[p] for p in positions))
                    )
                ):
                    scoped_details = [d for key, d in details.items()
                                      if isinstance(key, tuple) and key[0] == symbol
                                      and all(not limit or limit == wanted for limit, wanted in
                                              zip(key[1:], (scope.get("棟"), floor, scope.get("適用図"))))]
                    detail = dict(details.get(symbol, {}))
                    if scoped_details:
                        lengths = sorted({n for d in scoped_details for n in d["候補_mm"]})
                        detail.update({"端部長さ": lengths[0] if len(lengths) == 1 else None,
                                       "競合": lengths if len(lengths) > 1 else [],
                                       "頼った値": [n for d in scoped_details for n in d["頼った値"]]})
                    split = beam_parts(
                        end,
                        middle,
                        end_mm=base.get("端部長さ"),
                        detail_end_mm=detail.get("端部長さ"),
                        detail_conflicts=detail.get("競合", ()),
                        middle_mm=base.get("中央長さ"),
                        clear_span_mm=base.get("内法長さ", detail.get("内法長さ")),
                    )
                    value.update(split)
                    if "断面" not in split:
                        value["断面"] = None
                    state, check = split["状態"], split["確かめ"]
                    if split["確認が要る"]:
                        step, reason = "3-3", "端部の長さの根拠が足りないか、長さが食い違う"
                    depends.extend(detail.get("頼った値", ()))
                else:
                    if not unequal_ends:
                        value.update({"端部": end, "中央": middle})
                    state, step, check, reason = (
                        "不明",
                        "3-2",
                        "通らない",
                        "両端の断面が異なる" if unequal_ends else "端部か中央の断面が足りない",
                    )
            elif not required <= section.keys() or required.intersection(incomplete_parts[None]):
                step, state, check, reason = (
                    "3-2",
                    "不明",
                    "通らない",
                    "断面の見出しか寸法を読めない",
                )

            if state == "仮" and check == "未" and step is None:
                reason = "内法の長さが未入力で中央の長さを確かめられない"
            bbox = s1.union_box([c.bbox_pt for *_, c, _, _ in values])
            query_id = None
            if step == "3-2" and waiting and not conflict:
                query_id = next(iter(waiting))
                reason = "升目の寸法を読めないため回答待ち"
            elif step:
                query_id = f"Q-{number}-{step}"
                candidates = (
                    list(
                        dict.fromkeys(
                            f for explicit, suffix, *_ in values for f in (explicit, suffix) if f
                        )
                    )
                    if step == "3-4"
                    else list(dict.fromkeys(h for _, _, _, _, h, *_ in values if h))
                )
                if step == "3-3":
                    candidates = (
                        [value["端部の長さ"]] if value.get("端部の長さ") is not None else []
                    )
                questions.append(
                    _question(step, query_id, target, reason, page, bbox, candidates=candidates)
                )
            record = _record(
                number,
                target,
                {**value, **scope},
                state,
                "リスト",
                reason,
                page,
                bbox=bbox,
                check=check,
                depends=dict.fromkeys([table_number, *([f"{prefix}-role"] if table_role else []), *depends]),
                question=query_id,
                rules=("D16", "D34") if kind == "梁" else ("D16", "D41"),
            )
            if waiting:
                record["待っている升目の問い"] = list(waiting)
            if role_wait:
                record["表の役目の確認待ち"] = role_wait
                if state == "確定":
                    record.update({"状態": "仮", "確かめ": "未", "問いの番号": role_wait,
                                   "理由": "リストの寸法を読んだ。表の役目か境界の確認待ち"})
            records.append(record)
            if kind != "鉄骨" or table_role != "使う":
                entries.append(record)
    if not by_symbol:
        reason = "表の行・列から符号を結び付けられない"
        qid = f"Q-{prefix}-3-2"
        questions.append(
            _question(
                "3-2", qid, "表の符号", reason, page, table.bbox_pt, stops="この表"
            )
        )
        records.append(_record(f"{prefix}-heading", "表の符号の見出し", None, "不明", table.method,
                               reason, page, bbox=table.bbox_pt, check="通らない",
                               depends=[table_number], question=qid))

    for cell in table.physical_cells():
        if cell.text and cell not in used:
            shelf = _record(
                f"{cell_numbers[cell]}-shelf",
                "仕分け前の升目の文字",
                cell.text,
                "仮",
                "文字",
                "ここで使わない升目を棚に置いた",
                page,
                bbox=cell.bbox_pt,
                depends=[cell_numbers[cell]],
                rules=("D16", "D67"),
            )
            shelf["仮置き"] = {
                "読んだ段と手": "S3 3-1",
                "最初の読み": cell.text,
                "使う段の手": None,
                "後の読み": None,
                "行き先": "未定",
                "出どころが別か": None,
            }
            records.append(shelf)
    return entries, len(unread)


def list_pages(s0_truth, s1_pages):
    """段 1 の採用版と頁・図の役目で、段 0 の頁を選ぶ。"""
    source = {p["page"]: p for p in s0_truth["pages"]}
    role = _SETTINGS["list_role"]
    for row in s1_pages:
        intake = source.get(row["page"])
        if intake is None or row.get("版の保留"):
            continue
        regions = [f for f in (row.get("図") or ()) if f.get("役目") == role and f.get("bbox_pt")
                   and (f.get("読む") is not False or f.get("答え待ち"))]
        if row.get("使う") is False:
            regions = [f for f in regions if f.get("数量用に復帰")]
            if not regions:
                continue
        else:
            regions.extend({
                "bbox_pt": block["bbox_pt"], "図名": block.get("title"),
                "number": block["number"], "受付の塊": True,
            } for block in intake.get("blocks", ()) if block.get("bbox_pt")
                and block.get("block_kind") == "表の罫線だけ")
        if row.get("役目") == role or regions:
            yield intake, row, regions


def _deduplicate(entries, records, questions):
    grouped = defaultdict(list)
    for entry in entries:
        value = entry["値"]
        original = value.get("原文の符号") or value["符号"]
        grouped[value["符号"], original, value["階"], value.get("棟"), value.get("適用図")].append(entry)
    result = []
    for (symbol, original, floor, building, figure), candidates in grouped.items():
        by_role = [r for r in candidates if not r.get("表の役目の確認待ち")]
        if any(r["状態"] == "確定" for r in by_role):
            # 仮の出典は個々の記録に残す。確認済みの出典がある場合の競合には使わない。
            candidates = by_role
        with_dimensions = [
            r for r in candidates
            if any(r["値"].get(k) for k in ("断面", "端部", "中央"))
            or any((r["値"].get("位置ごとの断面") or {}).values())
        ]
        if with_dimensions:
            # 符号の参照だけを持つ図も記録には残す。寸法の競合は寸法がある出典で判定する。
            candidates = with_dimensions
        if len(candidates) == 1:
            result.extend(candidates)
            continue
        first, *other = candidates
        first_value = {k: v for k, v in first["値"].items() if k != "原文の符号"}
        if all({k: v for k, v in r["値"].items() if k != "原文の符号"} == first_value
               and r["状態"] == first["状態"] for r in other):
            result.append(first)
            continue
        anchor = first["根拠の位置"]
        number = f"{first['番号']}-conflict"
        reason = "同じ符号と階の断面の読みがそろわない"
        questions.append(
            _question(
                "3-2",
                f"Q-{number}",
                first["対象"],
                reason,
                anchor["頁"],
                anchor.get("bbox_紙pt"),
                candidates=[r["値"] for r in candidates],
            )
        )
        entry = _record(
            number,
            first["対象"],
            {"符号": symbol, "原文の符号": original, "階": floor, "棟": building, "適用図": figure,
             "断面": None, "候補": [r["値"] for r in candidates]},
            "不明",
            "リスト",
            reason,
            anchor["頁"],
            bbox=anchor.get("bbox_紙pt"),
            check="通らない",
            depends=[r["番号"] for r in candidates],
            question=f"Q-{number}",
        )
        records.append(entry)
        result.append(entry)
    return result


TABLE_ROLE_CHOICES = ("使う", "使わない")


def _recover_pointed_tables(raw, boxes, tables):
    """指した範囲を一件ずつ読み、升目の回収が止まった箇所を数える。"""
    recovered, inspections = [], []
    occupied = [table.bbox_pt for table, _ in tables]
    for bounds in boxes:
        box = tuple(bounds)
        horizontal, vertical = _rails(raw, box)
        words = [w for w in raw.words if _inside(box, *_centre(w))]
        headings = sum(_HEADINGS.get(_norm(w["text"])) in ("符号", "階", "断面", "幅", "せい", "厚さ") for w in words)
        found = find_tables(raw, box, keep_unknown_header=True)
        overlaps = 0
        for table in found:
            x, y, u, v = table.bbox_pt
            if any(_inside(previous, (x + u) / 2, (y + v) / 2) or
                   _inside(table.bbox_pt, (previous[0] + previous[2]) / 2, (previous[1] + previous[3]) / 2)
                   for previous in occupied):
                overlaps += 1
                continue
            recovered.append(table)
            occupied.append(table.bbox_pt)
        reasons = []
        if overlaps:
            reasons.append("既読の表と重なる")
        if not found:
            if not headings:
                reasons.append("見出しを読めない")
            else:
                reasons.append("見出しと升目の対応を確かめられない")
            closed_grid = any(t.method == "線" for t in find_tables(raw, box, has_heading=lambda _: True))
            if not closed_grid:
                reasons.append("罫線から閉じた升目を組めない")
        inspections.append({"範囲_紙pt": bounds, "横の罫線": len(horizontal), "縦の罫線": len(vertical),
                            "見出し": headings, "新しい表": len(found) - overlaps, "既読の表と重なる": overlaps,
                            "理由": reasons})
    return recovered, inspections


def _take_table_role(q, submitted, table, number, page, upstream, title, records):
    """表の役目の採否を寸法の検算から分離して保存する。"""
    if submitted is None:
        return None
    if not isinstance(submitted, dict) or submitted.get("選んだ") not in TABLE_ROLE_CHOICES:
        q["受けなかった答え"] = "この表を使うか使わないかを選んでください"
        return None
    bounds = submitted.get("範囲_紙pt", list(table.bbox_pt))
    if (not isinstance(bounds, (list, tuple)) or tuple(bounds) != table.bbox_pt
            or submitted.get("表", number) != number
            or ("指した" in submitted and submitted["指した"] != [list(table.bbox_pt)])):
        q["受けなかった答え"] = "答えが指す表の番号か範囲が問いと一致しません"
        return None
    chosen, who = submitted["選んだ"], s1.answer_author(submitted)
    excluded = chosen == "使わない"
    kind = _kind(title, table)
    route = ("型枠用の断面の出典から除外" if excluded else
             "鉄骨の仕様として参照" if kind == "鉄骨" else "寸法を確かめる")
    q.update({"状態": "閉じた", "答え": submitted, "答えた人": who,
              "答えの範囲": {"表": number, "範囲_紙pt": list(table.bbox_pt)}})
    records.append(_record(f"{number}-role", "表の役目",
                           {"表": number, "役目": chosen, "答えた人": who, "行き先": route},
                           "確定", "人", route, page, bbox=table.bbox_pt, check="通った",
                           depends=upstream, question=q["番号"]))
    return chosen


def run_lists(s0_truth, s1_pages, raw_by_page, *, beam_details=None, answers=None,
              role_questions=(), parts=None):
    """段 0・1 の記録と、その頁の段 0 生データで、3-1〜3-5 の記録・件数を作る。

    生データは s0.extract_pages の戻り値。beam_details は別資料の明示寸法と記録番号。
    upstream の入力への書き込みやサービスの呼び出しは行わない。
    """
    pages, records, questions, entries = [], [], [], []
    answers = answers or {}
    tag = str(s0_truth["source_sha256"])[:12]
    upstream_questions = {q["番号"]: q for q in role_questions if q["状態"] != "閉じた"}
    linked_role_questions = set()
    for intake, row, regions in list_pages(s0_truth, s1_pages):
        page_number = intake["page"]
        drawing = row.get("図番") or f"頁 {page_number}"
        prefix = f"S3-{tag}-p{page_number}"
        raw = raw_by_page.get(page_number)
        considered = (
            raw is not None
            and not raw.error
            and not intake.get("unread")
            and not intake.get("error")
        )
        tables, problems = [], []
        raw_number = s0.page_record_number(s0_truth, intake, "raw")
        role_number = f"S1-{tag}-p{page_number}-role"
        list_page = row.get("役目") == _SETTINGS["list_role"] and row.get("使う") is not False
        page_confirmed = list_page and row.get("役目の状態", "確定") == "確定"

        def owner_at(table):
            x, y, u, v = table.bbox_pt
            return next((f for f in regions if _inside(
                f["bbox_pt"], x, y
            ) and _inside(f["bbox_pt"], u, v)), {})

        def scan(bounds, issues):
            if parts is None:
                return find_tables(raw, bounds, problems=issues, keep_unknown_header=True)

            def calculate():
                problems = []
                found = find_tables(raw, bounds, problems=problems, keep_unknown_header=True)
                return {"表": [asdict(table) for table in found], "問題": problems}, ()

            result = parts.calculate(f"{prefix}:罫線:{bounds}", [raw_number], [bounds, considered], calculate)
            issues.extend(tuple(box) for box in result["問題"])
            return [Table(tuple(row["bbox_pt"]), row["method"], row["rows"], row["columns"],
                          tuple(Cell(cell["row"], cell["column"], tuple(cell["bbox_pt"]), cell["text"])
                                for cell in row["cells"]), tuple(row["slots"])) for row in result["表"]]

        if considered:
            seen = set()
            for owner in regions:
                box = tuple(owner["bbox_pt"])
                local_problems = []
                found = scan(box, local_problems)
                problems.extend(local_problems)
                if not found and not local_problems and not owner.get("受付の塊"):
                    problems.append(box)
                for table in found:
                    if table.bbox_pt not in seen:
                        seen.add(table.bbox_pt)
                        tables.append((table, owner))
            if list_page:
                fallback_problems = []
                for table in scan(None, fallback_problems):
                    x, y, u, v = table.bbox_pt
                    if table.bbox_pt in seen or any(
                        _inside(known.bbox_pt, (x + u) / 2, (y + v) / 2) for known, _ in tables
                    ):
                        continue
                    tables.append((table, owner_at(table)))
                problems.extend(box for box in fallback_problems if not any(
                    _inside(table.bbox_pt, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
                    for table, _ in tables
                ))
            problems = list(dict.fromkeys(tuple(b) for b in problems))
            problems = [
                box for box in problems
                if not any(_inside(table.bbox_pt, *box[:2]) and _inside(table.bbox_pt, *box[2:])
                           for table, _ in tables)
            ]
            tables.sort(key=lambda pair: (pair[0].bbox_pt[1], pair[0].bbox_pt[0]))
        if problems or not tables:
            reason = (
                "表の罫線と文字の並びから升目を決められない"
                if considered
                else "この頁の線と文字を読めない"
            )
            size = raw.size if raw and all(raw.size) else intake.get("size_pt")
            for index, bbox in enumerate(problems or [[0, 0, *size] if size else None], 1):
                qid = f"Q-{prefix}-3-1-{index}"
                stops = "この表" if problems else "この頁"
                q = _question("3-1", qid, "表の升目", reason, drawing, bbox, stops=stops)
                submitted = answers.get(qid)
                if submitted is not None:
                    boxes = submitted.get("指した") if isinstance(submitted, dict) else None
                    if not considered:
                        q["受けなかった答え"] = "この頁の線と文字を読めないため範囲を確認できません"
                    elif not (bbox and isinstance(boxes, list) and boxes and all(
                        isinstance(b, (list, tuple))
                        and len(b) == 4
                        and all(type(n) in (int, float) and math.isfinite(n) for n in b)
                        and bbox[0] <= b[0] < b[2] <= bbox[2]
                        and bbox[1] <= b[1] < b[3] <= bbox[3]
                        for b in boxes
                    )):
                        q["受けなかった答え"] = "表示した範囲内で表の境目を指してください"
                    else:
                        recovered, inspections = _recover_pointed_tables(raw, boxes, tables)
                        q["指定範囲の再検算"] = inspections
                        if recovered and all(r["新しい表"] for r in inspections):
                            answer_number = f"{qid}-answer"
                            who = s1.answer_author(submitted)
                            tables.extend((table, {**owner_at(table), "境界の記録": answer_number}) for table in recovered)
                            q.update({"状態": "閉じた", "答え": submitted, "答えた人": who})
                            records.append(_record(answer_number, "人が指した表の範囲",
                                                   {"範囲_紙pt": boxes, "答えた人": who, "範囲別の検算": inspections},
                                                   "確定", "人", "指定範囲から升目を再計算", drawing, bbox=bbox,
                                                   check="通った", depends=[raw_number, role_number], question=qid))
                        else:
                            q["受けなかった答え"] = "・".join(dict.fromkeys(
                                reason for inspection in inspections for reason in inspection["理由"]
                            ))
                questions.append(q)
                if q["状態"] == "閉じた":
                    continue
                records.append(
                    _record(
                        f"{prefix}-grid-unread-{index}",
                        "表の升目",
                        None,
                        "不明",
                        "線",
                        reason,
                        drawing,
                        bbox=bbox,
                        check="通らない",
                        depends=[raw_number, role_number],
                        question=qid,
                    )
                )
        page_entries, unread = [], 0
        question_start = len(questions)
        record_start = len(records)
        for i, (table, owner) in enumerate(tables, 1):
            table_prefix = f"{prefix}-t{i}"
            upstream = [raw_number, role_number]
            if boundary := owner.get("境界の記録"):
                upstream.append(boundary)
            figure = owner.get("number")
            if figure:
                upstream.append(f"{figure}-split")
            # 役目を確認済みのリスト頁は表そのものの罫線で範囲を検証できる。
            # 混在頁では部分図の役目と境界の確認を待つ。
            confirmed = (page_confirmed or (
                bool(owner) and not owner.get("受付の塊")
                and owner.get("役目の状態", "確定") == "確定"
                and owner.get("読む") is not False and not owner.get("答え待ち")
            ))
            role_wait = None
            table_role = None
            title = owner.get("図名") or row.get("図名")
            if not confirmed:
                page_pending = not row.get("役目") or (
                    list_page and row.get("役目の状態") == "仮"
                )
                page_question = f"Q-{role_number}"
                role_wait = (owner.get("答え待ち") or row.get("答え待ち") or row.get("図名の問い")
                             or (page_question if page_pending else f"Q-{table_prefix}-role"))
                upstream_q = upstream_questions.get(role_wait)
                if role_wait not in linked_role_questions:
                    if upstream_q:
                        q = dict(upstream_q)
                    elif role_wait == page_question:
                        q = s1.question(
                            role_wait, "頁の役目", drawing, "この頁はどの図ですか",
                            "表の役目か境界の確認待ち", candidates=[*s1.Q2_CHOICES[:-1], s1.ROLE_NONE],
                            stops="この頁", form="I3",
                        )
                        q.update({"頁": page_number, "範囲_pt": table.bbox_pt})
                        s1.attach_contract(q, {page_number: raw.size})
                    elif role_wait == f"Q-{table_prefix}-role":
                        q = _question(
                            "3-2", role_wait, "表の役目", "表の役目か境界の確認待ち",
                            drawing, table.bbox_pt, stops="この表", candidates=TABLE_ROLE_CHOICES,
                        )
                        q.update({"問い": "この範囲を部材の断面リストとして使いますか",
                                  "表": table_prefix, "図": [figure] if figure else []})
                        table_role = _take_table_role(q, answers.get(role_wait), table, table_prefix,
                                                      drawing, upstream, title, records)
                        if table_role:
                            upstream.append(f"{table_prefix}-role")
                            role_wait = None
                    else:
                        q = _question("3-2", role_wait, "表の境界か役目",
                                      "この表が待つ上流の問いを確かめる", drawing, table.bbox_pt, stops="この表")
                        if role_wait in answers:
                            q["受けなかった答え"] = "上流で発行された問いと対象の範囲を確かめてください"
                    questions.append(q)
                    linked_role_questions.add(q["番号"])
            scope = {key: val for key, val in {
                "棟": owner.get("棟") or row.get("棟"),
                "適用図": owner.get("適用図") or row.get("適用図"),
            }.items() if val}
            found, failed = _read_table(
                table,
                table_prefix,
                drawing,
                title,
                beam_details or {},
                records,
                questions,
                upstream,
                scope,
                role_wait,
                table_role=table_role,
                owner=figure,
            )
            page_entries.extend(found)
            unread += failed
        page_entries = _deduplicate(page_entries, records, questions)
        for record in records[record_start:]:
            record["根拠の位置"]["頁番号"] = page_number
        for question in questions[question_start:]:
            question.setdefault("頁番号", page_number)
        pages.append(
            {
                "page": page_number,
                "drawing": drawing,
                "tables": len(tables),
                "cells": sum(len(t.cells) for t, _ in tables),
                "unread_cells": unread,
                "unresolved_tables": len(problems),
                "sections": [sum(r["状態"] == "確定" for r in page_entries), len(page_entries)],
            }
        )
        entries.extend(page_entries)

    issued = {q["番号"] for q in questions}
    for number, submitted in answers.items():
        match = re.fullmatch(rf"Q-S3-{re.escape(tag)}-p(\d+)-(t\d+-role|3-1-\d+)", number)
        if not match or number in issued:
            continue
        is_role = match[2].endswith("-role")
        q = _question("3-2" if is_role else "3-1", number, "表の役目" if is_role else "表の升目",
                      "今の原図と上流の記録から、対応する問いを見つけられない",
                      f"p{match[1]}", stops="なし", candidates=TABLE_ROLE_CHOICES if is_role else ())
        q.update({"状態": "受けない", "頁番号": int(match[1]), "答え": submitted,
                  "受けなかった答え": "現在の表の番号と範囲を確かめてから答えてください"})
        questions.append(q)
    return {
        "pages": pages,
        "records": records,
        "sections": _deduplicate(entries, records, questions),
        "questions": questions,
    }


_SPLIT = _SETTINGS["split_tag"]


def _word_size(word):
    return word.get("size") or (word["bbox"][3] - word["bbox"][1])


def _follows(head, other):
    """other が head の斜めの並びの続きに接しているか。接していれば (向き deg, 'after'|'before')。
    条件は図の形だけ: 箱どうしが文字の高さの touch_share 以内で接し、x の重なりが overlap_share 以内
    （前の文字の終わりと次の文字の始まり）、中心を結ぶ向きが水平でも垂直でもない。"""
    a, b = head["bbox"], other["bbox"]
    size = max(_word_size(head), 1e-6)
    gap_x = max(a[0], b[0]) - min(a[2], b[2])
    gap_y = max(a[1], b[1]) - min(a[3], b[3])
    if gap_x > _SPLIT["touch_share"] * size or gap_y > _SPLIT["touch_share"] * size:
        return None
    if -gap_x > _SPLIT["overlap_share"] * size:
        return None
    (ax, ay), (bx, by) = _centre(head), _centre(other)
    dx, dy = bx - ax, by - ay
    if dx == 0:
        return None
    angle = math.degrees(math.atan2(dy if dx > 0 else -dy, abs(dx)))
    if not _SPLIT["min_angle_deg"] <= abs(angle) <= _SPLIT["max_angle_deg"]:
        return None
    # 文字の向き（字形の並びで決めた h／v）が同じで、並びの向きと食い違わない切れ端だけを同じ札の続きとする。
    # h は 45 度より寝ている並び・v は 45 度より立っている並び（境は dir_margin_deg だけ余裕を見る）
    margin = _SPLIT["dir_margin_deg"]
    if head.get("dir") != other.get("dir") or not (
        (head.get("dir") == "h" and abs(angle) <= 45 + margin)
        or (head.get("dir") == "v" and abs(angle) >= 45 - margin)
    ):
        return None
    return angle, ("after" if dx > 0 else "before")


def split_tag_tails(words):
    """斜めの札の文字が取り出しで割れた時の続きを見分ける。符号の語の隣に、同じ並びの上で続く切れ端があるものだけ。
    戻り値は (つなぐ, 不明, 切れ端の番号の集合)。語の番号・並びは変えない。
      つなぐ[i] = {"原文", "番号": [i, j, ...], "角度": 紙面の向き deg, "bbox": 全体の外接の箱}
      不明[i]   = 理由（向きや大きさが合わない・続きが複数・前にも続く等でつなげるか決められない）"""
    joined, unclear, tails = {}, {}, set()
    heads = [i for i, w in enumerate(words) if _symbol_tokens(w["text"])]
    if not heads:
        return joined, unclear, tails
    cell = 10.0
    index = defaultdict(list)
    for i, w in enumerate(words):
        index[int(w["bbox"][0] // cell), int(w["bbox"][1] // cell)].append(i)

    def near(i):
        w, found = words[i], []
        reach = _SPLIT["touch_share"] * _word_size(w) + 2.0
        x0, y0, x1, y1 = w["bbox"][0] - reach, w["bbox"][1] - reach, w["bbox"][2] + reach, w["bbox"][3] + reach
        for cx in range(int(x0 // cell) - 1, int(x1 // cell) + 2):
            for cy in range(int(y0 // cell) - 1, int(y1 // cell) + 2):
                for j in index.get((cx, cy), ()):
                    if j != i and (hit := _follows(w, words[j])):
                        found.append((j, *hit))
        return sorted(set(found))

    for i in heads:
        around = near(i)
        if not around:
            continue
        before = [f for f in around if f[2] == "before"]
        after = [f for f in around if f[2] == "after"]
        if before:
            unclear[i] = "符号の文字の手前にも斜めに続く文字がある"
            continue
        chain, angles, reason = [i], [], None
        current, options = i, after
        while options and reason is None:
            if len(options) > 1:
                reason = "斜めの続きが複数あり、どれが続きか決められない"
                break
            j, angle, _ = options[0]
            prev = words[current]
            ratio = _word_size(words[j]) / max(_word_size(prev), 1e-6)
            if not (_SPLIT["size_ratio"] <= ratio <= 1 / _SPLIT["size_ratio"]):
                reason = "斜めに続く文字の大きさが符号の文字と合わない"
            elif _symbol_tokens(words[j]["text"]):
                reason = "斜めに続く文字がそれ自身で符号の形をしている"
            elif angles and abs(angle - angles[-1]) > _SPLIT["max_turn_deg"]:
                reason = "斜めの並びの向きが途中で変わる"
            elif len(chain) >= _SPLIT["max_pieces"]:
                reason = "続く切れ端が多すぎる"
            if reason:
                break
            chain.append(j)
            angles.append(angle)
            current = j
            options = [f for f in near(j) if f[2] == "after" and f[0] not in chain]
        if reason:
            unclear[i] = reason
            continue
        boxes = [words[k]["bbox"] for k in chain]
        joined[i] = {
            "原文": "".join(words[k]["text"] for k in chain),
            "番号": chain,
            "角度": round(sum(angles) / len(angles), 1),
            "bbox": [min(b[0] for b in boxes), min(b[1] for b in boxes),
                     max(b[2] for b in boxes), max(b[3] for b in boxes)],
        }
        tails.update(chain[1:])
    return joined, unclear, tails
