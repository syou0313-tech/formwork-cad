"""突き合わせの集計と、審査の依頼・受け取りの形。"""
import hashlib
import json
from collections import Counter
from math import isfinite

from . import ai_roles, gates
from .s8_matching import question, record
from .s8_shelves import HELD, REFERENCE, SHELF_ROUTES

REFERENCE_MAX_RATIO = 0.20
CHECKED_STEPS = ("8-1", "8-2", "8-2b", "8-2c", "8-3", "8-4")
_REFERENCE_REVIEW_NOTE = "参考の見直しをしていない"
_OPEN_QUESTION_STATES = ("開いている", "直す待ち", "人の確認待ち")


def _reason(value):
    return value.strip() if isinstance(value, str) else ""


def _valid_uses(uses, refs, *, quantity):
    if not isinstance(uses, list) or not uses:
        return False
    for use in uses:
        if not isinstance(use, dict) or not _reason(use.get("手")):
            return False
        member = use.get("部材の番号")
        record_number = use.get("記録番号", member if quantity else None)
        if not _reason(record_number) or record_number not in refs:
            return False
        if quantity and (not _reason(member) or member not in refs):
            return False
    return True


def measure_references(shelf_rows, *, reference_max_ratio=REFERENCE_MAX_RATIO, include_held=False):
    """8-2d。2-11c の対象外を分母からも外し、参考と理由を保持する。"""
    if not isfinite(reference_max_ratio) or not 0 <= reference_max_ratio <= 1:
        raise ValueError("参考の割合の上限には 0 から 1 までを指定する")
    rows = list(shelf_rows)
    counts, reference_reasons, hold_reasons = Counter(), Counter(), Counter()
    references, no_reason, bad_shape = [], [], []
    seen = set()
    for row in rows:
        value = row.get("値") if isinstance(row.get("値"), dict) else {}
        origin, route = value.get("棚の記録"), value.get("行き先")
        refs = row.get("頼った値")
        refs_valid = isinstance(refs, (list, tuple))
        valid = (isinstance(origin, str) and refs_valid and origin in refs and origin not in seen
                 and route in (*SHELF_ROUTES, HELD))
        if route == REFERENCE:
            if reason := _reason(value.get("参考の理由")):
                reference_reasons[reason] += 1
                references.append(row)
            else:
                reference_reasons["理由が無い"] += 1
                no_reason.append(row["番号"])
        if route == HELD:
            reason = _reason(value.get("保留の理由"))
            hold_reasons[reason or "理由が無い"] += 1
            if include_held and reason:
                reference_reasons[reason] += 1
                references.append({**row, "値": {**value, "参考の理由": reason}})
            valid = valid and row["状態"] == "仮" and bool(reason)
            if "確認した利用先" in value:
                valid = valid and _valid_uses(value["確認した利用先"], refs, quantity=True)
        elif route in SHELF_ROUTES[:2]:
            quantity = route == "数量に使った"
            key = "数量の使用先" if quantity else "決まりの使用先"
            valid = valid and row["状態"] == "確定" and _valid_uses(value.get(key), refs, quantity=quantity)
        if not valid:
            bad_shape.append(row["番号"])
        if isinstance(origin, str):
            seen.add(origin)
        if route in (*SHELF_ROUTES, HELD):
            counts[route] += 1
    eligible = len(rows) - counts["関係しない"]
    reference_count = counts[REFERENCE] + (counts[HELD] if include_held else 0)
    ratio = reference_count / eligible if eligible else None
    over = ratio is not None and ratio > reference_max_ratio
    result = {"棚の総数": len(rows), "対象件数": eligible, "参考の件数": reference_count, "割合": ratio,
              "保留の件数": counts[HELD], "利用済みの件数": sum(counts[k] for k in SHELF_ROUTES[:2]),
              "関係しない件数": counts["関係しない"], "行き先別の件数": dict(counts),
              "参考の理由別の件数": dict(reference_reasons), "保留の理由別の件数": dict(hold_reasons),
              "比較": f"{reference_count}/{eligible}", "上限": reference_max_ratio,
              "仕分け済みの参考件数": counts[REFERENCE],
              "仕分け済みの参考が上限超過": bool(eligible and counts[REFERENCE] / eligible > reference_max_ratio),
              "上限超過": over, "理由が無い": no_reason, "形が合わない": bad_shape, "参考の一覧": references}
    if no_reason or bad_shape:
        state, why = "不明", "棚の行き先か理由の記録を引き渡せない"
    elif over:
        state, why = "仮", "参考の上限を超えた"
    else:
        state, why = "確定", "棚の行き先別の数と理由を数えた"
    return record("S8-reference", "8-2d", "棚の参考の割合", result, state, why, rows,
                  rules=("D68", "D69", "D71"), check="通った" if state == "確定" else "通らない")


