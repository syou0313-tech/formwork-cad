"""符号から支えを起こし、断面を四辺の原線と照合する。"""

import math
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from statistics import median

from ..label_anchored_extraction_service import type_by_symbol_prefix
from ..unplaced_labels import suggested_type
from . import s2_foundation as foundation
from . import s3_lists as lists
from . import s3_stage as schedules
from . import s4_geometry as planar
from . import s4_stage as symbols
from . import s5_geometry as geometry
from . import s5_stage as stage

TAG_GRID_REACH_MM = 1500.0
MIN_CONTOUR_SIDE_MM = 150.0
# S5 の閉じた輪郭と同じ桁で、分割された同一直線の PDF 座標を束ねる。
_LINE_DECIMALS = 4
_LINE_EPSILON = 10 ** -_LINE_DECIMALS


def _nearby_pieces(job, point, radius, counts):
    """束の空白を実線にしない。S4 が所属を決めた線の、実在する線片を使う。"""
    cx, cy = point
    pieces = []
    hidden = job.get("破線の根拠", {})
    for number, line in job["線"]:
        x, y, u, v = line[:4]
        if (max(x, u) < cx - radius or min(x, u) > cx + radius
                or max(y, v) < cy - radius or min(y, v) > cy + radius):
            continue
        proof = hidden.get(number) or hidden.get(str(number), {})
        if line[5] and proof.get("種類") != "破線":
            counts["種別不明の破線・鎖線"] += 1
            continue
        if proof.get("図の境界で保留") or proof.get("保留の理由"):
            counts["所属か並びが未確定"] += 1
            continue
        ends = proof.get("線片ごとの端_mm")
        numbers = proof.get("原線", [number])
        if ends is None:
            if len(numbers) != 1:
                counts["原線片の位置なし"] += len(numbers)
                continue
            ends = [((x, y), (u, v))]
        if len(ends) != len(numbers):
            counts["原線片と位置の数が不一致"] += 1
            continue
        for source, (a, b) in zip(numbers, ends):
            if math.dist(a, b) <= _LINE_EPSILON:
                continue
            counts["破線" if proof.get("種類") == "破線" else "実線"] += 1
            pieces.append((source, a, b))
    return pieces


def _direction_families(pieces):
    """同じ向きと直角の線を組にし、回転した図形もその向きで測る。"""
    families = {}
    # 最も長い原線が示す向きを使う。建物全体の回転を水平に丸めない。
    for n, a, b in sorted(pieces, key=lambda p: (-math.dist(p[1], p[2]), p[0])):
        angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 90
        closest = min(families, key=lambda old: min(abs(old - angle), 90 - abs(old - angle)), default=None)
        if closest is not None and min(abs(closest - angle), 90 - abs(closest - angle)) <= planar.ANGLE_TOLERANCE_DEG:
            angle = closest
        families.setdefault(angle, []).append((n, a, b))
    return families


def _projected_sides(pieces, cos_a, sin_a):
    # 縦辺は x、横辺は y で索引を作る。端まで追う時は各原線の本来の区間を使う。
    vertical, horizontal = defaultdict(list), defaultdict(list)
    for n, a, b in pieces:
        x, y = a[0] * cos_a + a[1] * sin_a, -a[0] * sin_a + a[1] * cos_a
        u, v = b[0] * cos_a + b[1] * sin_a, -b[0] * sin_a + b[1] * cos_a
        if abs(u - x) < abs(v - y):
            vertical[round((x + u) / 2, _LINE_DECIMALS)].append((min(y, v), max(y, v), n, x, u))
        else:
            horizontal[round((y + v) / 2, _LINE_DECIMALS)].append((min(x, u), max(x, u), n, y, v))
    def measured_tracks(groups):
        # 丸めは同一直線の束を作る時だけ。対辺間の寸法は元の座標で測る。
        return {median((a + b) / 2 for _, _, _, a, b in group): group for group in groups.values()}

    return measured_tracks(vertical), measured_tracks(horizontal)


