"""表示に保存した答え（一欄の文字、または選んだ・理由・文字の欄）を、段が受け取る答えに変える。

API の保存（reading_v2_view.save_answer）、流し直し（rerun）、命令（answers_from_view.py・answer_loop.py）は
すべてここを通す。保存した「入力」と通しへ渡す答えが食い違わないよう、変換はこの 1 か所で行う。
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Mapping

from . import gates, s1_page_roles, s2_levels, s3_stage
from .pipeline_view import OPEN, STAGES

_ANSWERABLE = OPEN | {"回答済み"}
_CHOICE_QUESTIONS = {
    ("S4", "この符号の部材と位置を確かめてください"),
    ("S4", "この線に付く符号を確かめてください"),
    ("S5", "この四角は何ですか"),
    ("S5", "この四角が載る通りを選んでください"),
    ("S6", "この外形の種類を確かめてください"),
}
_EXTRA_INPUT = {
    ("S8", "この線の対の行き先を確かめてください"): "部材番号、または対象外にする理由が必要です",
    ("S9", "小口と接する辺を確かめてください"): "辺の指定と、部材に接する場合は接する部材の番号が必要です",
    ("S9", "読み直した所の値を確かめてください"): "記録された候補を選ぶ欄か、候補に無い値を入力する欄が必要です",
}
VIEW_FIELDS = frozenset({"選んだ", "理由", "文字"})
# 「どれでもない」を選んで図面の原文を書く答えを受ける問い（README の表: 候補外には `文字`）。
_FREE_TEXT_QUESTIONS = {
    ("S4", "この線に付く符号を確かめてください"),
    ("S5", "この四角は何ですか"),
}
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


def _numeric_answer(question, text, choices, shape):
    number, stage = question["番号"], question["段"]
    if stage == "S7" and number.startswith("Q-S7-foot-"):
        return _foot(question, text, shape)
    if stage == "S2" and "高さの入力" in question:
        return _height(text, question["高さの入力"])
    if stage == "S2" and (match := _HEIGHT_NUMBER.fullmatch(number)):
        # 表示では「高さの入力」を省く。段の問いを作る時の番号と候補から元の欄を復元する。
        if match[1] == "GL":
            return _height(text, [s2_levels.GL])
        return _height(text, choices or [s2_levels.BASE])
    if stage in ("S0", "S2") and (set(shape) == {"分母"} or _SCALE_NUMBER.fullmatch(number)):
        return _scale(text, choices)
    raise _unsupported("どの欄に数値を入れるか分かりません")


def _choice_answer(question, text, choices, shape):
    stage, number = question["段"], question["番号"]
    label = question.get("問いの文") or question.get("問い")
    kind = stage, label if isinstance(label, str) else None
    if kind in _EXTRA_INPUT:
        raise _unsupported(_EXTRA_INPUT[kind])
    if set(shape) - _CHOICE_FIELDS:
        extra = "、".join(key for key in shape if key not in _CHOICE_FIELDS)
        raise _unsupported(f"{extra}の入力が必要です")
    if kind == ("S3", "この符号の断面を教えてください"):
        if not any(s3_stage._default_dimensions(text, part) for part in ("柱", "壁")):
            raise ValueError("断面の寸法を、図面にある幅×せいまたは厚さの文字で入力してください")
        return {"文字": text}
    untitled = stage == "S1" and number.endswith("-untitled")
    if kind not in _CHOICE_QUESTIONS and not untitled and "選んだ" not in shape:
        raise _unsupported("この問いの選択欄の受け取り方を確認できません")
    if kind == ("S4", "この符号の部材と位置を確かめてください") and not any(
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
        raise ValueError(f"画面の答えの欄は選んだ・理由・文字だけです（{extra}）")
    fields = {}
    for key, value in raw.items():
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError(f"{key}の欄は文字列で指定してください")
        if value.strip():
            fields[key] = value.strip()
    if not fields:
        raise ValueError("答えの欄がすべて空です")
    return fields


def _free_candidate(question, choices, shape):
    """自由記入（図面の原文）を受ける候補の一覧。"""
    untitled = question["段"] == "S1" and question["番号"].endswith("-untitled")
    needs_text = set(shape.get("文字が要る候補") or ())
    return [c for c in choices if isinstance(c, str) and (
        c in _PLACEHOLDERS or c in needs_text or (untitled and s1_page_roles.needs(c) == "文字"))]


def _choice_fields(question, fields, choices, shape):
    """I3 の「選んだ」と「文字」。候補の選択だけなら一欄と同じ変換、自由記入は原文を添えて返す。"""
    if "理由" in fields:
        raise ValueError("この問いは理由の欄を受けません。候補を選ぶか、図面の原文を入力してください")
    chosen, text = fields.get("選んだ"), fields.get("文字")
    label = question.get("問いの文") or question.get("問い")
    kind = question["段"], label if isinstance(label, str) else None
    if kind == ("S3", "この符号の断面を教えてください"):
        if chosen is not None and chosen not in _PLACEHOLDERS:
            raise ValueError("断面は「どれでもない（入力する）」を選び、図面の原文を入力してください")
        return _choice_answer(question, text or "", choices, shape)
    if text is None:
        if chosen is None:
            raise ValueError("候補を選んでください")
        if chosen in _free_candidate(question, choices, shape):
            raise ValueError(f"「{chosen}」を選んだ時は、図面の原文を入力してください")
        return _choice_answer(question, chosen, choices, shape)
    if kind in _EXTRA_INPUT:
        raise _unsupported(_EXTRA_INPUT[kind])
    if set(shape) - _CHOICE_FIELDS:
        extra = "、".join(key for key in shape if key not in _CHOICE_FIELDS)
        raise _unsupported(f"{extra}の入力が必要です")
    untitled = question["段"] == "S1" and question["番号"].endswith("-untitled")
    if kind not in _FREE_TEXT_QUESTIONS and not untitled and "文字" not in shape:
        raise _unsupported("この問いは候補の選択だけを受けます。図面の原文を受ける欄がありません")
    free = _free_candidate(question, choices, shape)
    if chosen is None:
        if len(free) != 1:
            raise ValueError("原文を入力する候補を選んでください")
        chosen = free[0]
    if chosen not in choices:
        raise ValueError("選んだ候補が問いの候補にありません。表示された候補を選んでください")
    if chosen not in free:
        raise ValueError(f"「{chosen}」は原文の入力を受けません。「どれでもない」を選んでから原文を入力してください")
    if chosen in (shape.get("指すが要る候補") or ()) or (untitled and s1_page_roles.needs(chosen) == "指す"):
        raise _unsupported("図の上で場所を指す入力が必要です")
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


def _convert(question, raw):
    form = question.get("入力の型") or question.get("打ち込む型")
    choices = question.get("候補") or []
    shape = question.get("受ける形") or {}
    if not isinstance(choices, list) or not isinstance(shape, Mapping):
        raise ValueError("問いの候補または受ける形を確認できません")
    if isinstance(raw, Mapping):
        fields = _fields(raw)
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
