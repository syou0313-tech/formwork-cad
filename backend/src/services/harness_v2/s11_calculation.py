"""S11 の積算入口。記録の実寸を製品に渡す手前で一度だけ m に直す。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from types import SimpleNamespace

from ...utils.jis_round import jis_round
from ..estimation_service import EstimationService
from . import manual_quantity
from . import s0_intake as s0

UNITS = ("㎡", "m³")
MM_PER_M = 1000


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


@dataclass(frozen=True)
class ColumnProductInput:
    member: SimpleNamespace
    width: float
    height: float
    depth: float
    conversion: dict


def column_product_input(record):
    """先回りで扱う矩形の独立柱。断面の辺順は接続なしの計算にだけ使う。"""
    value = record["値"]
    if record["状態"] not in ("確定", "仮") or not isinstance(value, dict):
        raise ValueError("部材の積算入力が未確認")
    if value.get("種類") != "柱":
        raise ValueError("この部材の製品計算への接続が未実装")
    if value.get("接続部材の記録") != []:
        raise ValueError("接続がないと確認できる柱だけをこの入口で計算する")
    section, position = value.get("断面_mm"), value.get("位置_mm")
    height, bottom = value.get("高さ_mm"), value.get("下端_階相対_mm")
    if not (
        _pair(section)
        and min(section) > 0
        and _pair(position)
        and finite(bottom)
        and finite(height)
        and height > 0
        and _text(value.get("階識別子"))
    ):
        raise ValueError("柱の断面・位置・梁下までの高さ・階と柱下端が必要")

    inputs_mm = {
        "幅": section[0],
        "高さ": height,
        "奥行": section[1],
        "x": position[0],
        "y": position[1],
        "z": bottom + height / 2,
    }
    if not all(map(finite, inputs_mm.values())):
        raise ValueError("柱の座標が積算に使える数でない")
    metres = {key: amount / MM_PER_M for key, amount in inputs_mm.items()}
    member = SimpleNamespace(
        id=record["番号"],
        name=value.get("符号") or record["番号"],
        pos_x=metres["x"],
        pos_y=metres["y"],
        pos_z=metres["z"],
    )
    return ColumnProductInput(
        member,
        metres["幅"],
        metres["高さ"],
        metres["奥行"],
        {
            "決まり": "D73",
            "手": "11-1",
            "変換前_mm": inputs_mm,
            "変換後_m": metres,
            "zの基準": "所属階の構造天端",
        },
    )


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
    return crop if isinstance(crop, dict) else {"画像_png": place.get("切り出し画像")}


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
                and _text(way.get("理由") or way.get("足りない物"))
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
        and (_text(answer) and answer != "答え待ち" or isinstance(answer, dict) and bool(answer))
    )
    if record["段"] == "S0" and _text(reply) and ":" in reply:
        valid_reply = all(map(_text, reply.split(":", 1)))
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
    ):
        return {}
    unit = entry["単位"]
    return {
        unit: jis_round(entry["数量"], 2 if unit == "㎡" else 3),
        "計算の根拠": [evidence["計算式"]],
        "手拾いの数量根拠": evidence.copy(),
    }


def calculate_member(source):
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
    state = source["状態"]
    question = None
    deps = list(dict.fromkeys([source["番号"], *source["頼った値"]]))
    number = f"{source['番号']}-S11-quantity"
    reason = "製品の計算で柱の型枠面積とコンクリート体積を算出した"
    asked = source.get("問いの番号")
    if state == "手拾い":
        entered = _manual_quantity(source)
        value.update(entered)
        reason = (
            "人が入力した手拾い数量を引き継いだ" if entered else "手拾いの数量と根拠を待っている"
        )
    else:
        try:
            inputs = column_product_input(source)
            value["単位変換"] = inputs.conversion
            result = EstimationService._calc_column(
                inputs.member, inputs.width, inputs.height, inputs.depth, []
            )
            if result.has_error or not all(
                map(quantity, (result.net_area, result.concrete_volume))
            ):
                raise ValueError("製品の計算から有効な数量が返らない")
            value.update(
                {
                    "㎡": jis_round(result.net_area, 2),
                    "m³": jis_round(result.concrete_volume, 3),
                    "計算の根拠": result.reasons,
                }
            )
        except ValueError as error:
            reason, state = str(error), "不明"

    step = "11-1b" if state == "手拾い" else "11-1"
    if state == "不明" or state == "手拾い" and not value["計算の根拠"]:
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