def _dimension_pairs(sides, width, tolerance):
    positions = sorted(sides)
    for i, low in enumerate(positions):
        # 回転を逆算した浮動小数の丸め分だけ、ちょうど境界にある実測値を拾う。
        epsilon = 8 * math.ulp(max(abs(low), width, abs(low + width), tolerance))
        first = bisect_left(positions, low + width - tolerance - epsilon, lo=i + 1)
        stop = bisect_right(positions, low + width + tolerance + epsilon, lo=first)
        for high in positions[first:stop]:
            yield low, high


def _edge_sources(pieces, track, low, high, tolerance):
    # 交差する長い通り芯・梁線を切り取って短い辺を作らない。
    inside = [(a, b, n) for a, b, n, t1, t2 in pieces
              if max(abs(t1 - track), abs(t2 - track)) <= tolerance
              and a >= low - tolerance and b <= high + tolerance
              and min(b, high) - max(a, low) > _LINE_EPSILON]
    if not inside:
        return [], False
    spans_side = min(a for a, _, _ in inside) <= low + tolerance and max(b for _, b, _ in inside) >= high - tolerance
    return sorted({n for _, _, n in inside}), spans_side


def find_section_rectangles(job, crossing, dimensions_mm, *, reach_mm=geometry.GRID_REACH_MM,
                            tolerance_mm=geometry.TOLERANCE_MM):
    """交点から reach_mm 以内の四角を、外周の四辺と断面二寸法で探す。

    戻り値は（該当する形の一覧、線の診断）。四辺の原線は外周の各頂点から次の
    頂点への辺の順。寸法の差は、実測した短辺・長辺から断面の同じ辺を引いた値。
    """
    cx, cy = crossing["位置_mm"]
    width, height = sorted(dimensions_mm)
    counts = Counter()
    detail = {"線種別の原線数": counts, "短辺の間隔の対": 0, "長辺の間隔の対": 0,
              "間隔二方向の組": 0, "四辺に線片がある組": 0}
    shapes = {}
    radius = reach_mm + math.hypot(width + tolerance_mm, height + tolerance_mm)
    pieces = _nearby_pieces(job, (cx, cy), radius, counts)
    for angle, family in _direction_families(pieces).items():
        radians = math.radians(angle)
        c, s = math.cos(radians), math.sin(radians)
        px, py = cx * c + cy * s, -cx * s + cy * c
        vert, horiz = _projected_sides(family, c, s)
        x_pairs = {d: list(_dimension_pairs(vert, d, tolerance_mm)) for d in {width, height}}
        y_pairs = {d: list(_dimension_pairs(horiz, d, tolerance_mm)) for d in {width, height}}
        detail["短辺の間隔の対"] += len(x_pairs[width]) + len(y_pairs[width])
        detail["長辺の間隔の対"] += len(x_pairs[height]) + len(y_pairs[height])
        for dx, dy in dict.fromkeys(((width, height), (height, width))):
            for left, right in x_pairs[dx]:
                for bottom, top in y_pairs[dy]:
                    if math.hypot(max(left - px, 0, px - right), max(bottom - py, 0, py - top)) > reach_mm:
                        continue
                    detail["間隔二方向の組"] += 1
                    edges = [_edge_sources(horiz[bottom], bottom, left, right, tolerance_mm),
                             _edge_sources(vert[right], right, bottom, top, tolerance_mm),
                             _edge_sources(horiz[top], top, left, right, tolerance_mm),
                             _edge_sources(vert[left], left, bottom, top, tolerance_mm)]
                    if not all(ids for ids, _ in edges):
                        continue
                    detail["四辺に線片がある組"] += 1
                    if not ((edges[0][1] and edges[2][1]) or (edges[1][1] and edges[3][1])):
                        continue
                    corners = ((left, bottom), (right, bottom), (right, top), (left, top))
                    ring = [(x * c - y * s, x * s + y * c) for x, y in corners]
                    key = tuple(sorted((round(x, _LINE_DECIMALS), round(y, _LINE_DECIMALS)) for x, y in ring))
                    if key in shapes:
                        continue
                    shape = geometry.rectangle(ring, min_side_mm=_LINE_EPSILON)
                    if shape is None:
                        continue
                    differences = [m - d for m, d in zip(shape["断面_mm"], (width, height))]
                    epsilon = 8 * math.ulp(max(abs(v) for point in ring for v in point))
                    if max(map(abs, differences)) > tolerance_mm + epsilon:
                        continue
                    shape["四辺の原線"] = [ids for ids, _ in edges]
                    shape["原線"] = sorted({n for ids, _ in edges for n in ids})
                    shape["寸法の差_mm"] = differences
                    shapes[key] = shape
    merged = _merge_near_shapes([shapes[k] for k in sorted(shapes)], tolerance_mm)
    if len(merged) < len(shapes):
        detail["ほぼ同じ四角の統合"] = [{"残した外周_mm": m["外周_mm"], "統合した外周_mm": m["統合した四角"]}
                                for m in merged if m.get("統合した四角")]
        shapes = {i: m for i, m in enumerate(merged)}
    if shapes:
        reason = "寸法に合う四角が一つ" if len(shapes) == 1 else "寸法に合う四角が複数"
    elif not pieces:
        reason = "探索範囲に使える実線・破線の線片がない"
    elif not detail["短辺の間隔の対"]:
        reason = "短辺の寸法に合う間隔の対辺がない"
    elif not detail["長辺の間隔の対"]:
        reason = "長辺の寸法に合う間隔の対辺がない"
    elif not detail["間隔二方向の組"]:
        reason = "交点の近くに両寸法の直交する対辺の組がない"
    elif not detail["四辺に線片がある組"]:
        reason = "寸法に合う辺の位置に収まる原線片が四辺にそろわない"
    else:
        reason = "四辺に線片はあるが向かい合う二辺を両端まで追えない"
    return [shapes[k] for k in sorted(shapes)], {**detail, "理由": reason}