def review_request(table, gate, facts, *, reference=None):
    """8-2d・8-5・8-門。既存の審査役に渡す数表の依頼を作る。"""
    spec = ai_roles.spec("Q12")
    version = hashlib.sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    refs = reference["値"]["参考の一覧"] if reference else []
    rows = {row["番号"]: dict(row) for row in table}
    for row in refs:
        rows[row["番号"]] = {
            "番号": row["番号"], "対象": row["対象"], "値": row["値"],
            "見直す観点": "型枠の数量か決まりに効く場合は、効く部材か手の番号を示す",
        }
    return {"型": "Q12", "役": "審査役", "番号": "Q12-S8", "段": "S8", "段の名前": "突き合わせ",
            "問い": spec["prompt"], "指示文の版": version, "表": list(rows.values()),
            "門の数": gate, "検算": list(facts), "参考の一覧": refs,
            "頼った値": [reference["番号"]] if reference else []}


def _verified_result(proof, reference):
    if not isinstance(proof, dict) or not isinstance(proof.get("記録"), str) or not proof["記録"].strip():
        return False
    if reference is not None:
        return bool(proof.get("戻す手") or proof.get("部材の番号"))
    # 審査役の指摘そのものではなく、検算が確かめた記録の番号と切り分けを受ける。
    return type(proof.get("上流がずれる")) is bool


def accept_review(request, answer, *, verify=None, attempts=()):
    """8-2d・8-5。形を検査し、照合を依存先へ委ね、記録と人への問いを返す。

    呼び出し側は形が壊れた答えを一度だけ問い直し、最終の答えと各試行を渡す。
    verify は該当する行と数を計算で確かめ、裏づけの記録番号と結果を返す。
    """
    references = {row["番号"]: row for row in request["参考の一覧"]}
    table_rows = {row["番号"]: row for row in request["表"]}
    problem = ((answer or {}).get("失敗") if isinstance(answer, dict) else None)
    problem = problem or ai_roles.shape_problem("Q12", answer)
    records, questions, referred = [], [], {}
    for index, point in enumerate(answer["ありえない"] if not problem else (), 1):
        target = point["行"]
        reference = references.get(target)
        previous = [reference] if reference else []
        proof = verify(point) if verify and target in table_rows else None
        verified = _verified_result(proof, reference)
        number = f"S8-review-{index}"
        value = {"指摘": point, "結果": "計算で確かめられない"}
        refs = [target] if target in table_rows else []
        refs.extend(fact["番号"] for fact in request["検算"]
                    if fact.get("行") == target and fact.get("番号"))
        qid = None
        if verified:
            value.update({"検算": proof, "結果": "参考から戻す" if reference else "数で確かめた食い違い",
                          "上流がずれる": reference is None and proof["上流がずれる"]})
            refs.append(proof["記録"])
            if reference:
                impact = proof.get("影響面積_m2")
                weight = abs(impact) if type(impact) in (int, float) and isfinite(impact) else 0
                referred[target] = max(referred.get(target, 0), weight)
        else:
            q = question(number, "8-5", target, "審査の指摘を確かめてください",
                         value["結果"], previous, form="I6")
            q.update({"指摘": point, "頼った値": list(dict.fromkeys(refs))})
            questions.append(q)
            qid = q["番号"]
        row = record(number, "8-2d" if reference else "8-5", "審査の指摘", value,
                     "確定" if verified else "不明", value["結果"], previous,
                     source="AI:Q12", question=qid, rules=("D6", "D38", "D68"),
                     extra_refs=refs)
        row["AI の答え"] = point
        records.append(row)

    ordered = sorted(references.values(),
                     key=lambda row: (row["番号"] not in referred, -referred.get(row["番号"], 0)))
    summary_value = {
        "参考の一覧": ordered, "参考から戻す": [row["番号"] for row in ordered if row["番号"] in referred],
        "表紙の注記": _REFERENCE_REVIEW_NOTE if problem and references else None,
        "失敗": problem, "指摘の数": len(records),
    }
    reason = ("審査の答えを受け取れない" if problem else "審査の指摘の確かめを待つ" if questions
              else "審査の答えと確かめを記録した")
    summary = record("S8-review", "8-5", "突き合わせの審査", summary_value,
                     "不明" if problem else "仮" if questions else "確定",
                     reason, source="AI:Q12", rules=("D6", "D38"),
                     question=request["番号"],
                     extra_refs=[*request["頼った値"], *table_rows, *(row["番号"] for row in records)])
    summary.update({"AI の答え": answer, "AI の試行": list(attempts), "審査の依頼": request,
                    "AI の問い": {"番号": request["番号"], "状態": "不明" if problem else "閉じた"}})
    return {"summary": summary, "records": records, "questions": questions}


