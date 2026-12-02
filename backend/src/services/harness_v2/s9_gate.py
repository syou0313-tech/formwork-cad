"""9-4・9-門の数表、審査の受け口、出口の判定。"""

from collections import Counter
from math import isfinite

from . import ai_roles, gates
from .s9_checks import human_question, make_check
from .s9_reread import prompt_version

OPEN_QUESTION_STATES = ("開いている", "直す待ち", "人の確認待ち")
CHECKED_STEPS = ("9-1", "9-2", "9-2b", "9-3", "9-4")
_LABEL_FIELDS = ("階識別子", "図", "棟", "工区", "符号", "検査", "結果", "種類", "単位")


def _numeric_value(value):
    if type(value) in (int, float):
        return value if isfinite(value) else None
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if ("画像" in key or key in ("辺", "輪郭_mm", "穴_mm", "範囲_mm", "根拠の位置")
                    or key.startswith(("bbox", "点_", "線_", "位置_", "外周_"))
                    or key.endswith(("_紙pt", "_紙mm", "_pt"))):
                continue
            number = item if key in _LABEL_FIELDS and isinstance(item, str) else _numeric_value(item)
            if number is not None:
                result[key] = number
        return result or None
    if isinstance(value, (list, tuple)) and value and all(type(v) in (int, float) and isfinite(v) for v in value):
        return value
    return None


def result_row(row):
    numeric = _numeric_value(row["値"])
    if numeric is None:
        return None
    return {"番号": row["番号"], "対象": row["対象"], "段": row["段"], "手": row.get("手"),
            "状態": row["状態"], "確かめ": row["確かめ"], "数値": numeric}


def build_check_table(checks, *, upstream_rows=()):
    """既存の記録から、審査役が見る数表と検算の行を作る。"""
    checked = {r["番号"]: r for row in checks if (r := result_row(row)) is not None}
    table = {r["番号"]: r for row in upstream_rows if (r := result_row(row)) is not None}
    table.update(checked)
    return {"表": list(table.values()), "検算": list(checked.values())}


def review_request(table, gate):
    """9-4 と 9-門をまとめて、既存の審査役に渡す依頼を 1 件にする。"""
    spec = ai_roles.spec("Q12")
    gate_counts = {key: value for key, value in gate["値"].items() if key != "管理の問い"}
    return {"型": "Q12", "役": "審査役", "番号": "Q12-S9", "段": "S9", "段の名前": "検算",
            "問い": spec["prompt"], "指示文の版": prompt_version(spec, ai_roles.system_prompt("審査役")),
            **table, "門の数": gate_counts, "頼った値": list(gate["頼った値"])}


def accept_review(request, answer, *, verify=None, attempts=()):
    """検算した証拠を受け、指摘と元の答えを残す。指摘で数量を更新しない。

    verify は指摘の行・数字・相手を実際の記録と計算で照合し、該当の記録番号と
    結果（食い違う／合う）を返す。食い違う時は上流がずれるかも明示する。
    """
    problem = answer.get("失敗") if isinstance(answer, dict) else None
    problem = problem or ai_roles.shape_problem("Q12", answer)
    rows = {entry["番号"]: entry for entry in request["表"]}
    records, questions = [], []
    for index, point in enumerate(answer["ありえない"] if not problem else (), 1):
        target = point["行"]
        proof = verify(point) if verify and target in rows else None
        known = isinstance(proof, dict) and isinstance(proof.get("記録"), str) and bool(proof["記録"].strip())
        result = proof.get("結果") if known else None
        verified = result == "合う" or (result == "食い違う" and type(proof.get("上流がずれる")) is bool)
        value = {"指摘": point, "結果": result if verified else "計算で確かめられない",
                 "上流がずれる": bool(verified and result == "食い違う" and proof["上流がずれる"])}
        refs = [target] if target in rows else []
        if verified:
            value["検算"] = proof
            refs.extend([proof["記録"], *proof.get("頼った値", ())])
        reason = {"食い違う": "照合で食い違いを確かめた", "合う": "照合した数は合い、指摘を採らない",
                  "計算で確かめられない": "指摘を裏づける検算が得られない"}[value["結果"]]
        row = make_check(f"S9-review-{index}", "9-4", target, value,
                         "確定" if verified else "不明", reason, rules=("D6", "D38", "D54"),
                         source="AI:Q12", refs=refs, check="通った" if verified else "未")
        row["AI の答え"] = point
        if not verified or value["結果"] == "食い違う" and not value["上流がずれる"]:
            q = human_question(row, "I6", "審査の指摘を確かめてください")
            q["指摘"] = point
            if target in rows:
                q["照合した行"] = rows[target]
            row["問いの番号"] = q["番号"]
            questions.append(q)
        records.append(row)

    state = "不明" if problem else "仮" if questions else "確定"
    summary = make_check("S9-review", "9-4", "検算の審査",
                         {"失敗": problem, "指摘の数": len(records)}, state,
                         "審査の答えを受け取れない" if problem else "審査の答えと指摘の確かめを記録した",
                         records, rules=("D6", "D38", "D54"), source="AI:Q12",
                         refs=[*request["頼った値"], *rows], question=request["番号"],
                         check="未" if state != "確定" else "通った")
    summary.update({"AI の答え": answer, "AI の試行": list(attempts), "審査の依頼": request,
                    "AI の問い": {"番号": request["番号"], "状態": "不明" if problem else "閉じた"}})
    if problem:
        q = human_question(summary, "I6", "審査の結果を確かめてください")
        questions.append(q)
        summary["問いの番号"] = q["番号"]
    return {"summary": summary, "records": records, "questions": questions}


