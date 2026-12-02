"""S10 の出口の数の測定と、審査役へ渡す数字の形。"""

from collections import Counter
from hashlib import sha256
from json import dumps
from math import isfinite

from . import ai_roles, gates, s0_intake
from .s10_questions import _indexed


def exit_gate(target, records, questions, *, upstream_evidence=(),
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN):
    """10-門。対象の値、束ねた開いた問い、確かめ済みの上流のずれを数える。"""
    if (type(min_ratio) not in (int, float) or not isfinite(min_ratio) or not 0 <= min_ratio <= 1
            or type(max_open) is not int or max_open < 0):
        raise ValueError("門の設定には 0 から 1 の割合と 0 以上の件数を指定する")

    rows = list(_indexed(records).values())
    ordered = list(_indexed(questions).values())
    proof = [row for row in _indexed(upstream_evidence).values()
             if row["状態"] == "確定" and row["確かめ"] == "通った" and row["頼った値"]
             and isinstance(row["値"], dict) and row["値"].get("上流がずれる") is True]
    states = Counter(row["状態"] for row in rows)
    resolved = states["確定"]
    total = len(rows)
    ratio = resolved / total if total else None
    pending_values = {row["番号"] for row in rows if row["状態"] in ("仮", "手拾い")}
    pending_questions = {row["問いの番号"] for row in rows if row["番号"] in pending_values}
    additional_questions = sum(
        pending_questions.isdisjoint(item["値"]["元の問いの番号"])
        and pending_values.isdisjoint(item["値"]["対象の記録"])
        for item in ordered
    )
    open_count = len(pending_values) + additional_questions
    low_ratio = ratio is not None and ratio < min_ratio
    too_many_open = open_count > max_open
    shortfall = Counter(row["理由"] for row in rows if row["状態"] != "確定") if low_ratio or too_many_open else Counter()
    if low_ratio:
        shortfall["確定した割合が下限未満"] = total - resolved
    if too_many_open:
        shortfall["仮・問い・手拾いの件数が上限超過"] = open_count
    if not total and ordered:
        shortfall["開いた問いが決める値の件数を測れない"] = len(ordered)

    outcome = gates.outcome(Counter(row["理由"] for row in proof), shortfall)
    cause_ids = sorted(row["番号"] for row in proof)
    management = gates.management_question("Q-S10-gate", "S10", target, outcome)
    if management:
        management.update({"手": "10-門", "頼った値": cause_ids})
    value = {
        **outcome,
        "確定した件数": {"件数": resolved, "対象件数": total, "比較": f"{resolved}/{total}", "割合": ratio},
        "仮の件数が決めた件数以下": {
            "件数": states["仮"], "上限": max_open, "比較": f"{states['仮']}/{max_open}",
            "満たした": states["仮"] <= max_open,
        },
        "仮": states["仮"], "不明": states["不明"], "手拾い": states["手拾い"],
        "人に聞く": len(ordered), "開いた件数": open_count, "割合の下限": min_ratio,
        "開いた件数の上限": max_open, "原因の記録": cause_ids, "管理の問い": management,
    }
    state = {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[outcome["門"]]
    row = s0_intake.make_record(
        "S10-gate", target, value, state, "集計", ("D6", "D16", "D20", "D38", "D55", "D71"),
        outcome["門"], page="集計", depends=sorted({item["番号"] for item in [*rows, *ordered, *proof]}),
        question=management["番号"] if management else None, check="通った" if state == "確定" else "未",
    )
    return {**row, "段": "S10", "手": "10-門"}


def review_request(measurement, table, checks=()):
    """数表と検算を既存の Q12 の受け口に渡せる依頼にする。"""
    table, checks = list(table), list(checks)
    counts = {key: value for key, value in measurement["値"].items() if key != "管理の問い"}
    refs = {measurement["番号"], *measurement["頼った値"]}
    refs.update(row["番号"] for row in [*table, *checks])
    spec = ai_roles.spec("Q12")
    prompt_parts = dumps((spec, ai_roles.system_prompt("審査役")), ensure_ascii=False, sort_keys=True)
    return {"型": "Q12", "役": "審査役", "番号": "Q12-S10", "段": "S10", "段の名前": "人への質問",
            "問い": spec["prompt"], "指示文の版": sha256(prompt_parts.encode("utf-8")).hexdigest(),
            "表": table, "検算": checks,
            "門の数": counts, "頼った値": sorted(refs)}
