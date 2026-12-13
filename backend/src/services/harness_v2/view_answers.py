"""表示に保存した答え（一欄の文字、または選んだ・理由・文字の欄）を、段が受け取る答えに変える。

API の保存（reading_v2_view.save_answer）、流し直し（rerun）、命令（answers_from_view.py・answer_loop.py）は
すべてここを通す。保存した「入力」と通しへ渡す答えが食い違わないよう、変換はこの 1 か所で行う。
"""

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping

from ...utils.jis_round import jis_round
from . import gates, manual_quantity, s1_page_roles, s2_grid, s2_levels, s3_stage
from . import s11_calculation as calculation
from . import s3_lists, s5_geometry
from .s5_stage import SUPPORT_TYPES
from .pipeline_view import OPEN, STAGES

_ANSWERABLE = OPEN | {"回答済み"}
GRID_QUESTION = ("S2", "この線を通り芯に使いますか")
GRID_CHOICES = ("使う（名前を入力する）", "使わない")
SPAN_SYMBOL_QUESTION = ("S4", "この線に付く符号を確かめてください")
MARK_POSITION_QUESTION = ("S4", "この符号の部材と位置を確かめてください")
SUPPORT_KIND_QUESTION = ("S5", "この四角は何ですか")
SUPPORT_GRID_QUESTION = ("S5", "この四角が載る通りを選んでください")
SMALL_PART_KIND_QUESTION = ("S6", "この外形の種類を確かめてください")
_GUIDANCE_ONLY_CHOICES = {SPAN_SYMBOL_QUESTION, MARK_POSITION_QUESTION, SMALL_PART_KIND_QUESTION}
_CHOICE_QUESTIONS = {
    MARK_POSITION_QUESTION,
    SPAN_SYMBOL_QUESTION,
    SUPPORT_KIND_QUESTION,
    SUPPORT_GRID_QUESTION,
    SMALL_PART_KIND_QUESTION,
}
_EXTRA_INPUT = {
    ("S8", "この線の対の行き先を確かめてください"): "部材番号、または対象外にする理由が必要です",
    ("S9", "小口と接する辺を確かめてください"): "辺の指定と、部材に接する場合は接する部材の番号が必要です",
    ("S9", "読み直した所の値を確かめてください"): "記録された候補を選ぶ欄か、候補に無い値を入力する欄が必要です",
}
BASE_FIELDS = frozenset({"選んだ", "理由", "文字"})
VIEW_FIELDS = frozenset({"選んだ", "理由", "文字", "部材の番号", "数量", "単位", "図番", "計算式", "通り", "切り出し",
                         "辺", "接する部材", "候補の番号", "階ごと", "点_紙pt", "辺_紙pt", "外周_紙pt",
                         "原線", "周長_mm", "確かめた"})
# 図の上で指した位置の欄（紙の pt の数の組）。ほかの欄は文字列。
POINT_FIELDS = {"点_紙pt": 1, "辺_紙pt": 2, "外周_紙pt": None}
# I3 の文字は、図名（第1段）、通り芯名（第2段）、断面寸法（第3段）のように受け取り側の条件を確かめられる時だけ渡す。
# ほかの段は打った文字を候補や台帳と照合し、
# 合わない原文を理由を残さずに捨てる（第4段 4-4 は階の台帳・s4_stage._human_symbol、第5段の四角の種類は候補・
# s5_stage の 5-2）。表示用のまとめには台帳が無く同じ照合ができないので、これらの自由記入は受けずに理由を返す。
NOT_FREE_TEXT = "候補から選んでください。この問いの段は、候補に無い原文を受け取りません"
_CHOICE_FIELDS = {"選んだ", "文字", "文字が要る候補", "指すが要る候補"}
_PLACEHOLDERS = {"どれでもない", "どれでもない（入力する）"}
_HEIGHT_NUMBER = re.compile(r"Q-S2-height-[A-Za-z0-9]+-(floors|GL)")
_SCALE_NUMBER = re.compile(r"Q-S0-.+-scale-[A-Za-z0-9-]+")


def _unsupported(reason):
    return ValueError(f"この画面からは答えられない型です。{reason}")


def _integer(text):
    normalized = unicodedata.normalize("NFKC", text).replace("−", "-")
    if not re.fullmatch(r"[+-]?[0-9]+", normalized):
        raise ValueError("ミリメートルの値または縮尺の分母を整数で入力してください")
    return int(normalized)


def _scale(text, choices):
    normalized = unicodedata.normalize("NFKC", text)
    ratio = re.fullmatch(r"1\s*/\s*([0-9]+)(?:\s*\([^()]+\))?", normalized)
    if ratio and ("(" not in normalized or text in choices):
        text = ratio[1]
    try:
        denominator = _integer(text)
    except ValueError:
        denominator = 0
    if denominator <= 0:
        raise ValueError("縮尺の分母を正の整数で入力してください")
    return {"分母": denominator}


def _height(text, names):
    if not isinstance(names, list) or not names:
        raise _unsupported("高さを入力する階または基準面が分かりません")
    if len(names) != 1:
        raise _unsupported("階ごとに高さを入力する欄が必要です")
    name = names[0]
    if not isinstance(name, str) or (name != s2_levels.GL and s2_levels.floor_identifier(name) != name):
        raise _unsupported("高さを入力する階または基準面が分かりません")
    value = _integer(text)
    if name == s2_levels.BASE and value != 0:
        raise ValueError("1階の床の高さは基準の0を入力してください")
    return {"高さ_mm": {name: value}}


def _floor_names(names):
    if (not isinstance(names, list) or not names or len(set(names)) != len(names)
            or any(not isinstance(n, str) or (n != s2_levels.GL and s2_levels.floor_identifier(n) != n) for n in names)):
        raise _unsupported("高さを入力する階または基準面が分かりません")
    return names


def _check_floor_order(values, others):
    """s2_levels.answer_floors と同じ確かめ。1 階は 0、上の階ほど高い（ほかの階の高さと合わせて）。"""
    if values.get(s2_levels.BASE, 0) != 0:
        raise ValueError("1階の床の高さは基準の0を入力してください")
    existing = {**others, **{n: v for n, v in values.items() if n != s2_levels.GL}}
    floors = sorted(existing, key=s2_levels.floor_key)
    for low, up in zip(floors, floors[1:]):
        if existing[up] <= existing[low]:
            raise ValueError(f"上の階の床の高さは下の階より大きくしてください（{low} {existing[low]} mm・{up} {existing[up]} mm）")


def _others(question):
    others = question.get("ほかの階の高さ_mm")
    if not isinstance(others, Mapping) or any(
            not isinstance(n, str) or s2_levels.floor_key(n) is None or type(v) is not int for n, v in others.items()):
        return None
    return dict(others)


