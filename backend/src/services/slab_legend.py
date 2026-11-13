"""床板の天端の凡例（網掛け）を読む（2026-11-13・反省の台帳 12 の次の段・案 B）。AI を使わない（費用 0）。

伏図の注記「スラブ天端は、下記による」の凡例（箱の柄＝白・破線の斜線・実線の斜線と、その右の値「2FL-10」など）を読み、
頁の網掛けを荒い升目にして残す。見張り（watches/slab_legend.py）が、床板の外形の内側の升目から凡例の値を引く。

- 凡例の見出しと値は、取込と同じ語（{"text", "bbox_2d"}・頁に対する割合）から読む（legend_rows）
- 柄は、凡例の見出しのある頁だけ pdftocairo で線にし（頁を 1 枚ずつ・時間の上限・大きさの上限・一時の場所は片付ける）、
  SVG を流し読みして（iterparse・読んだ要素は捨てる）細い斜線（45°・135°）だけを拾う（read_page_hatch）
- 凡例の箱の中の斜線で柄を決める: 無ければ白、長い線があれば実線の斜線、短い線だけなら破線の斜線
- 升目は、その升目の中を通る斜線だけで柄を決める（まわりの升目の線を混ぜない。A3 に縮めた 1/400 の図では 1m が約 7pt で、
  まわりを混ぜると小さな床板に隣の網掛けが入る。2026-11-13 岐阜の 2 階で 2 枚を取り違えた）
- 拾わない物: 凡例の箱の中の線より太い線・斜線でない線（点・交差の柄の横線や縦線）・塗りの柄（PDF の pattern）・画像。
  凡例の箱に線の柄が無い（塗りの柄・画像の網掛け）・柄が 2 つ以上同じ・横線や縦線の柄・塗りの箱・値が読めない頁は
  「取れない範囲」（error に理由）
- 凡例のほかの天端の書き方（「( )内の値は、1FL からのスラブ天端を示す」の定め・引出線の「(スラブ天端 2FL-1780)」・
  「水上／水下スラブ天端」）も、頁ごとに文と位置だけ残す（notes）。見張りは、その頁では推奨を外す・近くの床板を別に聞く
- 製品の答えの棚の道具（docs/verification/answer-shelf/slab_hatch_check.py）とは別に書いた（棚の道具を import しない）
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

HEADING_PATTERN = re.compile(r"スラブ天端.*下記")
VALUE_PATTERN = re.compile(r"^(\d*[A-Z]*FL)([-+±])([\d,]+)$")
PDFTOCAIRO_TIMEOUT_SECONDS = 60         # 頁ごとの時間の上限
MAX_SVG_BYTES = 50 * 1024 * 1024        # 頁ごとの SVG の大きさの上限
MAX_SEGMENTS = 300_000                  # 頁ごとに数える線分の上限（超えたら取れない範囲）
LONG_PT = 2.5                           # これ以上の長さの斜線は実線の一部（短い線は破線）
DEFAULT_THIN_PT = 0.2                   # 凡例の箱に斜線が無い時の、細い線の太さの上限
CELL_PT = 6.0                           # 升目の大きさ（升目の柄は、その升目の中を通る斜線だけで決める）
PIECE_PT = 1.0                          # 斜線を升目に振り分ける刻み
DOMINANT = 0.75                         # 向き・実線か破線かを決める割合（長さの合計で）
NOTE_DEFINITION = re.compile(r"スラブ天端を示す")              # 「( )内の値は、1FLからのスラブ天端を示す」の定め
NOTE_VALUE_WORD = re.compile(r"\d*[A-Z]*FL[-+±][\d,]+")         # 引出線の「(スラブ天端 2FL-1780)」の値の語
MAX_NOTES = 20
# 柄 = 斜線の向き（45＝右下がり・135＝右上がり・x＝交差）と、実線・破線・まじり（実線と破線が交互）の組。白は 0
FAMILIES = ("45", "135", "x")
KINDS = ("solid", "dashed", "mixed")
CODES = {"blank": 0, **{f"{f}-{k}": 1 + i * len(KINDS) + j for i, f in enumerate(FAMILIES) for j, k in enumerate(KINDS)}}
NAMES = {code: name for name, code in CODES.items()}
_NUMBER = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).replace(" ", "").replace("　", "")


def _lines(words: list[dict]) -> list[dict]:
    """語を行にまとめる（縦の中心が近い語・左から）。行 = {"text", "box": [x0, y0, x1, y1]}"""
    items = sorted((w for w in words if isinstance(w.get("bbox_2d"), (list, tuple)) and len(w["bbox_2d"]) == 4),
                   key=lambda w: ((w["bbox_2d"][1] + w["bbox_2d"][3]) / 2, w["bbox_2d"][0]))
    lines: list[list[dict]] = []
    for word in items:
        y = (word["bbox_2d"][1] + word["bbox_2d"][3]) / 2
        height = max(word["bbox_2d"][3] - word["bbox_2d"][1], 1e-6)
        if lines:
            last = lines[-1][-1]["bbox_2d"]
            if abs((last[1] + last[3]) / 2 - y) <= height * 0.5:
                lines[-1].append(word)
                continue
        lines.append([word])
    out = []
    for group in lines:
        group.sort(key=lambda w: w["bbox_2d"][0])
        # 同じ高さでも、大きく空いた所で分ける（凡例の値の右に並ぶ別の注記を、値の行に連ねない）
        parts: list[list[dict]] = [[group[0]]]
        for word in group[1:]:
            previous = parts[-1][-1]["bbox_2d"]
            height = max(previous[3] - previous[1], word["bbox_2d"][3] - word["bbox_2d"][1], 1e-6)
            if word["bbox_2d"][0] - previous[2] > max(0.008, height * 2):
                parts.append([word])
            else:
                parts[-1].append(word)
        for part in parts:
            box = [min(w["bbox_2d"][0] for w in part), min(w["bbox_2d"][1] for w in part),
                   max(w["bbox_2d"][2] for w in part), max(w["bbox_2d"][3] for w in part)]
            out.append({"words": part, "box": box})
    return out


def slab_top_notes(lines: list[dict]) -> list[dict]:
    """凡例のほかに床板の天端を示す文（定め・引出線の値・水上／水下）。{"text", "kind", "box"}（割合）を最大 MAX_NOTES。
    kind: "definition"（「( )内の値は、1FLからのスラブ天端を示す」）・"local"（「(スラブ天端 2FL-1780)」など）。
    引出線の注記の範囲は「天端」の語と、前後 2 語の中の値の語だけ（同じ高さに並ぶ梁の符号を含めない）"""
    out = []
    for line in lines:
        words = line["words"]
        texts = [_norm(w.get("text")) for w in words]
        text = "".join(texts)
        if "スラブ天端" not in text or HEADING_PATTERN.search(text):
            continue
        if NOTE_DEFINITION.search(text):
            sentence = re.search(r"^.*?スラブ天端を示す。?", text)
            out.append({"text": (sentence.group(0) if sentence else text)[:40], "kind": "definition",
                        "box": [round(v, 5) for v in line["box"]]})
            continue
        anchor = next((i for i, t in enumerate(texts) if "天端" in t), None)
        if anchor is None:
            continue
        near = sorted(range(max(anchor - 2, 0), min(anchor + 3, len(texts))), key=lambda j: abs(j - anchor))
        value = next((j for j in near if NOTE_VALUE_WORD.search(texts[j])), None)
        if value is None and not re.search(r"水上|水下", texts[anchor]):
            continue
        chosen = [words[anchor]] + ([words[value]] if value not in (None, anchor) else [])
        box = [min(w["bbox_2d"][0] for w in chosen), min(w["bbox_2d"][1] for w in chosen),
               max(w["bbox_2d"][2] for w in chosen), max(w["bbox_2d"][3] for w in chosen)]
        note = texts[anchor] + (f" {texts[value]}" if value not in (None, anchor) else "")
        out.append({"text": note[:40], "kind": "local", "box": [round(v, 5) for v in box]})
    return out[:MAX_NOTES]


def legend_rows(words: list[dict] | None) -> dict | None:
    """頁の語から凡例を探す。見出しが無ければ None。
    戻り値 {"heading": 文, "heading_box": [割合], "notes": [凡例のほかの天端の文],
           "rows": [{"text": "2FL-10", "datum": "2FL", "offset_m": -0.01, "box": [箱の範囲（割合）]}]}"""
    if not words:
        return None
    heading = None
    all_lines = _lines(words)
    for line in all_lines:
        text = "".join(_norm(w.get("text")) for w in line["words"])
        if HEADING_PATTERN.search(text):
            # 見出しの語だけの範囲（同じ高さのほかの注記を含めない）
            head_words = [w for w in line["words"] if re.search(r"スラブ|天端|下記|による", _norm(w.get("text")))]
            box = [min(w["bbox_2d"][0] for w in head_words), min(w["bbox_2d"][1] for w in head_words),
                   max(w["bbox_2d"][2] for w in head_words), max(w["bbox_2d"][3] for w in head_words)]
            heading = {"text": text, "box": box}
            break
    if heading is None:
        return None
    base = {"heading": heading["text"][:60], "heading_box": [round(v, 5) for v in heading["box"]],
            "notes": slab_top_notes(all_lines)}
    hx0, _hy0, _hx1, hy1 = heading["box"]
    # 値の行: 見出しの下（頁の高さの 8% まで）・見出しの左端の近く（頁の幅の 14% まで）の語だけで行を作る
    near = [w for w in words if isinstance(w.get("bbox_2d"), (list, tuple)) and len(w["bbox_2d"]) == 4
            and hy1 - 0.003 <= w["bbox_2d"][1] <= hy1 + 0.08 and hx0 - 0.005 <= w["bbox_2d"][0] <= hx0 + 0.14]
    lines = [(line, "".join(_norm(w.get("text")) for w in line["words"])) for line in _lines(near)]
    values = [(line, text, VALUE_PATTERN.match(text)) for line, text in lines if VALUE_PATTERN.match(text)]
    if not values:
        return {**base, "rows": []}
    column = min(line["box"][0] for line, _t, _m in values)
    tops = sorted(line["box"][1] for line, _t, _m in values)
    pitch = (tops[-1] - tops[0]) / (len(tops) - 1) if len(tops) > 1 else 0.01
    rows = []
    for line, text in lines:
        x0, y0, _x1, y1 = line["box"]
        match = VALUE_PATTERN.match(text)
        aligned = abs(x0 - column) <= 0.004 and tops[0] - 1.5 * pitch <= y0 <= tops[-1] + 2.2 * pitch
        if not match and not (aligned and text):
            continue
        row: dict[str, Any] = {"text": text[:30], "datum": None, "offset_m": None,
                               "box": [round(x0 - 0.022, 5), round(y0 - 0.0018, 5), round(x0 - 0.0013, 5),
                                       round(y1 + 0.0018, 5)]}
        if match:
            sign = -1 if match.group(2) == "-" else 1
            row.update(datum=match.group(1), offset_m=round(sign * int(match.group(3).replace(",", "")) / 1000, 4))
        rows.append(row)     # 数でない行（水勾配による など）は値なし。その柄の床板には値を入れずに聞く
    return {**base, "rows": rows}


# --- 線の読み（SVG の流し読み）---

def _matrix(text: str | None) -> tuple[float, ...]:
    match = re.match(r"\s*matrix\(([^)]*)\)", text or "")
    if not match:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    values = [float(v) for v in re.split(r"[ ,]+", match.group(1).strip()) if v]
    return tuple(values) if len(values) == 6 else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _compose(outer: tuple[float, ...], inner: tuple[float, ...]) -> tuple[float, ...]:
    a, b, c, d, e, f = outer
    A, B, C, D, E, F = inner
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)


def _apply(m: tuple[float, ...], x: float, y: float) -> tuple[float, float]:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def _diagonal(x0: float, y0: float, x1: float, y1: float) -> float | None:
    """45°・135° の線分なら長さ、そうでなければ None"""
    length = math.hypot(x1 - x0, y1 - y0)
    if length < 0.3:
        return None
    angle = round(math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180)
    return length if angle in (44, 45, 46, 134, 135, 136) else None


class HatchError(Exception):
    """網掛けを読めない理由（「取れない範囲」に出す文）"""


def _is_white(color: str) -> bool:
    text = color.strip().lower()
    if text in ("white", "#fff", "#ffffff"):
        return True
    parts = re.findall(r"([\d.]+)%", text)
    return len(parts) == 3 and all(float(v) >= 95.0 for v in parts)


def _segments(svg_path: Path, probe_boxes: list[list[float]] | None = None) \
        -> tuple[list[tuple[float, ...]], tuple[float, float], dict[str, int], dict[str, list]]:
    """SVG を流し読みし、斜線の候補を (x0, y0, x1, y1, 長さ, 太さ, 向き) で返す（長さは破線の指定があれば破線の長さ）。
    頁の大きさ（pt）と、塗りの柄・画像の数も返す。線分が上限を超えたら HatchError。
    probe_boxes（凡例の箱・頁に対する割合）があれば、箱ごとに、斜線でない線（横線・縦線の位置と太さ）と、
    白でない塗りの数も返す（凡例の柄が横線・縦線・塗りなら、斜線だけでは読めないので「取れない範囲」にする）。
    文字の形の定め（defs）の中は読まない"""
    stack: list[tuple[float, ...]] = [(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)]
    size = (0.0, 0.0)
    counts = {"pattern": 0, "image": 0, "segments": 0}
    found: list[tuple[float, ...]] = []
    probe = {"lines": [[] for _ in probe_boxes or []], "fills": [0 for _ in probe_boxes or []]}
    boxes_pt: list[list[float]] = []
    in_defs = 0
    for event, element in ET.iterparse(str(svg_path), events=("start", "end")):
        tag = element.tag.rsplit("}", 1)[-1]
        if event == "start":
            stack.append(_compose(stack[-1], _matrix(element.attrib.get("transform"))))
            if tag == "defs":
                in_defs += 1
            if tag == "svg" and size == (0.0, 0.0):
                view = [float(v) for v in re.split(r"[ ,]+", element.attrib.get("viewBox", "0 0 0 0").strip()) if v]
                if len(view) == 4:
                    size = (view[2], view[3])
                    # 凡例の箱は 1pt 内側だけを見る（箱の縁・隣の箱の縁を柄に数えない）
                    boxes_pt = [[b[0] * size[0] + 1.0, b[1] * size[1] + 1.0, b[2] * size[0] - 1.0, b[3] * size[1] - 1.0]
                                for b in probe_boxes or []]
            elif tag in ("pattern", "image"):
                counts[tag] += 1
            elif tag == "path" and not in_defs:
                stroked = element.attrib.get("stroke", "none") != "none"
                fill = element.attrib.get("fill", "none")
                m = stack[-1]
                tokens = re.findall(r"[MLCZ]|" + _NUMBER, element.attrib.get("d", ""))
                if fill != "none" and not _is_white(fill) and boxes_pt:
                    _probe_fill(tokens, m, boxes_pt, probe["fills"])
                if stroked and fill == "none":
                    scale = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
                    width = float(element.attrib.get("stroke-width") or 1.0) * scale
                    # 破線の指定（stroke-dasharray）で書かれた線は、破線の長さを線分の長さとみなす（短い線分の並びと同じ扱い）
                    dashes = [float(v) * scale for v in re.findall(_NUMBER, element.attrib.get("stroke-dasharray") or "")
                              if float(v) > 0]
                    dash = min(dashes) if dashes else None
                    i, cur, start = 0, None, None
                    while i < len(tokens):
                        token = tokens[i]
                        if token == "M" and i + 2 < len(tokens):
                            cur = start = _apply(m, float(tokens[i + 1]), float(tokens[i + 2]))
                            i += 3
                        elif token == "L" and i + 2 < len(tokens):
                            nxt = _apply(m, float(tokens[i + 1]), float(tokens[i + 2]))
                            if cur is not None:
                                counts["segments"] += 1
                                length = _diagonal(cur[0], cur[1], nxt[0], nxt[1])
                                if length is not None and dash is not None:
                                    length = min(length, dash)
                                if length is not None:
                                    family = 45.0 if (nxt[1] - cur[1]) * (nxt[0] - cur[0]) > 0 else 135.0
                                    found.append((cur[0], cur[1], nxt[0], nxt[1], length, width, family))
                                elif boxes_pt:
                                    _probe_line(cur, nxt, width, boxes_pt, probe["lines"])
                            cur = nxt
                            i += 3
                        elif token == "C" and i + 6 < len(tokens):
                            cur = _apply(m, float(tokens[i + 5]), float(tokens[i + 6]))
                            counts["segments"] += 1
                            i += 7
                        elif token == "Z":
                            cur = start
                            i += 1
                        else:
                            i += 1
                    if counts["segments"] > MAX_SEGMENTS:
                        raise HatchError(f"頁の線が多すぎる（{MAX_SEGMENTS:,} 本を超える）")
        else:
            if tag == "defs":
                in_defs -= 1
            stack.pop()
            element.clear()      # 読んだ要素は捨てる（大きな頁でも手元に溜めない）
    return found, size, counts, probe


def _probe_line(a: tuple[float, float], b: tuple[float, float], width: float, boxes: list[list[float]],
                out: list[list]) -> None:
    """凡例の箱の中の横線・縦線（("h", y, 太さ)・("v", x, 太さ)）を箱ごとに残す"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    if math.hypot(dx, dy) < 1.0:
        return
    if abs(dy) <= 0.02 * abs(dx):
        kind, position = "h", (a[1] + b[1]) / 2
    elif abs(dx) <= 0.02 * abs(dy):
        kind, position = "v", (a[0] + b[0]) / 2
    else:
        return
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    for index, (x0, y0, x1, y1) in enumerate(boxes):
        if x0 <= mx <= x1 and y0 <= my <= y1:
            out[index].append((kind, round(position, 2), width))


