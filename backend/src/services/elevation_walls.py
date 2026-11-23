"""軸組図の頁から、RC 壁の網掛けを通り・階・区間ごとに読む（2026-11-20・拾いこぼしを無くす 3 の読みの部品）。AI を使わない（費用 0）。

軸組図は壁の高さ・腰壁／垂壁／全高の別・開口が載る図（拾う物の一覧 P-W3〜P-W7・P-O1）。取込はこの頁を「断面」に仕分けて
飛ばしている。この部品は頁の線と文字から、凡例が「RC 壁」とする網掛けの範囲を、通り（軸組図の題）・階（FL の線の間）・
区間（隣り合う通り芯の間）ごとに mm で出す。部材は作らない。種類（腰壁・全高・垂壁）も決めない（上下の梁の下端・天端と
合わせて決める段は次。描き方の知識 37）。

物差しと出どころ（外れた時は「読まない」か「外した数を残す」側へ倒れる。黙って捨てない）:
| 物差し | 出どころ | 外れた時 |
|---|---|---|
| 網掛けの意味 | 凡例の行「[見本] 印は、RC壁を示す」の見本の中の斜めの線（向き・線の太さ）。見本は文字の左、文字の高さの 4 倍の中 | 凡例が無い・見本に網掛けが無い頁は読まない（理由を残す）。壁の見本と同じ向き・太さの線を持つ別の凡例があれば見分けられないので読まない |
| 軸組図の範囲 | 題「◯◯通」（「軸組図」の文字が同じ行）と、その下の行の通り芯の名前（同じ頭の文字の物 2 つ以上） | 通り芯が 2 つ未満の題は読まない（題を残す） |
| 階の線 | FL の名前（1FL・RFL など）の文字のすぐ下の、軸組図の幅の 3 割以上の水平線 | 線の無い階の名前は使わず、その階を挟む階を読まない（名前を残す）。推測の位置で埋めない |
| 縮尺（mm/pt） | 隣り合う通り芯の中央に書かれた寸法の文字 ÷ 通り芯の間隔の、頁全体の中央値。図枠の縮尺の文字（この頁の用紙の物）があれば 4% の中で合う時だけ採る | 寸法が無い・合わない頁は読まない（両方の値を残す） |
| 区間の網掛けのまとまり | 同じ階・区間の網掛けの線を、高さの重なる組に分け、組の中は網掛けの横の間隔の 1.5 倍より離れた所で分ける | 分けた結果をそのまま残す（まとめ方で数を捨てない） |

製品の答えの棚の道具（docs/verification/answer-shelf/elevation_wall_check.py）とは別に書いた（棚の道具を import しない）。
"""
from __future__ import annotations

import math
import os
import re
import statistics
import subprocess
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from src.services.wall_bands import (
    MAX_SVG_BYTES, MM_PER_PT_ON_PAPER, PDFTOCAIRO_TIMEOUT_SECONDS, PageLines, Segment, WallBandError, _lines_of,
    _weight_class, paper_size, scan_svg,
)

READER_VERSION = 1
LEGEND_LINE = re.compile(r"印は、?(.+?)を示す")
WALL_MEANING = re.compile(r"^(?:RC|鉄筋コンクリート)?壁$")   # 「ALC壁」「耐火壁」などは RC 壁でない
ELEVATION_TITLE = re.compile(r"^(.+?)通り?$")
ELEVATION_WORD = "軸組図"
GRID_NAME = re.compile(r"^([A-Z]{1,3})(\d{1,3}[a-z]?)$")
FLOOR_NAME = re.compile(r"^(B\d+FL|\d+FL|RFL|PHRFL|PH\d*FL)$")
DIMENSION = re.compile(r"^\d{1,2},\d{3}$|^\d{3,5}$")

LEGEND_SAMPLE_HEIGHTS = 4.0      # 見本を探す範囲: 文字の左、文字の高さの何倍まで
LEGEND_MIN_LINES = 2             # 網掛けとみなす同じ向きの線の数（1 本は矢印・記号の線と見分けられない）
ANGLE_TOLERANCE = 3.0            # 見本の中で同じ向きの群とみなす角度の差（°）
DRAWING_ANGLE_TOLERANCE = 6.0    # 図の中の網掛けを見本と同じ向きとみなす角度の差（°・見本 41° と図の中 45° の差を含む）
SCALE_AGREEMENT = 0.04           # 寸法の文字の縮尺と図枠の縮尺が合うとみなす差（wall_bands の図枠の照合と同じ 4%）
SCALE_SPREAD = 0.02              # 寸法の文字の縮尺を同じ群とみなす差
SCALE_MIN_DIMENSIONS = 3         # 縮尺を決める群の最少の寸法の数
SCALE_MIN_SHARE = 0.3            # 縮尺を決める群が、通り芯の間の寸法の文字の何割以上か
# 図枠の縮尺の文字（用紙の名前つき）。「A3：1/200,400」のように 2 つ以上の縮尺を併記することがある（軸組図と詳細図）
PAPER_SCALE = re.compile(r"([AB][0-4])[:：=]1/(\d{2,4}(?:[,、]\d{2,4})*)")
FLOOR_LINE_SHARE = 0.3           # 階の線とみなす水平線の長さ（軸組図の幅に対する割合）
FLOOR_LINE_BELOW_HEIGHTS = 2.5   # 階の名前の文字の下端から、階の線を探す距離（文字の高さの何倍まで）
GRID_ROW_BELOW_HEIGHTS = 6.0     # 題の下に通り芯の名前の行を探す距離（題の文字の高さの何倍まで）
PIECE_GAP_STEPS = 1.5            # 網掛けの組を横に分ける距離（網掛けの横の間隔の何倍より離れたら別の組か）
MAX_PIECES = 400                 # 頁ごとに記録に残す組の数の上限（超えた数は pieces_omitted に残す）


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _words_pt(words: list[dict[str, Any]] | None, size: tuple[float, float]) -> list[tuple[str, float, float, float, float]]:
    """語を (文字, x0, y0, x1, y1) の pt に直す（語の bbox_2d は頁に対する割合）"""
    width, height = size
    out = []
    for word in words or []:
        text, box = _norm(word.get("text")), word.get("bbox_2d")
        if text and isinstance(box, (list, tuple)) and len(box) == 4:
            x0, y0, x1, y1 = (float(v) for v in box)
            out.append((text, x0 * width, y0 * height, x1 * width, y1 * height))
    return out


