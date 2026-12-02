"""10-2 で受ける答えの形。図面と照らす検査は元の手が行う。"""

from json import loads
from math import isfinite
from pathlib import Path

from . import gates, s9_evidence

INPUT_BY_STEP = loads(Path(__file__).with_name("s10_input_routes.json").read_text())["steps"]


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _numeric_fields(question):
    if question.get("手") == "2-4":
        return ["寸法_mm"]
    shape = question.get("受ける形")
    return [k for k in shape if k.endswith(("_mm", "_mm2", "_deg"))] if isinstance(shape, dict) else []


def validate_answer(question, answer):
    """受付前に形と、問いに明記された単位・候補を検査する。"""
    form = question["入力の型"]
    shape = question.get("受ける形")
    shape = shape if isinstance(shape, dict) else {}
    if form == "I1":
        fields = _numeric_fields(question)
        suffixes = {field.rsplit("_", 1)[-1] for field in fields}
        unit = question.get("単位") or shape.get("単位") or (next(iter(suffixes)) if len(suffixes) == 1 else None)
        if "分母" in answer:
            if question.get("手") not in ("0-5", "0-6", "0-7", "2-4b") or type(answer["分母"]) is not int or answer["分母"] <= 0:
                raise ValueError("縮尺には正の整数の分母を入力してください")
            return
        named = bool(fields) and all(_number(answer.get(field)) for field in fields)
        generic = len(fields) <= 1 and _number(answer.get("値"))
        if not (named or generic) or not _text(answer.get("単位")):
            raise ValueError("数と単位を入力してください")
        if generic and named and answer[fields[0]] != answer["値"]:
            raise ValueError("同じ欄に違う数が入力されています")
        if isinstance(unit, str) and answer["単位"] != unit:
            raise ValueError("問いに記された単位で入力してください")
        if isinstance(unit, (list, tuple)) and answer["単位"] not in unit:
            raise ValueError("問いに記された単位を選んでください")
    elif form == "I2":
        selected = answer.get("指す物")
        points = {"線": ("線_紙pt", 2), "点": ("点_紙pt", 1)}.get(selected) if isinstance(selected, str) else None
        valid = points and s9_evidence.points(
            [answer.get(points[0])] if points[1] == 1 else answer.get(points[0]), points[1],
        )
        if not valid and not answer.get("指した") and answer.get("選んだ") not in (question.get("候補") or ()):
            raise ValueError("図の上で線か点を指してください")
    elif form == "I3":
        selected = answer.get("選んだ")
        candidates = question.get("候補") or []
        choices = [
            c.get("選んだ", c.get("番号", c.get("値", c))) if isinstance(c, dict) else c
            for c in candidates
        ]
        if selected == "どれでもない" or selected is None and answer.get("文字"):
            if not _text(answer.get("文字")):
                raise ValueError("候補にない場合は文字を入力してください")
        elif selected is None or (selected not in choices and selected not in candidates):
            raise ValueError("台帳にある候補を選んでください")
    elif form == "I4" and not _text(answer.get("文字")):
        raise ValueError("文字を入力してください")
    elif form == "I5":
        if answer.get("選んだ") != "手拾いにする" and not _text(answer.get("差し替え") or answer.get("ファイル")):
            raise ValueError("差し替えるファイルを指定してください")
    elif form == "I6":
        if not _text(answer.get("理由")):
            raise ValueError("理由を入力してください")
        gates.i6_answer(answer.get("選んだ"), answer["理由"], answer.get("答えた人", "人"))
    elif form == "I7" and (
        not _number(answer.get("数量")) or not answer.get("根拠")
    ):
        raise ValueError("数量と図番・計算式の根拠を入力してください")


def native_answer(question, answer):
    """入力した値を、元の手が照合する欄に渡す。"""
    result = dict(answer)
    if question.get("入力の型") == "I1" and "値" in answer:
        fields = _numeric_fields(question)
        if len(fields) == 1:
            result.setdefault(fields[0], answer["値"])
    return result
