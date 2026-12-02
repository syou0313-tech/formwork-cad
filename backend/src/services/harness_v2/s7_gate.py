"""7-5 と 7-門。確かめの数と審査の受け取りを計算する。"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from copy import deepcopy

from . import gates, s0_intake
from .question_payload import Question, answer_schema, normalize_list_answer, shape_problem
from .s7_floors import RISER_AREA, SIDE_CHECK, SIDE_HEIGHTS
from .s7_heights import (
    BOTTOM, TOP, answer_attempt, confirmation, difference, fields, finite, group_questions, make_record, positive,
)

DEPTH = "せい＝リストのせい"
EDGE = "梁の側面と段差の立ち上がりの二重拾いなし"


def _unique(records):
    return {row["番号"]: row for row in records}


def _depth(row):
    v = fields(row)
    top, bottom, actual, listed = (v.get(key) for key in (TOP, BOTTOM, "せい_mm", "リストのせい_mm"))
    if finite(top) and finite(bottom):
        length = difference(top, bottom)
        if finite(actual) and length != actual:
            return length, actual, "天端と下端の差が記録のせいと違う"
        actual = length
    return actual, listed, DEPTH


def _depth_passes(row):
    actual, listed, name = _depth(row)
    v = fields(row)
    return (name == DEPTH and positive(actual) and positive(listed) and actual == listed and
            finite(v.get(TOP)) and finite(v.get(BOTTOM)))


def _sides(value):
    result = value.get(SIDE_HEIGHTS)
    return result if isinstance(result, (tuple, list)) else ()


def _double_pick(row):
    v = fields(row)
    return any(finite(side) for side in _sides(v)) and positive(v.get(RISER_AREA))


def _edge_passes(row):
    v = fields(row)
    treatment = v.get("扱い")
    sides = _sides(v)
    area = v.get(RISER_AREA)
    if treatment == "梁の側面":
        if v.get("片側だけに床がある"):
            return (len(sides) == 2 and sum(finite(side) and side >= 0 for side in sides) == 1
                    and None in sides and area is None)
        return (len(sides) == 2 and all(finite(side) and side >= 0 for side in sides)
                and area is None and v.get(SIDE_CHECK) is not False)
    if treatment == "床の小口":
        return not sides and positive(area)
    return treatment in ("段差なし", "勾配", "床の外縁") and not sides and area is None


def exit_gate(heights, edges, *, expected=None, records=(), questions=(), reviews=(), upstream=(),
              unmeasured_zones=(), pending_divisions=(), min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN):
    """対象の一覧には未確定の出力も入れる。expected があれば元の台帳と件数を照らす。"""
    if not finite(min_ratio) or not 0 <= min_ratio <= 1 or type(max_open) is not int or max_open < 0:
        raise ValueError("門の割合は 0〜1、件数は 0 以上の整数です")
    heights, edges, reviews, upstream = (_unique(rows) for rows in (heights, edges, reviews, upstream))
    quantities = {**_unique(records), **heights, **edges}
    rows = {**_unique(records), **heights, **edges, **reviews}
    bad, short = Counter(), Counter()
    causes, measured, source_refs = [], {}, []
    for name, inventory, check, suffix in (
        (DEPTH, heights, _depth_passes, "-S7-ends"), (EDGE, edges, _edge_passes, "-S7-step"),
    ):
        expected_rows = _unique((expected or {}).get(name, ()))
        source_refs.extend(expected_rows)
        missing = [number for number in expected_rows if f"{number}{suffix}" not in inventory]
        if missing:
            bad[f"{name}の出力記録がない"] += len(missing)
            causes.extend(missing)
        count = 0
        for number, row in inventory.items():
            state, valid = row["状態"], check(row)
            if state == "確定" and valid:
                count += 1
            if (state == "確定" and not valid) or (name == EDGE and _double_pick(row)):
                bad[f"{name}の確定値か渡す形が合わない"] += 1
                causes.append(number)
        total = len(inventory) + len(missing)
        measured[name] = [count, total]
        if total and count / total < min_ratio:
            short[f"{name}の確認待ち"] += total - count
    for number, row in upstream.items():
        bad[row["理由"]] += 1
        causes.append(number)
    for number, review in reviews.items():
        for finding in fields(review).get("指摘", ()):
            if finding["確かめ"] == "通った" and finding["止める"]:
                cause = finding["検算"]["行"]
                if cause not in causes:
                    bad[f"審査で確かめた不一致（{finding['検算']['何']}）"] += 1
                    causes.append(cause)
    for number, row in rows.items():
        if row["状態"] == "手拾い" and not all(
            (row.get("手拾いの証明") or {}).get(key) for key in s0_intake.HAND_PICK_PROOF
        ):
            bad["手拾いの証明に不足がある"] += 1
            causes.append(number)
    open_questions = {q["番号"] for q in questions if q["状態"] in ("開いている", "直す待ち")}
    open_questions.update(q for row in reviews.values() for q in fields(row).get("開いた問い", ()))
    states = Counter(row["状態"] for row in rows.values())
    unresolved = states["仮"] + states["不明"] + states["手拾い"] + len(open_questions)
    if unresolved > max_open:
        short["仮・不明・確認待ち・手拾い"] = unresolved
    valid = {number for number, row in quantities.items()
             if row["状態"] == "確定" and (number not in heights or _depth_passes(row))
             and (number not in edges or _edge_passes(row))}
    success, total = len(valid), len(quantities)
    if total and success / total < min_ratio:
        short["部材と辺の高さが確認待ち"] = total - success
    if not total:
        short["出口の条件の測定対象なし"] = 1
    unmeasured_zones = list(dict.fromkeys(unmeasured_zones))
    if unmeasured_zones:
        short["床区画の共有辺を数えられない"] = len(unmeasured_zones)
    if pending_divisions:
        short["前の段が確認待ちの区分"] = len(pending_divisions)
    value = {**gates.outcome(bad, short), **measured, "決まった割合": success / total if total else 0,
             "決まった": success, "全部": total,
             "仮": states["仮"], "不明": states["不明"], "手拾い": states["手拾い"],
             "開いた問い": len(open_questions), "原因の記録": list(dict.fromkeys(causes)),
             "審査の記録": list(reviews), "共有辺を数えられない区画": unmeasured_zones,
             "確認待ちの区分": list(pending_divisions)}
    management = gates.management_question("Q-S7-gate", "S7", "高さ", value)
    if management:
        management["手"] = "7-門"
    value["管理の問い"] = management
    state = {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[value["門"]]
    return make_record("S7-gate", "7-門", "高さの出口の門", value, state, "検算",
                       ("D55", "D38", "D6", "D20", "D71"), "高さと辺を1件ずつ数えた",
                       refs=[*rows, *source_refs, *upstream, *causes, *unmeasured_zones], question=management["番号"] if management else None,
                       check="通らない" if management else None)


def _numeric_fields(value):
    return {name: number for name, number in value.items() if finite(number)}


def review_comparisons(row):
    v, number = fields(row), row["番号"]
    facts = []

    def compare(label, actual, expected, *, exceeds=False):
        if not (finite(actual) and finite(expected)):
            return
        facts.append({"行": number, "数字": str(actual), "何": label, "計算値": actual, "照合値": expected,
                      "合った": actual <= expected if exceeds else actual == expected,
                      "止める": row["状態"] == "確定", "頼った値": [number, *row.get("頼った値", ())]})

    top, bottom = v.get(TOP), v.get(BOTTOM)
    measured = difference(top, bottom) if finite(top) and finite(bottom) else None
    compare("天端と下端の差が記録のせいと違う", measured, v.get("せい_mm"))
    compare(DEPTH, measured if measured is not None else v.get("せい_mm"), v.get("リストのせい_mm"))
    compare("柱の面の間の長さ_mm", v.get("長さ_mm"), v.get("内法の長さ_mm"), exceeds=True)
    compare("外形から柱・梁を除いた面積_mm2", v.get("区画の面積_mm2"),
            v.get("外形から柱・梁を除いた面積_mm2"), exceeds=True)
    supports = v.get("両端の接続")
    if isinstance(supports, (list, tuple)) and len(supports) == 2:
        compare("梁の支えの数", sum(bool(end) for end in supports), len(supports))
    double_pick = _double_pick(row)
    if double_pick or row["対象"] == "床の辺の高さ":
        compare(EDGE, 2 if double_pick else 1, 1, exceeds=True)
        facts[-1]["止める"] = row["状態"] == "確定" or double_pick
    return facts


def _review_facts(row):
    return [fact for fact in review_comparisons(row) if not fact["合った"]]


def review_request(completed: Mapping, *, gate=None, number="Q12-S7-review"):
    """区分単位の完成済み記録を累積して、画像の無い審査票にする。"""
    rows = {}
    for division, records in completed.items():
        for record in records:
            rows.setdefault(record["番号"], (division, record))
    table, facts, sources = [], [], {}
    for number_of_row, (division, row) in rows.items():
        v = fields(row)
        loc = row.get("根拠の位置") or {}
        facts.extend(_review_facts(row))
        nums = _numeric_fields(v)
        support = v.get("両端の接続")
        if isinstance(support, (list, tuple)):
            nums["梁の支えの数"] = sum(bool(end) for end in support)
        for i, side in enumerate(_sides(v), 1):
            if finite(side):
                nums[f"梁の側面{i}の高さ_mm"] = side
        table.append({"行": number_of_row, "区分": division, "状態": row["状態"], "値": nums})
        sources[number_of_row] = {"区分": division, "根拠の位置": loc, "棟": v.get("棟"),
                                  "頼った値": row.get("頼った値", ())}
    measured = fields(gate)
    shown = {"段の名前": "高さ", "表": table, "検算": [
        {key: fact[key] for key in ("行", "数字", "何", "計算値", "照合値")} for fact in facts
    ]}
    if gate is not None:
        shown["門の数"] = {name: measured[name] for name in (DEPTH, EDGE, "決まった割合", "仮", "不明", "手拾い", "開いた問い")}
    refs = [*rows, *(gate["頼った値"] if gate is not None else ())]
    return Question("Q12", number, "区分の終わりの審査", "建物", shown=shown,
                    checks={"review_facts": facts, "sources": sources},
                    depends=tuple(dict.fromkeys(refs)),
                    stage="S7", step="7-門" if gate is not None else "7-5")


def accept_review(request, answer, *, final=False, attempts=(), human_answers=None):
    """形の問い直しは一度。数字で確かめられない指摘を人に回す。"""
    raw = answer
    answer = normalize_list_answer("Q12", answer)
    problem = shape_problem(request, answer, answer_schema("Q12"))
    trace = [*attempts, answer_attempt(request, raw, problem)]
    if problem and not final and not any(item["番号"] == request.number for item in attempts):
        return {"次": request, "記録": None, "questions": [], "試行": trace}
    findings, questions = [], []
    if problem:
        questions.append(gates.review_failure_question(request.number, "S7", request.step, request.target, problem))
    for item in answer["ありえない"] if not problem else ():
        finding = {"指摘": deepcopy(item), "止める": False, "検算": None}
        match = next((fact for fact in request.checks["review_facts"]
                      if (fact["行"], fact["数字"], fact["何"]) ==
                         (item["行"], item["数字"], item["合わない相手"])), None)
        if match:
            finding.update({"確かめ": "通った", "検算": match, "止める": match["止める"]})
        elif item["行"] in request.checks["sources"] or any(char.isdecimal() for char in item["数字"]):
            origin = request.checks["sources"].get(item["行"], {})
            location = origin.get("根拠の位置") or {}
            anchor = {"番号": item["行"], "値": {"棟": origin.get("棟")}, "根拠の位置": location}
            reason = f"{item['合わない相手']}について、指摘を元の数字と照らせない"
            question = confirmation(anchor, request.step, reason, refs=origin.get("頼った値", ()),
                                    division=origin.get("区分"))
            question["指摘"] = [deepcopy(item)]
            if location:
                question["行ごとの根拠の位置"] = {item["行"]: deepcopy(location)}
            questions.append(question)
            finding.update({"確かめ": "未", "問いの番号": question["番号"]})
        else:
            finding["確かめ"] = "根拠なし"
        findings.append(finding)
    questions = group_questions(questions)
    for q in questions:
        gates.take_review_answer(q, human_answers or {})
    open_questions = [q["番号"] for q in questions if q["状態"] in ("開いている", "直す待ち")]
    state = "不明" if problem else "仮" if open_questions else "確定"
    trace[-1].update({"検算": [f["確かめ"] for f in findings], "採った": not problem})
    row = make_record(f"{request.number}-record", request.step, request.target,
                      {"指摘": findings, "開いた問い": open_questions}, state, "AI:Q12",
                      ("D6", "D38", "D54"), problem or "審査の指摘を元の数字と照らした",
                      refs=request.depends, question=open_questions[0] if open_questions else request.number)
    row.update({"AI の答え": trace[-1]["答え"], "AI の試行": trace,
                "AI の問い": {"番号": request.number, "型": "Q12",
                             "状態": "人の確認待ち" if open_questions else "閉じた"}})
    return {"次": None, "記録": row, "questions": questions, "試行": trace}