def _floor_fields(question, fields, names):
    """第2段の複数階の高さ（I1）。階ごとの欄の整数を、段が受ける {高さ_mm: {階: mm}} にする。"""
    names = _floor_names(names)
    others = _others(question)
    if others is None:
        raise _unsupported("表示用のまとめにほかの階の高さがありません。流し直して作り直してから答えてください")
    if set(fields) - {"階ごと"}:
        raise ValueError("階ごとの高さは、階ごとの欄に入力してください")
    given = fields.get("階ごと") or {}
    missing = [n for n in names if n not in given]
    if missing or set(given) - set(names):
        raise ValueError(f"{'・'.join(missing) or '問いに無い階'}の高さを入力してください。全部の階をそろえて送ります")
    values = {}
    for name in names:
        try:
            values[name] = _integer(given[name])
        except ValueError:
            raise ValueError(f"{name} の高さを mm の整数で入力してください") from None
    _check_floor_order(values, others)
    return {"高さ_mm": values}


_FOOT_TARGET = re.compile(r"^(.+?)（(独立基礎|柱の台)）")


def _positive_mm(text):
    normalized = unicodedata.normalize("NFKC", text).replace(",", "")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", normalized) or float(normalized) <= 0:
        raise ValueError("ミリメートルの値を正の数で入力してください")
    value = float(normalized)
    return int(value) if value.is_integer() else value


def _foot(question, text, shape):
    """第7段の独立基礎の厚さ・基礎柱（台）の高さ。受ける形が無い表示では問いの文から読む。"""
    label = question.get("問いの文") or question.get("問い") or ""
    match = _FOOT_TARGET.match(label) if isinstance(label, str) else None
    keys = [key for key in shape if key in ("厚さ_mm", "高さ_mm")]
    if len(keys) > 1 or (shape and not keys):
        raise _unsupported("厚さまたは高さ以外の入力が必要です")
    if not keys:
        if not match:
            raise _unsupported("厚さと高さのどちらを入力する問いか分かりません")
        keys = ["厚さ_mm" if match[2] == "独立基礎" else "高さ_mm"]
    target = question.get("対象の名") or (match[1] if match else None)
    if not isinstance(target, str) or not target:
        raise _unsupported("対象の符号を確認できません")
    return {"対象": target, "単位": "mm", keys[0]: _positive_mm(text)}


def _numeric_target(question, choices, shape):
    """I1 の問いが受ける一欄の数値。("縮尺", None)・("高さ", 階の名の一覧)・("台", None) のどれか。"""
    number, stage = question["番号"], question["段"]
    if stage == "S7" and number.startswith("Q-S7-foot-"):
        return "台", None
    if stage == "S2" and "高さの入力" in question:
        return "高さ", question["高さの入力"]
    if stage == "S2" and (match := _HEIGHT_NUMBER.fullmatch(number)):
        # 表示では「高さの入力」を省く。段の問いを作る時の番号と候補から元の欄を復元する。
        return "高さ", [s2_levels.GL] if match[1] == "GL" else (choices or [s2_levels.BASE])
    if stage in ("S0", "S2") and (set(shape) == {"分母"} or _SCALE_NUMBER.fullmatch(number)):
        return "縮尺", None
    raise _unsupported("どの欄に数値を入れるか分かりません")


def _numeric_answer(question, text, choices, shape):
    kind, names = _numeric_target(question, choices, shape)
    if kind == "台":
        return _foot(question, text, shape)
    if kind == "高さ":
        answer = _height(text, names)
        if (others := _others(question)) is not None:
            _check_floor_order(answer["高さ_mm"], others)
        return answer
    return _scale(text, choices)


def _numeric_field(question, choices, shape):
    """画面の数値の欄（単位と、受ける数の決まり）。受けられない問いは ValueError。"""
    kind, names = _numeric_target(question, choices, shape)
    if kind == "縮尺":
        return {"種類": "縮尺", "単位": "分母", "決まり": "1/ の後ろの分母を正の整数で入力します（例 1/100 なら 100）"}
    if kind == "高さ" and isinstance(names, list) and len(names) > 1:
        names = _floor_names(names)
        if _others(question) is None:
            raise _unsupported("表示用のまとめにほかの階の高さがありません。流し直して作り直してから答えてください")
        return {"種類": "階ごとの高さ", "単位": "mm", "階": names, "ほかの階": _others(question),
                "決まり": "1階の床を 0 とした mm の整数。上の階ほど高くします（1FL は 0）"}
    if kind == "高さ":
        _height("0", names)  # 階が一つに決まらない問いはここで受けない理由を返す
        name = names[0]
        rule = ("1階の床の高さは基準の 0 です" if name == s2_levels.BASE
                else "1階の床からの高さを、下がる時は − を付けた整数で入力します")
        return {"種類": "高さ", "単位": "mm", "対象": name, "決まり": rule}
    label = question.get("問いの文") or question.get("問い") or ""
    match = _FOOT_TARGET.match(label) if isinstance(label, str) else None
    keys = [key for key in shape if key in ("厚さ_mm", "高さ_mm")]
    _foot(question, "1", shape)  # 対象や欄が分からない問いはここで受けない理由を返す
    key = keys[0] if keys else ("厚さ_mm" if match[2] == "独立基礎" else "高さ_mm")
    return {"種類": "厚さ" if key == "厚さ_mm" else "高さ", "単位": "mm",
            "対象": question.get("対象の名") or match[1], "決まり": "正の数を mm で入力します"}


LINE_QUESTION = ("S8", "この線の対の行き先を確かめてください")
LINE_MEMBER = "部材"
LINE_NOT_MEMBER = "部材でない（理由を入力）"


def _line_fields(question, fields):
    """第8段の線の対の行き先。部材は照合済みの候補（部材の候補）から、対象外は理由の文字。

    受け取り（s8_stage._apply_line_answers）は、部材の台帳で同じ線・棟・階の元の記録を持つ部材だけを受ける。
    表示用のまとめには台帳が無いので、段が同じ照合で選んだ「部材の候補」に無い番号は受けない。
    """
    if "理由" in fields:
        raise ValueError("対象外にする理由は文字の欄に入力してください")
    chosen, member, text = fields.get("選んだ"), fields.get("部材の番号"), fields.get("文字")
    if chosen == LINE_MEMBER:
        if text is not None:
            raise ValueError("部材を選んだ時は理由を入力しません。対象外にする時は「部材でない」を選んでください")
        candidates = question.get("部材の候補")
        if not isinstance(candidates, list):
            raise _unsupported("表示用のまとめに照合済みの部材の候補がありません。流し直して作り直してから答えてください")
        if member is None:
            raise ValueError("行き先の部材を選んでください")
        if member not in candidates:
            raise ValueError("選んだ部材は、この線の対と同じ線・棟・階の部材の候補にありません。候補から選んでください")
        return {"選んだ": LINE_MEMBER, "部材の番号": member}
    if chosen == LINE_NOT_MEMBER:
        if member is not None:
            raise ValueError("対象外にする時は部材を選びません")
        if text is None:
            raise ValueError("対象外にする理由を入力してください")
        return {"選んだ": LINE_NOT_MEMBER, "文字": text}
    raise ValueError("「部材」か「部材でない（理由を入力）」を選んでください")