def _angle(segment: Segment) -> float:
    """線の向き（°・0〜180。頁は y が下向きなので、右上がり＝0〜90）"""
    return math.degrees(math.atan2(-(segment.y1 - segment.y0), segment.x1 - segment.x0)) % 180.0


def _same_angle(a: float, b: float) -> bool:
    difference = abs(a - b) % 180.0
    return min(difference, 180.0 - difference) <= ANGLE_TOLERANCE


def _families(lines: list[Segment]) -> list[dict[str, float]]:
    """線を向きと太さの群（同じ向き・同じ太さ）に分け、LEGEND_MIN_LINES 本以上の群だけ返す"""
    groups: list[dict[str, Any]] = []
    for line in lines:
        angle, weight = _angle(line), _weight_class(line.width)
        for group in groups:
            if group["weight"] == weight and _same_angle(group["angle"], angle):
                group["angles"].append(angle)
                break
        else:
            groups.append({"weight": weight, "angle": angle, "angles": [angle]})
    return [{"angle": round(statistics.median(g["angles"]), 2), "weight": g["weight"], "lines": len(g["angles"])}
            for g in groups if len(g["angles"]) >= LEGEND_MIN_LINES]


def legend_patterns(words_pt, slanted: list[Segment]) -> list[dict[str, Any]]:
    """凡例の行「[見本] 印は、◯◯を示す」ごとに、見本の中の網掛けの群（向き・太さ・本数）を返す"""
    out = []
    for text, x0, y0, x1, y1 in words_pt:
        match = LEGEND_LINE.search(text.replace(" ", ""))
        if not match:
            continue
        height = y1 - y0
        left = x0 - LEGEND_SAMPLE_HEIGHTS * height
        inside = [s for s in slanted
                  if left <= (s.x0 + s.x1) / 2 <= x0 and y0 - 0.25 * height <= (s.y0 + s.y1) / 2 <= y1 + 0.25 * height]
        out.append({"meaning": match.group(1), "box": [round(left, 2), round(y0, 2), round(x0, 2), round(y1, 2)],
                    "families": _families(inside)})
    return out


def _side(angle: float) -> str:
    """線の向きの側: 右上がり「/」（0〜90°）か右下がり「\\」（90〜180°）"""
    return "/" if angle < 90.0 else "\\"


def _structure(families: list[dict[str, Any]]) -> tuple[float, frozenset[str]]:
    """網掛けの形: 線の太さと、向きの側の組（片側だけ＝片方向の網掛け・両側＝交差する網掛け）"""
    return (families[0]["weight"], frozenset(_side(f["angle"]) for f in families))


def wall_pattern(legends: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str | None]:
    """凡例のうち RC 壁の網掛け。決まらなければ (None, 理由)。

    見本は小さな四角に描かれ、図の中の同じ網掛けと角度が数度違う（4 階建ての構造図一式: 見本 41°・図の中 45°）。
    そこで見分けは角度の一致でなく、線の太さ・向きの側・交差の有無（片方向か交差か）で行う。
    同じ太さで同じ形（片方向で同じ側・交差で同じ組）の網掛けが別の凡例にもあれば見分けられないので読まない"""
    walls = [legend for legend in legends if WALL_MEANING.search(legend["meaning"])]
    if not walls:
        return None, "凡例に「壁を示す」行が無い"
    patterns = [legend for legend in walls if legend["families"]]
    if not patterns:
        return None, "凡例の壁の見本に網掛けの線が無い"
    if len({_structure(p["families"]) for p in patterns}) > 1:
        return None, "凡例の壁の見本が 2 通りある"
    pattern = patterns[0]
    if len({f["weight"] for f in pattern["families"]}) > 1:
        return None, "凡例の壁の見本の線の太さが 2 通りある"
    for other in legends:
        if other in walls or not other["families"]:
            continue
        if _structure(other["families"]) == _structure(pattern["families"]):
            return None, f"凡例の壁の見本と同じ形の網掛けが「{other['meaning']}」にもある"
    return pattern, None


def _crosses(a: Segment, b: Segment) -> bool:
    """2 本の線分が交わるか（端で触れるのも含む）"""
    def orient(p, q, r):
        value = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(value) < 1e-9 else (1 if value > 0 else -1)
    p1, p2, q1, q2 = (a.x0, a.y0), (a.x1, a.y1), (b.x0, b.y0), (b.x1, b.y1)
    return orient(p1, p2, q1) * orient(p1, p2, q2) <= 0 and orient(q1, q2, p1) * orient(q1, q2, p2) <= 0


