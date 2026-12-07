"""9-3 の読み直しの依頼と、別の読みとの照合。"""

from datetime import datetime, timezone
import hashlib
import json

from . import ai_roles
from .s9_checks import human_question, make_check

READING_ROLES = ("読む役", "判断する役")


def prompt_version(*parts):
    encoded = json.dumps(parts, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def reread_request(number, original_type, *, crop, context=None, load_prompt=ai_roles.spec):
    """依頼には変更後の切り出しの参照と元の型の入力だけを渡す。"""
    request = {"番号": f"Q11-{number}", "型": "Q11", "元の型": original_type, "段": "S9",
               "手": "9-3", "見せる資料": crop, "差し込む値": context or {}}
    reread_spec = load_prompt("Q11")
    try:
        spec = load_prompt(original_type) if original_type else None
    except FileNotFoundError:
        spec = None
    if spec is None or spec["role"] not in READING_ROLES:
        return {**request, "未接続": "元の読む型または判断する型が無い"}
    if not crop:
        return {**request, "未接続": "読み直す切り出しが無い"}
    system = ai_roles.system_prompt(spec["role"])
    return {**request, "役": spec["role"], "問い": spec["prompt"], "答えの形": spec["answer"],
            "選択肢": spec["choices"], "頭の指示文": system,
            "指示文の版": prompt_version(reread_spec, spec, system)}


def _read_again(request, read, original_attempt, validate, literal):
    attempts, used = [], [original_attempt]
    for _ in range(2):  # 初回と、形が壊れた時の 1 回だけ。
        try:
            session, answer = read(request, different_from=tuple(used))
        except Exception as error:  # 差し込んだ呼出側で受け取れなかった。
            return None, attempts, f"読み直しの答えを受け取れない（{type(error).__name__}）"
        if not session or session in used:
            attempts.append({"照会": session, "答え": answer, "形の問題": None})
            return None, attempts, "元の読みまたは直前の試行とは別の照会ではない"
        used.append(session)
        if isinstance(answer, dict) and answer.get("失敗"):
            attempts.append({"照会": session, "答え": answer, "形の問題": None})
            return None, attempts, "読み直しの呼出側で答えを受け取れなかった"
        try:
            problem = validate(request["元の型"], answer, literal)
        except (FileNotFoundError, ValueError):
            attempts.append({"照会": session, "答え": answer, "形の問題": "元の型の検査が未接続"})
            return None, attempts, "元の型の検査が未接続"
        attempts.append({"照会": session, "答え": answer, "形の問題": problem})
        if problem is None:
            return answer, attempts, None
    return None, attempts, problem


def run_reread(request, original, finding, *, original_attempt, read, check,
               validate=ai_roles.shape_problem, literal=None, original_literal=None, timestamp=None):
    """元の答えと独立した再読を検査し、有効な値が一致した時だけ差し替え案を返す。

    read は照会の識別子と答えを返す。check は元の型の原文と数の確かめを行い、
    確かめた値か None を返す。根拠の文は値に含めず、元の答えと再読の答えに残す。
    元の値の保存、問いの実台帳の更新、再検算は呼出側で行う。
    """
    before = original.get("AI の答え")
    new_answer, previous_value, new_value, attempts = None, None, None, []
    reason = request.get("未接続")
    if reason is None and read is None:
        reason = "読み直しの呼び出し口が未接続"
    if reason is None and (not original_attempt or before is None):
        reason = "比べる元の型の答えか照会の番号が無い"
    if reason is None:
        try:
            before_problem = validate(request["元の型"], before, original_literal)
        except (FileNotFoundError, ValueError):
            reason = "元の型の検査が未接続"
        else:
            if before_problem is not None:
                reason = f"元の答えの形を確認できない（{before_problem}）"
    if reason is None:
        new_answer, attempts, reason = _read_again(request, read, original_attempt, validate, literal)
    if reason is None:
        previous_value = check(before, request)
        new_value = check(new_answer, request)
        if previous_value is None or new_value is None:
            reason = "元の型の確かめを通らない"
        elif type(previous_value) is not type(new_value) or previous_value != new_value:
            reason = "元の答えと読み直しの値が食い違う"
    accepted = reason is None
    result = {"結果": "一致" if accepted else "人に聞く", "元の型": request["元の型"],
              "元の読みの値": previous_value, "読み直しの値": new_value,
              "差し替える記録": original["番号"] if accepted else None,
              "続き": "9-1" if accepted else None}
    row = make_check(request["番号"].replace("Q11-", "S9-reread-", 1), "9-3", original["対象"], result,
                     "確定" if accepted else "不明", reason or "別の二つの照会の値が確かめを通り一致した",
                     [original, finding], source="AI:Q11", rules=("D9", "D14", "D18", "D19", "D54"),
                     question=request["番号"] if accepted else None,
                     check="通った" if accepted else "通らない")
    last_answer = attempts[-1]["答え"] if attempts else None
    row.update({"AI の答え": last_answer, "AI の試行": attempts, "読み直しの依頼": request,
                "元の答え": before, "元の照会": original_attempt,
                "AI の問い": {"番号": request["番号"], "状態": "閉じた" if accepted else "不明"}})
    if accepted:
        row["差し替え"] = {"前の値": original["値"], "時刻": timestamp or datetime.now(timezone.utc).isoformat()}
        return {"record": row, "questions": []}
    candidates = [v for v in (previous_value, new_value) if v is not None]
    if not candidates and original["値"] is not None:
        candidates.append(original["値"])
    question = human_question(row, "I3", "読み直した所の値を確かめてください",
                              choices=candidates, evidence=[original, finding])
    question["読み直す資料"] = request["見せる資料"]
    row["問いの番号"] = question["番号"]
    return {"record": row, "questions": [question]}


def takeable_choices(choices, source, info):
    """人に見せる候補のうち、元の記録の欄に書き戻せる物の位置（0 から）。「どれでもない」は含めない。"""
    return [i for i, choice in enumerate(choices)
            if choice != "どれでもない" and replacement_value(source, info, choice) is not None]


def replacement_value(source, info, selected):
    """確かめ済みの答えと元の欄を対応づけられる場合だけ、その欄を書き換える。"""
    value = source["値"]
    fields = info.get("値の欄")
    if fields is None and info.get("型") == "Q5" and isinstance(value, dict):
        column = (info.get("見せる値") or {}).get("列の見出し")
        if column in ("幅", "せい") and "寸法_mm" in value:
            fields = {"寸法_mm": column}
        elif {"幅_mm", "せい_mm"} <= value.keys():
            fields = {"幅_mm": "幅", "せい_mm": "せい"}
    if not isinstance(fields, dict) or not fields:
        return None
    if fields == {"値": "値"}:
        return selected
    if (isinstance(value, dict) and isinstance(selected, dict)
            and all(name in value and key in selected for name, key in fields.items())):
        return {**value, **{name: selected[key] for name, key in fields.items()}}
    return None


def hold_replacement(result, source, reason):
    row = result["record"]
    row.update({"状態": "不明", "確かめ": "未", "理由": reason, "差し替え": None})
    row["値"].update({"結果": "人に聞く", "差し替える記録": None, "続き": None})
    row["AI の問い"]["状態"] = "人の確認待ち"
    question = human_question(row, "I3", "元の図と記録を確かめてください", evidence=[source])
    row["問いの番号"] = question["番号"]
    result["questions"] = [question]