MANUAL_QUESTION = ("S11", "手拾いした数量と計算式を入力してください")
MANUAL_FIELDS = frozenset({"数量", "単位", "図番", "計算式", "通り", "切り出し"})
MANUAL_DIGITS = {"㎡": 2, "m³": 3}  # 製品の丸め（面積 0.01㎡・体積 0.001m³）。段も同じ桁で丸める。
_UNITS = {"m2": "㎡", "m3": "m³"}


def _manual_place(question):
    place = question.get("手拾いの場所")
    if not isinstance(place, Mapping) or not isinstance(place.get("証明の不足"), list):
        raise _unsupported("表示用のまとめに手拾いの図番と場所の記録がありません。流し直して作り直してから答えてください")
    other = [str(f) for f in place["証明の不足"] if f not in ("場所", "問いと答え")]
    if other:
        raise _unsupported(f"手拾いの証明に{'、'.join(other)}が足りず、数量と根拠だけでは受けられません")
    for key in ("通り", "切り出し"):
        if place.get(key) not in ("有る", "無い"):
            raise _unsupported(f"記録の{key}が不完全で、画面の入力で置き換えられません")
    drawing = place.get("図番")
    return place, drawing if isinstance(drawing, str) and drawing.strip() else None


def _manual_field(question):
    place, drawing = _manual_place(question)
    shape = question.get("受ける形") or {}
    units = [u for u in shape.get("単位") or MANUAL_DIGITS if u in MANUAL_DIGITS] if isinstance(shape, Mapping) else []
    return {"種類": "手拾い", "単位": units or list(MANUAL_DIGITS), "図番": drawing,
            "要る欄": ["数量", "単位", "図番", "計算式", *(k for k in ("通り", "切り出し") if place[k] == "無い")],
            "決まり": "計算式（数と＋－×÷・括弧）の値が数量と合うこと。数量は式の値か、面積 0.01㎡・体積 0.001m³ に丸めた値"}


def _decimal(text):
    normalized = unicodedata.normalize("NFKC", text).replace(",", "")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", normalized) or float(normalized) <= 0:
        raise ValueError("数量を正の数で入力してください")
    return float(normalized)


def _manual_fields(question, fields):
    """第11段の手拾い（I7）。受け取り（s11_stage._manual_input）と同じ確かめをして、受けられる形だけを返す。"""
    place, drawing = _manual_place(question)
    if set(fields) - MANUAL_FIELDS:
        raise ValueError("手拾いは数量・単位・図番・計算式（記録に無ければ通り・切り出し）の欄で答えてください")
    absent = [key for key in ("数量", "単位", "図番", "計算式") if key not in fields]
    if absent:
        raise ValueError(f"{'、'.join(absent)}を入力してください。根拠の無い数量は受けません")
    unit = unicodedata.normalize("NFKC", fields["単位"]).replace("²", "2").replace("³", "3")
    unit = _UNITS.get(unit)
    shape = question.get("受ける形") or {}
    allowed = shape.get("単位") if isinstance(shape, Mapping) and isinstance(shape.get("単位"), list) else MANUAL_DIGITS
    if unit not in allowed:
        raise ValueError("単位は ㎡（型枠）か m³（コンクリート）を選んでください")
    amount = _decimal(fields["数量"])
    value = manual_quantity.evaluate(fields["計算式"])
    if value is None or value <= 0:
        raise ValueError("計算式は数と＋－×÷・括弧だけで、正の値になる式を書いてください")
    digits = MANUAL_DIGITS[unit]
    rounded = jis_round(value, digits)
    if math.isclose(value, amount):
        quantity = amount
    elif math.isclose(rounded, amount):
        # 丸めた数量で答えた時は、式の値をそのまま段へ渡す（段が同じ桁で丸める）。
        quantity = value
    else:
        raise ValueError(f"計算式の値 {value:g}{unit}（{10 ** -digits:g}{unit} に丸めて {rounded:.{digits}f}）と"
                         f"数量 {amount:g}{unit} が合いません")
    if manual_quantity.too_large(quantity, unit):
        limit = manual_quantity.MAX_PER_MEMBER[unit]
        raise ValueError(f"{manual_quantity.TOO_LARGE}（手拾い 1 件の上限 {limit:,}{unit}。"
                         f"本当にこれより大きい時は区画に分けて手拾いしてください）")
    sheet = fields["図番"]
    # 段は「不明」や空白だけの文字を図番・通り・切り出しとして受けない（s11_calculation._text・_valid_grid）。
    if not calculation._text(sheet):
        raise ValueError("図番を図面に書かれた番号で入力してください（「不明」は根拠になりません）")
    if drawing is not None:
        if sheet != drawing.strip():
            raise ValueError(f"図番は記録にある「{drawing.strip()}」を入力してください")
        sheet = drawing
    evidence = {"図番": sheet, "計算式": fields["計算式"]}
    for key in ("通り", "切り出し"):
        if place[key] == "有る" and key in fields:
            raise ValueError(f"{key}は記録にあるので入力しません")
        if place[key] == "無い":
            if key not in fields:
                raise ValueError(f"記録に{key}が無いので、{key}を入力してください")
            valid = calculation._valid_grid(fields[key]) if key == "通り" else calculation._text(fields[key])
            if not valid:
                raise ValueError(f"{key}を図面で確かめた内容で入力してください（「不明」は根拠になりません）")
            evidence[key] = fields[key] if key == "通り" else {"画像の参照": fields[key]}
    return {"数量": quantity, "単位": unit, "根拠": evidence}


def _grid_fields(choices, fields):
    if tuple(choices) != GRID_CHOICES:
        raise _unsupported("通り芯に使うかどうかの候補を確認できません")
    chosen, name = fields.get("選んだ"), fields.get("文字")
    if chosen not in choices or set(fields) - {"選んだ", "文字"}:
        raise ValueError("通り芯に使うかどうかを選んでください")
    if chosen == GRID_CHOICES[1]:
        if name is not None:
            raise ValueError("使わない線の通り芯の名前は入力しません")
        return {"選んだ": chosen}
    parsed = s2_grid.parse_name(name)
    if parsed is None:
        raise ValueError("図面にある通り芯の名前を入力してください（例 X1、Y2、A）")
    return {"選んだ": chosen, "文字": parsed["名前"]}


