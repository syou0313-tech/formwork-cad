"""実JWWから、基礎・基礎柱・地中梁の正解データを抽出する。

対象図面には X1〜X12 × Y1〜Y8 の96交点があり、各交点に次の情報がある。

* 基礎符号、基礎下端、基礎高さ、基礎天端
* 基礎フーチング平面外形
* 基礎柱符号、柱脚符号、基礎柱平面外形
* 柱脚コンクリート天端（特記16箇所と一般注記）
* 全格子辺172本の地中梁符号、方向、中心線長、フカシ込み外形断面

JWWの描画座標は建物寸法の1/100で表現されている。通り芯間寸法と外周寸法文字を
照合し、この倍率を受入条件として固定する。梁は構造断面だけでなく、図面凡例が示す
上・下・左右のフカシを外形寸法へ反映する。断面寸法は符号別の手転記値を採用せず、
各配置符号の直近にある幅・上面・せいの3文字を回転座標系で機械読取する。
複数条件が併記されたFG2/FG13/FG13Aと、端部・中央の上面が一致しないFG3Aの1区間は
範囲を保持し、投入値の選択を明示的な仮定として残す。

使用例（ezjww導入済み環境）:

    python extract_ground_truth.py source.jww --output ground-truth.json
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from ezjww import readfile


EXPECTED_SOURCE_SHA256 = (
    "0ce692259a9acc189b06c5129fea32afc6f9fbf96f917ce25d5103b0d6c5de20"
)
EXPECTED_SOURCE_FILENAME = "251024_基礎伏図_全体図-200.jww"
DRAWING_BBOX = (-841.0, -594.0, 841.0, 594.0)
# DrawingTraceModalが読む DrawingService.page_png は VIEW_DPI=150、
# DEFAULT_JWW_LONG_SIDE=4096 / DEFAULT_DPI=200 により3072pxでレンダリングする。
# JWW rendererは上下左右に長辺の約1%のmarginを足すため、生座標を
# DRAWING_BBOXだけで割ると照合枠が画像上でずれる。
TRACE_RENDER_LONG_SIDE = 3072
MM_PER_DRAWING_UNIT = 100.0
PLAN_X_RANGE = (-700.0, 650.0)
PLAN_Y_RANGE = (-320.0, 500.0)
FOOTING_LAYER = "1-B_ﾌｰﾁﾝｸﾞ"
STRUCTURAL_FOUNDATION_LAYER = "42_基礎"
COLUMN_OUTLINE_LAYER = "123RCSEC7"
FOUNDATION_LABEL_LAYER = "192KISKIGOF"
COLUMN_LABEL_LAYER = "2-8_柱壁符号"
BASEPLATE_LABEL_LAYER = "Z-BP符号"
GRID_LAYER = "020KIJNSN"
GROUND_BEAM_LABEL_LAYER = "2符号-0構造符号"

# 固定SHAの原本に対する独立の人手転記照合値。実際にJSONへ出すouter寸法は、
# 各配置符号の直近3文字から機械計算する。この表のnotationは機械抽出した文字集合と
# 符号単位で完全一致させるため、転記誤りと抽出誤りの双方を検出できる。
# structural_* は括弧内および梁符号中央値で示された構造寸法である。
# FG3A/FG11/FG14Aは端部・中央で構造梁成が変わる。
GROUND_BEAM_SECTION_SPECS: dict[str, dict[str, Any]] = {
    "FG1": {
        "structural_width_mm": 900,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 1060,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": ["150+900+10", "±0 (-300)", "300+1700"],
    },
    "FG1A": {
        "structural_width_mm": 900,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 1020,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": ["10+900+110", "±0 (-300)", "300+1700"],
    },
    "FG2": {
        "structural_width_mm": 900,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 1060,
        "outer_height_range_mm": {"lower": 1950, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": -50, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": [
            "150+900+10",
            "±0 (-300) / ±0・-50(-300)",
            "300+1700 / 300・250+1700",
        ],
    },
    "FG2A": {
        "structural_width_mm": 900,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 1060,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": ["150+900+10", "±0 (-300)", "300+1700"],
    },
    "FG3": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 1700, "upper": 1700},
        "outer_top_range_mm_from_1fl": {"lower": -1390, "upper": -1390},
        "outer_bottom_mm_from_1fl": -3090,
        "notation": ["10+700+10", "-1390(-1390)", "1700"],
    },
    "FG3A": {
        "structural_width_mm": 1300,
        "structural_depth_variants_mm": {"end": 1700, "center": 1350},
        "outer_width_mm": 1320,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": -1390, "upper": -1090},
        "outer_bottom_mm_from_1fl": -3090,
        "notation": [
            "10+1300+10",
            "-1090(-1390) / -1090(-1740) / -1390(-1390)",
            "300+1700 / 650+1350",
        ],
    },
    "FG4": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": ["10+700+10", "±0 (-300)", "300+1700"],
    },
    "FG4A": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": ["10+700+10", "±0 (-300)", "300+1700"],
    },
    "FG4B": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": ["10+700+10", "±0 (-300)", "300+1700"],
    },
    "FG4C": {
        "structural_width_mm": 1100,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 1120,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": ["10+1100+10", "±0 (-300)", "300+1700"],
    },
    "FG5": {
        "structural_width_mm": 1100,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 1120,
        "outer_height_range_mm": {"lower": 2000, "upper": 2400},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2400,
        "notation": [
            "10+1100+10",
            "±0 (-300)",
            "300+1700 / 300+1700+400",
        ],
    },
    "FG11": {
        "structural_width_mm": 1300,
        "structural_depth_variants_mm": {"end": 1700, "center": 1350},
        "outer_width_mm": 1360,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": [
            "50+1300+10",
            "±0 (-300) / ±0 (-650)",
            "300+1700 / 650+1350",
        ],
    },
    "FG12": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1550},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 1550, "upper": 1550},
        "outer_top_range_mm_from_1fl": {"lower": -1390, "upper": -1390},
        "outer_bottom_mm_from_1fl": -2940,
        "notation": ["10+700+10", "-1390(-1390)", "1550"],
    },
    "FG12A": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1550},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 1850, "upper": 1850},
        "outer_top_range_mm_from_1fl": {"lower": -1090, "upper": -1090},
        "outer_bottom_mm_from_1fl": -2940,
        "notation": ["10+700+10", "-1090(-1390)", "300+1550"],
    },
    "FG12B": {
        "structural_width_mm": 1000,
        "structural_depth_variants_mm": {"uniform": 1550},
        "outer_width_mm": 1020,
        "outer_height_range_mm": {"lower": 1850, "upper": 1850},
        "outer_top_range_mm_from_1fl": {"lower": -1090, "upper": -1090},
        "outer_bottom_mm_from_1fl": -2940,
        "notation": ["10+1000+10", "-1090(-1390)", "300+1550"],
    },
    "FG12C": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1550},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 1850, "upper": 1850},
        "outer_top_range_mm_from_1fl": {"lower": -1090, "upper": -1090},
        "outer_bottom_mm_from_1fl": -2940,
        "notation": ["10+700+10", "-1090(-1390)", "300+1550"],
    },
    "FG13": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 1950, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": -50, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": [
            "10+700+10",
            "±0 (-300) / ±0・-50(-300)",
            "300+1700 / 300・250+1700",
        ],
    },
    "FG13A": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1850},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 2100, "upper": 2150},
        "outer_top_range_mm_from_1fl": {"lower": -50, "upper": 0},
        "outer_bottom_mm_from_1fl": -2150,
        "notation": ["10+700+10", "±0・-50 (-300)", "300・250+1850"],
    },
    "FG14": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": ["10+700+10", "±0 (-300)", "300+1700"],
    },
    "FG14A": {
        "structural_width_mm": 1300,
        "structural_depth_variants_mm": {"end": 1900, "center": 1550},
        "outer_width_mm": 1320,
        "outer_height_range_mm": {"lower": 2400, "upper": 2400},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2400,
        "notation": [
            "10+1300+10",
            "±0 (-300) / ±0 (-650)",
            "300+1900+200 / 650+1550+200",
        ],
    },
    "FG14B": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": ["10+700+10", "±0 (-300)", "300+1700"],
    },
    "FG14C": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1700},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 2000, "upper": 2000},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -2000,
        "notation": ["10+700+10", "±0 (-300)", "300+1700"],
    },
    "FG15": {
        "structural_width_mm": 700,
        "structural_depth_variants_mm": {"uniform": 1550},
        "outer_width_mm": 720,
        "outer_height_range_mm": {"lower": 1850, "upper": 1850},
        "outer_top_range_mm_from_1fl": {"lower": 0, "upper": 0},
        "outer_bottom_mm_from_1fl": -1850,
        "notation": ["10+700+10", "±0 (-300)", "300+1550"],
    },
}

EXPECTED_GROUND_BEAM_COUNTS = {
    "FG1": 4, "FG1A": 4, "FG2": 6, "FG2A": 4, "FG3": 10, "FG3A": 6,
    "FG4": 22, "FG4A": 16, "FG4B": 2, "FG4C": 4, "FG5": 6,
    "FG11": 4, "FG12": 18, "FG12A": 12, "FG12B": 4, "FG12C": 2,
    "FG13": 11, "FG13A": 1, "FG14": 6, "FG14A": 2, "FG14B": 5,
    "FG14C": 2, "FG15": 21,
}

EXPECTED_GROUND_BEAM_LENGTHS_MM = {
    "FG1": 42100, "FG1A": 42100, "FG2": 61800, "FG2A": 41200,
    "FG3": 105250, "FG3A": 63150, "FG4": 226600, "FG4A": 164800,
    "FG4B": 20600, "FG4C": 41200, "FG5": 61800, "FG11": 44000,
    "FG12": 207000, "FG12A": 138000, "FG12B": 46000, "FG12C": 23000,
    "FG13": 121000, "FG13A": 11000, "FG14": 69000, "FG14A": 23000,
    "FG14B": 57500, "FG14C": 23000, "FG15": 241500,
}
EXPECTED_GROUND_BEAM_GROSS_FORMWORK_M2 = 8715.79
EXPECTED_GROUND_BEAM_CONCRETE_M3 = 2984.536


def normalize(value: object) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).strip()


def numeric_text(value: str) -> int | None:
    raw = value.replace(",", "")
    if not re.fullmatch(r"-?[0-9]+", raw):
        return None
    return int(raw)


def line_length(line: dict[str, Any]) -> float:
    return math.hypot(
        float(line["x2"]) - float(line["x1"]),
        float(line["y2"]) - float(line["y1"]),
    )


def extract_grid_coordinates(lines: list[dict[str, Any]]) -> tuple[list[float], list[float]]:
    candidates = [line for line in lines if line.get("layer") == GRID_LAYER]
    x_values = {
        round(float(line["x1"]), 4)
        for line in candidates
        if abs(float(line["x1"]) - float(line["x2"])) < 1e-6
        and line_length(line) > 700
        and PLAN_X_RANGE[0] <= float(line["x1"]) <= PLAN_X_RANGE[1]
    }
    y_values = {
        round(float(line["y1"]), 4)
        for line in candidates
        if abs(float(line["y1"]) - float(line["y2"])) < 1e-6
        and line_length(line) > 1200
        and PLAN_Y_RANGE[0] <= float(line["y1"]) <= PLAN_Y_RANGE[1]
    }
    xs, ys = sorted(x_values), sorted(y_values)
    if len(xs) != 12 or len(ys) != 8:
        raise ValueError(f"通り芯本数が想定外です: X={len(xs)} Y={len(ys)}")
    return xs, ys


def nearest_grid(
    row: dict[str, Any], xs: list[float], ys: list[float]
) -> tuple[float, float]:
    x, y = float(row["x"]), float(row["y"])
    return (
        min(xs, key=lambda value: abs(value - x)),
        min(ys, key=lambda value: abs(value - y)),
    )


def extract_label_map(
    texts: list[dict[str, Any]],
    layer: str,
    pattern: str,
    xs: list[float],
    ys: list[float],
) -> dict[tuple[float, float], dict[str, Any]]:
    regex = re.compile(pattern, re.IGNORECASE)
    result: dict[tuple[float, float], dict[str, Any]] = {}
    for row in texts:
        symbol = normalize(row.get("content")).upper()
        if row.get("layer") != layer or not regex.fullmatch(symbol):
            continue
        grid = nearest_grid(row, xs, ys)
        if grid in result:
            raise ValueError(f"同じ交点へ符号が重複しています: {grid} {symbol}")
        result[grid] = {"symbol": symbol, "row": row}
    if len(result) != 96:
        raise ValueError(f"{layer} の配置数が想定外です: {len(result)}")
    return result


def foundation_levels(
    foundation_row: dict[str, Any], texts: list[dict[str, Any]]
) -> tuple[int, int]:
    sx, sy = float(foundation_row["x"]), float(foundation_row["y"])
    local = [
        row
        for row in texts
        if row.get("layer") == FOUNDATION_LABEL_LAYER
        and abs(float(row["x"]) - sx) <= 25
        and abs(float(row["y"]) - sy) <= 8
    ]

    def value_after(marker: str) -> int:
        labels = [row for row in local if normalize(row.get("content")) == marker]
        if not labels:
            raise ValueError(f"基礎符号近傍に {marker} がありません: ({sx}, {sy})")
        label = min(labels, key=lambda row: abs(float(row["x"]) - sx))
        candidates: list[tuple[float, int]] = []
        for row in local:
            value = numeric_text(normalize(row.get("content")))
            if value is None:
                continue
            if float(row["x"]) <= float(label["x"]):
                continue
            if abs(float(row["y"]) - float(label["y"])) >= 0.05:
                continue
            candidates.append((float(row["x"]), value))
        if not candidates:
            raise ValueError(f"{marker} の数値がありません: ({sx}, {sy})")
        return min(candidates)[1]

    bottom_mm = value_after("h")
    height_mm = value_after("d")
    # 凡例と断面の整合により、h は「基礎天端」ではなく基礎下端、
    # d は下端から天端までの高さである。天端は h+d で決める。
    if bottom_mm >= 0 or height_mm <= 0 or bottom_mm + height_mm >= 0:
        raise ValueError(
            f"基礎レベルが不正です: h(下端)={bottom_mm} d(高さ)={height_mm}"
        )
    return bottom_mm, height_mm


def local_bbox(
    lines: list[dict[str, Any]],
    layer: str,
    gx: float,
    gy: float,
    radius: float,
    min_line_length: float = 0.0,
    require_closed: bool = True,
) -> tuple[float, float, float, float]:
    points: list[tuple[float, float]] = []
    local_lines: list[dict[str, Any]] = []
    for line in lines:
        if line.get("layer") != layer or line_length(line) < min_line_length:
            continue
        endpoints = [
            (float(line["x1"]), float(line["y1"])),
            (float(line["x2"]), float(line["y2"])),
        ]
        local = [
            (x, y)
            for x, y in endpoints
            if abs(x - gx) <= radius and abs(y - gy) <= radius
        ]
        if local:
            points.extend(local)
            local_lines.append(line)
    if not points:
        raise ValueError(f"{layer} の外形がありません: ({gx}, {gy})")
    bbox = (
        min(x for x, _ in points),
        min(y for _, y in points),
        max(x for x, _ in points),
        max(y for _, y in points),
    )
    if require_closed:
        validate_closed_axis_aligned_bbox(local_lines, layer, bbox, gx, gy)
    return bbox


def validate_closed_axis_aligned_bbox(
    lines: list[dict[str, Any]],
    layer: str,
    bbox: tuple[float, float, float, float],
    gx: float,
    gy: float,
) -> None:
    """min/maxの端点だけではなく、外周の4辺が連続して閉じることを確認。"""
    min_x, min_y, max_x, max_y = bbox
    # JWW原本の閉合点に最大0.0036図面単位(0.36mm)の誤差がある。
    # 1mmの上限はそれを含み、実寸の差を吸収するほどは大きくない。
    tolerance = 0.01

    def covers(intervals: list[tuple[float, float]], start: float, end: float) -> bool:
        if not intervals:
            return False
        cursor = start
        for left, right in sorted((min(a, b), max(a, b)) for a, b in intervals):
            if right < cursor - tolerance:
                continue
            if left > cursor + tolerance:
                return False
            cursor = max(cursor, right)
            if cursor >= end - tolerance:
                return True
        return cursor >= end - tolerance

    horizontal: dict[str, list[tuple[float, float]]] = {"bottom": [], "top": []}
    vertical: dict[str, list[tuple[float, float]]] = {"left": [], "right": []}
    boundary_lines: list[dict[str, Any]] = []
    for line in lines:
        x1, y1 = float(line["x1"]), float(line["y1"])
        x2, y2 = float(line["x2"]), float(line["y2"])
        if abs(y1 - y2) <= tolerance:
            if abs(y1 - min_y) <= tolerance:
                horizontal["bottom"].append((x1, x2))
                boundary_lines.append(line)
            if abs(y1 - max_y) <= tolerance:
                horizontal["top"].append((x1, x2))
                boundary_lines.append(line)
        if abs(x1 - x2) <= tolerance:
            if abs(x1 - min_x) <= tolerance:
                vertical["left"].append((y1, y2))
                boundary_lines.append(line)
            if abs(x1 - max_x) <= tolerance:
                vertical["right"].append((y1, y2))
                boundary_lines.append(line)
    boundary_lines = list({id(line): line for line in boundary_lines}.values())
    checks = {
        "bottom": covers(horizontal["bottom"], min_x, max_x),
        "top": covers(horizontal["top"], min_x, max_x),
        "left": covers(vertical["left"], min_y, max_y),
        "right": covers(vertical["right"], min_y, max_y),
    }
    # 外周は重複のない4線分で、端点を輿ると単一連結成分になること。
    unique_boundary_lines: dict[tuple[int, int, int, int], dict[str, Any]] = {}
    for line in boundary_lines:
        p1 = (round(float(line["x1"]) / tolerance), round(float(line["y1"]) / tolerance))
        p2 = (round(float(line["x2"]) / tolerance), round(float(line["y2"]) / tolerance))
        key = (*min(p1, p2), *max(p1, p2))
        unique_boundary_lines.setdefault(key, line)

    connected = False
    geometric_lines = list(unique_boundary_lines.values())
    if geometric_lines:
        reached = {0}
        changed = True
        while changed:
            changed = False
            reached_points = [
                (float(geometric_lines[index][field_x]), float(geometric_lines[index][field_y]))
                for index in reached
                for field_x, field_y in (("x1", "y1"), ("x2", "y2"))
            ]
            for index, line in enumerate(geometric_lines):
                if index in reached:
                    continue
                endpoints = [
                    (float(line["x1"]), float(line["y1"])),
                    (float(line["x2"]), float(line["y2"])),
                ]
                if any(
                    math.hypot(ax - bx, ay - by) <= tolerance
                    for ax, ay in endpoints
                    for bx, by in reached_points
                ):
                    reached.add(index)
                    changed = True
        connected = len(reached) == len(geometric_lines)

    checks.update(
        {
            # CENTER/DASHEDの同一線重ねがある基礎も、幾何は1矩形。
            "four_unique_boundary_geometries": len(unique_boundary_lines) == 4,
            "single_connected_component": connected,
        }
    )
    if not all(checks.values()):
        raise ValueError(
            f"{layer} の外形が閉じた軸平行矩形ではありません: "
            f"grid=({gx}, {gy}) bbox={bbox} checks={checks}"
        )


def validate_formwork_footing_envelope(
    formwork_bbox: tuple[float, float, float, float],
    structural_bbox: tuple[float, float, float, float],
    gx: float,
    gy: float,
) -> None:
    """接続部で切れる施工外形を、閉合構造外形の各側10mm増打ちとして照合。

    ``1-B_ﾌｰﾁﾝｸﾞ`` は基礎柱/梁との接続箇所に線の切れ目があり、
    その層単独で「閉じた四辺」と主張しない。代わりに ``42_基礎`` の
    閉合・単一矩形を正とし、施工外形の4端が各側0.1図面単位(10mm)
    だけ外側にあることを全96箇所で固定する。
    """
    expected = (
        structural_bbox[0] - 0.1,
        structural_bbox[1] - 0.1,
        structural_bbox[2] + 0.1,
        structural_bbox[3] + 0.1,
    )
    errors_mm = [abs(actual - wanted) * MM_PER_DRAWING_UNIT for actual, wanted in zip(formwork_bbox, expected)]
    if any(error > 1.0 for error in errors_mm):
        raise ValueError(
            "施工外形が閉合構造外形の各側10mm増打ちと一致しません: "
            f"grid=({gx}, {gy}) formwork={formwork_bbox} structural={structural_bbox} "
            f"errors_mm={errors_mm}"
        )


def to_mm(value: float) -> int:
    return round(value * MM_PER_DRAWING_UNIT)


def normalized_bbox(bbox: tuple[float, float, float, float]) -> list[float]:
    min_x, min_y, max_x, max_y = bbox
    drawing_min_x, drawing_min_y, drawing_max_x, drawing_max_y = DRAWING_BBOX
    source_width = drawing_max_x - drawing_min_x
    source_height = drawing_max_y - drawing_min_y
    if source_width >= source_height:
        canvas_width = TRACE_RENDER_LONG_SIDE
        canvas_height = round(TRACE_RENDER_LONG_SIDE * source_height / source_width)
    else:
        canvas_height = TRACE_RENDER_LONG_SIDE
        canvas_width = round(TRACE_RENDER_LONG_SIDE * source_width / source_height)
    margin = max(16, TRACE_RENDER_LONG_SIDE // 100)
    scale = min(
        (canvas_width - 2 * margin) / source_width,
        (canvas_height - 2 * margin) / source_height,
    )

    def pixel_x(x: float) -> float:
        return margin + (x - drawing_min_x) * scale

    def pixel_y(y: float) -> float:
        return margin + (drawing_max_y - y) * scale

    # source_bbox はページ画像左上原点。JWW rendererのmargin/scaleと
    # 同じ変換を使い、後段の1800px縮小に依存しない正規化値で保持する。
    return [
        round(pixel_x(min_x) / canvas_width, 6),
        round(pixel_y(max_y) / canvas_height, 6),
        round(pixel_x(max_x) / canvas_width, 6),
        round(pixel_y(min_y) / canvas_height, 6),
    ]


def counter_dict(values: list[str]) -> dict[str, int]:
    return dict(sorted(collections.Counter(values).items()))


def _text_bbox(row: dict[str, Any]) -> tuple[float, float, float, float]:
    """TEXTの始終点を文字高さだけ膨らませた追跡用外接矩形。"""
    height = float(row.get("height") or 0)
    x1, y1 = float(row["x"]), float(row["y"])
    x2 = float(row.get("end_x", x1))
    y2 = float(row.get("end_y", y1))
    return (
        min(x1, x2) - height / 2,
        min(y1, y2) - height / 2,
        max(x1, x2) + height / 2,
        max(y1, y2) + height / 2,
    )


def _union_bbox(rows: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    boxes = [_text_bbox(row) for row in rows]
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


def _interval_index(value: float, coordinates: list[float]) -> int | None:
    for index, (start, end) in enumerate(zip(coordinates, coordinates[1:])):
        if start - 1e-6 <= value <= end + 1e-6:
            return index
    return None


def _notation_token(value: object) -> str:
    """JWW文字の全半角と表示用空白を吸収した照合キー。"""
    return re.sub(r"\s+", "", normalize(value))


def _expression_values(value: object) -> list[int]:
    """``300・250+1700`` のような併記式を順序を保って数値化する。"""
    token = _notation_token(value).split("(", 1)[0].replace("±", "")
    if not token:
        return []
    terms: list[list[int]] = []
    for raw_term in token.split("+"):
        alternatives = raw_term.split("・")
        if not alternatives or any(
            not re.fullmatch(r"-?[0-9]+", alternative)
            for alternative in alternatives
        ):
            return []
        terms.append([int(alternative) for alternative in alternatives])
    alternative_count = max(len(term) for term in terms)
    if any(len(term) not in {1, alternative_count} for term in terms):
        raise ValueError(f"寸法式の選択肢数が揃っていません: {value}")
    return [
        sum(term[index] if len(term) > 1 else term[0] for term in terms)
        for index in range(alternative_count)
    ]


def _rotation_difference_degrees(left: float, right: float) -> float:
    return abs((left - right + 180.0) % 360.0 - 180.0)


def _dimension_evidence(
    row: dict[str, Any],
    along: float,
    perpendicular: float,
    values: list[int],
) -> dict[str, Any]:
    return {
        "content": normalize(row.get("content")),
        "token": _notation_token(row.get("content")),
        "values_mm": values,
        "x": float(row["x"]),
        "y": float(row["y"]),
        "rotation": float(row.get("rotation") or 0),
        "local_along": round(along, 4),
        "local_perpendicular": round(perpendicular, 4),
        "layer": row.get("layer"),
    }


def extract_ground_beam_section_notation(
    source_row: dict[str, Any],
    spec: dict[str, Any],
    texts: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """1つのFG符号に直属する幅・上面・せい文字を回転座標系で抽出。

    同じ文字レイヤーの交差梁寸法が半径12以内に入る箇所があるため、単なる
    近傍検索ではなく、符号文字から法線方向±3.5図面単位にある文字を選ぶ。
    これによりFG4A近傍の幅1020やFG13近傍の幅1155を混入させない。
    """
    source_rotation = float(source_row.get("rotation") or 0) % 360.0
    radians = math.radians(source_rotation)
    along_axis = (math.cos(radians), math.sin(radians))
    perpendicular_axis = (-math.sin(radians), math.cos(radians))
    candidates: dict[str, list[tuple[float, dict[str, Any], dict[str, Any]]]] = {
        "width": [],
        "height": [],
        "top": [],
    }
    for row in texts:
        if row.get("layer") != GROUND_BEAM_LABEL_LAYER:
            continue
        rotation = float(row.get("rotation") or 0) % 360.0
        if _rotation_difference_degrees(rotation, source_rotation) > 0.1:
            continue
        token = _notation_token(row.get("content"))
        values = _expression_values(token)
        if not values:
            continue
        delta_x = float(row["x"]) - float(source_row["x"])
        delta_y = float(row["y"]) - float(source_row["y"])
        if math.hypot(delta_x, delta_y) > 12.0:
            continue
        along = delta_x * along_axis[0] + delta_y * along_axis[1]
        perpendicular = (
            delta_x * perpendicular_axis[0] + delta_y * perpendicular_axis[1]
        )
        evidence = _dimension_evidence(row, along, perpendicular, values)
        if perpendicular > 2.0 and len(token.split("(", 1)[0].split("+")) >= 3:
            candidates["width"].append(
                (abs(perpendicular - 3.5), row, evidence)
            )
        elif perpendicular < -2.0:
            candidates["height"].append(
                (abs(perpendicular + 3.5), row, evidence)
            )
        elif abs(perpendicular) <= 0.5 and "(" in token:
            candidates["top"].append((abs(perpendicular), row, evidence))

    selected: dict[str, dict[str, Any]] = {}
    selected_rows: list[dict[str, Any]] = []
    for kind, rows in candidates.items():
        if not rows:
            raise ValueError(
                f"{source_row['_symbol']}の直属{kind}寸法がありません: "
                f"({source_row['x']}, {source_row['y']})"
            )
        rows.sort(key=lambda item: (item[0], abs(item[2]["local_along"])))
        score, raw_row, evidence = rows[0]
        if score > 0.25:
            raise ValueError(
                f"{source_row['_symbol']}の{kind}寸法位置が想定外です: "
                f"score={score} evidence={evidence}"
            )
        if len(rows) > 1 and abs(rows[1][0] - score) <= 1e-6:
            raise ValueError(
                f"{source_row['_symbol']}の{kind}寸法を一意に選べません: "
                f"{[item[2] for item in rows[:2]]}"
            )
        selected[kind] = evidence
        selected_rows.append(raw_row)

    width_components = [
        _expression_values(component)
        for component in selected["width"]["token"].split("(", 1)[0].split("+")
    ]
    if len(width_components) != 3 or width_components[1] != [
        spec["structural_width_mm"]
    ]:
        raise ValueError(
            f"{source_row['_symbol']}の構造幅が符号表と一致しません: "
            f"{selected['width']}"
        )
    allowed_depths = set(spec["structural_depth_variants_mm"].values())
    height_components = [
        _expression_values(component)
        for component in selected["height"]["token"].split("(", 1)[0].split("+")
    ]
    matched_depths = {
        value
        for component in height_components
        for value in component
        if value in allowed_depths
    }
    if len(matched_depths) != 1:
        raise ValueError(
            f"{source_row['_symbol']}の構造成が符号表と一致しません: "
            f"allowed={sorted(allowed_depths)} evidence={selected['height']}"
        )

    width_values = selected["width"]["values_mm"]
    height_values = selected["height"]["values_mm"]
    top_values = selected["top"]["values_mm"]
    alternative_count = max(len(height_values), len(top_values))
    if any(len(values) not in {1, alternative_count} for values in (height_values, top_values)):
        raise ValueError(
            f"{source_row['_symbol']}の上面と外形高さの選択肢数が一致しません: "
            f"top={top_values} height={height_values}"
        )
    pairs = [
        {
            "outer_top_mm_from_1fl": (
                top_values[index] if len(top_values) > 1 else top_values[0]
            ),
            "outer_height_mm": (
                height_values[index] if len(height_values) > 1 else height_values[0]
            ),
        }
        for index in range(alternative_count)
    ]
    for pair in pairs:
        pair["outer_bottom_mm_from_1fl"] = (
            pair["outer_top_mm_from_1fl"] - pair["outer_height_mm"]
        )

    return (
        {
            "source_label": {
                "content": source_row["_symbol"],
                "x": float(source_row["x"]),
                "y": float(source_row["y"]),
                "rotation": float(source_row.get("rotation") or 0),
            },
            "outer_width_values_mm": width_values,
            "condition_pairs": pairs,
            "notation": selected,
        },
        selected_rows,
    )


def validate_ground_beam_symbol_evidence(beams: list[dict[str, Any]]) -> None:
    """各符号の手転記照合値と、原本から読んだ全配置の文字・数値を比較。"""
    for symbol, spec in GROUND_BEAM_SECTION_SPECS.items():
        symbol_beams = [beam for beam in beams if beam["symbol"] == symbol]
        observed_tokens = {
            evidence["token"]
            for beam in symbol_beams
            for section in beam["source_evidence"]["sections"]
            for evidence in section["notation"].values()
        }
        expected_tokens = {
            _notation_token(part)
            for notation_row in spec["notation"]
            for part in notation_row.split(" / ")
        }
        if observed_tokens != expected_tokens:
            raise ValueError(
                "FG断面の独立転記値と原本直属寸法文字が一致しません: "
                f"symbol={symbol} missing={sorted(expected_tokens - observed_tokens)} "
                f"unexpected={sorted(observed_tokens - expected_tokens)}"
            )

        widths = {
            value
            for beam in symbol_beams
            for section in beam["source_evidence"]["sections"]
            for value in section["outer_width_values_mm"]
        }
        heights = {
            pair["outer_height_mm"]
            for beam in symbol_beams
            for section in beam["source_evidence"]["sections"]
            for pair in section["condition_pairs"]
        }
        tops = {
            pair["outer_top_mm_from_1fl"]
            for beam in symbol_beams
            for section in beam["source_evidence"]["sections"]
            for pair in section["condition_pairs"]
        }
        if widths != {spec["outer_width_mm"]}:
            raise ValueError(f"{symbol}の外形幅が独立転記値と不一致です: {widths}")
        if {"lower": min(heights), "upper": max(heights)} != spec[
            "outer_height_range_mm"
        ]:
            raise ValueError(f"{symbol}の外形高さ範囲が独立転記値と不一致です: {heights}")
        if {"lower": min(tops), "upper": max(tops)} != spec[
            "outer_top_range_mm_from_1fl"
        ]:
            raise ValueError(f"{symbol}の外形上面範囲が独立転記値と不一致です: {tops}")


def extract_ground_beams(
    texts: list[dict[str, Any]], xs: list[float], ys: list[float]
) -> list[dict[str, Any]]:
    """一次平面のFG文字184個を格子辺172本へ一意に対応付ける。

    FG3A/FG11/FG14Aは端部・中央の二つの符号表記が同じ辺にある。
    その12辺だけ文字が2個で、両方が同符号であることも受入条件にする。
    """
    labels: list[dict[str, Any]] = []
    for row in texts:
        symbol = normalize(row.get("content")).upper()
        if row.get("layer") != GROUND_BEAM_LABEL_LAYER:
            continue
        if symbol not in GROUND_BEAM_SECTION_SPECS:
            continue
        labels.append({**row, "_symbol": symbol})
    if len(labels) != 184:
        raise ValueError(f"一次平面の地中梁符号数が想定外です: {len(labels)}")

    grouped: dict[tuple[str, int, int], list[dict[str, Any]]] = collections.defaultdict(list)
    for row in labels:
        rotation = float(row.get("rotation") or 0) % 180
        if min(abs(rotation), abs(rotation - 180)) <= 1e-6:
            direction = "X"
            grid_index = min(range(len(ys)), key=lambda index: abs(ys[index] - float(row["y"])))
            # FG11の端部/中央表記は通り芯から最大34.4図面単位離れる。
            # 隣のY通りまでの半分(51.5以上)未満に限るため40を受入上限とする。
            if abs(ys[grid_index] - float(row["y"])) > 40:
                raise ValueError(f"水平FG符号がY通り芯から離れています: {row}")
            midpoint = (float(row["x"]) + float(row.get("end_x", row["x"]))) / 2
            span_index = _interval_index(midpoint, xs)
        elif abs(rotation - 90) <= 1e-6:
            direction = "Y"
            grid_index = min(range(len(xs)), key=lambda index: abs(xs[index] - float(row["x"])))
            # FG3Aの端部/中央二重表記はX通り芯から約27.5離れる。
            # X通り間の半分55以下に対し、誤割当てのない40を上限とする。
            if abs(xs[grid_index] - float(row["x"])) > 40:
                raise ValueError(f"鉛直FG符号がX通り芯から離れています: {row}")
            midpoint = (float(row["y"]) + float(row.get("end_y", row["y"]))) / 2
            span_index = _interval_index(midpoint, ys)
        else:
            raise ValueError(f"FG符号の回転角が想定外です: {rotation} {row}")
        if span_index is None:
            raise ValueError(f"FG符号を格子辺へ割り当てられません: {row}")
        grouped[(direction, grid_index, span_index)].append(row)

    expected_keys = {
        *{("X", y_index, x_index) for y_index in range(8) for x_index in range(11)},
        *{("Y", x_index, y_index) for x_index in range(12) for y_index in range(7)},
    }
    if set(grouped) != expected_keys:
        missing = sorted(expected_keys - set(grouped))
        unexpected = sorted(set(grouped) - expected_keys)
        raise ValueError(f"地中梁の格子辺割当てが不完全です: missing={missing} unexpected={unexpected}")
    multiplicities = collections.Counter(len(rows) for rows in grouped.values())
    if multiplicities != {1: 160, 2: 12}:
        raise ValueError(f"地中梁符号の重複構成が想定外です: {dict(multiplicities)}")

    beams: list[dict[str, Any]] = []
    ordered_keys = [
        *(("X", y_index, x_index) for y_index in range(8) for x_index in range(11)),
        *(("Y", x_index, y_index) for x_index in range(12) for y_index in range(7)),
    ]
    for direction, grid_index, span_index in ordered_keys:
        source_rows = grouped[(direction, grid_index, span_index)]
        symbols = {row["_symbol"] for row in source_rows}
        if len(symbols) != 1:
            raise ValueError(
                f"同じ格子辺のFG符号が矛盾しています: "
                f"{(direction, grid_index, span_index)} {sorted(symbols)}"
            )
        symbol = next(iter(symbols))
        if len(source_rows) == 2 and symbol not in {"FG3A", "FG11", "FG14A"}:
            raise ValueError(f"二重表記のFG符号が想定外です: {symbol}")
        spec = GROUND_BEAM_SECTION_SPECS[symbol]
        section_notations: list[dict[str, Any]] = []
        notation_rows: list[dict[str, Any]] = []
        for source_row in source_rows:
            section, section_rows = extract_ground_beam_section_notation(
                source_row, spec, texts
            )
            section_notations.append(section)
            notation_rows.extend(section_rows)

        width_values = [
            value
            for section in section_notations
            for value in section["outer_width_values_mm"]
        ]
        condition_pairs = [
            pair
            for section in section_notations
            for pair in section["condition_pairs"]
        ]
        height_values = [pair["outer_height_mm"] for pair in condition_pairs]
        top_values = [pair["outer_top_mm_from_1fl"] for pair in condition_pairs]
        bottom_values = [
            pair["outer_bottom_mm_from_1fl"] for pair in condition_pairs
        ]
        outer_width_range = {"lower": min(width_values), "upper": max(width_values)}
        outer_height_range = {"lower": min(height_values), "upper": max(height_values)}
        outer_top_range = {"lower": min(top_values), "upper": max(top_values)}
        outer_bottom_range = {
            "lower": min(bottom_values),
            "upper": max(bottom_values),
        }
        selected_height_mm = outer_height_range["upper"]
        selected_pairs = [
            pair
            for pair in condition_pairs
            if pair["outer_height_mm"] == selected_height_mm
        ]
        # 高さ上限の候補が複数ある時は、上面も上側を選ぶ。これは面積には
        # 影響しないが、直方体しか持てない現行モデルのZ配置を決定するため。
        selected_pair = max(
            selected_pairs, key=lambda pair: pair["outer_top_mm_from_1fl"]
        )
        selected_top_mm = selected_pair["outer_top_mm_from_1fl"]
        selected_bottom_mm = selected_pair["outer_bottom_mm_from_1fl"]
        selected_width_mm = outer_width_range["upper"]

        if direction == "X":
            start_grid = {"x": f"X{span_index + 1}", "y": f"Y{grid_index + 1}"}
            end_grid = {"x": f"X{span_index + 2}", "y": f"Y{grid_index + 1}"}
            start_x, start_y = xs[span_index], ys[grid_index]
            end_x, end_y = xs[span_index + 1], ys[grid_index]
        else:
            start_grid = {"x": f"X{grid_index + 1}", "y": f"Y{span_index + 1}"}
            end_grid = {"x": f"X{grid_index + 1}", "y": f"Y{span_index + 2}"}
            start_x, start_y = xs[grid_index], ys[span_index]
            end_x, end_y = xs[grid_index], ys[span_index + 1]
        centerline_length_mm = to_mm(math.hypot(end_x - start_x, end_y - start_y))
        beam_id = (
            f"FGB-{direction}-{start_grid['x']}-{start_grid['y']}-"
            f"{end_grid['x']}-{end_grid['y']}"
        )
        assumption = None
        certainty = "confirmed_from_legend_and_plan_label"
        if symbol == "FG13A":
            certainty = "range_confirmed_but_two_condition_interval_unresolved"
            assumption = {
                "id": "FG13A-OUTER-HEIGHT-UPPER-2150",
                "status": "explicit_conservative_assumption",
                "unresolved_from_drawing": (
                    "直属寸法は外形上面 1FL±0 / -50mmの2条件を示すが、"
                    "対象スパン内の適用区間は一次平面だけで確定できない"
                ),
                "confirmed_range": {
                    "outer_width_mm": outer_width_range,
                    "outer_height_mm": outer_height_range,
                    "outer_top_mm_from_1fl": outer_top_range,
                    "outer_bottom_mm_from_1fl": outer_bottom_range,
                },
                "selected_for_injection": {
                    "outer_width_mm": selected_width_mm,
                    "outer_height_mm": 2150,
                    "outer_top_mm_from_1fl": 0,
                    "outer_bottom_mm_from_1fl": -2150,
                    "policy": "型枠面積を過小にしない保守的上限",
                },
            }
        elif symbol in {"FG2", "FG13"} and (
            outer_height_range["lower"] != outer_height_range["upper"]
        ):
            certainty = "range_confirmed_but_two_condition_interval_unresolved"
            assumption = {
                "id": f"{beam_id}-SECTION-UPPER",
                "status": "explicit_conservative_assumption",
                "unresolved_from_drawing": (
                    "直属寸法は上面0/-50mmと上フカシ300/250mmの2条件を"
                    "併記するが、対象スパン内の適用区間は一次平面だけで確定できない"
                ),
                "confirmed_range": {
                    "outer_width_mm": outer_width_range,
                    "outer_height_mm": outer_height_range,
                    "outer_top_mm_from_1fl": outer_top_range,
                    "outer_bottom_mm_from_1fl": outer_bottom_range,
                },
                "selected_for_injection": {
                    "outer_width_mm": selected_width_mm,
                    "outer_height_mm": selected_height_mm,
                    "outer_top_mm_from_1fl": selected_top_mm,
                    "outer_bottom_mm_from_1fl": selected_bottom_mm,
                    "policy": "型枠面積を過小にしない外形高さ上限",
                },
            }
        elif symbol == "FG3A" and (
            outer_top_range["lower"] != outer_top_range["upper"]
            or outer_bottom_range["lower"] != outer_bottom_range["upper"]
        ):
            certainty = "end_center_vertical_range_confirmed_box_z_unresolved"
            assumption = {
                "id": f"{beam_id}-BOX-Z-UPPER",
                "status": "explicit_modeling_assumption",
                "unresolved_from_drawing": (
                    "同一区間の端部表記は外形上面-1390mm、中央表記は-1090mm。"
                    "現行FGBは一様な直方体のため、この縦断変化を単一Zへ確定できない"
                ),
                "confirmed_range": {
                    "outer_width_mm": outer_width_range,
                    "outer_height_mm": outer_height_range,
                    "outer_top_mm_from_1fl": outer_top_range,
                    "outer_bottom_mm_from_1fl": outer_bottom_range,
                },
                "selected_for_injection": {
                    "outer_width_mm": selected_width_mm,
                    "outer_height_mm": selected_height_mm,
                    "outer_top_mm_from_1fl": selected_top_mm,
                    "outer_bottom_mm_from_1fl": selected_bottom_mm,
                    "policy": (
                        "面積・体積に影響しない単一箱Zとして上側(-1090mm)を選択"
                    ),
                },
            }
        beams.append(
            {
                "id": beam_id,
                "symbol": symbol,
                "direction": direction,
                "start_grid": start_grid,
                "end_grid": end_grid,
                "start_position_m": {
                    "x": round((start_x - xs[0]) * MM_PER_DRAWING_UNIT / 1000, 4),
                    "y": round((start_y - ys[0]) * MM_PER_DRAWING_UNIT / 1000, 4),
                },
                "end_position_m": {
                    "x": round((end_x - xs[0]) * MM_PER_DRAWING_UNIT / 1000, 4),
                    "y": round((end_y - ys[0]) * MM_PER_DRAWING_UNIT / 1000, 4),
                },
                "centerline_length_mm": centerline_length_mm,
                "structural_width_mm": spec["structural_width_mm"],
                "structural_depth_variants_mm": spec["structural_depth_variants_mm"],
                "outer_width_mm": selected_width_mm,
                "outer_width_range_mm": outer_width_range,
                "outer_height_range_mm": outer_height_range,
                "outer_top_range_mm_from_1fl": outer_top_range,
                "outer_bottom_range_mm_from_1fl": outer_bottom_range,
                "outer_bottom_mm_from_1fl": selected_bottom_mm,
                "selected_outer_height_mm_for_injection": selected_height_mm,
                "selected_outer_top_mm_from_1fl_for_injection": selected_top_mm,
                "selected_outer_bottom_mm_from_1fl_for_injection": (
                    selected_bottom_mm
                ),
                "dimension_certainty": certainty,
                "assumption": assumption,
                "source_bbox": normalized_bbox(
                    _union_bbox([*source_rows, *notation_rows])
                ),
                "source_evidence": {
                    "layer": GROUND_BEAM_LABEL_LAYER,
                    "label_count": len(source_rows),
                    "labels": [
                        {
                            "content": row["_symbol"],
                            "x": float(row["x"]),
                            "y": float(row["y"]),
                            "rotation": float(row.get("rotation") or 0),
                        }
                        for row in source_rows
                    ],
                    "notation_expected": spec["notation"],
                    "selection_rule": (
                        "符号文字と同回転・半径12以内から、法線+3.5の幅、"
                        "法線-3.5のせい、法線0の上面文字を各1件選択"
                    ),
                    "sections": section_notations,
                },
            }
        )

    validate_ground_beam_symbol_evidence(beams)
    counts = counter_dict([beam["symbol"] for beam in beams])
    if counts != EXPECTED_GROUND_BEAM_COUNTS:
        raise ValueError(f"地中梁の符号別本数が手検証と一致しません: {counts}")
    lengths: dict[str, int] = collections.defaultdict(int)
    for beam in beams:
        lengths[beam["symbol"]] += beam["centerline_length_mm"]
    lengths = dict(sorted(lengths.items()))
    if lengths != EXPECTED_GROUND_BEAM_LENGTHS_MM:
        raise ValueError(f"地中梁の符号別延長が手検証と一致しません: {lengths}")
    if sum(lengths.values()) != 1_874_600:
        raise ValueError(f"地中梁の全延長が想定外です: {sum(lengths.values())}")
    return beams


def validate_foundation_level_contract(placements: list[dict[str, Any]]) -> None:
    """h=下端、d=高さ、天端=h+dを全基礎・基礎柱で機械確認する。"""
    for placement in placements:
        foundation = placement["foundation"]
        column = placement["column"]
        bottom = foundation["bottom_mm_from_1fl"]
        height = foundation["height_mm"]
        top = foundation["top_mm_from_1fl"]
        if top != bottom + height:
            raise ValueError(
                f"{placement['grid']} 基礎天端がh+dと一致しません: "
                f"{top} != {bottom}+{height}"
            )
        if column["bottom_mm_from_1fl"] != top:
            raise ValueError(f"{placement['grid']} 基礎柱下端が基礎天端と一致しません")
        if column["height_mm"] != column["top_mm_from_1fl"] - top:
            raise ValueError(f"{placement['grid']} 基礎柱高さが上下端差と一致しません")


def jis_round(value: float, digits: int) -> float:
    quantizer = Decimal(10) ** -digits
    return float(Decimal(str(value)).quantize(quantizer, rounding=ROUND_HALF_UP))


def calculate_manual_totals(
    placements: list[dict[str, Any]],
    ground_beams: list[dict[str, Any]],
    structural_foundations: bool = False,
) -> dict[str, Any]:
    footing_formwork = 0.0
    footing_concrete = 0.0
    column_formwork = 0.0
    column_concrete = 0.0
    ground_beam_formwork = 0.0
    ground_beam_concrete = 0.0
    ground_beam_by_symbol: dict[str, dict[str, float | int]] = {}
    for row in placements:
        foundation = row["foundation"]
        dimension_prefix = "structural_" if structural_foundations else "formwork_"
        fw = foundation[f"{dimension_prefix}width_mm"] / 1000
        fd = foundation[f"{dimension_prefix}depth_mm"] / 1000
        fh = foundation["height_mm"] / 1000
        # 本体の契約数量と同じく、部材ごとにJIS四捨五入してから合算する。
        footing_formwork += jis_round(2 * (fw + fd) * fh, 2)
        footing_concrete += jis_round(fw * fd * fh, 3)

        column = row["column"]
        cw = column["width_mm"] / 1000
        cd = column["depth_mm"] / 1000
        ch = column["height_mm"] / 1000
        column_formwork += jis_round(2 * (cw + cd) * ch, 2)
        column_concrete += jis_round(cw * cd * ch, 3)

    for beam in ground_beams:
        length = beam["centerline_length_mm"] / 1000
        width = beam["outer_width_mm"] / 1000
        height = beam["selected_outer_height_mm_for_injection"] / 1000
        formwork = jis_round((width + 2 * height) * length, 2)
        concrete = jis_round(width * height * length, 3)
        ground_beam_formwork += formwork
        ground_beam_concrete += concrete
        symbol_row = ground_beam_by_symbol.setdefault(
            beam["symbol"],
            {
                "count": 0,
                "centerline_length_mm": 0,
                "gross_formwork_m2": 0.0,
                "concrete_m3": 0.0,
            },
        )
        symbol_row["count"] += 1
        symbol_row["centerline_length_mm"] += beam["centerline_length_mm"]
        symbol_row["gross_formwork_m2"] += formwork
        symbol_row["concrete_m3"] += concrete

    for row in ground_beam_by_symbol.values():
        row["gross_formwork_m2"] = jis_round(row["gross_formwork_m2"], 2)
        row["concrete_m3"] = jis_round(row["concrete_m3"], 3)

    return {
        "foundation_formwork_m2": jis_round(footing_formwork, 2),
        "foundation_concrete_m3": jis_round(footing_concrete, 3),
        "column_formwork_m2": jis_round(column_formwork, 2),
        "column_concrete_m3": jis_round(column_concrete, 3),
        "ground_beam_gross_formwork_m2": jis_round(ground_beam_formwork, 2),
        "ground_beam_concrete_m3": jis_round(ground_beam_concrete, 3),
        "ground_beam_by_symbol": dict(sorted(ground_beam_by_symbol.items())),
        "total_formwork_m2": jis_round(
            footing_formwork + column_formwork + ground_beam_formwork, 2
        ),
        "total_concrete_m3": jis_round(
            footing_concrete + column_concrete + ground_beam_concrete, 3
        ),
    }


def extract(source: Path) -> dict[str, Any]:
    source_bytes = source.read_bytes()
    source_sha256 = hashlib.sha256(source_bytes).hexdigest()
    if source_sha256 != EXPECTED_SOURCE_SHA256:
        raise ValueError(
            "対象JWWのSHA-256が受入済み原本と一致しません: "
            f"{source_sha256}"
        )

    drawing = readfile(str(source))
    audit = drawing.audit(explode_inserts=True, max_block_nesting=32)
    if audit.get("has_issues"):
        raise ValueError(f"JWW監査で問題を検出しました: {audit.get('issue_codes')}")
    source_bounds = drawing.bbox(explode_inserts=True, max_block_nesting=32)
    actual_drawing_bbox = tuple(
        float(source_bounds[key]) for key in ("min_x", "min_y", "max_x", "max_y")
    )
    if any(
        abs(actual - expected) > 1e-6
        for actual, expected in zip(actual_drawing_bbox, DRAWING_BBOX, strict=True)
    ):
        raise ValueError(
            "JWW描画範囲がsource_bbox変換の固定値と一致しません: "
            f"actual={actual_drawing_bbox} expected={DRAWING_BBOX}"
        )
    converted = drawing.to_dxf(explode_inserts=True, max_block_nesting=32)
    entities = list(converted.get("entities") or [])
    texts = [row for row in entities if row.get("type") == "TEXT"]
    lines = [row for row in entities if row.get("type") == "LINE"]

    xs, ys = extract_grid_coordinates(lines)
    foundation_map = extract_label_map(
        texts,
        FOUNDATION_LABEL_LAYER,
        r"F[1-5][A-F]?",
        xs,
        ys,
    )
    column_map = extract_label_map(
        texts,
        COLUMN_LABEL_LAYER,
        r"C[1-4](?:A|B|AB|BA)?",
        xs,
        ys,
    )
    baseplate_map = extract_label_map(
        texts,
        BASEPLATE_LABEL_LAYER,
        r"BP[1-6]",
        xs,
        ys,
    )

    special_top_rows = [
        row
        for row in texts
        if normalize(row.get("content")) == "柱脚天端1FL-1390"
    ]
    special_grids = {nearest_grid(row, xs, ys) for row in special_top_rows}
    if len(special_top_rows) != 16 or len(special_grids) != 16:
        raise ValueError("柱脚天端1FL-1390の16箇所を一意に割り当てられません")
    default_notes = [
        normalize(row.get("content"))
        for row in texts
        if "特記無き柱脚コン天端" in normalize(row.get("content"))
    ]
    if len(default_notes) != 1 or "1FL-300" not in default_notes[0]:
        raise ValueError("柱脚コンクリート天端の一般注記を確認できません")

    placements: list[dict[str, Any]] = []
    for y_index, gy in enumerate(ys, start=1):
        for x_index, gx in enumerate(xs, start=1):
            grid = (gx, gy)
            foundation_label = foundation_map[grid]
            foundation_bottom_mm, foundation_height_mm = foundation_levels(
                foundation_label["row"], texts
            )
            foundation_top_mm = foundation_bottom_mm + foundation_height_mm
            footing_bbox = local_bbox(
                lines, FOOTING_LAYER, gx, gy, radius=45, require_closed=False
            )
            structural_footing_bbox = local_bbox(
                lines, STRUCTURAL_FOUNDATION_LAYER, gx, gy, radius=45
            )
            validate_formwork_footing_envelope(
                footing_bbox, structural_footing_bbox, gx, gy
            )
            column_bbox = local_bbox(
                lines,
                COLUMN_OUTLINE_LAYER,
                gx,
                gy,
                radius=20,
                min_line_length=2,
            )
            column_top_mm = -1390 if grid in special_grids else -300
            column_height_mm = column_top_mm - foundation_top_mm
            if column_height_mm <= 0:
                raise ValueError(
                    f"基礎柱高さが不正です: X{x_index}-Y{y_index} "
                    f"{column_top_mm} - {foundation_top_mm}"
                )

            placements.append(
                {
                    "grid": {"x": f"X{x_index}", "y": f"Y{y_index}"},
                    "position_m": {
                        "x": round((gx - xs[0]) * MM_PER_DRAWING_UNIT / 1000, 4),
                        "y": round((gy - ys[0]) * MM_PER_DRAWING_UNIT / 1000, 4),
                    },
                    "foundation": {
                        "symbol": foundation_label["symbol"],
                        "bottom_mm_from_1fl": foundation_bottom_mm,
                        "top_mm_from_1fl": foundation_top_mm,
                        "height_mm": foundation_height_mm,
                        # 施工外形は構造外形より全方向10mmずつ大きく、図中の明示寸法
                        # (4220等) と一致する。型枠は実際のコンクリート外面なので、
                        # CAD投入には formwork_* を使う。構造値も比較用に失わず残す。
                        "formwork_width_mm": to_mm(footing_bbox[2] - footing_bbox[0]),
                        "formwork_depth_mm": to_mm(footing_bbox[3] - footing_bbox[1]),
                        "structural_width_mm": to_mm(
                            structural_footing_bbox[2] - structural_footing_bbox[0]
                        ),
                        "structural_depth_mm": to_mm(
                            structural_footing_bbox[3] - structural_footing_bbox[1]
                        ),
                        "source_bbox": normalized_bbox(footing_bbox),
                    },
                    "column": {
                        "symbol": column_map[grid]["symbol"],
                        "baseplate_symbol": baseplate_map[grid]["symbol"],
                        "top_mm_from_1fl": column_top_mm,
                        "bottom_mm_from_1fl": foundation_top_mm,
                        "height_mm": column_height_mm,
                        "width_mm": to_mm(column_bbox[2] - column_bbox[0]),
                        "depth_mm": to_mm(column_bbox[3] - column_bbox[1]),
                        "source_bbox": normalized_bbox(column_bbox),
                    },
                }
            )

    # 梁を追加する前に、基礎レベルの記号契約を全96箇所で固定する。
    # hを天端と誤読するとFNDのZ中心とCOL高さが同時に誤るため、
    # この検査を地中梁抽出より先に実行する。
    validate_foundation_level_contract(placements)
    ground_beams = extract_ground_beams(texts, xs, ys)

    x_spans_mm = [to_mm(xs[index + 1] - xs[index]) for index in range(11)]
    y_spans_mm = [to_mm(ys[index + 1] - ys[index]) for index in range(7)]
    normalized_text_counts = collections.Counter(
        normalize(row.get("content")) for row in texts
    )
    if x_spans_mm != [11000, *([11500] * 9), 11000]:
        raise ValueError(f"X通り芯間寸法が想定外です: {x_spans_mm}")
    if y_spans_mm != [10525, *([10300] * 5), 10525]:
        raise ValueError(f"Y通り芯間寸法が想定外です: {y_spans_mm}")
    if normalized_text_counts["126,700"] != 2:
        raise ValueError("X外周総寸法126,700の二重表記を確認できません")
    if normalized_text_counts["73,750"] != 2:
        raise ValueError("Y外周総寸法73,750の二重表記を確認できません")

    foundation_symbols = [row["foundation"]["symbol"] for row in placements]
    column_symbols = [row["column"]["symbol"] for row in placements]
    baseplate_symbols = [row["column"]["baseplate_symbol"] for row in placements]
    result = {
        "schema_version": 2,
        "scope": {
            "included": [
                "96基の独立基礎フーチング（FND）",
                "96本の基礎柱・柱脚コンクリート（COL）",
                "通り芯上の全格子辺172本の地中梁（FGB）",
            ],
            "excluded": [
                "土間・舗装・地盤改良・アンカー・鉄骨柱",
            ],
            "reason": (
                "基礎・柱はJWWの符号・レベル文字・閉じた外形を交点単位で照合し、"
                "地中梁は全172格子辺の符号と直属する断面寸法文字を照合した。"
                "FG2・FG13・FG13Aの二条件とFG3Aの端/中央レベル差は"
                "適用区間を確定できないため、範囲と投入仮定を明示する。"
            ),
        },
        "source": {
            "filename": EXPECTED_SOURCE_FILENAME,
            "size_bytes": len(source_bytes),
            "sha256": source_sha256,
            "entity_count": len(entities),
            "entity_types": dict(
                sorted(collections.Counter(row.get("type") for row in entities).items())
            ),
            "audit_issue_codes": audit.get("issue_codes") or [],
            "drawing_bbox": list(actual_drawing_bbox),
            "trace_render_long_side": TRACE_RENDER_LONG_SIDE,
            "trace_bbox_basis": (
                "JwwPreprocessService renderer margin/scale適用後のページ画像正規化座標"
            ),
            "mm_per_drawing_unit": MM_PER_DRAWING_UNIT,
        },
        "grids": {
            "x_labels": [f"X{index}" for index in range(1, 13)],
            "x_coordinates_m": [
                round((value - xs[0]) * MM_PER_DRAWING_UNIT / 1000, 4)
                for value in xs
            ],
            "x_spans_mm": x_spans_mm,
            "x_grid_total_mm": sum(x_spans_mm),
            "x_outer_total_mm": 126700,
            "y_labels": [f"Y{index}" for index in range(1, 9)],
            "y_coordinates_m": [
                round((value - ys[0]) * MM_PER_DRAWING_UNIT / 1000, 4)
                for value in ys
            ],
            "y_spans_mm": y_spans_mm,
            "y_grid_total_mm": sum(y_spans_mm),
            "y_outer_total_mm": 73750,
        },
        "counts": {
            "placements": len(placements),
            "foundations": counter_dict(foundation_symbols),
            "columns": counter_dict(column_symbols),
            "baseplates": counter_dict(baseplate_symbols),
            "ground_beams": len(ground_beams),
            "ground_beams_by_symbol": counter_dict(
                [beam["symbol"] for beam in ground_beams]
            ),
            "special_column_tops_1fl_minus_1390": len(special_grids),
            "default_column_tops_1fl_minus_300": 96 - len(special_grids),
        },
        "manual_formula": {
            "foundation_formwork": "2 × (width + depth) × height",
            "column_formwork": "2 × (width + depth) × height",
            "ground_beam_gross_formwork": (
                "(フカシ込み外形幅 + 2 × フカシ込み外形高さ) × 通り芯間延長"
            ),
            "foundation_dimension_basis": (
                "図示施工外形・型枠外面（構造外形に各側10mmの増打ちを含む）"
            ),
            "connection_policy": (
                "フーチング上面・基礎柱底面は型枠面に含めず、両部材とも鉛直側面だけを計上"
            ),
            "ground_beam_connection_policy": (
                "手計算は控除前A式（底面1面+側面2面）。"
                "幾何Bとの同条件比較では小口2面を除外する。"
            ),
            "foundation_level_semantics": {
                "h": "基礎下端標高（mm, 1FL基準）",
                "d": "基礎高さ（mm）",
                "foundation_top": "h + d",
                "foundation_pos_z": "(h + (h+d)) / 2",
                "column_bottom": "h + d",
            },
        },
        "ground_beam_assumptions": [
            beam["assumption"] for beam in ground_beams if beam["assumption"] is not None
        ],
        "manual_totals": calculate_manual_totals(placements, ground_beams),
        "structural_dimension_reference_totals": calculate_manual_totals(
            placements, ground_beams, structural_foundations=True
        ),
        "placements": placements,
        "ground_beams": ground_beams,
    }
    if result["counts"]["baseplates"] != {
        "BP1": 28,
        "BP2": 8,
        "BP3": 46,
        "BP4": 2,
        "BP5": 7,
        "BP6": 5,
    }:
        raise ValueError(f"柱脚符号数が凡例と一致しません: {result['counts']['baseplates']}")
    actual_beam_manual = result["manual_totals"]
    for symbol, expected_count in EXPECTED_GROUND_BEAM_COUNTS.items():
        row = actual_beam_manual["ground_beam_by_symbol"].get(symbol)
        if row is None or row["count"] != expected_count:
            raise ValueError(f"{symbol}の地中梁本数の手計算検査に失敗しました: {row}")
        if row["centerline_length_mm"] != EXPECTED_GROUND_BEAM_LENGTHS_MM[symbol]:
            raise ValueError(f"{symbol}の地中梁延長の手計算検査に失敗しました: {row}")
    if actual_beam_manual["ground_beam_gross_formwork_m2"] != (
        EXPECTED_GROUND_BEAM_GROSS_FORMWORK_M2
    ):
        raise ValueError(
            "地中梁A式の控除前手計算合計が確定値と一致しません: "
            f"{actual_beam_manual['ground_beam_gross_formwork_m2']}"
        )
    if actual_beam_manual["ground_beam_concrete_m3"] != EXPECTED_GROUND_BEAM_CONCRETE_M3:
        raise ValueError(
            "地中梁のコンクリート手計算合計が確定値と一致しません: "
            f"{actual_beam_manual['ground_beam_concrete_m3']}"
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = extract(args.source)
    payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
        print(args.output)
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
