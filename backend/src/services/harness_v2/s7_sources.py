"""高さ資料の番号・図面上の位置を、前段の台帳と照らす。"""

import re
from collections import defaultdict

from . import s2_levels
from .s7_heights import ABSOLUTE, BOTTOM, TOP, fields, finite


def scope(row, value=None):
    value = fields(row) if value is None else value
    floor = s2_levels.floor_identifier(value.get("階識別子") or value.get("床の階"))
    return value.get("棟") or s2_levels.WHOLE, floor


def box(value):
    if isinstance(value, (list, tuple)) and len(value) == 4 and all(finite(n) for n in value):
        x, y, right, bottom = value
        if x < right and y < bottom:
            return tuple(value)
    return None


def contains(outer, inner):
    return outer and inner and outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def paper(row):
    return box(((row.get("根拠の位置") or {}).get("紙の上の位置") or {}).get("bbox_pt"))


def level_records(building, book, index):
    """新旧の台帳を受け、人の回答を採った時はその記録番号で引く。"""
    entries = {**(book.get("階") or {}), **(book.get("別の基準") or {}), "GL": book.get("GL")}
    tag = re.sub(r"[^0-9A-Za-z]+", "", building) or "all"
    by_basis = {}
    for name, entry in entries.items():
        pending = index.get(f"S2-height-{tag}-{name}")
        if entry:
            legacy = f"S2-height-{building}-{name}-answer" if entry.get("道") == "人の答え" else f"S2-height-{tag}-{name}"
            record = index.get(entry.get("記録番号") or legacy)
            if record and finite(fields(record).get(ABSOLUTE)) and fields(record)[ABSOLUTE] == entry.get(ABSOLUTE):
                by_basis[name] = record
        elif pending and pending["状態"] == "不明":
            by_basis[name] = pending
    return by_basis


def floor_candidates(zones, levels, shelves, index):
    """同じ図と頁の位置の両方が合い、区画が一つの手がかりを返す。"""
    zones_by_drawing = defaultdict(list)
    for zone in zones:
        loc = zone.get("根拠の位置") or {}
        if (bounds := paper(zone)) and (drawing := fields(zone).get("図")):
            zones_by_drawing[(*scope(zone), drawing, loc.get("頁"))].append((zone["番号"], bounds))

    matched = defaultdict(list)

    def match(row, buildings, floor, drawings, page, bounds):
        hits = {number for building in buildings for drawing in drawings
                for number, outer in zones_by_drawing.get((building, floor, drawing, page), ())
                if contains(outer, bounds)}
        if len(hits) == 1:
            matched[next(iter(hits))].append(row)

    for building, book in levels.items():
        for candidate in book.get("区画の FL", ()):
            if record := index.get(candidate.get("記録番号")):
                match(record, (building,), candidate.get("階識別子"), candidate.get("図") or (),
                      candidate.get("頁"), box(candidate.get("範囲_紙pt")))
    for row in shelves:
        shelf = row.get("仮置き") or {}
        first = shelf.get("最初の読み")
        if shelf.get("使う段の手", shelf.get("戻す手")) != "7-4" or not isinstance(first, dict):
            continue
        evidence = {**fields(row), **first}
        building, floor = scope(row, evidence)
        buildings = (building,) if evidence.get("棟") else levels.keys() or (building,)
        match(row, buildings, floor, (evidence.get("図"),),
              (row.get("根拠の位置") or {}).get("頁"), paper(row))
    return matched


def compare_shelf(shelf, reading):
    record = {**shelf["仮置き"]}
    first = record["最初の読み"]
    distinct = (shelf["番号"] != reading["番号"] and shelf["番号"] not in reading.get("頼った値", ()))
    old, new = first.get(ABSOLUTE), fields(reading).get(ABSOLUTE)
    same_kind = first.get("高さの種類") == fields(reading).get("高さの種類")
    result = ("一致" if old == new else "食い違い") if distinct and same_kind and finite(old) and finite(new) else "照合待ち"
    record.update({"後の読み": {"記録番号": reading["番号"], ABSOLUTE: new,
                               "高さの種類": fields(reading).get("高さの種類"), "照合": result},
                   "出どころが別か": distinct,
                   "行き先": "使う" if result == "一致" and reading["状態"] == "確定" else record.get("行き先", "未定")})
    return {**shelf, "仮置き": record}


def compare_height_reference(original, measured):
    """梁・柱・床で、同じ位置の同じ高さを独立した図から読み直した時だけ採用する。"""
    shelf = original["仮置き"]
    first = shelf.get("最初の読み")
    value = fields(measured)
    if not isinstance(first, dict) or not first.get("図") or first["図"] != value.get("図"):
        return None
    if scope(original, first) != scope(measured) or not scope(measured)[1]:
        return None
    before, after = original.get("根拠の位置") or {}, measured.get("根拠の位置") or {}
    if (not before.get("頁") or not after.get("頁") or before["頁"] == after["頁"]
            or not box(before.get("bbox_mm")) or box(before["bbox_mm"]) != box(after.get("bbox_mm"))):
        return None
    keys = (TOP, BOTTOM, "天端の床からの高さ_mm", "下端の床からの高さ_mm", "柱の高さ_mm",
            "せい_mm", "段差_mm", "仕上げの高さ_1階基準_mm")
    dimensions = {k: first[k] for k in keys if k in first}
    if not dimensions or not all(finite(height) and finite(value.get(k)) and value[k] == height
                                 for k, height in dimensions.items()):
        return None
    return {**original, "仮置き": {
        **shelf, "使う段の手": measured["手"], "出どころが別か": True,
        "後の読み": {"記録番号": measured["番号"], "照合": "一致", **dimensions},
        "行き先": "数量に使った（高さの元の手で別図の寸法を照合）", "使用先の記録": [measured["番号"]],
    }}