def _tag_kind(value):
    """符号表の種類を優先し、一般名「基礎」だけは第5段の支えの呼称に分ける。"""
    observed = value.get("種類")
    if observed in stage.SUPPORT_TYPES:
        return observed
    if observed not in (None, "基礎"):
        return None
    code = value["符号"]
    tag = stage.SUPPORT_LABEL.fullmatch(code)
    if tag:
        # P・FP は型枠の計算区分ではなく、図から支えを探す時の呼称。
        name = stage.PREFIXES[tag[1]]
        if name in ("杭", "基礎の上の台"):
            return name
        suggested, _ = suggested_type(code, ())
        product = type_by_symbol_prefix(code, "FND" if observed == "基礎" else suggested)
        if product == "COL" and observed is None:
            return "柱"
        if product == "FND":
            return "独立基礎"
    return observed


def _tag_crossing(value, crossings, reach):
    if value.get("所属の保留"):
        return None, "符号の所属する図が決まらない"
    position = value.get("位置_mm") or {}
    point = position.get("X_mm"), position.get("Y_mm")
    if not all(type(n) in (int, float) and math.isfinite(n) for n in point):
        return None, "符号の建物座標が決まらない"
    distances = [(math.dist(point, grid["位置_mm"]), grid) for grid in crossings]
    shortest = min((d for d, _ in distances), default=math.inf)
    if shortest > reach:
        return None, "符号の探索範囲に通り芯の交点がない"
    nearest = [g for d, g in distances if abs(d - shortest) <= geometry.COORDINATE_EPSILON_MM]
    if len(nearest) != 1:
        return None, "符号に最も近い交点が複数ある"
    return nearest[0], None