def _ledger(has_input, total):
    if not has_input:
        return "未接続"
    return "対象あり" if total else "確認済みの対象なし"


def _measure(rows, open_ids, inventory=None):
    count = len(rows)
    orphaned = [row for row in rows if row["手"] == "8-2" and row["値"]["行き先"] == "質問"
                and row["問いの番号"] not in open_ids]
    orphan_ids = {row["番号"] for row in orphaned}
    settled = sum(row["状態"] == "確定" for row in rows)
    if inventory is None:
        missing, total = orphan_ids, count
    else:
        expected = {row["番号"] for row in inventory}
        if rows and rows[0]["手"] == "8-2b":
            covered = {row["値"].get("棚の記録") for row in rows if isinstance(row.get("値"), dict)
                       and isinstance(row["値"].get("棚の記録"), str)}
        else:
            covered = {number for row in rows if row["番号"] not in orphan_ids for number in row["頼った値"]}
        other_orphans = {row["番号"] for row in orphaned if not expected.intersection(row["頼った値"])}
        missing = (expected - covered) | other_orphans
        total = len(expected) + len(other_orphans)
    return {"件数": count, "確定": settled, "未確定": count - settled,
            "台帳": _ledger(inventory is not None or bool(rows), max(total, count)),
            "漏れの記録": sorted(missing), "漏れの検査対象": total, "黙って落ちる物": len(missing)}


def _ratio(count, total):
    return {"比較": f"{count}/{total}", "件数": count, "対象件数": total,
            "割合": count / total if total else None}