def _support_choices(kind, choices, shape):
    if set(shape) - _CHOICE_FIELDS or ("選んだ" in shape and shape["選んだ"] != choices):
        return []
    extra = {*_PLACEHOLDERS, *(shape.get("文字が要る候補") or ()), *(shape.get("指すが要る候補") or ())}
    return list(dict.fromkeys(c for c in choices if isinstance(c, str) and c.strip() and c not in extra
                              and (kind != SUPPORT_KIND_QUESTION or c in SUPPORT_TYPES)))


def _choice_answer(question, text, choices, shape):
    stage, number = question["段"], question["番号"]
    label = question.get("問いの文") or question.get("問い")
    kind = stage, label if isinstance(label, str) else None
    if kind in _EXTRA_INPUT:
        raise _unsupported(_EXTRA_INPUT[kind])
    if set(shape) - _CHOICE_FIELDS:
        extra = "、".join(key for key in shape if key not in _CHOICE_FIELDS)
        raise _unsupported(f"{extra}の入力が必要です")
    if kind == GRID_QUESTION:
        return _grid_fields(choices, {"選んだ": text})
    if kind in (SUPPORT_KIND_QUESTION, SUPPORT_GRID_QUESTION):
        if text in _PLACEHOLDERS:
            raise _unsupported("図面の原文を採用できるか照合する材料がありません。原図に合う候補を選んでください")
        if text not in choices:
            raise ValueError("入力した文は問いの候補にありません。表示された候補を選んでください")
        if text not in _support_choices(kind, choices, shape):
            raise ValueError("原図で確認して、画面にある候補を選んでください")
        return {"選んだ": text}
    if kind == ("S3", "この符号の断面を教えてください"):
        if not any(s3_stage._default_dimensions(text, part) for part in ("柱", "壁")):
            raise ValueError("断面の寸法を、図面にある幅×せいまたは厚さの文字で入力してください")
        return {"文字": text}
    untitled = stage == "S1" and number.endswith("-untitled")
    if kind not in _CHOICE_QUESTIONS and not untitled and "選んだ" not in shape:
        raise _unsupported("この問いの選択欄の受け取り方を確認できません")
    if kind == MARK_POSITION_QUESTION and not any(
        isinstance(choice, str) and choice not in _PLACEHOLDERS for choice in choices
    ):
        raise _unsupported("選べる線の候補がありません。断面や図上の位置を確認する欄が必要です")
    if text not in choices:
        raise ValueError("入力した文は問いの候補にありません。表示された候補を選んでください")
    extra = s1_page_roles.needs(text) if untitled else None
    if extra == "指す" or text in (shape.get("指すが要る候補") or ()):
        raise _unsupported("図の上で場所を指す入力が必要です")
    if extra == "文字" or text in _PLACEHOLDERS or text in (shape.get("文字が要る候補") or ()):
        raise _unsupported("候補の選択に加えて、図面の原文を入力する欄が必要です")
    return {"選んだ": text}


def _fields(raw):
    """画面の欄（選んだ・理由・文字）を、空の欄を除いた文字列の辞書にする。"""
    if set(raw) - VIEW_FIELDS:
        extra = "、".join(str(key) for key in raw if key not in VIEW_FIELDS)
        raise ValueError(f"画面の答えの欄は選んだ・理由・文字と、型ごとの欄（{'・'.join(sorted(VIEW_FIELDS - BASE_FIELDS))}）だけです（{extra}）")
    fields = {}
    for key, value in raw.items():
        if value is None:
            continue
        if key in POINT_FIELDS:
            fields[key] = _paper_points(key, value, POINT_FIELDS[key])
            continue
        if key == "階ごと":
            if not isinstance(value, Mapping) or any(not isinstance(k, str) or not isinstance(v, str)
                                                     for k, v in value.items()):
                raise ValueError("階ごとの欄は、階の名前と文字列の組で指定してください")
            floors = {k: v.strip() for k, v in value.items() if v.strip()}
            if floors:
                fields[key] = floors
            continue
        if not isinstance(value, str):
            raise ValueError(f"{key}の欄は文字列で指定してください")
        if value.strip():
            fields[key] = value.strip()
    if not fields:
        raise ValueError("答えの欄がすべて空です")
    return fields


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _paper_points(key, value, count):
    """紙の pt の点（[x, y]）か点の列。数の組でない値は受けない。"""
    single = count == 1
    points = [value] if single else value
    if (not isinstance(points, list) or not points
            or any(not isinstance(p, list) or len(p) != 2 or not all(_number(v) for v in p) for p in points)):
        raise ValueError(f"{key}は図の上で指した紙の位置（数の組）で指定してください")
    if count and len(points) != count:
        raise ValueError(f"{key}は図の上で{count}点を指してください")
    return [list(map(float, p)) for p in points] if not single else list(map(float, value))


# 第5段・第6段の「図の上で指す」問い（I2）。段が問いに残した「指す材料」と、段の受け取りと同じ照合で変える。
PICK_POINT, PICK_GAP, PICK_OUTLINE = "図の点", "足りない線", "外周"
OLD_PICK = "この問いには図の上で指す材料がありません。流し直して作り直してから答えてください"


def _pick_kind(question, shape):
    if question.get("段") == "S5" and set(shape) == {"点_紙pt"}:
        return PICK_POINT
    if question.get("段") == "S5" and set(shape) == {"選んだ", "原線", "辺_紙pt"}:
        return PICK_GAP
    if question.get("段") == "S6" and set(shape) == {"外周_紙pt", "周長_mm"}:
        return PICK_OUTLINE
    return None


def _pick_material(question):
    material = question.get("指す材料")
    if not isinstance(material, Mapping):
        raise _unsupported(OLD_PICK)
    if material.get("受けない理由"):
        raise ValueError(str(material["受けない理由"]))
    box, scale = material.get("図の範囲_紙pt"), material.get("縮尺_mm_per_紙pt")
    if (not isinstance(box, list) or len(box) != 4 or not all(_number(v) for v in box)
            or not _number(scale) or scale <= 0):
        raise _unsupported(OLD_PICK)
    return material


def _pick_field(question, kind):
    material = _pick_material(question)
    field = {"種類": kind, "材料": dict(material)}
    if kind == PICK_GAP and not material.get("種類の候補"):
        raise ValueError("足りない線を補っても、照合できる種類がありません")
    if kind == PICK_OUTLINE and len(material.get("頂点") or ()) < 3:
        raise ValueError("外形の角が 3 点に足りないため、図の上で外周を指せません")
    if kind == PICK_GAP and not material.get("原線の候補"):
        raise ValueError("輪郭の開いた両端を通る原線がありません")
    return field


