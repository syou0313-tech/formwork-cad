"""S11 の積算入口。記録の実寸を製品に渡す手前で一度だけ m に直す。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from types import SimpleNamespace

from shapely.geometry import Polygon
from shapely.ops import unary_union

from ...utils.jis_round import jis_round
from ..calculation_constants import BASE_SLAB_POLICY
from ..estimation_service import (
    STAIR_LANDING_MAX_M,
    EstimationService,
    _connection_neighbors,
    _member_box,
    _side_contacts_of,
)
from . import manual_quantity
from . import s0_intake as s0

UNITS = ("㎡", "m³")
MM_PER_M = 1000
INPUT_ISSUES = ("積算入力の食い違い", "積算入力の未確認")
BEAM_TYPES = ("梁", "大梁", "小梁", "基礎梁")


def _end_areas(member, adjacent):
    """製品と同じ接続面を使い、両端を丸め前の面積で記録する。"""
    if member.type not in {"WAL", "GIR", "BEM", "FGB"}:
        return {}
    along_x = member.width > member.depth
    axis = "X" if along_x else "Y"
    bounds = _member_box(member)
    span = bounds[3] - bounds[2] if along_x else bounds[1] - bounds[0]
    full = span * (bounds[5] - bounds[4])
    faces = [
        _side_contacts_of(bounds, neighbor)
        for neighbor in _connection_neighbors(member, adjacent)
        if member.type != "WAL" or neighbor.type != "STR"
    ]
    ends = {}
    for side in ("-", "+"):
        covered = [face[(axis, side)] for face in faces if (axis, side) in face]
        hidden = unary_union(covered).area if covered else 0.0
        free = max(full - hidden, 0.0)
        ends[side] = {"㎡": free, "表示_㎡": jis_round(free, 2),
                      "根拠": {"端の面積_㎡": full, "接続面積_㎡": hidden}}
    return ends


def finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def quantity(value):
    return finite(value) and value >= 0


def _text(value):
    return isinstance(value, str) and value.strip() and value.strip() != "不明"


def _pair(value):
    return isinstance(value, (list, tuple)) and len(value) == 2 and all(map(finite, value))


PRODUCT_TYPES = {
    "柱": ("COL", "_calc_column"),
    "基礎柱": ("COL", "_calc_column"),
    "梁": ("BEM", "_calc_beam"),
    "大梁": ("GIR", "_calc_beam"),
    "小梁": ("BEM", "_calc_beam"),
    "基礎梁": ("FGB", "_calc_foundation_beam"),
    "床": ("SLB", "_calc_slab"),
    "床板": ("SLB", "_calc_slab"),
    "スラブ": ("SLB", "_calc_slab"),
    "べた基礎": ("SLB", "_calc_slab"),
    "耐圧スラブ": ("SLB", "_calc_slab"),
    "壁": ("WAL", "_calc_wall"),
    "基礎": ("FND", "_calc_foundation"),
    "独立基礎": ("FND", "_calc_foundation"),
    "布基礎": ("FND", "_calc_foundation"),
    "階段": ("STR", "_calc_stairs"),
    "パラペット": ("PAR", "_calc_parapet"),
    "擁壁": ("RWL", "_calc_retaining_wall"),
    "ピット": ("PIT", "_calc_pit"),
    "庇": ("EVE", "_calc_eave"),
    "土間": ("DOM", "_calc_doma"),
    "手すり壁": ("HRW", "_calc_handrail_wall"),
}


@dataclass(frozen=True)
class ProductInput:
    member: SimpleNamespace
    width: float
    height: float
    depth: float
    conversion: dict


def _positive(value):
    return finite(value) and value > 0


def _rectangle(points):
    if not isinstance(points, (list, tuple)) or not points or not all(map(_pair, points)):
        raise ValueError("矩形の製品計算に渡せる外周ではない")
    corners = list(map(tuple, points))
    if corners[0] == corners[-1]:
        corners.pop()
    x, y = (sorted({p[i] for p in corners}) for i in (0, 1))
    if (len(corners) != 4 or len(set(corners)) != 4 or len(x) != 2 or len(y) != 2
            or any((a[0] == b[0]) == (a[1] == b[1]) for a, b in zip(corners, corners[1:] + corners[:1]))):
        raise ValueError("矩形の製品計算に渡せる外周ではない")
    return [x[1] - x[0], y[1] - y[0]], [(x[0] + x[1]) / 2, (y[0] + y[1]) / 2]


def _input_issue(member):
    if member.get("積算入力の食い違い"):
        return "積算入力の根拠が食い違う"
    if member.get("積算入力の未確認"):
        return "高さの根拠が未確認"
    intervals = member.get("高さの区間")
    if member.get("穴_mm") or (intervals and (not isinstance(intervals, (list, tuple)) or len(intervals) > 1)):
        return "穴や段差のある部材を矩形の製品計算に渡せない"
    if member.get("種類") in BEAM_TYPES and member.get("内法の長さは仮"):
        if member.get("幅の照合") is False or member.get("長さの照合") is False or member.get("接続の照合保留"):
            return "梁の幅・長さ・接続の照合が通らない"
        if "内法の長さ_mm" in member:
            span, length = member["内法の長さ_mm"], member.get("長さ_mm")
            if not (_positive(span) and _positive(length)):
                return "梁の内法の長さが未確認"
            # 第5段の内法は小数4桁。第6段の仮の長さは小数1桁に丸める場合がある。
            if round(length, 4) != span and round(span, 1) != length:
                return "梁の内法と長さが食い違う"
    return None


def product_input(record, *, absolute=False):
    value = record["値"]
    if record["状態"] not in ("確定", "仮") or not isinstance(value, dict):
        if isinstance(value, dict) and any(value.get(key) for key in INPUT_ISSUES):
            raise ValueError(record["理由"])
        raise ValueError("部材の積算入力が未確認")
    if issue := _input_issue(value):
        raise ValueError(issue)
    kind = value.get("種類")
    if kind == "基礎の上の台" and value.get("積算の種類の問い") and not value.get("積算の種類"):
        raise ValueError("符号に対応する積算の種類を人が確認する")
    if not isinstance(kind, str) or kind not in PRODUCT_TYPES:
        raise ValueError("判断表に合う部材の種類が未確認" if not _text(kind)
                         else "判断表に無い部材")
    code, _ = PRODUCT_TYPES[kind]
    rectangle, center = _rectangle(value.get("外周_mm")) if value.get("外周_mm") else (None, None)
    dimension = "断面_mm" if code == "COL" else "平面寸法_mm"
    section = value.get(dimension) or rectangle
    position = value.get("位置_mm") or center
    if rectangle and value.get("探索結果") in ("一つ", "人が位置を選択"):
        # S5 の断面は短辺・長辺の順。重心も同じ外周から得た値と厳密に照合する。
        if dimension == "断面_mm" and _pair(section) and sorted(section) == sorted(rectangle):
            section = rectangle
        if _pair(position) and tuple(position) == Polygon(value["外周_mm"]).centroid.coords[0]:
            position = center
    if rectangle and (_pair(section) and list(section) != rectangle or _pair(position) and list(position) != center):
        raise ValueError("外周と部材の寸法・位置が食い違う")
    height, bottom = value.get("高さ_mm"), value.get("下端_階相対_mm")
    floor = value.get("階識別子")
    if not (_pair(section) and min(section) > 0 and _pair(position)
            and finite(bottom) and _positive(height) and _text(floor)):
        raise ValueError("既知の部材の実寸・位置・高さ・階の根拠が足りない")
    offset = value.get("床の高さ_1階基準_mm") if absolute else 0
    if not finite(offset):
        raise ValueError("接続する部材の高さを共通の基準で確かめられない")
    inputs_mm = {
        "幅": section[0], "高さ": height, "奥行": section[1],
        "x": position[0], "y": position[1], "z": offset + bottom + height / 2,
    }
    if not all(map(finite, inputs_mm.values())):
        raise ValueError("部材の座標が積算に使える数でない")
    metres = {key: amount / MM_PER_M for key, amount in inputs_mm.items()}
    member = SimpleNamespace(
        id=record["番号"], name=value.get("符号") or record["番号"], type=code,
        width=metres["幅"], height=metres["高さ"], depth=metres["奥行"],
        pos_x=metres["x"], pos_y=metres["y"], pos_z=metres["z"], floor_id=floor,
        bottom_face_policy=BASE_SLAB_POLICY if kind in ("耐圧スラブ", "べた基礎") else value.get("底面の扱い"),
    )
    if code == "STR":
        steps, riser, tread = (value.get(key) for key in ("段数", "蹴上_mm", "踏面_mm"))
        side, landing = value.get("側板のせい_mm"), value.get("踊り場_mm")
        if not (type(steps) is int and steps > 0 and _positive(riser) and _positive(tread)
                and quantity(side) and (landing == [] or _pair(landing) and min(landing) > 0)):
            raise ValueError("階段の段・側板・踊り場の根拠が足りない")
        member.properties = {"step_count": steps, "riser": riser, "tread": tread, "side_depth": side}
        if landing:
            member.properties.update(landing_width=landing[0] / MM_PER_M, landing_depth=landing[1] / MM_PER_M)
    return ProductInput(member, member.width, member.height, member.depth, {
        "決まり": "D73", "手": "11-1", "変換前_mm": inputs_mm, "変換後_m": metres,
        "zの基準": "一階の床" if absolute else "所属階の構造天端",
    })


def column_product_input(record):
    """独立柱の単位変換を従来の呼び出し口からも使えるようにする。"""
    return product_input(record)


def contact_numbers(source):
    value = source["値"]
    numbers = value.get("接続部材の記録") if isinstance(value, dict) else None
    if not isinstance(numbers, (list, tuple)) or not all(map(_text, numbers)):
        raise ValueError("既知の部材の接続を確認した記録が足りない")
    if source["番号"] in numbers:
        raise ValueError("部材が自身を接続相手として参照している")
    return list(dict.fromkeys(numbers))


def _openings(value):
    raw = value.get("開口_mm")
    if not isinstance(raw, list) or not all(_pair(pair) and min(pair) > 0 for pair in raw):
        raise ValueError("既知の部材の開口を確認した記録が足りない")
    numbers = value.get("開口の記録") or ()
    return [SimpleNamespace(
        name=numbers[i] if i < len(numbers) else f"開口 {i + 1}", width=w / MM_PER_M, height=h / MM_PER_M,
    ) for i, (w, h) in enumerate(raw)]


def _product_result(source, inputs, adjacent):
    member = inputs.member
    _, formula = PRODUCT_TYPES[source["値"]["種類"]]
    calculate = getattr(EstimationService, formula)
    args = member, inputs.width, inputs.height, inputs.depth
    if member.type in {"WAL", "SLB"}:
        value = source["値"]
        return calculate(*args, _openings(value), adjacent=adjacent,
                         wall_structure=value.get("構造") == "壁式")
    if member.type == "COL":
        return calculate(*args, adjacent, column_through=source["値"].get("柱を通す", True))
    if member.type in {"GIR", "BEM", "FGB"}:
        return calculate(*args, adjacent)
    if member.type == "STR" and adjacent:
        raise ValueError("階段の側面ごとの接続を製品計算に渡せない")
    return calculate(*args)


def _valid_grid(grid):
    if not isinstance(grid, dict):
        return _text(grid)
    for axis in ("X", "Y"):
        names = grid.get(axis)
        if isinstance(names, list):
            if not names or not all(map(_text, names)):
                return False
        elif not _text(names):
            return False
    return True


def proof_crop(place):
    """符号・支えの段の切り出しと、部材の形の段の切り出しを同じ形で引く。"""
    crop = place.get("切り出し")
    return crop if isinstance(crop, dict) else {
        "画像_png": place.get("切り出し画像"), "画像の参照": place.get("切り出し画像の参照"),
    }


def missing_proof_fields(record):
    """D50 の 4 欄を S5 の証明の形で調べる。切り出しの位置だけでは証明にならない。"""
    proof = record.get("手拾いの証明")
    proof = proof if isinstance(proof, dict) else {}
    place, ways, reply = (proof.get(key) for key in ("場所", "試した道", "問いと答え"))
    crop = proof_crop(place) if isinstance(place, dict) else {}
    grid = place.get("通り") if isinstance(place, dict) else None
    valid_place = (
        (manual_quantity.png_crop(crop.get("画像_png")) or _text(crop.get("画像の参照")))
        and _text(place.get("図番"))
        and _valid_grid(grid)
    )
    valid_ways = (
        isinstance(ways, list)
        and len(ways) == 3
        and (
            all(
                isinstance(way, dict)
                and way.get("道") == name
                and _has_route_reason(way.get("理由") or way.get("足りない物"))
                for way, name in zip(ways, ("通常", "代替", "最後"))
            )
            or record["段"] == "S0"
            and all(
                _text(way) and way.startswith(prefix) and ":" in way and _text(way.split(":", 1)[1])
                for way, prefix in zip(ways, ("通常の道", "通常でない時の道", "それも無い時の扱い"))
            )
        )
    )
    answer = reply.get("答え") if isinstance(reply, dict) else None
    valid_reply = isinstance(reply, dict) and (
        _text(reply.get("理由"))
        if answer == "聞いていない"
        else _text(reply.get("問いの番号") or reply.get("番号"))
        and (_text(answer) and answer not in ("答え待ち", "未回答", "未") or isinstance(answer, dict) and bool(answer))
    )
    if record["段"] == "S0" and _text(reply) and ":" in reply:
        number, text = (value.strip() for value in reply.split(":", 1))
        valid_reply = all(map(_text, (number, text))) and text not in ("答え待ち", "未回答", "未")
    return [
        key
        for key, valid in (
            ("場所", valid_place),
            ("手", _text(proof.get("手"))),
            ("試した道", valid_ways),
            ("問いと答え", valid_reply),
        )
        if not valid
    ]


def _has_route_reason(value):
    return _text(value) or isinstance(value, list) and bool(value) and all(map(_text, value))


def _manual_quantity(source):
    value = source["値"] if isinstance(source["値"], dict) else {}
    entry = value.get("手拾い", value) if source["段"] == "S4" else value.get("手拾い")
    if not isinstance(entry, dict) or missing_proof_fields(source) or not source.get("問いの番号"):
        return {}
    evidence = entry.get("根拠")
    if (
        entry.get("単位") not in UNITS
        or not quantity(entry.get("数量"))
        or not isinstance(evidence, dict)
        or evidence.get("図番") != source["手拾いの証明"]["場所"]["図番"]
        or not manual_quantity.matches(evidence.get("計算式"), entry["数量"])
        or manual_quantity.too_large(entry["数量"], entry["単位"])
    ):
        return {}
    unit = entry["単位"]
    return {
        unit: jis_round(entry["数量"], 2 if unit == "㎡" else 3),
        "計算の根拠": [evidence["計算式"]],
        "手拾いの数量根拠": evidence.copy(),
    }


def _provisional_beam_sides(member):
    """高さの基準が決まらない梁の仮の数量。両側面×内法の長さ×せい（控除は未確認）。"""
    if not member.get("内法の長さは仮") or member.get("種類") not in BEAM_TYPES or _input_issue(member):
        return None
    width, length, depth = (member.get(key) for key in ("幅_mm", "長さ_mm", "高さ_mm"))
    if not all(map(_positive, (width, length, depth))):
        return None
    # 第6段の投影計算で生じた微小誤差だけを除く。第5段の内法（小数4桁）に
    # 近くても実測に差があれば、その精度を保ち、仮の長さも丸め直さない。
    rounded = round(length, 4)
    if rounded > 0 and math.isclose(length, rounded, rel_tol=0, abs_tol=1e-9):
        length = rounded
    area = 2 * length * depth / MM_PER_M**2
    volume = width * length * depth / MM_PER_M**3
    return {
        "㎡": jis_round(area, 2), "m³": jis_round(volume, 3),
        "計算の根拠": [f"仮: 両側面 2 × 内法の長さ {length}mm × せい {depth}mm = {area:.4f}㎡"
                       f"／体積 幅 {width}mm × 長さ × せい = {volume:.4f}m³"],
        "未確認": ["高さの基準（天端・下端の床からの高さ）", "梁の記号の意味",
                 "区分（面ごとの型枠）の確認", "床・柱との取り合いの控除（控除は未確認・0 とは確定していない）"],
    }


def _provisional_support_sides(member):
    """人が厚さ（高さ）を答えた独立基礎・基礎柱の仮の数量。側面（外周の長さ × 厚さ）。底面・控除は未確認。"""
    if (member.get("種類") not in ("独立基礎", "基礎柱") or _input_issue(member)
            or member.get("下端_階相対_mm") is not None):
        return None
    height, ring = member.get("高さ_mm"), member.get("外周_mm")
    if not _positive(height) or not isinstance(ring, (list, tuple)) or len(ring) < 3 or not all(map(_pair, ring)):
        return None
    polygon = Polygon(ring)
    if not polygon.is_valid or polygon.area <= 0:
        return None
    entered = member.get("断面_mm") or member.get("平面寸法_mm")
    if entered:
        try:
            x0, y0, x1, y1 = polygon.bounds
            if sorted(round(v, 1) for v in entered) != sorted(round(v, 1) for v in (x1 - x0, y1 - y0)):
                return None
        except TypeError:
            return None
    perimeter, plane = polygon.length, polygon.area
    area = perimeter * height / MM_PER_M**2
    volume = plane * height / MM_PER_M**3
    return {
        "㎡": jis_round(area, 2), "m³": jis_round(volume, 3),
        "計算の根拠": [f"仮: 側面 外周の長さ {perimeter:.1f}mm × 厚さ（高さ）{height}mm = {area:.4f}㎡"
                       f"／体積 平面 {plane:.1f}mm² × {height}mm = {volume:.4f}m³"],
        "未確認": ["底面（型枠に入れていない）", "基礎と台の重なりの控除（0 とは確定していない）",
                 "梁の貫通・取り合いの控除（0 とは確定していない）", "下端の高さ・位置・階の根拠"],
    }


def calculate_member(source, contacts=None):
    """部材の数量記録と、数量が決まらない時の I7 の問いを返す。"""
    member = source["値"] if isinstance(source["値"], dict) else {}
    value = {
        "部材の記録": source["番号"],
        "符号": member.get("符号") or source["番号"],
        "種類": member.get("種類"),
        "階識別子": member.get("階識別子"),
        "区分": member.get("区分"),
        "㎡": None,
        "m³": None,
        "計算の根拠": [],
    }
    for field in ("積算入力の根拠", *INPUT_ISSUES, "積算の種類の根拠"):
        if field in member:
            value[field] = member[field]
    state = source["状態"]
    question = None
    deps = list(dict.fromkeys([source["番号"], *source["頼った値"], *member.get("開口の根拠", ())]))
    number = f"{source['番号']}-S11-quantity"
    reason = "製品の計算で型枠面積とコンクリート体積を算出した"
    asked = source.get("問いの番号")
    if state == "手拾い":
        entered = _manual_quantity(source)
        value.update(entered)
        reason = (
            "人が入力した手拾い数量を引き継いだ" if entered else "手拾いの数量と根拠を待っている"
        )
    else:
        try:
            inputs = product_input(source)
            connected = []
            for target in contact_numbers(source):
                neighbor = (contacts or {}).get(target)
                if neighbor is None:
                    raise ValueError("既知の部材の接続相手の記録が足りない")
                if neighbor["番号"] == source["番号"]:
                    raise ValueError("部材が自身を接続相手として参照している")
                deps = list(dict.fromkeys([*deps, target, neighbor["番号"], *neighbor["頼った値"]]))
                if neighbor["状態"] == "仮":
                    state = "仮"
                connected.append(neighbor)
            absolute = any(row["値"].get("階識別子") != member.get("階識別子")
                           for row in connected if isinstance(row["値"], dict))
            if absolute:
                inputs = product_input(source, absolute=True)
            converted = [product_input(row, absolute=absolute) for row in connected]
            adjacent = [entry.member for entry in converted]
            value["単位変換"] = inputs.conversion
            if converted:
                value["接続の単位変換"] = {entry.member.id: entry.conversion for entry in converted}
            result = _product_result(source, inputs, adjacent)
            if result.has_error or not all(
                map(quantity, (result.net_area, result.concrete_volume))
            ):
                raise ValueError("製品の計算から有効な数量が返らない")
            if inputs.member.type == "STR":
                warnings = [line for line in result.reasons if line.startswith("要確認:")]
                landing = inputs.member.properties
                if max(landing.get("landing_width", 0), landing.get("landing_depth", 0)) > STAIR_LANDING_MAX_M:
                    value["製品の未計上"] = ["踊り場"]
                if warnings:
                    value["製品の警告"] = warnings
                    raise ValueError("階段の計算を保留: " + "／".join(warnings))
            value.update(
                {
                    "㎡": jis_round(result.net_area, 2),
                    "m³": jis_round(result.concrete_volume, 3),
                    "計算の根拠": result.reasons,
                }
            )
            if ends := _end_areas(inputs.member, adjacent):
                value["製品が計上した小口"] = ends
        except ValueError as error:
            reason, state = str(error), "不明"
            provisional = (_provisional_beam_sides(member) or _provisional_support_sides(member)
                           if source["状態"] in ("確定", "仮") else None)
            if provisional:
                value.update(provisional)
                reason = ("人が答えた厚さ（高さ）で側面だけの仮の数量を出した。"
                          "底面・控除・下端の根拠が未確認（" + str(error) + "）"
                          if member.get("種類") in ("独立基礎", "基礎柱") else
                          "両側面×内法の長さ×せいで仮の数量を出した。"
                          "高さの基準・区分・控除が未確認（" + str(error) + "）")
                state = "仮"

    step = "11-1b" if state == "手拾い" else "11-1"
    if state == "不明" and member.get("積算の種類の問い") and not member.get("積算の種類"):
        asked = member["積算の種類の問い"]
    elif state == "不明" and member.get("厚さの問い") and not _positive(member.get("高さ_mm")):
        asked = member["厚さの問い"]
        reason = f"厚さ（高さ）が未確認。先に答える問い {asked}"
    elif state == "不明" or state == "手拾い" and not value["計算の根拠"]:
        # 上流で既に開いている手拾いの入力は同じ番号でつなぐ。
        asked = (asked if state == "手拾い" else None) or f"Q-{number}"
        question = s0.question(
            asked,
            "手拾い",
            source["番号"],
            "手拾いした数量と計算式を入力してください",
            reason,
            stops=source["番号"],
        )
        question.update(
            {
                "段": "S11",
                "手": step,
                "入力の型": "I7",
                "頼った値": deps,
                **{key: value[key] for key in INPUT_ISSUES if key in value},
                "見せる図": source["根拠の位置"],
                "手拾いの証明": source.get("手拾いの証明"),
                "受ける形": {
                    "数量": "数",
                    "単位": list(UNITS),
                    "根拠": {"図番": "図番", "計算式": "数式"},
                },
            }
        )
    row = s0.make_record(
        number,
        "部材の積算数量",
        value,
        state,
        "人" if state == "手拾い" and value["計算の根拠"] else "検算",
        ["D16", "D73", *(["D50"] if state == "手拾い" else [])],
        reason,
        depends=deps,
        question=asked,
        check="通った" if state == "確定" else "未",
    )
    return {**row, "段": "S11", "手": step, "根拠の位置": source["根拠の位置"]}, question