def _probe_fill(tokens: list[str], m: tuple[float, ...], boxes: list[list[float]], out: list[int]) -> None:
    """白でない塗りの外接の箱が、凡例の箱の中にあり、箱の 4 分の 1 以上を覆うなら、その箱の塗りの数を足す"""
    points = []
    i = 0
    while i < len(tokens):
        if tokens[i] in ("M", "L") and i + 2 < len(tokens):
            points.append(_apply(m, float(tokens[i + 1]), float(tokens[i + 2])))
            i += 3
        elif tokens[i] == "C" and i + 6 < len(tokens):
            points.append(_apply(m, float(tokens[i + 5]), float(tokens[i + 6])))
            i += 7
        else:
            i += 1
    if not points:
        return
    px0, py0 = min(p[0] for p in points), min(p[1] for p in points)
    px1, py1 = max(p[0] for p in points), max(p[1] for p in points)
    cx, cy = (px0 + px1) / 2, (py0 + py1) / 2
    for index, (x0, y0, x1, y1) in enumerate(boxes):
        inside_x0, inside_y0, inside_x1, inside_y1 = max(px0, x0), max(py0, y0), min(px1, x1), min(py1, y1)
        if x0 <= cx <= x1 and y0 <= cy <= y1 and inside_x1 > inside_x0 and inside_y1 > inside_y0 \
                and (inside_x1 - inside_x0) * (inside_y1 - inside_y0) >= 0.25 * (x1 - x0) * (y1 - y0):
            out[index] += 1