def pattern_lines(slanted: list[Segment], pattern: dict[str, Any]) -> list[Segment]:
    """図の中で、凡例の壁の見本と同じ形の網掛けの線: 同じ太さ・同じ向きの側・見本の角度から DRAWING_ANGLE_TOLERANCE の中。
    片方向の見本では、同じ太さの反対の側の線と交わる線（交差する網掛け＝増打ちなど）を除く。交差の見本では、交わる線だけ"""
    weight, sides = _structure(pattern["families"])
    angles = {_side(f["angle"]): f["angle"] for f in pattern["families"]}
    same_weight = [s for s in slanted if _weight_class(s.width) == weight]
    by_side: dict[str, list[Segment]] = {"/": [], "\\": []}
    for s in same_weight:
        angle = _angle(s)
        by_side[_side(angle)].append(s)
    # 反対の側の線を升目（CELL pt）に入れ、交わりは近くの升目の線とだけ確かめる
    cell = 8.0
    buckets: dict[str, dict[tuple[int, int], list[Segment]]] = {"/": {}, "\\": {}}
    for side, lines in by_side.items():
        for s in lines:
            for i in range(int(min(s.x0, s.x1) // cell), int(max(s.x0, s.x1) // cell) + 1):
                for j in range(int(min(s.y0, s.y1) // cell), int(max(s.y0, s.y1) // cell) + 1):
                    buckets[side].setdefault((i, j), []).append(s)

    def crossed(s: Segment, side: str) -> bool:
        other = "\\" if side == "/" else "/"
        for i in range(int(min(s.x0, s.x1) // cell), int(max(s.x0, s.x1) // cell) + 1):
            for j in range(int(min(s.y0, s.y1) // cell), int(max(s.y0, s.y1) // cell) + 1):
                if any(_crosses(s, t) for t in buckets[other].get((i, j), ())):
                    return True
        return False

    out = []
    for side in sides:
        for s in by_side[side]:
            if abs(_angle(s) - angles[side]) > DRAWING_ANGLE_TOLERANCE:
                continue
            if crossed(s, side) != (len(sides) == 2):
                continue
            out.append(s)
    return out


def _grid_rows(words_pt, title: tuple[str, float, float, float, float],
               titles: list[tuple[str, float, float, float, float]]) -> list[tuple[str, float]]:
    """題の下の行の通り芯の名前（同じ頭の文字の物のうち一番多い組・2 つ以上）を左から。
    同じ行に軸組図が横に並ぶ頁では、名前は左にある一番近い題の軸組図の物とする"""
    _text, tx0, ty0, _tx1, ty1 = title
    height = ty1 - ty0

    def in_row(y0: float, top: float) -> bool:
        return -1.5 * height < y0 - top < GRID_ROW_BELOW_HEIGHTS * height

    row = []
    for text, x0, y0, x1, _y1 in words_pt:
        match = GRID_NAME.match(text)
        if not match or x0 <= tx0 or not in_row(y0, ty0):
            continue
        nearest = max((t[1] for t in titles if t[1] < x0 and in_row(y0, t[2])), default=None)
        if nearest == tx0:
            row.append((match.group(1), text, (x0 + x1) / 2, y0))
    by_prefix: dict[str, list] = {}
    for prefix, text, x, y in row:
        by_prefix.setdefault(prefix, []).append((text, x, y))
    if not by_prefix:
        return []
    best = max(by_prefix.values(), key=len)
    names = sorted(best, key=lambda item: item[1])
    return [(text, round(x, 2)) for text, x, _y in names] if len(names) >= 2 else []


def elevations(words_pt) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """軸組図ごとに、題・通り芯（名前と x）・範囲を返す。読めない題は (外した題, 理由) に残す"""
    marks = [w for w in words_pt if w[0] == ELEVATION_WORD]
    titles = []
    for word in words_pt:
        match = ELEVATION_TITLE.match(word[0])
        if not match or word[0] == ELEVATION_WORD:
            continue
        height = word[4] - word[2]
        if any(abs(m[2] - word[2]) < 0.6 * height and 0 <= m[1] - word[3] < 6 * height for m in marks):
            titles.append((match.group(1),) + word[1:])
    found, skipped = [], []
    for title in titles:
        grids = _grid_rows(words_pt, title, titles)
        if len(grids) < 2:
            skipped.append({"name": title[0], "reason": "題の下に通り芯の名前が 2 つ以上無い"})
            continue
        spacing = statistics.median(b[1] - a[1] for a, b in zip(grids, grids[1:]))
        found.append({"name": title[0], "title_box": [round(v, 2) for v in title[1:]], "grids": grids,
                      "x_range": [grids[0][1] - spacing, grids[-1][1] + spacing]})
    # 上下の範囲: 題の上から、上にある別の軸組図の題（同じ列）の下まで
    for item in found:
        tx0, ty0 = item["title_box"][0], item["title_box"][1]
        above = [o["title_box"][3] for o in found if o is not item and o["title_box"][3] < ty0
                 and o["x_range"][0] < item["x_range"][1] and item["x_range"][0] < o["x_range"][1]]
        item["y_range"] = [max(above, default=0.0), ty0]
    return found, skipped


def _horizontal_rows(axis: list[Segment], left: float, right: float) -> dict[float, float]:
    """水平線を y（0.05pt 刻み）ごとにまとめ、範囲の中の長さの合計を返す（一点鎖線の階の線は短い線の連なり）"""
    rows: dict[float, float] = {}
    for s in axis:
        if abs(s.y0 - s.y1) > 0.05:
            continue
        lo, hi = max(min(s.x0, s.x1), left), min(max(s.x0, s.x1), right)
        if hi > lo:
            key = round(round(((s.y0 + s.y1) / 2) / 0.05) * 0.05, 2)
            rows[key] = rows.get(key, 0.0) + (hi - lo)
    return rows


def floor_lines(words_pt, axis: list[Segment], elevation: dict[str, Any]) -> tuple[dict[str, float], list[str]]:
    """階の名前ごとの階の線の y。名前の文字の下 FLOOR_LINE_BELOW_HEIGHTS の中で、同じ高さの水平線の長さの合計が
    軸組図の幅の FLOOR_LINE_SHARE 以上の一番近い線（一点鎖線は短い線の連なり）。無い階は (使わない名前) に残す"""
    left, right = elevation["x_range"]
    top, bottom = elevation["y_range"]
    title_x = elevation["title_box"][0]
    width = right - left
    rows = {y: length for y, length in _horizontal_rows(axis, left, right).items() if length >= FLOOR_LINE_SHARE * width}
    lines, missing = {}, []
    for text, x0, y0, _x1, y1 in words_pt:
        if not FLOOR_NAME.match(text) or not top < y0 < bottom or not title_x - width * 0.1 < x0 < title_x + width * 0.2:
            continue
        height = y1 - y0
        below = [y for y in rows if 0 <= y - y1 <= FLOOR_LINE_BELOW_HEIGHTS * height]
        if not below:
            missing.append(text)
        elif text not in lines:
            lines[text] = min(below)
    return lines, missing


def page_scale(words_pt, found: list[dict[str, Any]], words: list[dict[str, Any]] | None,
               size: tuple[float, float]) -> tuple[float | None, dict[str, Any]]:
    """寸法の文字の縮尺（頁全体の中央値）。図枠の縮尺の文字があれば合う時だけ採る"""
    ratios = []
    for elevation in found:
        xs = [x for _name, x in elevation["grids"]]
        top, bottom = elevation["y_range"]
        for text, x0, y0, x1, _y1 in words_pt:
            if not DIMENSION.match(text) or not top < y0 < bottom + 10:
                continue
            cx = (x0 + x1) / 2
            for a, b in zip(xs, xs[1:]):
                if a < cx < b and abs(cx - (a + b) / 2) < 0.05 * (b - a):
                    ratios.append(int(text.replace(",", "")) / (b - a))
    measures: dict[str, Any] = {"dimension_ratios": len(ratios)}
    # 高さの寸法（650・2,840）が通り芯の間の中央に来ることがある。比を 2% の群に分け、一番大きな群を採る
    groups: list[list[float]] = []
    for ratio in sorted(ratios):
        if groups and ratio - groups[-1][0] <= SCALE_SPREAD * groups[-1][0]:
            groups[-1].append(ratio)
        else:
            groups.append([ratio])
    best = max(groups, key=len) if groups else []
    if len(best) < SCALE_MIN_DIMENSIONS or len(best) < SCALE_MIN_SHARE * len(ratios):
        measures["reason"] = "通り芯の間の寸法の文字から縮尺が決まらない"
        return None, measures
    value = statistics.median(best)
    measures["dimension_mm_per_pt"] = round(value, 3)
    measures["dimension_outliers"] = len(ratios) - len(best)
    # 図枠の縮尺: 用紙の名前つき（この頁の用紙の物）だけを照らす。名前の無い「1/50」は同じ頁の詳細図の縮尺のことがある
    titles = paper_scales(words, size)
    if titles:
        measures["title_mm_per_pt"] = titles
        if not any(abs(t - value) <= SCALE_AGREEMENT * value for t in titles):
            measures["reason"] = "寸法の文字の縮尺と図枠の縮尺が合わない"
            return None, measures
    return value, measures


def paper_scales(words: list[dict[str, Any]] | None, size: tuple[float, float]) -> list[float]:
    """図枠の、この頁の用紙の名前つきの縮尺の文字（併記は全部）の mm/pt"""
    paper = paper_size(size)
    found: set[float] = set()
    for line in _lines_of(words or []):
        for match in PAPER_SCALE.finditer(unicodedata.normalize("NFKC", line).replace(" ", "")):
            if match.group(1) == paper:
                found.update(round(int(n) * MM_PER_PT_ON_PAPER, 4) for n in re.split(r"[,、]", match.group(2)))
    return sorted(found)


def _step(lines: list[Segment], angle: float) -> float | None:
    """網掛けの横の間隔（pt）: 平行な線の、線に垂直な方向の間隔の中央値 ÷ sin(角度)"""
    theta = math.radians(angle)
    normal = (math.sin(theta), math.cos(theta))      # 頁の座標（y 下向き）で線に垂直な向き
    offsets = sorted({round((s.x0 * normal[0] + s.y0 * normal[1]), 2) for s in lines})
    gaps = [b - a for a, b in zip(offsets, offsets[1:]) if b - a > 0.5]
    if not gaps or abs(math.sin(theta)) < 0.1:
        return None
    return statistics.median(gaps) / abs(math.sin(theta))


def _pieces(lines: list[Segment], gap: float) -> list[dict[str, Any]]:
    """1 つの階・区間の網掛けの線を、高さの重なる組に分け、組の中は横に gap より離れた所で分ける"""
    boxes = sorted(((min(s.x0, s.x1), min(s.y0, s.y1), max(s.x0, s.x1), max(s.y0, s.y1)) for s in lines),
                   key=lambda b: b[1])
    bands: list[dict[str, Any]] = []
    for box in boxes:
        if bands and box[1] <= bands[-1]["y1"] + 0.5:
            bands[-1]["boxes"].append(box)
            bands[-1]["y1"] = max(bands[-1]["y1"], box[3])
        else:
            bands.append({"boxes": [box], "y1": box[3]})
    pieces = []
    for band in bands:
        ordered = sorted(band["boxes"])
        group = [ordered[0]]
        for box in ordered[1:]:
            if box[0] - max(g[2] for g in group) > gap:
                pieces.append(group)
                group = []
            group.append(box)
        pieces.append(group)
    return [{"lines": len(g), "x": (min(b[0] for b in g), max(b[2] for b in g)),
             "y": (min(b[1] for b in g), max(b[3] for b in g))} for g in pieces]


def _floor_order(name: str) -> tuple[int, int]:
    """階の名前の下から上の順（B2FL < B1FL < 1FL < … < RFL < PHRFL）"""
    if name.startswith("B"):
        return (0, -int(re.sub(r"\D", "", name) or 0))
    if name == "RFL":
        return (2, 0)
    if name.startswith("PH"):
        return (3, int(re.sub(r"\D", "", name) or 0))
    return (1, int(re.sub(r"\D", "", name) or 0))


def elevation_walls_from_lines(page: PageLines, words: list[dict[str, Any]] | None) -> dict[str, Any]:
    """1 頁の線と語から、軸組図ごとの RC 壁の網掛けの組を返す（status・reason・measures・elevations・skipped）"""
    words_pt = _words_pt(words, page.size)
    result: dict[str, Any] = {"version": READER_VERSION, "status": "ok", "reason": None, "measures": {},
                              "elevations": [], "skipped": []}
    legends = legend_patterns(words_pt, page.slanted_lines)
    pattern, why = wall_pattern(legends)
    result["legend"] = [{"meaning": legend["meaning"][:20], "families": legend["families"]} for legend in legends]
    if pattern is None:
        return {**result, "status": "no_legend", "reason": why}
    found, skipped = elevations(words_pt)
    result["skipped"] = skipped
    if not found:
        return {**result, "status": "no_elevation", "reason": "軸組図の題（「◯◯通」と「軸組図」）と通り芯の行が無い"}
    scale, measures = page_scale(words_pt, found, words, page.size)
    result["measures"] = measures
    if scale is None:
        return {**result, "status": "no_scale", "reason": measures.get("reason")}
    legend_box = pattern["box"]
    hatch = [s for s in pattern_lines(page.slanted_lines, pattern)
             if not (legend_box[0] <= (s.x0 + s.x1) / 2 <= legend_box[2] and legend_box[1] - 2 <= (s.y0 + s.y1) / 2 <= legend_box[3] + 2)]
    angle = pattern["families"][0]["angle"]
    measures["hatch_lines"] = len(hatch)
    if hatch:
        # 図の中の網掛けの水平からの角度（見本の角度とは違うことがある・描き方の知識 37）。下書きの幅の許しに使う
        measures["hatch_angle_deg"] = round(statistics.median(min(_angle(s), 180.0 - _angle(s)) for s in hatch), 1)
    used: set[int] = set()
    # 1. 軸組図・階・区間ごとに網掛けの線を振り分ける（線の中点で 1 か所だけ）
    groups: list[tuple[dict[str, Any], dict[str, Any], str, float, list[Segment]]] = []
    for elevation in found:
        lines, missing = floor_lines(words_pt, page.axis, elevation)
        names = sorted(lines, key=_floor_order)
        entry = {"name": elevation["name"], "grids": [[n, x] for n, x in elevation["grids"]],
                 "floors": {name: round((lines[names[0]] - lines[name]) * scale) for name in names} if names else {},
                 "floors_without_line": missing, "stories": []}
        if len(names) < 2:
            entry["reason"] = "階の名前とその下の階の線が 2 つ以上無い"
        left, right = elevation["x_range"]
        grids = elevation["grids"]
        for lower, upper in zip(names, names[1:]):
            floor_y, upper_y = lines[lower], lines[upper]
            story = {"floor": lower, "upper": upper, "height_mm": round((floor_y - upper_y) * scale), "pieces": [],
                     "_floor_y": floor_y}
            by_bay: dict[str, list[Segment]] = {}
            for index, s in enumerate(hatch):
                mx, my = (s.x0 + s.x1) / 2, (s.y0 + s.y1) / 2
                if index in used or not (left < mx < right and upper_y <= my < floor_y):
                    continue
                for (a, ax), (b, bx) in zip(grids, grids[1:]):
                    if ax <= mx <= bx:
                        by_bay.setdefault(f"{a}-{b}", []).append(s)
                        used.add(index)
                        break
            for bay, bay_lines in sorted(by_bay.items()):
                ax = next(x for n, x in grids if n == bay.split("-")[0])
                groups.append((entry, story, bay, ax, bay_lines))
            entry["stories"].append(story)
        result["elevations"].append(entry)
    # 2. 網掛けの横の間隔は区間ごとに測る（頁全体で測ると別の壁の線が混ざって狭く出る）。測れない区間は頁の中央値
    steps = {id(g[4]): _step(g[4], angle) for g in groups}
    known = [v for v in steps.values() if v]
    page_step = statistics.median(known) if known else 0.0
    measures["hatch_step_pt"] = round(page_step, 2)
    count = 0
    for _entry, story, bay, ax, bay_lines in groups:
        step = steps[id(bay_lines)] or page_step
        floor_y = story["_floor_y"]
        for piece in _pieces(bay_lines, PIECE_GAP_STEPS * step):
            count += 1
            if count > MAX_PIECES:
                continue
            story["pieces"].append({
                "bay": bay, "lines": piece["lines"],
                "from_mm": round((piece["x"][0] - ax) * scale), "to_mm": round((piece["x"][1] - ax) * scale),
                "bottom_mm": round((floor_y - piece["y"][1]) * scale),
                "top_mm": round((floor_y - piece["y"][0]) * scale)})
    for entry in result["elevations"]:
        for story in entry["stories"]:
            story.pop("_floor_y", None)
    if count > MAX_PIECES:
        result["pieces_omitted"] = count - MAX_PIECES   # 黙って捨てない
    # 軸組図の範囲（階と区間）の外の網掛け（見本を除く）。数だけ残す（端の通りの外・階の線の無い所）
    result["hatch_outside"] = len(hatch) - len(used)
    return result


def read_page_elevation_walls(pdf_path: Path, page: int, words: list[dict[str, Any]] | None) -> dict[str, Any]:
    """軸組図の 1 頁の線を pdftocairo で読み、RC 壁の網掛けの組を返す。失敗は status と reason に残す"""
    with tempfile.TemporaryDirectory(prefix="cad-elev-") as directory:
        target = Path(directory) / "page.svg"
        try:
            subprocess.run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), str(pdf_path), str(target)],
                           check=True, timeout=PDFTOCAIRO_TIMEOUT_SECONDS, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return _failed("timeout", f"頁の線を {PDFTOCAIRO_TIMEOUT_SECONDS} 秒で読み終えられない")
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed("error", f"頁の線を読めない（{type(exc).__name__}）")
        try:
            if not target.exists():
                raise WallBandError("頁の線を書き出せない")
            if os.path.getsize(target) > MAX_SVG_BYTES:
                raise WallBandError(f"頁の線が大きすぎる（{MAX_SVG_BYTES // (1024 * 1024)}MB を超える）")
            lines = scan_svg(target)
        except WallBandError as exc:
            return _failed("too_large", str(exc))
        except ET.ParseError:
            return _failed("error", "頁の線を読めない（SVG の形が壊れている）")
    return elevation_walls_from_lines(lines, words)


def _failed(status: str, reason: str) -> dict[str, Any]:
    return {"version": READER_VERSION, "status": status, "reason": reason, "measures": {}, "elevations": [], "skipped": []}


# 取込の図面の文字の記録（drawing_words.pages[頁].elevation_walls）に残す形（2026-11-20・3 の 2 段目の (1)）。
# 組は列の名前と値の並びにする（案件の設定を小さく保つ・壁の帯の band_columns と同じ考え）。凡例の見本の群（角度の値）は残さない
PIECE_COLUMNS = ("bay", "lines", "from_mm", "to_mm", "bottom_mm", "top_mm")


def compact_record(result: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in result.items() if k not in ("legend", "elevations")}
    out["legend"] = [str(legend.get("meaning") or "") for legend in result.get("legend") or []]
    out["piece_columns"] = list(PIECE_COLUMNS)
    out["elevations"] = [
        {**elevation, "stories": [{**story, "pieces": [[piece.get(c) for c in PIECE_COLUMNS] for piece in story.get("pieces") or []]}
                                  for story in elevation.get("stories") or []]}
        for elevation in result.get("elevations") or []]
    return out


def page_read(entry: Any) -> bool:
    """記録の頁が、今の読みの版で軸組図を読めたか（拾いこぼしの見張りが「読んだ頁」に数える）"""
    return isinstance(entry, dict) and entry.get("version") == READER_VERSION and entry.get("status") == "ok"


# ---------------------------------------------------------------------------------------------------------------
# 壁の答えの下書き（2026-11-20・拾いこぼしを無くす 3 の 2 段目の (2)・計画 docs/plans/2026-11-19-rules-first-plan.md）
#
# 記録の網掛けの組から、人の答え（wall_answers）と同じ形の下書きを区間ごとに作る。下書きは読取の候補（未確認）で、
# ここでは保存も計算もしない（人が確かめた答えだけが計算に入る）。岐阜の数字に合わせた決めは置かず、描き方と縮尺で
# 説明できる物だけで決める。決まらない区間は推測で埋めず、聞く理由を付けて返す（黙って捨てない）:
# | 決め | 物差し |
# |---|---|
# | 網掛けの組 | 2 本以上の線の組（1 本の線は矢印・階段の斜めの線などと見分けられない・LEGEND_MIN_LINES） |
# | 下に付く・上に付く | 組の下端が FL から、上端が上の部材の下端（呼ぶ側が製品の部材から渡す）から、紙の上の 1mm 以内 |
# | 区間いっぱい | 組の幅 ≥ 柱の面の間（呼ぶ側が渡す）− 両端それぞれ（max(0, 横の間隔 − 組の高さ ÷ tan 角度)＋許容）。
# |   | 低い帯では網掛けの線が端まで届かない分だけ短く出る（線は帯の中で高さ ÷ tan 角度しか横に進まない） |
# | 種類 | 下だけ＝腰壁（koshi_mm＝組の上端・FL から）、上だけ＝垂壁（tare_mm＝上の部材の下端 − 組の下端）、
# |   | 両方＝全高、下だけの組 1 つと上だけの組 1 つ＝腰壁＋垂壁 |
# 聞く理由: no_group（1 本の線だけ）・stray_lines（組と同じ区間に 1 本だけの線＝階段の脇などで組に混ざる疑い）・
# no_faces（柱の面・上の部材の下端が分からない）・middle（どちらにも付かない組）・mixed（組が 1 つの種類にならない）・
# partial（区間の一部だけ）・conflict（同じ区間を 2 頁で違って読んだ）
DRAFT_MIN_LINES = LEGEND_MIN_LINES


@dataclass(frozen=True)
class BayFaces:
    """区間の上の部材の下端（FL から mm）と、両端の柱の面の間の長さ（mm）。呼ぶ側が製品の部材から作る"""
    upper_mm: float
    clear_mm: float
    # 一部だけの壁の範囲の物差し（2026-11-23 第 83 回）: 両端の通りの間（mm）と、端の通りの名前ごとの、その通りから
    # 柱の面までの内向きの長さ（mm。柱の面で無い端は None＝答えの長さ・空きを通り芯から測る端）。無ければ範囲を出さない
    grid_mm: float | None = None
    faces_mm: dict[str, float | None] | None = field(default=None, hash=False)


def _record_pieces(record: dict[str, Any]) -> list[tuple[str, str, str, int, list[dict[str, Any]]]]:
    """記録（compact_record の形でも読みの結果の形でも）から、(階, 通り, 区間, 階の高さ, 組の一覧) を並べる"""
    columns = record.get("piece_columns") or list(PIECE_COLUMNS)
    out = []
    for elevation in record.get("elevations") or []:
        for story in elevation.get("stories") or []:
            by_bay: dict[str, list[dict[str, Any]]] = {}
            for piece in story.get("pieces") or []:
                row = dict(zip(columns, piece)) if isinstance(piece, (list, tuple)) else dict(piece)
                by_bay.setdefault(str(row.get("bay")), []).append(row)
            for bay, pieces in by_bay.items():
                out.append((str(story.get("floor")), str(elevation.get("name")), bay,
                            story.get("height_mm"), pieces))
    return out


def _ask_row(code: str, reason: str) -> dict[str, str]:
    return {"code": code, "reason": reason}


def _part_range(kinds: list[tuple[str, float, float, float, float, float, float]], faces: BayFaces, near_name: str,
                far_name: str) -> tuple[dict[str, Any] | None, str | None]:
    """一部だけの網掛けの組から、一部だけの壁の答えの範囲（length_mm・range_from・offset_mm）を出す（2026-11-23 第 83 回）。

    組の位置（from_mm・to_mm）は軸組図の区間の左の通り（near_name）から。柱の面（無い端は通り芯）から近い方の端を
    range_from にし、組の端がその面から片側の許し（横の間隔 − 高さ ÷ tan 角度＋紙の 1mm）以内なら空き 0、外なら
    空き＝面から組の端まで。長さ＝その面（空きの後）から組の遠い端まで（網掛けの線は壁の外形の中に引かれる・
    `wall_answer_build._answer_span` と同じ測り方）。決まらない時は (None, 理由)"""
    ends = faces.faces_mm or {}
    if faces.grid_mm is None or near_name not in ends or far_name not in ends:
        return None, "柱の面の位置が分からない"
    spread = (max(k[5] for k in kinds) - min(k[5] for k in kinds)) + (max(k[6] for k in kinds) - min(k[6] for k in kinds))
    if spread > max(k[4] for k in kinds):                     # 腰壁と垂壁の組が違う範囲（答えは 1 つの範囲しか持てない）
        return None, "組ごとに範囲が違う"
    start, stop = min(k[5] for k in kinds), max(k[6] for k in kinds)
    slack = max(k[4] for k in kinds) / 2                       # 片側の許し
    face_a = ends[near_name] or 0.0
    face_b = faces.grid_mm - (ends[far_name] or 0.0)
    gap_a, gap_b = start - face_a, face_b - stop
    if min(gap_a, gap_b) < -slack:
        return None, "網掛けが柱の面（柱が無ければ通り芯）の外へ出る"
    side, gap, reach = (near_name, gap_a, stop - face_a) if gap_a <= gap_b else (far_name, gap_b, face_b - start)
    offset = 0.0 if gap <= slack else gap
    length = reach - offset
    if length <= slack:
        return None, "壁の長さが残らない"
    return {"length_mm": round(length), "range_from": side, "offset_mm": round(offset)}, None


def _bay_draft(pieces: list[dict[str, Any]], faces: BayFaces | None, tolerance: float, step_mm: float,
               cot: float, bay_names: tuple[str, str] | None = None) -> tuple[dict[str, Any] | None, dict[str, str] | None]:
    groups = [p for p in pieces if int(p.get("lines") or 0) >= DRAFT_MIN_LINES]
    stray = len(pieces) - len(groups)
    if not groups:
        return None, _ask_row("no_group", f"網掛けの組が無く、1 本だけの線が {stray} 本ある（網掛けか分からない）")
    if stray:
        return None, _ask_row("stray_lines", f"網掛けと同じ向きの 1 本だけの線が {stray} 本ある（階段の斜めの線などが組に混ざる疑い）")
    if faces is None:
        return None, _ask_row("no_faces", "区間の柱の面・上の部材の下端が分からない")
    kinds = []
    for p in groups:
        bottom, top = float(p["bottom_mm"]), float(p["top_mm"])
        low = abs(bottom) <= tolerance
        high = abs(top - faces.upper_mm) <= tolerance
        if not (low or high):
            return None, _ask_row("middle", f"床にも上の部材の下端にも付かない組がある（{bottom:.0f}〜{top:.0f}mm）")
        kind = "full" if low and high else "koshi" if low else "tare"
        allowance = 2 * (max(0.0, step_mm - (top - bottom) * cot) + tolerance)
        width = float(p["to_mm"]) - float(p["from_mm"])
        kinds.append((kind, bottom, top, width, allowance, float(p["from_mm"]), float(p["to_mm"])))
    names = sorted(k[0] for k in kinds)
    if len(set(names)) != len(names) or ("full" in names and len(names) > 1):
        return None, _ask_row("mixed", f"組が 1 つの種類にならない（{'・'.join(names)}）")
    part: dict[str, Any] = {}
    short = [k for k in kinds if k[3] < faces.clear_mm - k[4]]
    if short:
        # 一部だけの網掛け: 範囲（長さ・どちらの端から・空き）を推奨の答えに添える。決まらなければ前のとおり聞く
        why = "区間の両端の通りの名前が無い"
        if bay_names is not None:
            got, why = _part_range(kinds, faces, *bay_names)
            part = got or {}
        if not part:
            width = short[0][3]
            return None, _ask_row("partial", f"組の幅 {width:.0f}mm が柱の面の間 {faces.clear_mm:.0f}mm に足りない"
                                             f"（区間の一部だけの疑い・範囲を出せない: {why}）")
    by_kind = {k[0]: k for k in kinds}
    if names == ["full"]:
        return {"kind": "full", **part}, None
    draft: dict[str, Any] = {}
    if "koshi" in by_kind:
        draft.update({"kind": "koshi", "koshi_mm": round(by_kind["koshi"][2]), "koshi_from": "floor"})
    if "tare" in by_kind:
        draft.update({"kind": "tare", "tare_mm": round(faces.upper_mm - by_kind["tare"][1])})
    if len(by_kind) == 2:
        draft["kind"] = "koshi_tare"
        if by_kind["koshi"][2] >= by_kind["tare"][1]:
            return None, _ask_row("mixed", "腰壁の組の上端が垂壁の組の下端より上にある")
    if any(draft.get(f, 1) <= 0 for f in ("koshi_mm", "tare_mm")):
        return None, _ask_row("mixed", "高さが 0 以下になる")
    return {**draft, **part}, None


def wall_answer_drafts(records: dict[Any, Any], faces: dict[tuple[str, str, str, str], BayFaces]) -> list[dict[str, Any]]:
    """頁ごとの記録（drawing_words.pages[頁].elevation_walls）から、区間ごとの下書き（または聞く理由）を返す。

    faces の鍵は (階の名前, 壁の通り, 両端の通り〈名前の順〉)。今の読みの版で読めた頁だけを使う。
    返す行: floor・line・start・end（名前の順）・page（最初の頁）・pages・draft（wall_answers と同じ形 or None）・
    ask（{code, reason} or None）・tolerance_mm・pieces（組の数）"""
    rows: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for page in sorted(records, key=lambda p: (str(type(p)), p)):
        record = records[page]
        if not page_read(record):
            continue
        measures = record.get("measures") or {}
        scale = float(measures.get("dimension_mm_per_pt") or 0)
        if scale <= 0:
            continue
        tolerance = scale / MM_PER_PT_ON_PAPER                    # 紙の上の 1mm（mm）
        step_mm = float(measures.get("hatch_step_pt") or 0) * scale
        angle = float(measures.get("hatch_angle_deg") or 45.0)
        cot = 1.0 / math.tan(math.radians(min(max(angle, 1.0), 89.0)))
        for floor, line, bay, _height, pieces in _record_pieces(record):
            names = bay.split("-", 1)
            if len(names) != 2:
                continue
            first, second = sorted(names)
            key = (floor, line, first, second)
            draft, ask = _bay_draft(pieces, faces.get(key), tolerance, step_mm, cot, (names[0], names[1]))
            row = {"floor": floor, "line": line, "start": first, "end": second, "page": page, "pages": [page],
                   "draft": draft, "ask": ask, "tolerance_mm": round(tolerance), "pieces": len(pieces)}
            before = rows.get(key)
            if before is None:
                rows[key] = row
                continue
            before["pages"].append(page)
            if (before["draft"], before["ask"]) != (draft, ask):
                before["draft"] = None
                before["ask"] = _ask_row("conflict", f"頁 {before['page']} と頁 {page} で読みが違う")
    return [rows[k] for k in sorted(rows)]
