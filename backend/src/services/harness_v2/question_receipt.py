"""D54 の独立照合、仮の値・辞書候補・人の問いへの受け渡し。"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from . import q8_view, s0_intake, s1_page_roles, s2_grid, s2_levels, s2_zones
from .question_payload import Question

STEPS = {
    "Q2": ("S1", "1-6", "I3", ("D24", "D41")),
    "Q3": ("S2", "2-3", "I4", ("D4",)),
    "Q4": ("S2", "2-6", "I3", ("D7", "D41")),
    "Q5": ("S3", "3-5", "I1", ("D8",)),
    "Q6": ("S3", "3-6", "I3", ("D41",)),
    "Q7": ("S4", "4-3", "I3", ("D11",)),
    "Q8": ("S5", "5-2", "I3", ("D15",)),
    "Q9": ("S6", "6-3", "I2", ("D13",)),
    "Q10": ("S7", "7-2", "I1", ("D30", "D41")),
    "Q11": ("S9", "9-3", "I3", ("D9", "D19")),
    "Q12": ("S1", "1-7", "I6", ("D32", "D38")),
    "Q13": ("S2", "2-11b", "I3", ("D41",)),
    "Q14": ("S6", "6-8b", "I3", ("D48",)),
    "Q15": ("S2", "2-11", "I3", ("D33", "D41")),
    "Q16": ("S1", "1-4", "I3", ("D26", "D41")),
}


@dataclass
class Receipt:
    value: Any = None
    state: str = "確定"
    problem: str | None = None
    ask: bool = False
    candidates: list[dict] = field(default_factory=list)
    options: list[Any] = field(default_factory=list)
    onward: list[str] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    comparison: str = "通った"


def _finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def _close(value, target, tolerance):
    return _finite(value) and _finite(target) and abs(value - target) <= tolerance


def _size_matches(size, reference, tolerance):
    return (
        isinstance(size, (tuple, list))
        and isinstance(reference, (tuple, list))
        and len(size) == len(reference) == 2
        and all(_close(a, b, tolerance) for a, b in zip(size, reference))
    )


def _candidate(phrase, value, kind):
    return {"言い回し": phrase, "意味": value, "種類": kind, "状態": "候補"}


def _provisional(value, *candidates, ask=True):
    return Receipt(value, "仮", ask=ask, candidates=list(candidates))


def _fail(reason, *options):
    return Receipt(
        state="不明", problem=reason, ask=True, options=list(options), comparison="通らない"
    )


def _q2(q, answer, _):
    role = answer["役目"]
    neighbours = s1_page_roles.number_neighbors(
        q.checks.get("page_row", {}), q.checks.get("neighbours", []), role
    )
    known = q.checks.get("same_title_roles", ())
    if neighbours["矛盾"] or any(previous != role for previous in known):
        return _fail("図番の並びか同じ図名の役目と食い違う", role)
    phrase = answer["図名の文字"]
    candidates = [_candidate(phrase, role, "図名")] if phrase else []
    return _provisional(role, *candidates)


def _q3(q, answer, _):
    name = answer["名前"]
    if s2_grid.fits_between(q.shown.get("左"), name, q.shown.get("右")):
        return Receipt(name)
    return _fail("両隣の通り芯の並びに合わない")


def _q4(q, answer, _):
    rows = [] if answer["境"] == "書かれていない" else answer["境"]
    problem = s2_zones.check_q4({"境": rows}, q.shown.get("通り芯", []))
    if problem:
        return _fail(problem)
    phrase = q.shown.get("原文")
    candidate = [_candidate(phrase, rows, "工区")] if phrase and rows else []
    choice = rows or "工区は 1 つ（全体）"
    return _provisional(choice, *candidate)


def _q5(q, answer, tolerance):
    dims = {key: answer[key] for key in ("幅", "せい")}
    if not answer["見えた文字"].strip() or not answer["根拠"].strip():
        return _fail("寸法を書き写した文字か根拠が無い")
    plan = q.checks.get("plan_mm", {})
    if (
        all(dims.values())
        and plan
        and all(_close(dims.get(key), value, tolerance) for key, value in plan.items())
    ):
        return Receipt(dims)
    receipt = _fail("升目の寸法と伏図の線間隔を照合できない", dims)
    receipt.value = dims
    return receipt


def _q6(q, answer, _):
    rows = answer["既定"]
    if not rows:
        return Receipt([])
    if any(
        (row["符号"] and row["符号"] not in q.checks.get("symbols", ()))
        or not (row["符号"] or row["断面"])
        for row in rows
    ):
        return _fail("既定の断面またはリストに実在する符号を確認できない", *rows)
    return _provisional(rows, *[_candidate(row["原文"], row, "既定の部材") for row in rows])


def _q7(q, answer, tolerance):
    selection = answer["答え"]
    if _close(
        q.checks.get("widths_mm", {}).get(selection), q.checks.get("list_width_mm"), tolerance
    ):
        return Receipt(selection)
    return _fail("選んだ線の対をリストの幅と照合できない")


def _q8(q, answer, tolerance):
    kind = answer["種類"]
    if kind == q8_view.NOT_SUPPORT:
        return Receipt(kind)
    if q.checks.get("beam_ends_supported") is True and _size_matches(
        q.checks.get("box_mm"), q.checks.get("list_sizes_mm", {}).get(kind), tolerance
    ):
        return Receipt(kind)
    return _fail("梁の両端の支えとリストの寸法を確認できない")


def _q9(q, answer, tolerance):
    end = answer["端"]
    if _close(q.checks.get("lengths_mm", {}).get(end), q.checks.get("dimension_mm"), tolerance):
        return Receipt(end)
    return _fail("候補の端から測った長さと寸法の文字が合わない")


def _q10(q, answer, _):
    levels = q.checks.get("levels_mm", {})
    top, bottom, depth = (answer[key] for key in ("天端", "下端", "せい"))
    if top is not None or bottom is not None:
        a, b = levels.get(top), levels.get(bottom)
        if not (_finite(a) and _finite(b)) or (depth is not None and a - b != depth):
            return _fail("天端と下端を共通の基準に直せないか、せいと食い違う")
        depth = a - b
    expected = q.checks.get("list_depth_mm")
    if not _finite(expected) or expected <= 0 or depth != expected:
        return _fail("天端と下端の差またはせいがリストと合わない")
    value = {"天端": top, "下端": bottom, "せい": depth}
    candidates = [
        _candidate(key, q.checks["height_aliases"][key], "高さの記号")
        for key in (top, bottom)
        if key in q.checks.get("height_aliases", {})
    ]
    return Receipt(value, candidates=candidates)


def _same_review_number(first, second):
    """数字の桁区切りと小数末尾の 0 は同じ数として扱う。"""
    if first == second:
        return True

    def number(value):
        text = s1_page_roles.norm(str(value))
        if re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", text):
            return Decimal(text.replace(",", ""))
        return None

    a, b = number(first), number(second)
    return a is not None and a == b


def review_findings(stage, answer, facts):
    check = s1_page_roles.check_review_point if stage == "S1" else s0_intake.check_review_point
    named = [row for row in facts if row.get("何")]
    findings = []
    for item in answer["ありえない"]:
        if not any(char.isdecimal() for char in item["数字"]):
            continue
        comparison, fact = check(item, named)
        # 後段は、同じ行の二つの数値を独立に得て比較する。
        match = next(
            (
                row
                for row in facts
                if row.get("行") == item["行"]
                and (row.get("何") or row.get("合わない相手")) == item["合わない相手"]
                and _same_review_number(row.get("数字"), item["数字"])
                and _finite(row.get("計算値"))
                and _finite(row.get("照合値"))
                and _finite(row.get("許容差", 0))
                and row.get("許容差", 0) >= 0
            ),
            None,
        )
        if match is not None:
            comparison = (
                "通らない"
                if _close(match["計算値"], match["照合値"], match.get("許容差", 0))
                else "通った"
            )
            fact = match
        elif stage in ("S4", "S5"):
            fact = next((row for row in facts if row.get("確かめ済み") and
                         all(row.get(key) == item[key] for key in ("行", "数字", "合わない相手"))), None)
            if fact is not None:
                comparison = "通った"
        findings.append({"指摘": item, "確かめ": comparison, "検算": fact})
    return findings


def _q12(q, answer, _):
    findings = review_findings(q.stage, answer, q.checks.get("review_facts", []))
    if any(finding["確かめ"] == "未" for finding in findings):
        return Receipt(findings, state="仮", comparison="未", findings=findings)
    return Receipt(findings, findings=findings)


def _q13(q, answer, _):
    rows = answer["決まり"]
    units = q.checks.get("units", {})
    ranges = q.checks.get("ranges", ())
    for row in rows:
        value = row["中身"]
        if row["種類"] == "不明":
            return _fail("決まりの読み方が一つに定まらない", *row["読み方の候補"])
        if row["種類"] != "関係しない" and (
            value["単位"] not in units.get(value["値"], ())
            or (row["範囲"] and row["範囲"] not in ranges)
        ):
            return _fail("単位・数字・範囲を図面の別の値と照合できない", *row["読み方の候補"])
    return _provisional(rows, *[_candidate(row["原文"], row, "決まり") for row in rows])


def _q14(q, answer, _):
    count, scheduled = q.checks.get("plan_count"), q.checks.get("schedule_count")
    if (
        type(count) is not int
        or count <= 0
        or type(scheduled) is not int
        or count != scheduled
        or any(not q.literal.get(key) for key in ("幅", "高さ", "記号の頭の字"))
    ):
        return _fail(
            "建具表の幅・高さ・記号または平面図の個数を照合できない", *answer["読み方の候補"]
        )
    kind = answer["種類"]
    value = {
        "種類": kind,
        "寸法": {"幅": answer["幅"], "高さ": answer["高さ"], "状態": "確定"},
        "床まで届く": answer["床まで届く"],
        "個数": scheduled,
    }
    return _provisional(value, _candidate(answer["記号の頭の字"], kind, "建具"))


def _q15(q, answer, _):
    kind = q.checks.get("line_kind")
    if not kind or "symbols" not in q.checks:
        return _fail("線の種類または符号を照らすリストが無い")
    pair = q.checks.get("line_pair", True if q.checks.get("dashed_pair") else None)
    if pair is not None and answer["2本線"] != pair:
        return _fail("答えた線の本数が図の線と合わない")
    symbol = answer["近くの符号"]
    if (
        symbol is not None
        and "nearby_symbols" in q.checks
        and symbol not in q.checks["nearby_symbols"]
    ):
        return _fail("答えた符号が切り出しに無い")
    in_list = None if symbol is None else symbol in q.checks["symbols"]
    value = {**answer, "符号がリストにある": in_list}
    result = _provisional(value, _candidate(kind, answer["意味"], "線の意味"))
    hidden = answer["意味"] == "下に隠れた部材（下がり梁・地中梁など）"
    if answer["2本線"] and (hidden or "破線" in kind):
        result.onward.append("8-2")
    return result


def _q16(q, answer, _):
    floor = answer["階"]
    confirmed = q.checks.get("confirmed_floor")
    named_floor = floor == "基礎" or (
        floor.endswith("階") and s2_levels.floor_identifier(floor) is not None
    )
    if not named_floor or not answer["根拠"].strip() or (confirmed and floor != confirmed):
        return _fail("階の形・根拠または確認済みの階と合わない")
    if confirmed:
        return Receipt(confirmed)
    return _provisional(floor, _candidate(answer["言い回し"], floor, "階"))


RECEIVE = {
    "Q2": _q2,
    "Q3": _q3,
    "Q4": _q4,
    "Q5": _q5,
    "Q6": _q6,
    "Q7": _q7,
    "Q8": _q8,
    "Q9": _q9,
    "Q10": _q10,
    "Q12": _q12,
    "Q13": _q13,
    "Q14": _q14,
    "Q15": _q15,
    "Q16": _q16,
}


def fallback(q: Question, result: Receipt, answer, tolerance):
    """確かめと読み直しを終えてから、型ごとに決まった仮の道へ送る。"""
    qid, checks = q.base, q.checks
    value = None
    if qid == "Q3":
        result.options.extend(
            s2_grid.neighbour_candidates(
                q.shown.get("左"), q.shown.get("右"), checks.get("direction")
            )
        )
    elif qid == "Q4":
        result.options.append("工区は 1 つ（全体）")
    elif qid == "Q5":
        value = dict(result.value or {})
        for key, measured in checks.get("plan_mm", {}).items():
            if key in {"幅", "せい"} and not value.get(key) and _finite(measured) and measured > 0:
                value[key] = measured
    elif qid == "Q7":
        choices = [
            key
            for key, width in checks.get("widths_mm", {}).items()
            if _close(width, checks.get("list_width_mm"), tolerance)
        ]
        value = choices[0] if len(choices) == 1 else None
        result.options.extend(choices)
    elif qid == "Q8":
        box = checks.get("box_mm")
        sizes = checks.get("list_sizes_mm", {})
        if isinstance(box, (list, tuple)) and len(box) == 2 and all(_finite(x) for x in box):
            distances = sorted(
                (math.dist(box, size), kind)
                for kind, size in sizes.items()
                if isinstance(size, (list, tuple))
                and len(size) == 2
                and all(_finite(x) for x in size)
            )
            if distances:
                result.options.extend(
                    kind for distance, kind in distances if distance == distances[0][0]
                )
    elif (
        qid == "Q9"
        and _finite(checks.get("column_face_length_mm"))
        and checks["column_face_length_mm"] > 0
    ):
        value = {"柱の面で切った長さ_mm": checks["column_face_length_mm"]}
    elif (
        qid == "Q10"
        and _finite(checks.get("default_top_mm"))
        and _finite(checks.get("list_depth_mm"))
    ):
        top, depth = checks["default_top_mm"], checks["list_depth_mm"]
        if depth > 0:
            value = {"仮の天端_mm": top, "仮の下端_mm": top - depth, "せい": depth}
    elif qid == "Q13" and answer:
        result.options.extend(choice for row in answer["決まり"] for choice in row["読み方の候補"])
    elif qid == "Q14":
        if answer:
            result.options.extend(answer["読み方の候補"])
        if checks.get("schedule_row"):
            result.options.append(
                {"建具表の行": checks["schedule_row"], "扱い": "開口候補として保持"}
            )
    elif qid == "Q15" and checks.get("dashed_pair"):
        result.onward.append("8-2")
    elif qid == "Q16":
        result.options.extend(checks.get("floor_candidates", ()))
    if value:
        result.value, result.state = value, "仮"
    return result
