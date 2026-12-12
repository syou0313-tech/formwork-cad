"""二重登録の疑いを拾う。数量や部材は変更せず、比較した部材と根拠を返す。"""
from __future__ import annotations

import math
from collections import defaultdict

from shapely import STRtree, box

from src.services.face_classes import symbol_key
from src.services.reading_sources import ReviewSource, page_box
from src.services.value_sources import unplaced_now


def _model_box(member):
    if unplaced_now(member):
        return None
    x, y, z, w, d, h = (member.get(k) for k in ("pos_x", "pos_y", "pos_z", "width", "depth", "height"))
    if (not all(type(v) in (float, int) and math.isfinite(v) for v in (x, y, z, w, d, h))
            or min(w, d, h) <= 0):
        return None
    return (x - w / 2, y - d / 2, x + w / 2, y + d / 2, z - h / 2, z + h / 2)


def _ratio(a0, a1, b0, b1):
    """長い方に対する重なりの割合。包含だけでは別の長さの部材を拾わない。"""
    length = max(a1 - a0, b1 - b0)
    return (min(a1, b1) - max(a0, b0)) / length if length > 0 else 0


def _matches(a, b, *, drawing: bool) -> bool:
    same_name = bool(a["name"]) and a["name"] == b["name"]
    if a["parent"] == b["id"] or b["parent"] == a["id"]:
        return False
    if a["segment"] != b["segment"]:
        return False
    if a["model"] and b["model"]:
        vertical = _ratio(*a["model"][4:], *b["model"][4:])
        if vertical < (0.9 if same_name else 0.98):
            return False
    left, right = a["origin"], b["origin"]
    same_page = (left and right and not left.invalid and not right.invalid and left.page == right.page
                 and (left.digest == right.digest if left.digest and right.digest else
                      left.drawing_id and left.drawing_id == right.drawing_id))
    if drawing:
        if not same_name or not same_page:
            return False
    elif same_page:
        # 部分図ごとに原点が異なる。原図上で離れた部材は同一扱いしない。
        if a["drawing"] and b["drawing"]:
            if not all(_ratio(a["drawing"][i], a["drawing"][i + 2],
                              b["drawing"][i], b["drawing"][i + 2]) > 0 for i in (0, 1)):
                return False
        elif left.rectangles and right.rectangles and not any(
                r[0] < s[2] and r[2] > s[0] and r[1] < s[3] and r[3] > s[1]
                for r in left.rectangles for s in right.rectangles):
            return False
    key = "drawing" if drawing else "model"
    limit = 0.9 if same_name else 0.98
    return all(_ratio(a[key][i], a[key][i + 2], b[key][i], b[key][i + 2]) >= limit for i in (0, 1))


def _record(member):
    ai = member.get("ai_extracted") or {}
    evidence = ai.get("input_evidence") if isinstance(ai, dict) else None
    split = evidence.get("split_from_variable_height") if isinstance(evidence, dict) else None
    return {
        "id": str(member["id"]), "name": symbol_key(member.get("name")),
        "model": _model_box(member), "drawing": page_box(member.get("source_bbox")),
        "segment": split.get("segment_index") if isinstance(split, dict) else None,
        "parent": str(member.get("parent_member_id")), "origin": ReviewSource.for_member(member),
    }


def _groups(rows: list[dict], basis: str, known: dict[str, int]):
    """同じ重なりの連鎖は1組にまとめる。重複した全対を保存するとメモリが部材数の二乗になる。"""
    located = [r for r in rows if r[basis]]
    if len(located) < 2:
        return
    shapes = [box(*r[basis][:4]) for r in located]
    tree = STRtree(shapes)
    parents = list(range(len(located)))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for i, a in enumerate(located):
        for j in tree.query(shapes[i]):
            if i >= j or root(i) == root(j):
                continue
            b = located[j]
            # 三次元の比較ですでに同じ組になった相手を、原図でも別の組に数えない。
            if a["id"] in known and known[a["id"]] == known.get(b["id"]):
                continue
            if _matches(a, b, drawing=basis == "drawing"):
                parents[root(j)] = root(i)
    groups = defaultdict(list)
    for index, row in enumerate(located):
        groups[root(index)].append(row["id"])
    yield from (ids for ids in groups.values() if len(ids) > 1)


def find_overlaps(members: list[dict]) -> list[dict]:
    """同じ階・同じ種類で各方向が長い方の90%以上重なる組。異符号のモデルは98%以上に絞る。

    各部材が少なくとも一つの相手と重なる組で返す。
    読取枠は部材の外形とは限らないので、同じ原図・頁・符号が分かる時だけ比較する。
    """
    groups = defaultdict(list)
    for member in members:
        if not member.get("is_deleted") and member.get("type"):
            groups[str(member.get("floor_id")), member["type"]].append(_record(member))

    result = []
    for key in sorted(groups):
        rows = sorted(groups[key], key=lambda r: r["id"])
        if len(rows) < 2:
            continue
        known = {}
        for basis in ("model", "drawing"):
            for ids in _groups(rows, basis, known):
                if basis == "model":
                    known.update({mid: len(result) for mid in ids})
                    reason = ("同じ階・種類で幅・奥行・高さがそれぞれ長い方の90%以上重なる相手があります。"
                              "別の部分図では原点の違いも確認してください。")
                else:
                    reason = ("同じ原図・頁に、同じ符号と種類で読取枠が縦横とも90%以上重なる相手があります。"
                              "同じ部材を繰り返し読んでいないか確認してください。")
                result.append({"member_ids": ids, "basis": basis, "reason": reason})
    return result