def _merge_near_shapes(shapes, tolerance_mm):
    """四隅がすべて許容内で重なる四角（二重線・重なった線の数 mm のずれ）を一つにまとめる。

    残すのは断面の寸法との差が最も小さい四角。統合した相手の外周は「統合した四角」に残す。
    """
    def near(a, b):
        return all(min(math.dist(p, q) for q in b) <= tolerance_mm for p in a) and (
            all(min(math.dist(p, q) for q in a) <= tolerance_mm for p in b))

    kept = []
    for shape in sorted(shapes, key=lambda s: max(map(abs, s["寸法の差_mm"]))):
        for head in kept:
            if near(head["外周_mm"], shape["外周_mm"]):
                head.setdefault("統合した四角", []).append(shape["外周_mm"])
                head["原線"] = sorted({*head["原線"], *shape["原線"]})
                break
        else:
            kept.append(dict(shape))
    return sorted(kept, key=lambda s: sorted(s["外周_mm"]))


def _same_place(a, b):
    """同じ交点、または共に交点に結べず符号の位置が近い（相手は近くの交点に結べない符号）。"""
    if a.get("交点") and b.get("交点"):
        return a["交点"]["位置_mm"] == b["交点"]["位置_mm"]
    if a.get("交点") or b.get("交点"):
        return False
    pa, pb = (a.get("符号の位置_mm") or {}), (b.get("符号の位置_mm") or {})
    pa, pb = (pa.get("X_mm"), pa.get("Y_mm")), (pb.get("X_mm"), pb.get("Y_mm"))
    return all(type(n) in (int, float) for n in (*pa, *pb)) and math.dist(pa, pb) <= TAG_GRID_REACH_MM


def _narrow_by_partner(candidates, tolerance_mm):
    """同じ交点に確定した相手（台と独立基礎）との包含関係で、複数の四角を絞る。

    台は同じ交点の独立基礎の外周の中、独立基礎は同じ交点の台を中に含む物だけ残す。
    一つに絞れた時だけ確定し、何で絞ったかを探索の内訳と理由に残す。
    """
    from shapely.geometry import Polygon

    inner_kind, outer_kind = "基礎の上の台", "独立基礎"
    for _ in range(2):
        changed = False
        for row in candidates:
            value = row["値"]
            kind = value["種類"]
            choices = value.get("位置の選択肢")
            if row["状態"] == "確定" or value.get("探索結果") != "複数" or kind not in (inner_kind, outer_kind) or not choices:
                continue
            partner_kind = outer_kind if kind == inner_kind else inner_kind
            partners = [r["値"] for r in candidates
                        if r is not row and r["状態"] == "確定" and r["値"]["種類"] == partner_kind
                        and r["値"]["外周_mm"] and _same_place(r["値"], value)]
            if not partners:
                continue

            def fits(shape):
                mine = Polygon(shape["外周_mm"]).buffer(tolerance_mm)
                return all((mine.covers(Polygon(o["外周_mm"])) if kind == outer_kind
                            else Polygon(o["外周_mm"]).buffer(tolerance_mm).covers(Polygon(shape["外周_mm"])))
                           for o in partners)
            kept = [c for c in choices if fits(c)]
            if not kept or len(kept) == len(choices):
                continue
            near = "近くの" if not value.get("交点") else "同じ交点の"
            how = (f"{near}独立基礎の外周の中に収まる四角だけ" if kind == inner_kind
                   else f"{near}台を中に含む四角だけ")
            value["探索の内訳"] = {**value["探索の内訳"], "相手との関係で絞る": {
                "相手": [o["符号"] for o in partners], "条件": how, "絞る前の四角の数": len(choices),
                "絞った後の四角の数": len(kept)}}
            value["位置の選択肢"] = kept
            value["四角の数"] = len(kept)
            row["理由"] = f"寸法に合う四角が{len(choices)}つ。{how}に絞ると" + ("一つ" if len(kept) == 1 else f"{len(kept)}つ")
            if len(kept) == 1:
                value.update(kept[0], 位置_mm=list(kept[0]["芯_mm"]), 探索結果="一つ")
                value.pop("位置の選択肢")
                row.update(状態="確定", 確かめ="通った")
            changed = True
        if not changed:
            break


def _linked_dimensions(link):
    value = link["値"]
    section = schedules._dimension_mm(value.get("断面"))
    if link["状態"] != "確定" or not value.get("断面の記録") or not isinstance(section, dict):
        return None
    pair = section.get("幅_mm"), section.get("奥行_mm", section.get("せい_mm"))
    return pair if all(lists._positive_number(n) for n in pair) else None