def run_review(request, reviewer, *, verify=None):
    """差し込んだ審査役の応答を受ける。形が壊れた場合の再試行は既存の受け口に任せる。"""
    if reviewer is None:
        return accept_review(request, {"失敗": "審査役が未接続"}, verify=verify)
    answer, attempts = gates.review_attempts(reviewer, request)
    return accept_review(request, answer, verify=verify, attempts=attempts)


def _ratio(count, total):
    return {"件数": count, "対象件数": total, "比較": f"{count}/{total}",
            "割合": count / total if total else None}


def _resolved(row):
    value = row["値"]
    return (row["状態"] == "確定" and row["確かめ"] == "通った"
            and not (isinstance(value, dict) and value.get("結果") == "食い違う"))


def exit_gate(target, checks, *, expected=None, questions=(), review=None, verified_upstream=(),
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN, previous_pending=None, manual=()):
    """確かめた件数・人に回した件数・引き渡しの漏れを数える。

    expected で検査する台帳は手番号ごとに渡し、ほかの手で同じ元記録を使用していても漏れを数える。
    """
    if (type(min_ratio) not in (int, float) or not isfinite(min_ratio) or not 0 <= min_ratio <= 1
            or type(max_open) is not int or max_open < 0):
        raise ValueError("門の設定には 0 から 1 の割合と 0 以上の件数を指定する")
    checks = list(checks)
    inventories = {step: {row["番号"]: row for row in rows} for step, rows in (expected or {}).items()}
    review_rows = [] if review is None else review["records"]
    measured = [*checks, *review_rows]
    open_questions = {q["番号"]: q for q in [*questions, *(review["questions"] if review else [])]
                      if q["状態"] in OPEN_QUESTION_STATES}
    open_ids = set(open_questions)
    asked_checks = {ref for q in open_questions.values() for ref in q.get("頼った値", ())}

    def asked(row):
        return row.get("問いの番号") in open_ids or row["番号"] in asked_checks

    resolved = [row for row in measured if _resolved(row)]
    unresolved = [row for row in measured if not _resolved(row)]
    to_human = [row for row in unresolved if asked(row)]
    not_routed = [row for row in unresolved if not asked(row)]
    missing = []
    for step, entries in inventories.items():
        represented = {ref for row in measured if row["手"] == step for ref in [row["番号"], *row["頼った値"]]}
        missing.extend((step, number) for number in entries.keys() - represented)
    inventory = [row for items in inventories.values() for row in items.values()]
    settled = _ratio(len(resolved), len(measured))
    accounted = _ratio(len(resolved) + len(to_human), len(measured))

    upstream, pending = Counter(), Counter(row["理由"] for row in unresolved)
    pending.update(previous_pending or {})
    if missing:
        upstream["検算の記録につながらない元の記録がある"] = len(missing)
    proofs = [row for row in [*verified_upstream, *review_rows]
              if row["確かめ"] == "通った" and row["値"].get("上流がずれる") is True and row["頼った値"]]
    upstream.update(row["理由"] for row in proofs)

    states = Counter(row["状態"] for row in measured)
    matching_questions = {row.get("問いの番号") for row in measured if row["状態"] in ("仮", "手拾い")}
    hand_pick = {row["番号"]: row for row in (*manual, *measured) if row["状態"] == "手拾い"}
    matching_questions.update(row.get("問いの番号") for row in hand_pick.values())
    open_count = states["仮"] + len(hand_pick) + len(open_ids - matching_questions)
    if hand_pick:
        pending["手拾いの記録が残っている"] = len(hand_pick)
    if settled["割合"] is not None and settled["割合"] < min_ratio:
        pending["解消した割合が下限未満"] = len(unresolved)
    if open_count > max_open:
        pending["仮・問い・手拾いの件数が上限超過"] = open_count
    if not_routed:
        pending["未解消の検算が人への問いにつながっていない"] = len(not_routed)
    if open_ids:
        pending["人への問いが開いている"] = len(open_ids)
    if review and review["summary"]["状態"] == "不明":
        pending["審査が未確認"] = 1
    if review is None:
        pending["審査を受け取っていない"] = 1

    by_step = {}
    for step in CHECKED_STEPS:
        rows = [row for row in measured if row["手"] == step]
        passed = sum(_resolved(row) for row in rows)
        by_step[step] = {"解消": _ratio(passed, len(rows)),
                         "人へ": sum(not _resolved(row) and asked(row) for row in rows)}
    result = {**gates.outcome(upstream, pending), "解消した件数": settled, "解消または人へ": accounted,
              "手ごとの数": by_step, "問いへ未接続": sorted(row["番号"] for row in not_routed),
              "照合元を引き渡した件数": _ratio(len(inventory) - len(missing), len(inventory)),
              "漏れの記録": sorted({number for _, number in missing}),
              "手ごとの漏れ": [{"手": step, "記録": number} for step, number in sorted(missing)],
              "仮": states["仮"], "手拾い": len(hand_pick),
              "不明": states["不明"], "人に聞く": len(open_ids), "開いた件数": open_count,
              "割合の下限": min_ratio, "開いた件数の上限": max_open,
              "審査の結果": review["summary"]["番号"] if review else None}
    management = gates.management_question("Q-S9-gate", "S9", target, result)
    result["管理の問い"] = management
    state = {gates.STOP: "不明", gates.PROVISIONAL: "仮", gates.GO: "確定"}[result["門"]]
    evidence = [*measured, *inventory, *proofs, *hand_pick.values()] + ([review["summary"]] if review else [])
    return make_check("S9-gate", "9-門", target, result, state, result["門"], evidence,
                      rules=("D6", "D20", "D38", "D55", "D71"), refs=sorted(open_ids),
                      question=management["番号"] if management else None,
                      check="通った" if state == "確定" else "未")