def _inside(material, point):
    if not s3_lists._inside(material["図の範囲_紙pt"], *point):
        raise ValueError("指した位置が図の範囲の外です")


def _point_pick(question, fields):
    """第5段の支えの位置（support_tags._point_answer と交点・四角の照合と同じ）。"""
    material = _pick_material(question)
    if set(fields) - {"点_紙pt", "確かめた"}:
        raise ValueError("支えの位置は、図の上の点で答えてください")
    point = fields.get("点_紙pt")
    if point is None:
        raise ValueError("図の上で点を指してください")
    _inside(material, point)
    scale = material["縮尺_mm_per_紙pt"]
    crossings = [c for c in material.get("交点_紙pt") or () if isinstance(c, list) and len(c) == 2]
    near = [c for c in crossings if math.dist(c, point) * scale <= s5_geometry.TOLERANCE_MM]
    shapes = material.get("四角_紙pt") or []
    if shapes:
        from shapely.geometry import Point, Polygon
        hits = [s for s in shapes if Polygon(s).covers(Point(point))]
        if len(hits) != 1:
            raise ValueError("候補の四角のどれか一つの中を指してください（重なりや外側の点は受けません）")
    elif not material.get("交点の外"):
        if len(near) != 1:
            raise ValueError(f"通り芯の交点を一つ指してください（交点から {s5_geometry.TOLERANCE_MM:g} mm 以内）")
    elif not near:
        gap = min((math.dist(c, point) * scale for c in crossings), default=None)
        if (gap is None or gap > s5_geometry.GRID_REACH_MM) and fields.get("確かめた") != "はい":
            where = "通り芯の交点が見つかりません" if gap is None else f"いちばん近い通り芯の交点から {gap:,.0f} mm 離れています"
            raise ValueError(f"{where}。指した位置で正しいか確かめて、もう一度送ってください")
    return {"点_紙pt": point}


def _gap_pick(question, fields):
    """第5段の輪郭の足りない線（s5_stage の 5-2 の受け取りと同じ照合。両端は開いた端に合わせる）。"""
    material = _pick_material(question)
    if set(fields) - {"選んだ", "原線", "辺_紙pt"}:
        raise ValueError("足りない線は、種類・原線・図の上の両端で答えてください")
    kinds, lines = material.get("種類の候補") or [], material.get("原線の候補") or []
    chosen = fields.get("選んだ")
    if chosen not in kinds:
        raise ValueError("種類は、足りない線を補った四角で照合できる候補から選んでください")
    number = fields.get("原線")
    if number is None and len(lines) == 1:
        number = str(lines[0])
    if number is None or not number.isdigit() or int(number) not in lines:
        raise ValueError("原線は、輪郭の開いた両端を通る線の候補から選んでください")
    ends = fields.get("辺_紙pt")
    if ends is None:
        raise ValueError("図の上で足りない線の両端を指してください")
    for point in ends:
        _inside(material, point)
    opened = material.get("足りない辺_紙pt") or []
    scale = material["縮尺_mm_per_紙pt"]
    if len(opened) != 2:
        raise ValueError("輪郭の開いた両端を確認できません")
    pairs = [(0, 1), (1, 0)]
    fits = [pair for pair in pairs if all(math.dist(ends[i], opened[j]) * scale <= s5_geometry.TOLERANCE_MM
                                           for i, j in enumerate(pair))]
    if not fits:
        raise ValueError(f"両端は輪郭の開いた端（印）を指してください（{s5_geometry.TOLERANCE_MM:g} mm 以内）")
    # 段は開いた端と同じ位置だけを受ける。指した点は開いた端の位置に合わせて渡す。
    return {"選んだ": chosen, "原線": [int(number)], "辺_紙pt": [list(opened[j]) for j in fits[0]]}


def _outline_pick(question, fields):
    """第6段の外周（s6_stage._outline の受け取りと同じ照合。周長は指した外周の長さと許容差で合う物）。"""
    from shapely.geometry import Polygon

    material = _pick_material(question)
    if set(fields) - {"外周_紙pt", "周長_mm"}:
        raise ValueError("外周は、図の上で順に指した点と通り芯の寸法の和で答えてください")
    points, text = fields.get("外周_紙pt"), fields.get("周長_mm")
    if points is None or len(points) < 3:
        raise ValueError("外周の曲がり角を順に 3 点以上指してください")
    if text is None:
        raise ValueError("通り芯の寸法の和（周長_mm）を入力してください")
    for point in points:
        _inside(material, point)
    # 段は指した角を通り芯の寸法の端と突き合わせる。角は材料の頂点（外形の角・閉じない辺の点）そのものに限る。
    scale = material["縮尺_mm_per_紙pt"]
    vertices = [v["紙pt"] for v in material.get("頂点") or () if isinstance(v, Mapping)]
    snapped = []
    for point in points:
        same = [v for v in vertices if math.dist(v, point) * scale <= s5_geometry.COORDINATE_EPSILON_MM]
        if not same:
            raise ValueError("外周の角は印の付いた頂点を指してください（頂点から外れた点は通り芯の寸法と照合できません）")
        snapped.append([float(v) for v in same[0]])
    points = snapped
    polygon = Polygon(points)
    if not polygon.is_valid or polygon.area <= 0:
        raise ValueError("指した点が閉じた外周になりません（辺が交わるか、面積がありません）")
    total = _positive_mm(text)
    length = polygon.length * material["縮尺_mm_per_紙pt"]
    tolerance = s5_geometry.TOLERANCE_MM
    if abs(length - total) > tolerance:
        for factor, unit in ((1000, "m"), (10, "cm")):
            if abs(length - total * factor) <= tolerance:
                raise ValueError(f"周長は mm で入力してください（{unit} で入力したようです。指した外周は約 {length:,.0f} mm）")
        raise ValueError(f"周長 {total:,} mm が、指した外周の長さ 約 {length:,.0f} mm と合いません"
                         f"（許容 {tolerance:g} mm）。通り芯の寸法の和を確かめてください")
    return {"外周_紙pt": points, "周長_mm": total}


def _pick_fields(question, fields, kind):
    if kind == PICK_POINT:
        return _point_pick(question, fields)
    if kind == PICK_GAP:
        return _gap_pick(question, fields)
    return _outline_pick(question, fields)


def _free_candidate(question, choices, shape):
    """第1段の題の無い図で、図名の原文（文字）が要る候補の一覧。"""
    needs_text = set(shape.get("文字が要る候補") or ())
    return [c for c in choices if isinstance(c, str) and (c in needs_text or s1_page_roles.needs(c) == "文字")]