def _feature(items: list[tuple[float, float, bool]]) -> str:
    """斜線の刻み (長さ, 向き, 長い線か) の並びから柄の名前（"blank"・"135-solid" など）"""
    totals = {45.0: [0.0, 0.0], 135.0: [0.0, 0.0]}      # 向きごとの [長い線の長さの合計, 短い線の長さの合計]
    for length, family, is_long in items:
        totals[family][0 if is_long else 1] += length
    total = sum(sum(v) for v in totals.values())
    if total <= 0:
        return "blank"
    if sum(totals[45.0]) >= DOMINANT * total:
        family = "45"
    elif sum(totals[135.0]) >= DOMINANT * total:
        family = "135"
    else:
        family = "x"
    share = sum(v[0] for v in totals.values()) / total
    kind = "solid" if share >= DOMINANT else "dashed" if share <= 1 - DOMINANT else "mixed"
    return f"{family}-{kind}"


def _pieces(segment: tuple[float, ...], step: float):
    """線分を step ごとに刻んだ点（x, y, 刻みの長さ, 長い線か, 向き）。長い線か短い線かは線分全体の長さで決める"""
    x0, y0, x1, y1, length, _width, family = segment
    full = math.hypot(x1 - x0, y1 - y0)
    count = max(int(math.ceil(full / step)), 1)
    is_long = length >= LONG_PT
    for i in range(count):
        t = (i + 0.5) / count
        yield x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, length / count, is_long, family