def _symbol_center(mark):
    position = mark.get("位置_mm") or {}
    point = position.get("X_mm"), position.get("Y_mm")
    if all(type(n) in (int, float) and math.isfinite(n) for n in point) and not mark.get("所属の保留"):
        return [float(point[0]), float(point[1])]
    return None


def _support_from_link(job, link, kind, crossing, reason, reach_mm, tolerance_mm, *, center=None, center_source=None):
    """crossing が None で center（符号の位置か、人が指した点）がある時は、交点に結ばず center を探索の中心にする。"""
    mark = link["値"]
    section = mark.get("断面の記録")
    value = {**stage._scope(job), "符号": mark["符号"], "符号の札": [mark["符号"]], "種類": kind,
             "交点": crossing, "通り": crossing["通り"] if crossing else None,
             "階識別子": stage._floor(job, kind), "位置_mm": None, "外周_mm": None,
             "断面の記録": [section] if section else [], "断面の出どころ": link["出どころ"] if section else None,
             "四角の数": None, "探索の内訳": {}, "符号の位置_mm": mark.get("位置_mm")}
    question = None
    state = "不明"
    proof_refs = []
    dims = _linked_dimensions(link)
    free = crossing is None and center is not None and dims is not None and kind != "柱"
    if crossing is None and not free:
        value["探索結果"] = "交点待ち"
    elif crossing is not None and not dims:
        value["探索結果"] = "断面の問いが先"
        reason = "断面の問いが先。確定した二方向の寸法と記録番号が必要"
        question = link.get("問いの番号")
    else:
        shapes, details = find_section_rectangles(job, crossing or {"位置_mm": center}, dims,
                                                  reach_mm=reach_mm, tolerance_mm=tolerance_mm)
        used = {n for shape in shapes for n in shape["原線"]}
        proof_refs = [symbols._rail_record_number(job, n) for n, proof in job.get("破線の根拠", {}).items()
                      if used.intersection(proof["原線"])]
        value.update({"照合した寸法_mm": list(dims), "四角の数": len(shapes), "探索の内訳": details})
        reason = details["理由"]
        if details.get("ほぼ同じ四角の統合"):
            reason += f"（ほぼ同じ四角 {sum(len(m['統合した外周_mm']) for m in details['ほぼ同じ四角の統合'])} 個を統合）"
        if free:
            how = {"人": "人が指した点", None: "符号の位置"}[center_source]
            value.update({"交点に結べない": True, "探索の中心": how, "探索の中心_mm": list(center)})
            reason = f"通り芯の交点には結べていない。{how}を探索の中心にして、" + reason
        if len(shapes) == 1:
            shape, = shapes
            value.update(shape, 位置_mm=list(shape["芯_mm"]), 探索結果="一つ")
            state = "確定"
        elif free and not shapes:
            # 見つからない時は黙って符号の位置に置かず、交点待ちのまま問いを開いておく。
            value["探索結果"] = "交点待ち"
            reason = "符号の探索範囲に通り芯の交点がない。" + reason
        else:
            value["探索結果"] = "複数" if shapes else "見つからない"
            value["位置の選択肢"] = shapes
    refs = [*job.get("頼った値", ()), *link.get("頼った値", ()), mark["番号"], link["番号"],
            *value["断面の記録"], *(crossing or {}).get("頼った値", ()), *proof_refs]
    located = crossing is not None or value["探索結果"] in ("一つ", "複数")
    return stage.record(f"{link['番号']}-S5-support", "符号から起こした支え" if located else "支え符号の交点待ち",
                        value, state, "文字", reason, job, refs=refs, box=mark.get("bbox_紙pt"),
                        real_box=value.get("bbox_mm"), question=question, decisions=("D15", "D16", "D73"))


def _same_ring(first, second):
    # S5 の線の輪郭は頂点を小数第4位 mm まで保存する。断面の許容幅で別の形をまとめない。
    return all(any(math.dist(p, q) <= 2 * _LINE_EPSILON for q in second) for p in first) and (
        all(any(math.dist(q, p) <= 2 * _LINE_EPSILON for p in first) for q in second))