def _choice_fields(question, fields, choices, shape):
    """I3 の「選んだ」と「文字」。候補の選択だけなら一欄と同じ変換、自由記入は段が原文を受ける問いだけ。"""
    if "理由" in fields:
        raise ValueError("この問いは理由の欄を受けません。候補を選ぶか、図面の原文を入力してください")
    chosen, text = fields.get("選んだ"), fields.get("文字")
    label = question.get("問いの文") or question.get("問い")
    kind = question["段"], label if isinstance(label, str) else None
    if kind == GRID_QUESTION:
        if set(shape) - _CHOICE_FIELDS:
            raise _unsupported("通り芯に使うかどうかの回答形式を確認できません")
        return _grid_fields(choices, fields)
    if kind == ("S3", "この符号の断面を教えてください"):
        if chosen is not None and chosen not in _PLACEHOLDERS:
            raise ValueError("断面は「どれでもない（入力する）」を選び、図面の原文を入力してください")
        return _choice_answer(question, text or "", choices, shape)
    if kind in _EXTRA_INPUT:
        raise _unsupported(_EXTRA_INPUT[kind])
    untitled = question["段"] == "S1" and question["番号"].endswith("-untitled")
    if not untitled:
        if text is not None or chosen in _PLACEHOLDERS:
            raise ValueError(NOT_FREE_TEXT)
        if chosen is None:
            raise ValueError("候補を選んでください")
        return _choice_answer(question, chosen, choices, shape)
    free = _free_candidate(question, choices, shape)
    if text is None:
        if chosen is None:
            raise ValueError("候補を選んでください")
        if chosen in free:
            raise ValueError(f"「{chosen}」を選んだ時は、図面の原文を入力してください")
        return _choice_answer(question, chosen, choices, shape)
    if set(shape) - _CHOICE_FIELDS:
        extra = "、".join(key for key in shape if key not in _CHOICE_FIELDS)
        raise _unsupported(f"{extra}の入力が必要です")
    if chosen is None:
        if len(free) != 1:
            raise ValueError("原文を入力する候補を選んでください")
        chosen = free[0]
    if chosen not in choices:
        raise ValueError("選んだ候補が問いの候補にありません。表示された候補を選んでください")
    if chosen not in free:
        raise ValueError(f"「{chosen}」は原文の入力を受けません。原文が要る候補を選んでから入力してください")
    return {"選んだ": chosen, "文字": text}


def _review_fields(question, fields, shape):
    """I6 の「直す／このままでよい」と理由。受け取り（gates.i6_answer）と同じ確かめをする。"""
    if "文字" in fields:
        raise ValueError("審査の問いは「直す／このままでよい」の選択と理由の欄で答えてください")
    choices = question.get("候補") or list(gates.I6_CHOICES)
    chosen = fields.get("選んだ")
    if chosen not in choices:
        raise ValueError("「直す」か「このままでよい」を選んでください")
    if chosen == "直す" and set(shape) - {"選んだ", "理由"}:
        # 第10段の管理の問いは、直す時に元の問いへの訂正値（訂正した答え）を求める。理由だけでは直せない。
        extra = "、".join(key for key in shape if key not in ("選んだ", "理由"))
        raise _unsupported(f"直す時は{extra}の入力が必要です。この画面では受けられないので、問いは開いたままにします")
    answer = gates.i6_answer(chosen, fields.get("理由"), "人")
    return {"選んだ": answer["選んだ"], "理由": answer["理由"]}


ENDS_QUESTION = ("S9", "小口と接する辺を確かめてください")
ENDS_CHOICES = ("小口", "部材に接する", "地盤に接する")
REREAD_QUESTION = ("S9", "読み直した所の値を確かめてください")


def _edges(question):
    options = question.get("選べる辺")
    if not isinstance(options, list):
        raise _unsupported("表示用のまとめに選べる辺がありません。流し直して作り直してから答えてください")
    if not options:
        raise _unsupported("確かめる辺を元の記録で一つに特定できません。画面からは答えられません")
    return options


def _ends_field(question):
    options = _edges(question)
    return {"種類": "小口の辺", "候補": [c for c in ENDS_CHOICES if c in (question.get("候補") or ())],
            "辺": [{"番号": str(i), "辺": item.get("辺"), "接する物": item.get("接する物"),
                   "接する部材の候補": item.get("接する部材の候補") or []} for i, item in enumerate(options, 1)]}


def _ends_fields(question, fields):
    """第9段の小口と接する辺。受け取り（s9_answers._edge_change）が元の記録を直せる答えだけを受ける。

    段は「どれでもない」と文字を記録には残すが、元の記録の辺を直さず直す待ちのままにするので、画面では受けない。
    """
    options = _edges(question)
    if set(fields) - {"選んだ", "辺", "接する部材"}:
        raise ValueError("小口の辺は、選んだ・辺・接する部材の欄で答えてください")
    chosen = fields.get("選んだ")
    if chosen not in ENDS_CHOICES or chosen not in (question.get("候補") or ()):
        raise ValueError("「小口」「部材に接する」「地盤に接する」から選んでください")
    index = fields.get("辺") or ("1" if len(options) == 1 else None)
    if index is None:
        raise ValueError("確かめる辺を選んでください")
    if not index.isdigit() or not 1 <= int(index) <= len(options):
        raise ValueError("選んだ辺は、この問いの辺の候補にありません")
    option = options[int(index) - 1]
    answer = {"選んだ": chosen, "辺": option.get("辺")}
    member = fields.get("接する部材")
    if chosen == "部材に接する":
        if member is None:
            raise ValueError("接する部材を選んでください")
        if member not in (option.get("接する部材の候補") or ()):
            raise ValueError("選んだ部材は、この辺に接する部材の候補にありません")
        answer["接する部材"] = member
    elif member is not None:
        raise ValueError("部材に接する時だけ接する部材を選びます")
    return answer


def _taken(question):
    choices = question.get("候補") or []
    taken = question.get("採れる候補")
    if not isinstance(taken, list):
        raise _unsupported("表示用のまとめに採れる候補がありません。流し直して作り直してから答えてください")
    taken = [i for i in taken if type(i) is int and 0 <= i < len(choices) and choices[i] != "どれでもない"]
    if not taken:
        raise _unsupported("元の記録の欄に書き戻せる候補がありません。画面からは答えられません")
    return choices, taken


def _reread_field(question):
    choices, taken = _taken(question)
    return {"種類": "読み直しの値", "候補": [{"番号": str(i + 1), "値": choices[i]} for i in taken]}