def _pattern(segments: list[tuple[float, ...]], box_pt: list[float], thin: float) -> str:
    x0, y0, x1, y1 = box_pt
    items = []
    for segment in segments:
        if segment[5] > thin:
            continue
        for px, py, piece, is_long, family in _pieces(segment, 0.5):
            if x0 <= px <= x1 and y0 <= py <= y1:
                items.append((piece, family, is_long))
    return _feature(items)


def _grid(segments: list[tuple[float, ...]], size: tuple[float, float], thin: float) -> list[str]:
    """頁を CELL_PT 角の升目にし、升目ごとの柄の番号（CODES）を、行ごとに「番号x個数」の並びで返す。
    升目の柄は、その升目の中を通る斜線だけで決める（まわりの升目の線は混ぜない）"""
    cols, rows = max(int(math.ceil(size[0] / CELL_PT)), 1), max(int(math.ceil(size[1] / CELL_PT)), 1)
    bins: dict[tuple[int, int], list[tuple[float, float, bool]]] = {}
    for segment in segments:
        if segment[5] > thin:
            continue
        for px, py, piece, is_long, family in _pieces(segment, PIECE_PT):
            bins.setdefault((int(px // CELL_PT), int(py // CELL_PT)), []).append((piece, family, is_long))
    codes = {key: CODES[_feature(items)] for key, items in bins.items()}
    out = []
    for row in range(rows):
        runs: list[list[int]] = []
        for col in range(cols):
            code = codes.get((col, row), 0)
            if runs and runs[-1][0] == code:
                runs[-1][1] += 1
            else:
                runs.append([code, 1])
        out.append(",".join(f"{code}x{count}" for code, count in runs))
    return out


def _public(rows: list[dict]) -> list[dict]:
    """記録に残す凡例の行（箱の範囲は残さない）"""
    return [{k: v for k, v in row.items() if k != "box"} for row in rows]


def _other_marks(lines: list[tuple[str, float, float]], fills: int, thin: float) -> str | None:
    """凡例の箱（1pt 内側）の中の、斜線でない柄（細い横線か縦線が 3 本以上並ぶ・塗り）。
    箱の縁が内側に入っても 2 本までなので、柄に数えない"""
    if fills:
        return "塗り"
    for kind, name in (("h", "横線"), ("v", "縦線")):
        positions = {round(position * 4) / 4 for k, position, width in lines if k == kind and width <= thin}
        if len(positions) >= 3:
            return name
    return None


def read_page_hatch(pdf_path: Path, page: int, legend: dict) -> dict:
    """凡例のある 1 頁の網掛けを読む。戻り値は凡例（値と柄）と升目、または {"error": 理由}（取れない範囲）"""
    rows = legend.get("rows") or []
    head = {"heading": legend.get("heading"), "heading_box": legend.get("heading_box"), "notes": legend.get("notes") or []}
    if not rows:
        return {**head, "rows": [], "error": "凡例の値が読めない（「スラブ天端は、下記による」の下に値が無い）"}
    with tempfile.TemporaryDirectory(prefix="cad-hatch-") as directory:
        target = Path(directory) / "page.svg"
        try:
            subprocess.run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), str(pdf_path), str(target)],
                           check=True, timeout=PDFTOCAIRO_TIMEOUT_SECONDS, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return {**head, "rows": _public(rows), "error": f"頁の線を {PDFTOCAIRO_TIMEOUT_SECONDS} 秒で読み終えられない"}
        except (OSError, subprocess.SubprocessError) as exc:
            return {**head, "rows": _public(rows), "error": f"頁の線を読めない（{type(exc).__name__}）"}
        try:
            if not target.exists() or os.path.getsize(target) > MAX_SVG_BYTES:
                raise HatchError(f"頁の線が大きすぎる（{MAX_SVG_BYTES // (1024 * 1024)}MB を超える）"
                                 if target.exists() else "頁の線を書き出せない")
            segments, size, counts, probe = _segments(target, [list(row["box"]) for row in rows])
        except HatchError as exc:
            return {**head, "rows": _public(rows), "error": str(exc)}
        except ET.ParseError:
            return {**head, "rows": _public(rows), "error": "頁の線を読めない（SVG の形が壊れている）"}
    if size[0] <= 0 or size[1] <= 0:
        return {**head, "rows": _public(rows), "error": "頁の大きさが分からない"}
    boxes_pt = [[row["box"][0] * size[0], row["box"][1] * size[1], row["box"][2] * size[0], row["box"][3] * size[1]]
                for row in rows]
    # 細い線の太さ: 凡例の箱の中の斜線の太さ（無ければ既定）。これより太い線は網掛けとみなさない
    widths = [segment[5] for segment in segments
              for x0, y0, x1, y1 in boxes_pt
              if x0 <= (segment[0] + segment[2]) / 2 <= x1 and y0 <= (segment[1] + segment[3]) / 2 <= y1]
    thin = max(widths) * 1.5 if widths else DEFAULT_THIN_PT
    named = [dict(row, pattern=_pattern(segments, box, thin)) for row, box in zip(rows, boxes_pt)]
    patterns = [row["pattern"] for row in named]
    base = {**head, "rows": _public(named)}
    others = [(row["text"], mark) for row, lines, fills in zip(named, probe["lines"], probe["fills"])
              if (mark := _other_marks(lines, fills, thin))]
    if others:
        return {**base, "error": "凡例の柄に斜線でない柄がある（" + "・".join(f"{text} の{mark}" for text, mark in others)
                + "。横線・縦線・塗りの網掛けは読まない）"}
    if len(set(patterns)) != len(patterns):
        reason = "凡例の柄を線として見分けられない（同じ柄の行がある）"
        if counts["pattern"] or counts["image"]:
            reason += f"。塗りの柄 {counts['pattern']}・画像 {counts['image']} があり、線でない網掛けの見込み"
        return {**base, "error": reason}
    return {**base, "cell_pt": CELL_PT, "size": [round(size[0], 2), round(size[1], 2)], "thin": round(thin, 3),
            "grid": _grid(segments, size, thin), "segments": counts["segments"]}


def cell_codes(grid: list[str]) -> list[list[int]]:
    """升目の並び（「番号x個数」）を、行ごとの番号の並びに戻す"""
    out = []
    for line in grid:
        codes: list[int] = []
        for part in line.split(","):
            if "x" in part:
                code, count = part.split("x", 1)
                codes.extend([int(code)] * int(count))
        out.append(codes)
    return out