def _reconcile_contours(candidates, contours, minimum):
    remaining, excluded, merged = [], [], []
    located = [r for r in candidates if r["値"]["外周_mm"]]
    for contour in contours:
        ring = [tuple(p) for p in contour["外周_mm"]]
        if ring[-1] == ring[0]:
            ring.pop()
        if min(math.dist(a, b) for a, b in zip(ring, ring[1:] + ring[:1])) < minimum:
            excluded.append({"輪郭": contour, "理由": f"輪郭の短辺が {minimum:g} mm 未満"})
            continue
        matches = [r for r in located if _same_ring(r["値"]["外周_mm"], contour["外周_mm"])]
        if not matches:
            remaining.append(contour)
            continue
        merged.append({"輪郭": contour, "候補番号": [r["番号"] for r in matches]})
        for row in matches:
            row["値"].setdefault("一致した輪郭", []).append(contour)
            refs = [*contour.get("符号段の柱面", ())]
            if contour.get("記録"):
                refs.append(contour["記録"])
            row["頼った値"] = list(dict.fromkeys([*row["頼った値"], *refs]))
    return {"残す輪郭": remaining, "除外輪郭": excluded, "統合輪郭": merged}


def build_support_tags(job, links, *, contours=(), tag_reach_mm=TAG_GRID_REACH_MM,
                       shape_reach_mm=geometry.GRID_REACH_MM, tolerance_mm=geometry.TOLERANCE_MM,
                       min_contour_side_mm=MIN_CONTOUR_SIDE_MM):
    """第5段の図別 job と第3段「照合」を受け、符号ごとの支えと輪郭の振り分けを返す。

    contours は同じ図・階の geometry.rectangles の四角。記録番号が既にある時は
    「記録」で引き継ぐ。未確定の位置は常に None。断面待ちは既存の問いを参照する。
    """
    basis = job.get("土台") or {}
    crossings = basis.get("交点")
    if crossings is None:
        crossings = foundation.support_grid(basis) if basis else []
    candidates, unbound = [], []
    for link in links:
        mark = link["値"]
        if any(mark.get(k) != job.get(k) for k in ("棟", "図", "床の階", "柱の階")):
            continue
        kind = _tag_kind(mark)
        if not kind:
            continue
        grid, reason = _tag_crossing(mark, crossings, tag_reach_mm)
        row = _support_from_link(job, link, kind, grid, reason, shape_reach_mm, tolerance_mm,
                                 center=None if grid else _symbol_center(mark))
        (candidates if grid or row["値"]["探索結果"] in ("一つ", "複数") else unbound).append(row)
    return {"候補": candidates, "交点待ち": unbound, **_reconcile_contours(candidates, contours, min_contour_side_mm)}


def _point_answer(job, answer):
    if not isinstance(answer, dict) or not job.get("土台"):
        return None
    point = answer.get("点_紙pt")
    if (isinstance(point, (list, tuple)) and len(point) == 2
            and all(type(v) in (int, float) and math.isfinite(v) for v in point)
            and lists._inside(job["図の範囲_紙pt"], *point)):
        return symbols._building_coordinates(job["土台"])[0](point)
    return None


def _crossings(job):
    basis = job.get("土台") or {}
    crossings = basis.get("交点")
    if crossings is None:
        crossings = foundation.support_grid(basis) if basis else []
    return crossings