def _reread_fields(question, fields):
    """第9段の読み直した所の値。記録された候補そのものを返す。

    段は候補外の文字（どれでもない）を記録に残すだけで元の記録の値を直さないので、文字の入力は受けない。
    """
    choices, taken = _taken(question)
    if set(fields) != {"候補の番号"}:
        raise ValueError("読み直した値は、記録された候補から選んでください（候補に無い値はこの問いでは受けません）")
    index = fields["候補の番号"]
    if not index.isdigit() or int(index) - 1 not in taken:
        raise ValueError("選んだ候補は、この問いで元の記録に書き戻せる候補にありません")
    return {"選んだ": choices[int(index) - 1]}


def _review_field(question, choices, shape):
    """I6 の審査。候補が空の問い（第1段の審査など）も「直す／このままでよい」で答える。"""
    allowed = list(gates.I6_CHOICES)
    if choices and any(c not in allowed for c in choices):
        raise _unsupported("審査の候補が「直す／このままでよい」ではありません")
    shown = [c for c in (choices or allowed) if c in allowed]
    if set(shape) - {"選んだ", "理由"}:
        # 第10段の管理の問いなど、直す時に訂正値が要る問いは「このままでよい」だけを受ける（_review_fields と同じ）。
        shown = [c for c in shown if c != "直す"]
    return {"種類": "審査", "候補": shown}


def _kind(question):
    label = question.get("問いの文") or question.get("問い")
    return question["段"], label if isinstance(label, str) else None


def _guidance_only_reason(kind, choices):
    if kind == SPAN_SYMBOL_QUESTION:
        return ("切り出しの枠の中で対象の二本線を一組に特定する情報が不足しています。"
                "伏図で二本線の位置と通り芯の区間を照合し、符号を断面リストで確認してください。")
    if kind == MARK_POSITION_QUESTION:
        has_candidates = any(isinstance(c, str) and c.strip() and c not in _PLACEHOLDERS for c in choices)
        reason = ("線の候補と原図上の位置を対応付ける情報が、この画面にはありません。" if has_candidates
                  else "候補となる線の対が、この読取結果には記録されていません。")
        return reason + "伏図で符号が指す二本線とその幅、通り芯の区間を照合してください。"
    return ("種類ごとに照合できる断面の根拠が、この読取結果にはありません。"
            "数量に使うには、原図と詳細図で部材の名称・断面寸法・伏図の長さを照合してください。")


def answer_field(question, rows=None):
    """画面に出す答えの欄（数値・手拾い・線の対の行き先）。欄を出せない問いは理由を返す。ほかの問いは None。

    rows は表示用のまとめの行（番号ごと）。線の対の部材の候補に、行にある符号・区分・階を添える。
    """
    form, kind = question.get("入力の型") or question.get("打ち込む型"), _kind(question)
    choices = question.get("候補") or []
    shape = question.get("受ける形") or {}
    if not isinstance(choices, list) or not isinstance(shape, Mapping):
        return None
    try:
        if form == "I1":
            return _numeric_field(question, choices, shape)
        if form == "I7" and kind == MANUAL_QUESTION:
            return _manual_field(question)
        if form == "I3" and kind == GRID_QUESTION:
            if tuple(choices) != GRID_CHOICES or set(shape) - _CHOICE_FIELDS:
                raise _unsupported("通り芯に使うかどうかの候補または回答形式を確認できません")
            return {"種類": "通り芯", "使う": GRID_CHOICES[0], "使わない": GRID_CHOICES[1]}
        if form == "I3" and kind in _GUIDANCE_ONLY_CHOICES:
            return {"種類": "未接続", "理由": _guidance_only_reason(kind, choices)}
        if form == "I3" and kind in (SUPPORT_KIND_QUESTION, SUPPORT_GRID_QUESTION):
            # 第5段の受け取りが作った候補一覧を持つ問いだけ、対応済みの選択欄を出す。
            if shape.get("選んだ") != choices:
                return None
            options = _support_choices(kind, choices, shape)
            if not options:
                return {"種類": "未接続", "理由": "選べる候補の記録がありません。原図で支えの種類や通り芯を確認してください。"}
            return {"種類": "候補から選ぶ", "候補": options,
                    "案内": ("原図で支えの種類を確認してください。数量を出すには、通り芯や断面寸法、高さの確認が続く場合があります。"
                             if kind == SUPPORT_KIND_QUESTION else "原図で四角が載る通り芯の交点を確認してください。")}
        if form == "I3" and kind == ENDS_QUESTION:
            return _ends_field(question)
        if form == "I3" and kind == REREAD_QUESTION:
            return _reread_field(question)
        if form == "I6":
            return _review_field(question, choices, shape)
        if form == "I2" and (pick := _pick_kind(question, shape)):
            return _pick_field(question, pick)
        if form == "I3" and kind == LINE_QUESTION:
            candidates = question.get("部材の候補")
            if isinstance(candidates, list):
                rows = rows or {}
                candidates = [{"番号": n, **{k: (rows.get(n) or {}).get(k) for k in ("符号", "区分", "階")}}
                              for n in candidates]
            return {"種類": "線の行き先", "部材": LINE_MEMBER, "対象外": LINE_NOT_MEMBER,
                    "部材の候補": candidates if isinstance(candidates, list) else None}
    except ValueError as error:
        return {"種類": "未接続", "理由": str(error)}
    return None


def with_answer_fields(summary):
    """表示用のまとめの写しに、問いごとの「答える欄」を付ける（保存した記録は変えない）。"""
    questions = summary.get("問い") if isinstance(summary, Mapping) else None
    if not isinstance(questions, list):
        return summary
    rows = {row["番号"]: row for row in summary.get("行") or () if isinstance(row, Mapping) and "番号" in row}
    shown = []
    for question in questions:
        field = answer_field(question, rows) if isinstance(question, Mapping) and isinstance(question.get("番号"), str) \
            and isinstance(question.get("段"), str) else None
        shown.append({**question, "答える欄": field} if field else question)
    result = {**summary, "問い": shown}
    if counts := _screen_question_counts(summary.get("数")):
        result["数"] = counts
    return result


