"""独立基礎・基礎柱（柱の台）の厚さ（高さ）。図に数字が無い時は符号ごとに 1 件、人へ問う。

厚さ・高さを既定値で埋めない。人の答え（mm の正の数）がある時だけ高さの記録を確定にする。
"""
import hashlib
import json
from collections import defaultdict

from . import s0_intake
from .s7_heights import finite, make_record, positive

FIELDS = {"独立基礎": ("厚さ_mm", "厚さ_mm"), "基礎柱": ("高さ_mm", "柱の高さ_mm")}
ASK = {"独立基礎": "{}（独立基礎）の厚さ（高さ）を教えてください（mm）",
       "基礎柱": "{}（柱の台）の高さ（下の独立基礎の天端から台の天端まで）を教えてください（mm）"}


def support_kind(value):
    """積算の種類が独立基礎・基礎柱で、外周のある支えだけを対象にする。"""
    if value.get("積算の種類") in FIELDS or value.get("種類") == "独立基礎":
        kind = value.get("積算の種類") or "独立基礎"
    else:
        return None
    return kind if kind in FIELDS and value.get("外周_mm") and value.get("符号") else None


def _answer(question, answers, key):
    submitted = answers.get(question["番号"])
    if submitted is None:
        return None
    value = submitted.get(key) if isinstance(submitted, dict) else None
    if (not positive(value) or submitted.get("単位") != "mm" or submitted.get("対象") != question["対象"]):
        question["受けなかった答え"] = f"対象と単位 mm を確かめ、{key} に正の数を入力してください"
        return None
    question.update({"状態": "閉じた", "答え": {**submitted, "答えた人": submitted.get("答えた人") or "人"}})
    return value


def measure(sources, answers):
    """支えの記録の並びから、高さの記録の並びと問いの並び（符号ごとに 1 件）を返す。"""
    groups = defaultdict(list)
    for row in sources:
        value = row.get("値") if isinstance(row.get("値"), dict) else {}
        kind = support_kind(value)
        if kind and row["状態"] in ("確定", "仮"):
            groups[value.get("棟"), value["符号"], kind].append(row)
    rows, questions = [], []
    for (building, symbol, kind), members in groups.items():
        answer_key, field = FIELDS[kind]
        seed = json.dumps([building, symbol, kind], ensure_ascii=False).encode()
        first = members[0]
        q = s0_intake.question(f"Q-S7-foot-{hashlib.sha256(seed).hexdigest()[:16]}", "高さ", symbol,
                               ASK[kind].format(symbol), f"{symbol} の{kind}の厚さ（高さ）が図から決まらない", (), "")
        q.update({"段": "S7", "手": "7-3", "入力の型": "I1", "区分": kind, "棟": building,
                  "見せる図": first["根拠の位置"], "受ける形": {answer_key: "数値（mm）"},
                  "対象の記録": [m["番号"] for m in members], "頼った値": [m["番号"] for m in members]})
        height = _answer(q, answers, answer_key)
        for member in members:
            value = member["値"]
            body = {"図": value.get("図"), "床の階": value.get("床の階"), "階識別子": value.get("階識別子"),
                    "部材": member["番号"], "符号": symbol, "種類": kind, field: height}
            if height is not None:
                row = make_record(f"{member['番号']}-S7-thickness", "7-3", "支えの厚さ", body, "確定", "人の答え",
                                  ("D9", "D19", "D59"), "人が答えた厚さ（高さ）", anchor=member,
                                  refs=[member["番号"]], question=q["番号"])
                row["確かめ"] = "通った"
            else:
                row = make_record(f"{member['番号']}-S7-thickness", "7-3", "支えの厚さ", body, "不明", "線",
                                  ("D16",), "厚さ（高さ）が未確認。人の答えを待つ", anchor=member,
                                  refs=[member["番号"]], question=q["番号"])
                row["不足した欄"] = [f"{symbol} の{answer_key}"]
            row["値"]["厚さの問い"] = q["番号"]
            rows.append(row)
        questions.append(q)
    return rows, questions