def pick_material(job, crossings, *, free, shapes=()):
    """画面で図を指す時の材料（紙の pt）。受け取り（_point_answer と交点・四角の照合）と同じ値から作る。

    交点の外も指せる問い（free）は、段が指した点の近くで四角を探す。四角の候補がある問いは、四角の中を指す。
    """
    basis = job.get("土台")
    if not basis or not job.get("図の範囲_紙pt") or not basis.get("縮尺_mm_per_紙pt") or not basis.get("建物の座標"):
        return None
    _, to_paper = symbols._building_coordinates(basis)
    placed = [c for c in crossings if c.get("位置_mm")]
    return {"図の範囲_紙pt": list(job["図の範囲_紙pt"]), "縮尺_mm_per_紙pt": basis["縮尺_mm_per_紙pt"],
            "交点_紙pt": [list(to_paper(c["位置_mm"])) for c in placed],
            # 画面のボタンに出す通りの名前（support_grid の「通り」。交点_紙pt と同じ順）。
            "交点の名前": ["-".join(str(v) for v in (c.get("通り") or {}).values()) or None for c in placed],
            "交点の許容_mm": geometry.TOLERANCE_MM, "交点の確認_mm": geometry.GRID_REACH_MM, "交点の外": bool(free),
            "四角_紙pt": [[list(to_paper(p)) for p in shape["外周_mm"]] for shape in shapes]}


def _confirm_grid(job, links, found, answers, reach_mm):
    by_id = {f"{link['番号']}-S5-support": link for link in links}
    crossings = _crossings(job)
    pending, questions = [], []
    for row in found["交点待ち"]:
        link = by_id[row["番号"]]
        free_ok = _linked_dimensions(link) is not None and row["値"]["種類"] != "柱"
        if free_ok:
            ask = stage.question(row["番号"] + "-grid", "5-1", job, "この符号の支えの位置を図で指してください（点）",
                                 row["理由"], form="I2", box=link["値"].get("bbox_紙pt"))
            ask["受ける形"] = {"点_紙pt": "支えの内側の点（通り芯の交点を指してもよい）"}
        else:
            ask = stage.question(row["番号"] + "-grid", "5-1", job, "この符号が載る通りの交点を図で指してください",
                                 row["理由"], form="I2", box=link["値"].get("bbox_紙pt"))
            ask["受ける形"] = {"点_紙pt": "確かめた通り芯の交点"}
        row["問いの番号"] = ask["番号"]
        ask["指す材料"] = pick_material(job, crossings, free=free_ok)
        if ask["指す材料"] and link["値"].get("所属の保留"):
            # 段は所属を保留した符号の点を受けない。画面でも受けずに理由を返す。
            ask["指す材料"]["受けない理由"] = "この符号は載る図が決まっていません。図を確定してから答えてください"
        answer = answers.get(ask["番号"])
        point = _point_answer(job, answer)
        matches = [c for c in crossings if point and math.dist(point, c["位置_mm"]) <= geometry.TOLERANCE_MM]
        placed = None
        if len(matches) == 1 and not link["値"].get("所属の保留"):
            placed = _support_from_link(job, link, row["値"]["種類"], matches[0], None,
                                        reach_mm, geometry.TOLERANCE_MM)
            placed["値"].update({"交点の出どころ": "人", "交点の問い": ask["番号"]})
        elif free_ok and point and not matches and not link["値"].get("所属の保留"):
            tried = _support_from_link(job, link, row["値"]["種類"], None, None, reach_mm, geometry.TOLERANCE_MM,
                                       center=list(point), center_source="人")
            if tried["値"]["探索結果"] == "一つ":
                placed = tried
                placed["値"].update({"交点の出どころ": "人", "交点の問い": ask["番号"]})
        if placed:
            found["候補"].append(placed)
            ask.update(状態="閉じた", 答え=answer)
        else:
            pending.append(row)
            if answer is not None:
                ask["受けなかった答え"] = ("指した点の近くに、断面の寸法に合う四角が一つ決まる位置を指してください"
                                          if free_ok else "図を確定し、その図で一つに決まる交点を指定してください")
        questions.append(ask)
    return pending, questions