def _screen_question_counts(counts):
    """一律に案内だけを表示する問いは、表示上限の外も含めて画面の回答可能数から除く。"""
    if not isinstance(counts, Mapping) or "画面で回答できない問い" in counts:
        return None
    ready, by_stage = counts.get("今答えられる問い"), counts.get("今答えられる段ごとの件数")
    groups = counts.get("問いの文ごとの件数")
    if type(ready) is not int or not isinstance(by_stage, Mapping) or not isinstance(groups, list):
        return None
    blocked = Counter()
    for group in groups:
        if isinstance(group, Mapping) and (group.get("段"), group.get("問いの文")) in _GUIDANCE_ONLY_CHOICES:
            count = group.get("件数")
            if type(count) is not int or count < 0:
                return None
            blocked[group["段"]] += count
    total = blocked.total()
    if not total or total > ready or any(type(by_stage.get(s)) is not int or by_stage[s] < n for s, n in blocked.items()):
        return None
    result = {**counts, "今答えられる問い": ready - total, "画面で回答できない問い": total,
              "今答えられる段ごとの件数": {s: n - blocked[s] for s, n in by_stage.items()}}
    if isinstance(split := counts.get("絞り方"), Mapping) and split.get("今答えられる問い") == ready:
        result["絞り方"] = {**split, "今答えられる問い": ready - total, "画面で回答できない問い": total}
    forms_key = "今答えられる問いの段・型・状態ごとの件数"
    if isinstance(forms := counts.get(forms_key), list):
        # 種類を確かめるこの三つの問いは、いずれも開いている選択式で作られる。
        forms = [dict(form) for form in forms]
        for form in forms:
            if form.get("入力の型") == "I3" and form.get("状態") == "開いている" and (n := blocked.pop(form.get("段"), 0)):
                if type(form.get("件数")) is not int or form["件数"] < n:
                    result.pop(forms_key, None)
                    return result
                form["件数"] -= n
        if blocked:
            result.pop(forms_key, None)
        else:
            result[forms_key] = [form for form in forms if form.get("件数")]
    return result


def _convert(question, raw):
    form = question.get("入力の型") or question.get("打ち込む型")
    choices = question.get("候補") or []
    shape = question.get("受ける形") or {}
    if not isinstance(choices, list) or not isinstance(shape, Mapping):
        raise ValueError("問いの候補または受ける形を確認できません")
    if isinstance(raw, Mapping):
        fields = _fields(raw)
        kind = _kind(question)
        if form == "I7" and kind == MANUAL_QUESTION:
            return _manual_fields(question, fields)
        if form == "I3" and kind == LINE_QUESTION:
            if set(fields) - {"選んだ", "理由", "文字", "部材の番号"}:
                raise ValueError("線の対の行き先は、部材を選ぶか、対象外にする理由を入力してください")
            return _line_fields(question, fields)
        if form == "I3" and kind == ENDS_QUESTION:
            return _ends_fields(question, fields)
        if form == "I3" and kind == REREAD_QUESTION:
            return _reread_fields(question, fields)
        if form == "I2" and (pick := _pick_kind(question, shape)):
            return _pick_fields(question, fields, pick)
        if form == "I1" and "階ごと" in fields:
            target, names = _numeric_target(question, choices, shape)
            if target != "高さ":
                raise ValueError("この問いは階ごとの欄を受けません")
            return _floor_fields(question, fields, names)
        if set(fields) - BASE_FIELDS:
            extra = "、".join(key for key in fields if key not in BASE_FIELDS)
            raise ValueError(f"この問いは{extra}の欄を受けません")
        if form == "I6":
            return _review_fields(question, fields, shape)
        if form == "I3":
            return _choice_fields(question, fields, choices, shape)
        if form == "I1":
            if set(fields) - {"文字"}:
                raise ValueError("数値の問いは文字の欄に値を入力してください")
            raw = fields["文字"]
        else:
            raw = next(iter(fields.values()))
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("答えには空でない文字列を指定してください")
    text = raw.strip()
    if form == "I1":
        return _numeric_answer(question, text, choices, shape)
    if form == "I3":
        return _choice_answer(question, text, choices, shape)
    if form == "I2":
        if pick := _pick_kind(question, shape):
            what = {PICK_POINT: "点", PICK_GAP: "足りない線の両端", PICK_OUTLINE: "外周の曲がり角"}[pick]
            raise ValueError(f"図の上で{what}を指す答えが必要です（一欄の文字では受けません）")
        if "点_紙pt" in shape:
            raise _unsupported("図の上で点を指す入力が必要です（画面の一欄では受けられません）")
        raise _unsupported("図の上で指す位置や、原線・寸法などの入力が必要です")
    if form == "I6":
        raise _unsupported("「直す／このままでよい」の選択と理由の入力が必要です")
    if form == "I7":
        raise _unsupported("数量、単位、図番、計算式などの入力が必要です")
    raise _unsupported("問いの受け取り方を確認できません")


def convert_view_answers(summary, view_answers, *, existing_answers=None):
    """通しに渡す答え、未変換の番号と理由、今回流し直す最初の段を返す。

    既存の答えを渡した場合、同じ内容の再送では既存の付加情報を保つ。
    内容が異なる同番号の答えは既存の答えを保ち、未変換の理由に残す。
    """
    questions = summary.get("問い") if isinstance(summary, Mapping) else None
    if not isinstance(questions, list) or any(
        not isinstance(q, Mapping) or not isinstance(q.get("番号"), str) for q in questions
    ):
        raise ValueError("表示用のまとめには番号を持つ問いの一覧が必要です")
    if not isinstance(view_answers, Mapping) or any(not isinstance(number, str) for number in view_answers):
        raise ValueError("画面の答えは問いの番号と、文字列または欄の辞書の組で指定してください")
    if existing_answers is None:
        existing_answers = {}
    if not isinstance(existing_answers, Mapping) or any(
        not isinstance(number, str) or not isinstance(answer, dict) for number, answer in existing_answers.items()
    ):
        raise ValueError("既存の答えは問いの番号と答えの欄を持つ辞書で指定してください")

    by_number = {q["番号"]: q for q in questions}
    counts = Counter(q["番号"] for q in questions)
    answers = dict(existing_answers)
    rejected, stages = [], set()
    for number, raw in view_answers.items():
        try:
            if number not in by_number:
                raise ValueError("表示用のまとめにこの番号の問いがありません")
            if counts[number] != 1:
                raise ValueError("表示用のまとめで問いの番号が重複しています")
            question = by_number[number]
            stage = question.get("段")
            if stage not in STAGES:
                raise ValueError("流し直す段を確認できません")
            state = question.get("状態")
            if not isinstance(state, str) or state not in _ANSWERABLE:
                raise ValueError("表示用のまとめで回答できる状態を確認できません")
            answer = _convert(question, raw)
            kind = _kind(question)
            form = question.get("入力の型") or question.get("打ち込む型")
            if state != "回答済み" and form == "I3" and kind in _GUIDANCE_ONLY_CHOICES:
                raise ValueError(_guidance_only_reason(kind, question.get("候補") or ()))
            if number in answers:
                if any(key not in answers[number] or answers[number][key] != value for key, value in answer.items()):
                    raise ValueError("同じ番号の既存の答えと内容が異なります")
            else:
                answers[number] = answer
        except ValueError as error:
            rejected.append({"番号": number, "理由": str(error)})
        else:
            stages.add(stage)
    return {
        "答え": answers,
        "直せなかった答え": rejected,
        "流し直す段": next((stage for stage in STAGES if stage in stages), None),
    }