def exit_gate(checks, *, expected=None, questions=(), reference=None, review=None, members=None,
              unconnected=(), verified_upstream=(), manual=(),
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN):
    """8-門。引き渡した値の漏れ、確定率、仮・問い・手拾いを独立に数える。

    初回は審査前の数を得る。審査を受け取った後は review を添えて同じ数え方を使う。
    対象ゼロと確かめた手は expected に空の台帳を渡す。部材の照合は別の分母で数える。
    """
    if not isfinite(min_ratio) or not 0 <= min_ratio <= 1 or type(max_open) is not int or max_open < 0:
        raise ValueError("門の設定には 0 から 1 の割合と 0 以上の件数を指定する")
    by_step = {step: list(checks.get(step, ())) for step in CHECKED_STEPS}
    review_records = list(review["records"]) if review else []
    by_step["8-2d"] = [reference] if reference else []
    by_step["8-5"] = [review["summary"]] if review else []
    for row in review_records:
        by_step[row["手"]].append(row)
    inventories = {step: list(rows) for step, rows in (expected or {}).items()}
    open_questions = {q["番号"]: q for q in [*questions, *((review or {}).get("questions") or [])]
                      if q["状態"] in _OPEN_QUESTION_STATES}
    open_ids = set(open_questions)
    measures = {step: _measure(rows, open_ids, inventories.get(step)) for step, rows in by_step.items()}
    rows = [row for group in by_step.values() for row in group]
    total = sum(data["件数"] for data in measures.values())
    confirmed = sum(data["確定"] for data in measures.values())
    missing = sum(data["黙って落ちる物"] for data in measures.values())
    inventory_total = sum(data["漏れの検査対象"] for data in measures.values())
    decided = _ratio(confirmed, total)
    accounted = _ratio(inventory_total - missing, inventory_total)
    # 審査の仮の集計行は未確認の指摘を要約したもの。率には行として入り、問題の数は指摘で数える。
    review_summary = review["summary"] if review else None
    issues = [row for row in rows if row is not review_summary or not review_records]
    pending = Counter(row["理由"] for row in issues if row["状態"] in ("仮", "不明", "手拾い"))
    upstream = Counter()
    if missing:
        upstream["確認の記録につながらず、引き渡せない物"] = missing
    for step, measure in measures.items():
        if measure["台帳"] == "未接続":
            pending[f"{step} の測定記録が未接続"] += 1
    for label in dict.fromkeys(unconnected):
        pending[f"{label}が未接続"] += 1

    member_rows = list(members) if members is not None else []
    member_total = len(member_rows)
    member_settled = sum(row["状態"] == "確定" for row in member_rows)
    member_pending = member_total - member_settled
    member_measure = {**_ratio(member_settled, member_total), "未確定": member_pending,
                      "台帳": _ledger(members is not None, member_total)}
    if members is None:
        pending["部材の突き合わせ台帳が未接続"] += 1
    if member_pending:
        pending["部材ごとの照合が未確定"] = member_pending
    if reference:
        data = reference["値"]
        if data["仕分け済みの参考が上限超過"]:
            upstream["棚の参考が上限を超えた"] = data["仕分け済みの参考件数"]
        elif data["上限超過"]:
            pending["保留を含む参考の見直し対象が上限を超えた"] = data["参考の件数"]
        if data["理由が無い"]:
            upstream["理由が無く、棚の仕分けを引き渡せない"] = len(data["理由が無い"])
        if data["形が合わない"]:
            upstream["棚の行き先の記録の形が正しくない"] = len(data["形が合わない"])

    proofs = []
    for row in [*verified_upstream, *review_records]:
        if row["確かめ"] == "通った":
            proofs.append(row)
            if row["値"].get("上流がずれる") is True:
                upstream[row["理由"]] += 1
            elif row["値"].get("結果") in ("参考から戻す", "数で確かめた食い違い"):
                pending[row["値"]["結果"]] += 1
    if review_summary and review_summary["値"]["表紙の注記"]:
        pending[review_summary["値"]["表紙の注記"]] += 1
    if decided["割合"] is not None and decided["割合"] < min_ratio:
        pending["出口で決まった割合が下限未満"] = total - confirmed

    states = Counter(row["状態"] for row in rows)
    record_questions = {row["問いの番号"] for row in rows if row.get("問いの番号")}
    # 仮・手拾いに付いた問いは開いた件数にも表示し、上限の比較では同じ案件内の問題を一度だけ数える。
    unresolved = [row for row in issues if row["状態"] in ("仮", "手拾い")]
    same_issue = {row["問いの番号"] for row in unresolved if row.get("問いの番号") in open_ids}
    manual_ids = {row["番号"] for row in manual}
    manual_already_counted = {number for row in unresolved if row["状態"] == "手拾い"
                              for number in (row["番号"], *row["頼った値"])} & manual_ids
    standalone_manual = manual_ids - manual_already_counted
    same_issue.update(row["問いの番号"] for row in manual
                      if row["番号"] in standalone_manual and row.get("問いの番号") in open_ids)
    count_open = len(unresolved) + len(open_ids - same_issue) + len(standalone_manual)
    if open_ids:
        pending["人への問いが開いている"] = len(open_ids)
    if count_open > max_open:
        pending["仮・人に聞く・手拾いの件数が上限超過"] = count_open
    value = {**gates.outcome(upstream, pending), "黙って落ちる物": accounted, "漏れの件数": missing,
             "決まった割合": decided, "決まった割合の下限": min_ratio, "手ごとの数": measures,
             "部材の突き合わせ": member_measure,
             "仮": states["仮"], "不明": states["不明"], "手拾い": states["手拾い"] + len(standalone_manual),
             "人に聞く": len(open_ids), "開いた件数": count_open, "開いた件数の上限": max_open,
             "審査の結果": review["summary"]["番号"] if review else None}
    management = gates.management_question("Q-S8-gate", "S8", "突き合わせ", value)
    value["管理の問い"] = management
    state = {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[value["門"]]
    sources = [*rows, *member_rows, *proofs, *(row for inventory in inventories.values() for row in inventory)]
    return record("S8-gate", "8-門", "突き合わせの出口の門", value, state,
                  value["門"], sources, rules=("D55", "D71"),
                  question=management["番号"] if management else None,
                  extra_refs=sorted(open_ids | record_questions))
