"""審査用の数表と、指摘を元の記録で確かめる道。"""

from collections import Counter
from decimal import Decimal, InvalidOperation

from . import gates
from .s9_checks import _number, human_question, make_check

COMPARISONS = {
    "寸法の和": ("読んだ長さの和_mm", "通り芯間_mm", "許す差_mm", "通り芯間"),
    "部材の長さの和": ("読んだ長さの和_mm", "通り芯間_mm", "許す差_mm", "通り芯間"),
    "面積の和": ("読めた区画の面積の和_mm2", "外形の面積_mm2", "許す差_mm2", "建物の外形"),
    "小口の件数": ("小口の件数", "帳票の件数", None, "帳票の小口"),
}
LOCAL_DIFFERENCES = {"重なり", "すき間", "外形の外"}


def _decimal(text):
    try:
        result = Decimal(text)
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def comparison(row):
    value = row["値"]
    if not isinstance(value, dict):
        return None
    kind = value.get("検査")
    if kind in COMPARISONS:
        observed, expected, tolerance, partner = COMPARISONS[kind]
        a, b, limit = value.get(observed), value.get(expected), value.get(tolerance) if tolerance else 0
    elif kind in LOCAL_DIFFERENCES:
        a, b, limit, partner = value.get("差_mm2"), 0, 0, kind
    else:
        return None
    if not all(_number(v) for v in (a, b, limit)) or limit < 0:
        return None
    return {"行": row["番号"], "何": kind, "数字": str(a), "合わない相手": partner,
            "計算値": a, "照合値": b, "許容差": limit, "理由": row["理由"]}


def verify(point, records, book, prior_facts):
    number = point["行"]
    row = records.get(number)
    value = comparison(row) if row else None
    known = book.get(number)
    sources = [book[n] for n in row["頼った値"] if n in book] if row else []
    if value:
        labels = {value["何"], value["合わない相手"], *row.get("照合先の記録", ())}
    elif known:
        matches = [fact for fact in prior_facts.get(number, ()) if point["合わない相手"] in (
            fact.get("何"), fact.get("合わない相手")
        ) and _decimal(point["数字"]) == _decimal(fact.get("数字"))]
        if len(matches) != 1:
            return None
        value = matches[0]
        # 前の段で保持した数表を、元の行と独立な比較行の値に照らしてから使う。
        sources = [book[n] for n in value.get("頼った値", ()) if n in book and n != number]
        if _decimal(str(value.get("計算値"))) not in _record_numbers(known) or not any(
            _decimal(str(value.get("照合値"))) in _record_numbers(source) for source in sources
        ):
            return None
        sources = [known, *sources]
        labels = {value.get("合わない相手"), value.get("何")}
    else:
        return None

    a, b, tolerance = value.get("計算値"), value.get("照合値"), value.get("許容差", 0)
    if (point["合わない相手"] not in labels or _decimal(point["数字"]) != _decimal(str(a))
            or not all(_number(v) for v in (a, b, tolerance)) or tolerance < 0 or not sources):
        return None
    mismatch = abs(a - b) > tolerance
    if row:
        # 仮の長さ・形や欠けた根拠との違いは、確定値の誤りと判定できない。
        needed = {n for n in row["頼った値"] if n != number}
        confirmed = needed == {r["番号"] for r in sources} and all(r["状態"] == "確定" for r in sources)
    else:
        confirmed = all(r["状態"] == "確定" for r in sources)
    return {"記録": number, "結果": "食い違う" if mismatch else "合う",
            "上流がずれる": mismatch and confirmed, "頼った値": [r["番号"] for r in sources],
            "計算値": a, "照合値": b, "許容差": tolerance}


def _record_numbers(row):
    def visit(value):
        if _number(value):
            yield Decimal(str(value))
        elif isinstance(value, dict):
            for item in value.values():
                yield from visit(item)

    return set(visit(row["値"]))


def _positive_causes(value):
    items = value.items() if isinstance(value, dict) else value or ()
    return {name: count for name, count in items if isinstance(name, str) and type(count) is int and count > 0}


def previous_stops(previous, book):
    """前の門が止まった理由を門の記録と、その記録が指す元の行で確認する。"""
    proofs, questions, pending = [], [], Counter()
    for stage, previous_result in previous.items():
        gate = previous_result.get("門の数") or {}
        if gate.get("門") != gates.STOP:
            continue
        saved = book.get(f"{stage}-gate")
        value = (saved or {}).get("値") or {}
        causes = _positive_causes(gate.get("上流がずれる原因"))
        refs = [n for n in (value.get("原因の記録") or (saved or {}).get("頼った値", ()))
                if n != f"{stage}-gate" and n in book]
        verified = (causes and refs and value.get("門") == gates.STOP
                    and _positive_causes(value.get("上流がずれる原因")) == causes)
        if verified:
            proofs.append(make_check(f"S9-{stage}-upstream", "9-門", "前の段の門",
                                     {"上流がずれる": True, "原因": causes}, "確定",
                                     f"{stage} の門に上流の修正が残っている", [saved],
                                     refs=refs, check="通った"))
        else:
            reason = f"{stage} の門が止まった理由を元の記録で確かめられない"
            pending[reason] += 1
            enquiry = make_check(f"S9-{stage}-unconfirmed-gate", "9-門", "前の段の門", {},
                                 "不明", reason, [saved] if saved else ())
            questions.append(human_question(enquiry, "I6", "前の段の門が止まった箇所を確かめてください"))
    return proofs, questions, pending