def prepare_records(job, links, shapes, dimensions, answers, reach_mm):
    """符号の問いの優先順を守り、確かめた外周だけを輪郭・梁端へ渡す。"""
    from shapely.geometry import Point, Polygon

    found = build_support_tags(job, links, shape_reach_mm=reach_mm)
    unbound, questions = _confirm_grid(job, links, found, answers, reach_mm)
    candidates = found["候補"]
    _narrow_by_partner(candidates, geometry.TOLERANCE_MM)
    for row in candidates:
        value = row["値"]
        result = value["探索結果"]
        row["対象"] = "交点の支え"
        box = (row["根拠の位置"].get("紙の上の位置") or {}).get("bbox_pt")
        if result in ("複数", "見つからない"):
            prompt = "この支えの位置を図で指してください"
            q = stage.question(row["番号"] + "-position", "5-1", job, prompt, row["理由"], form="I2", box=box)
            choices = value.get("位置の選択肢", [])
            q["受ける形"] = {"点_紙pt": "支えの内側の点"}
            q["位置の選択肢"] = choices
            q["指す材料"] = pick_material(job, _crossings(job), free=not choices, shapes=choices)
            row["問いの番号"] = q["番号"]
            answer = answers.get(q["番号"])
            if isinstance(answer, dict):
                point = _point_answer(job, answer)
                if point and not choices:
                    # 人が示した別の位置も、断面と原線をもう一度照合する。
                    choices, _ = find_section_rectangles(job, {"位置_mm": point},
                                                         value["照合した寸法_mm"], reach_mm=0)
                selected = [s for s in choices if point and Polygon(s["外周_mm"]).covers(Point(point))]
                if len(selected) == 1:
                    shape, = selected
                    value.update(shape, 位置_mm=list(shape["芯_mm"]), 探索結果="人が位置を選択")
                    row.update(状態="確定", 出どころ="人", 確かめ="通った", 理由="人が示した位置と四辺を照合した")
                    row["根拠の位置"]["bbox_mm"] = shape["bbox_mm"]
                    q.update(状態="閉じた", 答え=answer)
                else:
                    q["受けなかった答え"] = "指した位置に四辺を確かめられる候補が一つ必要です"
            questions.append(q)
        elif result == "断面の問いが先" and not row["問いの番号"]:
            q = stage.question(row["番号"] + "-section", "5-1", job, "この符号の断面寸法を確かめてください",
                               row["理由"], form="I1", box=box)
            q["戻って確かめる手"] = "3-2"
            row["問いの番号"] = q["番号"]
            questions.append(q)
    contours = _reconcile_contours(candidates, shapes, MIN_CONTOUR_SIDE_MM)
    by_footprint = defaultdict(list)
    for row in candidates:
        value = row["値"]
        if value["外周_mm"]:
            ring = tuple(sorted((round(x, _LINE_DECIMALS), round(y, _LINE_DECIMALS)) for x, y in value["外周_mm"]))
            by_footprint[value["種類"], ring].append(row)
    for rows in by_footprint.values():
        for row in rows:
            value = row["値"]
            box = (row["根拠の位置"].get("紙の上の位置") or {}).get("bbox_pt")
            if len(rows) > 1:
                reason = "同じ種類の複数の符号が同じ四辺を指している"
                q = stage.question(row["番号"] + "-duplicate", "5-1", job,
                                   "この輪郭に対応する符号を図で確かめてください", reason, form="I2", box=box)
                value.update({"競合する符号": [r["番号"] for r in rows], "観測した外周_mm": value["外周_mm"],
                              "位置_mm": None, "外周_mm": None, "探索結果": "符号が競合"})
                row.update(状態="不明", 理由=reason, 確かめ="未", 問いの番号=q["番号"])
                questions.append(q)
            elif value["種類"] == "柱":
                position, state, source, reason, refs, q = stage._position_column(
                    row["番号"], job, value, value["交点"], dimensions, answers, box, row["出どころ"],
                )
                value.update(position)
                row["頼った値"].extend(refs)
                row.update(状態=state, 理由=reason, 出どころ=source, 確かめ="通った" if state == "確定" else "未")
                if q:
                    questions.append(q)
                    row["問いの番号"] = q["番号"]
    for row in candidates:
        faces = [n for contour in row["値"].get("一致した輪郭", ()) for n in contour.get("符号段の柱面", ())]
        if faces:
            row["値"]["符号段の柱面"] = faces
    return candidates, unbound, questions, contours
