"""保存済みの部材・人の答えから、数量と帳票を組み立てる S11 の入口。"""

from __future__ import annotations

import asyncio
import json
import re
from collections import ChainMap, Counter, defaultdict, deque
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from itertools import chain
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.sax.saxutils import escape

from openpyxl import load_workbook
from pypdf import PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate

from . import gates, manual_quantity, s0_intake, s6_stage, s8_stage, s9_checks, s9_evidence, s9_review, s10_stage
from . import s11_calculation as calculation
from . import s11_reports as reports
from . import s11_review as review
from .pipeline_ai import review_material
from .pipeline_stream import read_rows, report_source
from .question_flow import Outcome

STATES = ("確定", "仮", "不明", "手拾い")
PENDING = ("開いている", "直す待ち", "人の確認待ち")
CALCULATION_RECORD_VERSION = 4
HEIGHT_FIELDS = {
    "高さ_mm": "柱の高さ_mm",
    "下端_階相対_mm": "下端の床からの高さ_mm",
}


def _value(row):
    value = row.get("値")
    return value if isinstance(value, dict) else {}


def _record(number, step, target, value, state, reason, *, refs=(), question=None):
    row = s0_intake.make_record(
        number,
        target,
        value,
        state,
        "検算",
        ["D16", "D71"],
        reason,
        page="建物",
        depends=list(dict.fromkeys(refs)),
        question=question,
        check="通った" if state == "確定" else "未",
    )
    return {**row, "段": "S11", "手": step}


def question_port(ai, *, previous_reviews=None):
    """Q12 の数表を、画像を付けずに既存の照会と試行台帳へ渡す。"""
    previous = {}
    for stage, earlier in (previous_reviews or {}).items():
        material = review_material(earlier, {}, stage)
        previous[stage] = {key: material[key] for key in ("表", "門の数", "検算")}

    async def ask(question):
        material = review_material(question.shown, previous, "S11")
        shown = {key: material[key] for key in ("表", "門の数", "検算", "前段の結果", "段の名前")}
        if question.reread_shown:
            alternate = review_material(question.reread_shown, {}, "S11")
            question = replace(question, reread_shown=alternate)
        question = replace(question, shown=shown)
        saved = ai.receipts.get(question.number)
        result = await asyncio.wrap_future(ai.submit(question, native=True))
        receipt = ai.receipts[question.number]
        # PipelineAI の再利用では、以前の試行を保持し、今回の呼び出し件数と区別する。
        result.record["今回の呼び出し"] = (
            0
            if receipt is saved
            else sum(not trial.get("呼ばなかった") for trial in receipt["試行"])
        )
        return result

    return ask


def _adopted(number, current, fallback):
    record = current.get(number, fallback)
    seen = {number}
    while (target := record.get("差し替え先")) in current and target not in seen:
        seen.add(target)
        record = current[target]
    return record


def _reconcile_height(record, height_rows, current):
    value = record["値"]
    refs = record["頼った値"]
    kind = value.get("種類")
    field = {
        "柱": "柱の高さ_mm", "基礎柱": "柱の高さ_mm", "独立基礎": "厚さ_mm",
        "梁": "せい_mm", "大梁": "せい_mm", "小梁": "せい_mm", "基礎梁": "せい_mm",
        "床": "厚さ_mm", "床板": "厚さ_mm", "スラブ": "厚さ_mm",
        "耐圧スラブ": "厚さ_mm", "べた基礎": "厚さ_mm",
    }.get(kind)
    if not field or not height_rows:
        return
    heights = {r["番号"]: r for raw in height_rows
               if raw["段"] == "S7"
               for r in [_adopted(raw["番号"], current, raw)] if not r.get("差し替え先")}
    # 人の答えを待つ支えの厚さは根拠の食い違いにせず、問いの番号だけ残す。
    waiting = [n for n, r in heights.items() if _value(r).get("厚さの問い") and r["状態"] == "不明"]
    if waiting:
        value["厚さの問い"] = _value(heights[waiting[0]])["厚さの問い"]
        heights = {n: r for n, r in heights.items() if n not in waiting}
        refs.extend(waiting)
    mapping = {**HEIGHT_FIELDS, "高さ_mm": field, "階識別子": "階識別子",
               "床の高さ_1階基準_mm": "床の高さ_1階基準_mm"}
    selected, disagreements, unverified = {}, {}, {}
    refs.extend(heights)
    for key, measured_key in mapping.items():
        measured = [r for r in heights.values() if _value(r).get(measured_key) is not None
                    or key in HEIGHT_FIELDS and r["状態"] == "不明"]
        amended = [r for r in measured if r["状態"] in ("仮", "確定") and
                   (r.get("差し替え") or r.get("出どころ") == "人")]
        if key != "階識別子" and len(amended) == 1:
            measured = amended
        pairs = [{"記録": r["番号"], "値": _value(r).get(measured_key), "状態": r["状態"]} for r in measured]
        if value.get(key) is not None and (len(amended) != 1 or key == "階識別子"):
            pairs.append({"記録": record["番号"], "値": value[key], "状態": record["状態"]})
        if not pairs:
            continue
        # 欠測や「不明」は比較値に含めない。同じ数値でも未確認の記録からは採用しない。
        valid = calculation._text if key == "階識別子" else calculation.finite
        readings = [p for p in pairs if valid(p["値"])]
        if len({p["値"] for p in readings}) > 1:
            disagreements[key] = readings
        if len(readings) != len(pairs) or any(p["状態"] not in ("確定", "仮") for p in pairs):
            unverified[key] = pairs
        if key in disagreements or key in unverified:
            continue
        value[key] = pairs[0]["値"]
        selected[key] = pairs[0]["記録"]
        if any(p["状態"] == "仮" for p in pairs) and record["状態"] == "確定":
            record.update(状態="仮", 確かめ="未")
    if selected:
        value["積算入力の根拠"] = selected
    reasons = []
    if disagreements:
        value["積算入力の食い違い"] = disagreements
        reasons.append("部材と高さの採用根拠が食い違う（" + "・".join(disagreements) + "）")
    if unverified:
        value["積算入力の未確認"] = unverified
        reasons.append("高さの根拠が未確認（" + "・".join(unverified) + "）")
    if reasons:
        record.update(状態="不明", 確かめ="未", 理由="。".join(reasons))


def _member_sources(support, shape, height, matching, current, missing):
    """前段の同じ部材を表す番号と、S10 の採用中の値を結ぶ。"""
    sources = []
    support = s6_stage.member_supports(support, shape, adopted=lambda n, row: _adopted(n, current, row))
    for result, keys, stage in (
        (support, s8_stage.MEMBER_KEYS, "S5"),
        (shape, s8_stage.MEMBER_KEYS, "S6"),
        (height, ("梁の高さ", "柱の高さ", "床の高さ"), "S7"),
    ):
        selected = {}
        details = defaultdict(list)
        for row in result.get("records", ()):
            if row.get("対象") in ("階段の形", "小物の形"):
                if kind := s8_stage.DETAIL_MEMBERS.get(row.get("手")):
                    details[kind].append(row)
        for key in keys:
            selected[key] = []
            for index, original in enumerate(result.get(key, details[key]), 1):
                number = original.get("番号")
                if not number:
                    missing[f"{stage} 部材の記録番号"] += 1
                    number = f"{stage}-S11-unlinked-{key}-{index}"
                    original = {
                        **original,
                        "番号": number,
                        "状態": "不明",
                        "確かめ": "未",
                        "理由": "部材の元の記録番号が無い",
                    }
                record = _adopted(number, current, original)
                if number != record["番号"]:
                    record = {**record, "頼った値": list(dict.fromkeys([*record.get("頼った値", ()), number]))}
                needed = []
                normalized = dict(record)
                if not record.get("段"):
                    needed.append("段")
                    normalized["段"] = stage
                if not record.get("対象"):
                    needed.append("対象")
                    normalized["対象"] = key
                if not isinstance(record.get("頼った値"), (list, tuple)):
                    needed.append("頼った値")
                    normalized["頼った値"] = []
                if needed:
                    missing.update(f"{stage} {field}" for field in needed)
                    normalized.update(
                        状態="不明", 確かめ="未", 理由="前の段の記録に足りない欄がある"
                    )
                selected[key].append(normalized)
        sources.append(selected)
    candidates, aliases, related = s8_stage._members(*sources)
    matched = {}
    for index, base in enumerate(matching.get("部材の突き合わせ", ()), 1):
        record = _adopted(base.get("番号"), current, base)
        match_number, match_state = record.get("番号"), record.get("状態")
        if not match_number:
            missing["S8 突き合わせの記録番号"] += 1
        if match_state not in STATES:
            missing["S8 突き合わせの状態"] += 1
        confirmed = bool(match_number) and match_state == "確定"
        number = _value(record).get("部材の番号")
        if not number:
            missing["S8 突き合わせの部材の番号"] += 1
            number = f"S8-S11-unlinked-{index}"
            candidates[number] = {
                **record,
                "番号": number,
                "段": "S8",
                "状態": "不明",
                "値": {},
                "理由": "突き合わせに部材の番号が無い",
            }
            continue
        if number in aliases:
            matched[aliases[number][0]] = (match_number, confirmed)
        elif number and number in current:
            candidates[number] = current[number]
            matched[number] = (match_number, confirmed)
        elif number:
            missing["S8 部材の番号が指す記録"] += 1
            candidates[number] = {
                **record,
                "番号": number,
                "状態": "不明",
                "値": {},
                "理由": "突き合わせが指す部材の記録が無い",
                "頼った値": [match_number] if match_number else [],
            }
    active = {}
    for root, source in candidates.items():
        shelf = source.get("仮置き")
        is_reference = isinstance(shelf, dict) and shelf.get("行き先") in (
            "関係しない",
            "参考として残した",
        )
        if source.get("差し替え先") or is_reference:
            continue
        record, filled = s0_intake.complete_record({**source, "値": dict(_value(source))})
        missing.update(f"{source.get('段') or 'S8'} {key}" for key in filled if key != "根拠の位置")
        value = record["値"]
        if not isinstance(source.get("頼った値"), (list, tuple)):
            missing[f"{source.get('段') or 'S8'} 頼った値"] += 1
            record.update(状態="不明", 確かめ="未")
        refs = list(source["頼った値"]) if isinstance(source.get("頼った値"), (list, tuple)) else []
        if value.get("種類") == "基礎の上の台" and value.get("積算の種類"):
            value["種類"] = value["積算の種類"]
        if not value.get("種類") and (kind := {"床の範囲": "床", "壁の形": "壁",
                                                  "階段の形": "階段"}.get(record.get("対象"))):
            value["種類"] = kind
        if value.get("種類") in ("床", "床板", "スラブ", "耐圧スラブ", "べた基礎"):
            if value.get("厚さ_mm") is not None and value.get("高さ_mm") is None:
                value["高さ_mm"] = value["厚さ_mm"]
        if value.get("種類") == "壁" and value.get("下端_階相対_mm") is None:
            value["下端_階相対_mm"] = value.get("下端_mm")
        record["頼った値"] = refs
        _reconcile_height(record, related[root].values(), current)
        if root in matched:
            match_number, confirmed = matched[root]
            if match_number:
                refs.append(match_number)
            if not confirmed and record["状態"] == "確定":
                record["状態"] = "仮"
        record["頼った値"] = list(dict.fromkeys(refs))
        active[record["番号"]] = record
    links = {alias: candidates[root]["番号"] for alias, (root, _) in aliases.items() if root in candidates}
    return active, links


def _missing_fields(source, missing):
    value = _value(source)
    stage = source["段"]
    common = ((f"{stage} {key}", value.get(key)) for key in ("種類", "符号", "階識別子"))
    absent = [key for key, entry in common if entry in (None, "", "不明")]
    if (source.get("根拠の位置") or {}).get("頁") in (None, "", "不明"):
        absent.append(f"{stage} 図番")
    if value.get("種類") == "柱":
        for key, origin in (
            ("断面_mm", "S3/S5 柱の断面_mm"),
            ("位置_mm", "S5 柱の位置_mm"),
            ("高さ_mm", "S7 柱の高さ_mm"),
            ("下端_階相対_mm", "S7 柱下端_階相対_mm"),
            ("接続部材の記録", "S6 接続部材の記録"),
        ):
            if value.get(key) is None:
                absent.append(origin)
    missing.update(absent)
    return absent


def _prepare_manual(source, inquiry):
    if source.get("手拾いの証明"):
        return source
    value, evidence = _value(source), source["根拠の位置"]
    proof = {
        "場所": {"図番": evidence.get("図番") or evidence.get("頁"), "通り": value.get("通り") or evidence.get("通り"),
               "切り出し": value.get("切り出し") or evidence.get("切り出し")},
        "手": "11-1",
        "試した道": [
            {"道": "通常", "理由": inquiry["理由"]},
            {"道": "代替", "理由": "採用できる手拾いの数量と証明が無い"},
            {"道": "最後", "理由": "数量と図面上の根拠を人に確認する"},
        ],
        "問いと答え": {"問いの番号": inquiry["番号"], "答え": "答え待ち"},
    }
    return {**source, "手拾いの証明": proof}


def _show_manual_proof(source, inquiry):
    proof = source.get("手拾いの証明") or {}
    missing = [field for field in calculation.missing_proof_fields(source) if field != "問いと答え"]
    inquiry["手拾いの証明"] = proof
    inquiry["証明の不足"] = missing
    # 画面の手拾いの欄が _manual_input と同じ確かめをするための要約（画像そのものは載せない）。
    place = proof.get("場所") if isinstance(proof.get("場所"), dict) else {}
    drawing = source["根拠の位置"].get("図番") or place.get("図番")
    crop = calculation.proof_crop(place)
    valid = {
        "通り": calculation._valid_grid(place.get("通り")),
        "切り出し": bool(manual_quantity.png_crop(crop.get("画像_png")) or calculation._text(crop.get("画像の参照"))),
    }
    inquiry["手拾いの場所"] = {
        "図番": drawing if calculation._text(drawing) else None,
        **{key: "有る" if ok else "不正" if place.get(key) else "無い" for key, ok in valid.items()},
        "証明の不足": missing,
    }
    if "場所" in missing:
        inquiry["受ける形"] = {**inquiry["受ける形"], "根拠": {
            **inquiry["受ける形"]["根拠"], "通り": "通りの名前", "切り出し": {"画像の参照": "図面の切り出し"},
        }}


def _manual_input(source, inquiry, answer):
    if not isinstance(answer, dict):
        return None
    amount, unit, evidence = (answer.get(k) for k in ("数量", "単位", "根拠"))
    if not (
        calculation.quantity(amount)
        and unit in calculation.UNITS
        and isinstance(evidence, dict)
        and manual_quantity.matches(evidence.get("計算式"), amount)
        and not manual_quantity.too_large(amount, unit)
    ):
        return None
    proof = source.get("手拾いの証明") or {}
    place = proof.get("場所") or {}
    location = source["根拠の位置"]
    expected_drawing = location.get("図番") or place.get("図番")
    if not calculation._text(evidence.get("図番")) or (
        calculation._text(expected_drawing) and evidence["図番"] != expected_drawing
    ):
        return None
    place = {**place, "図番": evidence["図番"]}
    for key in ("通り", "切り出し"):
        if not place.get(key) and evidence.get(key):
            place[key] = evidence[key]
    number = inquiry["番号"]
    updated = {
        **source,
        "状態": "手拾い",
        "問いの番号": number,
        "根拠の位置": {**location, "図番": place["図番"]},
        "値": {**_value(source), "手拾い": answer},
        "手拾いの証明": {**proof, "場所": place, "問いと答え": {"問いの番号": number, "答え": answer}},
    }
    return updated if not calculation.missing_proof_fields(updated) else None


def _reconcile_s6_hand_picks(shape_result, question_result, current):
    """元の手拾いと第10段の問いを、部材と問いの番号で照合する。"""
    originals = {
        row["番号"]: row for row in shape_result.get("records", ())
        if row.get("状態") == "手拾い" and row.get("手") in s8_stage.DETAIL_MEMBERS
    }
    if not originals:
        return {}
    linked = {row.get("問いの番号") for row in originals.values()}
    questions = {
        q["番号"]: q for q in s10_stage._items(question_result.get("questions", ()))
        if q.get("番号") in linked and q.get("入力の型") == "I7"
    }
    saved_answers = question_result.get("人の答え", {})
    receipts = {
        (number, qid): receipt
        for receipt in question_result.get("答えの記録", {}).values()
        for qid in receipt.get("元の問いの番号", ())
        if qid in linked and qid in receipt.get("閉じた問い", ())
        for number in receipt.get("差し替えた値", {})
        if number in originals
    }
    audit = {}
    for number, original in originals.items():
        row = current.get(number)
        qid = original.get("問いの番号")
        original_proof = original.get("手拾いの証明") or {}
        if (not row or row["状態"] != "手拾い" or row.get("差し替え先")
                or not qid or row.get("問いの番号") != qid or row.get("手") != original["手"]
                or original_proof.get("手") != original["手"]):
            continue
        reply = original_proof.get("問いと答え") or {}
        if (not isinstance(reply, dict) or (reply.get("問いの番号") or reply.get("番号")) != qid
                or "試した道" in calculation.missing_proof_fields(original)):
            continue
        proof = row.get("手拾いの証明") or {}
        routes = original_proof["試した道"]
        if not proof.get("試した道"):
            row = {**row, "手拾いの証明": {**proof, "試した道": routes}}
            current[number] = row
        elif proof["試した道"] != routes:
            continue
        question = questions.get(qid, {})
        targets = question.get("対象の記録")
        if targets is not None and number not in targets:
            question = {}
        receipt = receipts.get((number, qid), {})
        answer = receipt.get("答え")
        if answer:
            if fixed := _manual_input(row, {"番号": qid, "頁": row["根拠の位置"].get("頁")}, answer):
                current[number] = fixed
        audit[number] = {
            "元の記録": number, "手": original["手"], "試した道": routes, "問いの番号": qid,
            "問いの状態": "閉じた" if receipt else question.get("状態"),
            "回答の記録": receipt.get("計画の記録"), "答え": answer,
            "未回答": (question.get("状態") in PENDING and answer is None and question.get("答え") is None
                       and qid not in saved_answers and reply.get("答え") is None),
        }
    return audit


def _question_page(item):
    shown = item.get("見せる図") or {}
    pages = {page for crop in (shown if isinstance(shown, list) else [shown])
             if isinstance(crop, dict) and isinstance(page := crop.get("頁"), (str, int)) and page}
    return item.get("頁") or (next(iter(pages)) if len(pages) == 1 else None)


def _bundle(questions):
    groups = {}
    for item in questions:
        page = _question_page(item)
        key = (
            (page, item["理由"], item["入力の型"], item["状態"])
            if page not in (None, "", "不明")
            else (item["番号"],)
        )
        groups.setdefault(key, []).append(item)
    output = []
    for key, items in groups.items():
        if len(items) == 1:
            output.append(items[0])
            continue
        digest = sha256(repr(key).encode()).hexdigest()[:16]
        first = items[0]
        output.append(
            {
                **{k: first[k] for k in ("段", "手", "種類", "問い", "理由", "入力の型", "状態")},
                "番号": f"Q-S11-group-{digest}",
                "頁": key[0],
                "対象": "同じ頁と理由の確認",
                "項目": items,
                "件数": len(items),
                "答え": None,
                "頼った値": list(dict.fromkeys(n for q in items for n in q.get("頼った値", ()))),
            }
        )
    return output


def _prior_questions(question_result, excluded):
    pending = []
    for group in question_result.get("questions", ()):
        states = (q["状態"] for q in s10_stage._items([group])
                  if q["番号"] not in excluded and q.get("状態") in PENDING)
        if first := next(states, None):
            pending.append({"番号": group["番号"], "状態": first, "件数": 1 + sum(1 for _ in states)})
    return pending


def _facts(check, supplied, quantities, *, alternate=False, held_categories=(), additional_records=()):
    table = {row["種類"]: row for row in review.review_table(quantities)}
    saved = {}
    for record in chain(check.get("records", ()), additional_records):
        value = _value(record)
        if bool(value.get("読み直し用")) != alternate:
            continue
        common = {"番号": record["番号"], "頼った値": record.get("頼った値", []), "原因の段": "S9"}
        if value.get("検査") == "帳票の比較" and record["状態"] == "確定":
            category, unit = value.get("区分"), value.get("単位")
            group = table.get(category)
            column = s9_evidence.REPORT_COMPARISON_COLUMNS.get(unit)
            coverage = {"㎡": ("面積あり",), "m³": ("体積あり",), "㎡/m³": ("面積あり", "体積あり")}
            if (group and column and common["頼った値"] and category not in held_categories
                    and all(group[field] == group["部材数"] for field in coverage[unit])):
                saved[record["番号"]] = {**common, "行": group["行"], "何": value.get("何"),
                    "区分": value["区分"], "単位": value["単位"], "計算値": group[column], "照合値": value.get("照合値"),
                    "原因の段": value.get("原因の段") or "S9", "許容差": value.get("許容差", 0)}
        elif record["確かめ"] in ("通った", "通らない") and common["頼った値"]:
            if fact := s9_review.comparison(record):
                saved[record["番号"]] = {**common, **fact}
    extras = () if alternate else (*check.get("帳票の検算", ()), *supplied)
    for item in (*saved.values(), *extras):
        if all(calculation.finite(item.get(k)) for k in ("計算値", "照合値")):
            if item.get("行") is not None and item.get("何"):
                yield {
                    **item,
                    "行": str(item["行"]),
                    "数字": str(item.get("数字", item["計算値"])),
                    "差": abs(item["計算値"] - item["照合値"]),
                }


def _report_open_end_lines(quantities):
    for row in quantities:
        value = _value(row)
        ends = value.get("製品が計上した小口")
        if not ends:
            continue
        number = value["部材の記録"]
        yield _record(f"{row['番号']}-ends", "11-3", "帳票の小口の計上範囲",
                      {"部材の番号": number, "区分": "計上の範囲", "掲載行を確認": True},
                      row["状態"], "製品式の両端の計上を確認した", refs=[row["番号"]])
        for side, end in ends.items():
            if end["㎡"] > 0:
                yield _record(f"{row['番号']}-end-{side}", "11-3", "帳票に計上した小口",
                              {"部材の番号": number, "区分": "小口", "側": side, **end},
                              row["状態"], "製品式から帳票に計上された小口", refs=[row["番号"]])


def _missing_trace(numbers, records, known_questions):
    missing, seen = set(), set()
    pending = list(numbers)
    while pending:
        number = pending.pop()
        if number in seen or number in known_questions:
            continue
        seen.add(number)
        if record := records.get(number):
            pending.extend(record.get("頼った値", ()))
        else:
            missing.add(number)
    return sorted(missing)


def _compare_quantity_shelf(active, rows):
    shelves = {}
    for row in rows:
        entry = row.get("仮置き") or {}
        if entry.get("使う段の手") != "11-1":
            continue
        first = entry.get("最初の読み")
        shelves[row["番号"]] = dict(row)
        if not isinstance(first, dict) or entry.get("行き先") == "関係しない":
            continue
        fields = {key: value for key, value in first.items() if key.endswith("_mm") and calculation.finite(value)}
        targets = [number for number in s10_stage._ids(entry.get("使用先の記録")) if number in active]
        if not fields or len(targets) != 1:
            continue
        source = active[targets[0]]
        now = {key: source["値"].get(key) for key in fields}
        if not all(map(calculation.finite, now.values())):
            continue
        same = all(fields[key] == now[key] for key in fields)
        shelves[row["番号"]] = {**row, "仮置き": {**entry, "後の読み": now, "行き先": (
            "数量に使った（11-1 の採用寸法と照合）" if same else "後回し（採用寸法との食い違い）"
        )}}
        source["頼った値"] = list(dict.fromkeys([*source["頼った値"], row["番号"]]))
        if not same:
            source["値"]["積算入力の食い違い"] = {
                **source["値"].get("積算入力の食い違い", {}), row["番号"]: {"最初の読み": fields, "後の読み": now},
            }
            source.update(状態="不明", 確かめ="未", 理由="棚の最初の読みと数量の寸法が食い違う")
    return shelves


def _drawing_titles(earlier, current):
    by_page = defaultdict(dict)
    for original in earlier.get("records", ()):
        row = _adopted(original.get("番号"), current, original)
        number = _value(row).get("図番")
        page = (row.get("根拠の位置") or {}).get("頁")
        if row.get("状態") == "確定" and row["番号"].endswith("-title") and calculation._text(number) and page:
            by_page[page][number] = row["番号"]
    return {page: next(iter(numbers.items())) for page, numbers in by_page.items() if len(numbers) == 1}


def _accepted_member_handoff(stage, upstream, question_result, current, removed):
    additions = question_result.get("追加の引き渡し", {}).get(stage, {})
    if not additions and not removed:
        return upstream
    keys = s10_stage.VALUE_KEYS[stage]
    result = ChainMap({}, upstream)
    for key in keys:
        if key not in upstream and not additions.get(key):
            continue
        rows = {row["番号"]: row for row in upstream.get(key, ()) if row.get("番号") not in removed}
        rows.update((n, current[n]) for n in additions.get(key, ()) if n in current)
        result[key] = list(rows.values())
    return result


def _earlier_measurements(results):
    records, summaries = {}, {}
    for result in results:
        for row in result.get("records", ()):
            stage = row.get("段")
            if stage and (row.get("手") == f"{stage[1:]}-門" or row["番号"] == f"{stage}-gate"):
                records[stage, row["番号"]] = {
                    "段": stage, "門の記録": row["番号"],
                    "測定": _value(row), "根拠": list(row.get("頼った値", ())),
                }
        for entry in result.get("帳票の段別測定", ()):
            summaries[entry["段"], entry["門の記録"]] = entry
    past = {**summaries, **records}
    return sorted(past.values(), key=lambda entry: int(entry["段"][1:]))


def _digest(row):
    return sha256(json.dumps(row if isinstance(row, dict) else dict(row), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _changed_records(previous, records):
    signatures = {number: _digest(row) for number, row in records.items()}
    old = previous.get("計算の入力の指紋", {})
    changed = {n for n in old.keys() | signatures.keys() if old.get(n) != signatures.get(n)}
    if not changed or not old:
        return signatures, changed
    children = defaultdict(list)
    for number, record in records.items():
        contacts = _value(record).get("接続部材の記録")
        dependencies = list(record.get("頼った値", ()))
        if isinstance(contacts, (list, tuple)):
            dependencies.extend(contact for contact in contacts if isinstance(contact, str))
        for dep in dependencies:
            children[dep].append(number)
    pending = deque(changed)
    while pending:
        for child in children[pending.popleft()]:
            if child not in changed:
                changed.add(child)
                pending.append(child)
    return signatures, changed


def _review_gate(gate, previous, findings, pending, *, min_ratio, handoff_pending):
    upstream = Counter(dict(gate["上流がずれる原因"]))
    for previous_gate in previous:
        if previous_gate.get("門") == gates.STOP:
            upstream["前の段の修正待ち"] += sum(dict(previous_gate.get("上流がずれる原因", ())).values()) or 1
            gate["原因の記録"].extend(previous_gate.get("原因の記録", ()))
    if findings:
        upstream["帳票の審査で確認した不一致"] += len(findings)
        gate["原因の記録"].extend(item.get("番号") or "S11-review" for item in findings)
        gate["原因の根拠"] = list(dict.fromkeys(
            n for item in findings for n in item.get("頼った値", ())
        ))
    shortfall = Counter(dict(gate["後で詰める"]))
    shortfall.update(q["理由"] for q in pending if q["状態"] in PENDING)
    if handoff_pending:
        shortfall["人への質問の段で確定を保留している"] = handoff_pending
    comparable, _ = gate["測定"]["部材別の数量"]
    confirmed, total = gate["測定"]["確定した数量"]
    if comparable > confirmed and total and confirmed / total < min_ratio:
        shortfall["確定前に計算した数量が残る"] = comparable - confirmed
    gate["原因の記録"] = list(dict.fromkeys(gate["原因の記録"]))
    gate.update(gates.outcome(upstream, shortfall))
    gate["管理の問い"] = gates.management_question("Q-S11-gate", "S11", "計算と帳票", gate)
    return gate


def _unavailable(question):
    reason = "帳票の審査の接続先が無い"
    human = gates.review_failure_question(question.number, "S11", "11-2b", question.target, reason)
    return Outcome(
        _record(
            question.number,
            "11-2b",
            question.target,
            [],
            "不明",
            reason,
            refs=question.depends,
            question=human["番号"],
        ),
        {"答え": None},
        [human],
        [],
        [],
        [],
    )


async def _review(quantities, initial, reviewer, facts, responses, reread_shown,
                  alternate_facts, alternate_records, evidence_versions):
    async def ask(question):
        if reviewer is None:
            return _unavailable(question)
        result = await reviewer(question)
        for index, item in enumerate(result.findings, 1):
            if item["確かめ"] == "通らない" and item["検算"] is None:
                # 受付の検査名に一致しても、この帳票に対応する検算が無ければ確認待ち。
                item["確かめ"] = "未"
                result.human_questions.append(
                    gates.review_question(
                        f"{question.number}-human-{index}",
                        "S11",
                        "11-2b",
                        question.target,
                        "帳票の指摘を数で照合できない",
                    )
                )
        return result

    return await review.review_report(
        quantities, initial, ask, review_facts=facts, reread_shown=reread_shown, answers=responses,
        alternate_facts=alternate_facts, alternate_records=alternate_records, evidence_versions=evidence_versions,
    )


def _review_repairs(audited, quantities, facts, previous, responses, repairs):
    groups = {
        name: sorted(row["値"]["部材の記録"] for row in rows)
        for name, rows in review._by_category(quantities).items()
    }
    routes = []
    for old in s10_stage._items(previous.get("questions", ())):
        number = old["番号"]
        answer = responses.get(number)
        if not old.get("指摘") or not isinstance(answer, dict) or answer.get("選んだ") != "直す":
            continue
        try:
            checked = gates.i6_answer(answer["選んだ"], answer.get("理由"), "人")
        except ValueError:
            continue
        for key in ("元の問いの番号", "訂正した答え"):
            if key in answer:
                checked[key] = answer[key]
        category = old.get("対象の区分")
        point = old["指摘"]
        matches = [
            fact for fact in facts
            if groups.get(category) == old.get("対象の部材") and fact.get("区分") == category
            and fact["何"] == point["合わない相手"]
            and (not old.get("比較の単位") or old["比較の単位"] == fact.get("単位"))
        ]
        prior_sources = set(old.get("独立資料の記録", ()))
        if prior_sources:
            matches = [fact for fact in matches if fact.get("番号") in prior_sources]
        measured = matches[0] if len(matches) == 1 and groups.get(category) else None
        fixed = repairs.get(number)
        closed = bool(fixed and measured and measured["差"] <= measured.get("許容差", 0))
        active = next((q for q in audited.human_questions if q["番号"] == number), None)
        if active is None:
            active = dict(old)
            audited.human_questions.append(active)
        active.update(状態="閉じた" if closed else "直す待ち", 答え=checked, 再検算=measured)
        if measured:
            active["比較の単位"] = measured.get("単位")
            active["独立資料の記録"] = [measured["番号"]] if measured.get("番号") else []
            if not closed and measured["差"] > measured.get("許容差", 0):
                findings = audited.record["確認した不一致"]
                if measured not in findings:
                    findings.append(measured)
        if fixed:
            active["再測定した段"] = fixed
            routes.append({"問いの番号": number, "根拠の記録": audited.record["番号"],
                           "頼った値": fixed["修正した記録"], **fixed})
        else:
            routes.append({"段": (measured or {}).get("原因の段", "S11"), "問いの番号": number,
                           "根拠の記録": audited.record["番号"], "頼った値": old.get("比較の根拠", ())})
    review.update_review_state(audited)
    return routes


def _review_answer_history(previous, questions):
    active = {q["番号"] for q in questions}
    history = dict(previous.get("審査の回答履歴", {}))
    for old in s10_stage._items(previous.get("questions", ())):
        if old.get("指摘") and old.get("答え") and old["番号"] not in active:
            history[old["番号"]] = old
    return history


def _review_evidence_versions(quantities, comparisons, previous_stages, signatures):
    needed = {n for row in quantities for n in row["頼った値"]}
    needed.update(n for row in comparisons for n in [row.get("番号"), *row.get("頼った値", ())] if n)
    versions = {n: version for n, version in signatures.items() if n in needed}
    for stage in previous_stages:
        for row in stage.get("records", ()):
            number = row["番号"]
            if number in needed and number not in versions:
                versions[number] = _digest(row)
    return versions


def _appendices(model):
    yield (
        "段ごとの門の数",
        ["段", "門の記録", "測定", "数の内訳"],
        [
            [row["段"], row["門の記録"], json.dumps(row["測定"], ensure_ascii=False),
             _measurements_text(row["測定"])]
            for row in model["段ごとの門の数"]
        ],
    )
    yield (
        "質問と答え",
        ["番号", "図番", "理由", "状態", "答え", "項目数"],
        [
            [
                q["番号"],
                q.get("頁"),
                q.get("理由"),
                q.get("状態"),
                json.dumps(q["答え"], ensure_ascii=False) if q.get("答え") is not None else None,
                q.get("件数", 1),
            ]
            for q in model["質問と答え"]
        ],
    )
    yield (
        "参考",
        ["番号", "影響面積（㎡）", "理由", "根拠の記録"],
        [
            [
                r["番号"],
                _value(r).get("影響面積_m2"),
                _value(r).get("参考の理由") or r.get("理由"),
                "、".join(r.get("頼った値", ())),
            ]
            for r in model["参考"]
        ],
    )
    yield (
        "その他の内訳",
        ["数量の記録", "名称", "種類", "状態", "面積（㎡）", "体積（m³）", "図番"],
        [
            [r["根拠の記録"], r["name"], r["部材の種類"], r["状態"],
             r["formwork_area"], r["concrete_volume"], r["図番"]]
            for r in model["その他の内訳"]
        ],
    )
    if lines := model.get("小口の内訳"):
        yield (
            "小口の内訳",
            ["部材の記録", "側", "面積（㎡）", "根拠"],
            [[line["値"]["部材の番号"], line["値"]["側"],
              line["値"].get("表示_㎡", line["値"]["㎡"]),
              json.dumps(line["値"]["根拠"], ensure_ascii=False)
              if isinstance(line["値"]["根拠"], dict) else line["値"]["根拠"]]
             for line in lines if line["値"]["区分"] == "小口"],
        )


def _measurements_text(value):
    if isinstance(value, dict):
        return "、".join(f"{key} {content}" for key, entry in value.items()
                        if (content := _measurements_text(entry)))
    if isinstance(value, (list, tuple)):
        if len(value) == 2 and all(type(v) is int for v in value):
            return f"{value[0]}/{value[1]}"
        return "、".join(filter(None, map(_measurements_text, value)))
    return "" if value is None else str(value)


def _reference(rows):
    def impact(row):
        value = _value(row).get("影響面積_m2")
        return value if calculation.quantity(value) else -1

    return sorted(rows, key=impact, reverse=True)


def _report_value(value):
    # 添付資料や保存先、認証情報など、帳票の回答欄に載せない入力は転記しない。
    if type(value) in (int, float, bool):
        return True
    return (isinstance(value, str) and 0 < len(value) <= 512
            and not re.search(
                r"[/\\]|data:|base64|token|password|secret|api[_ -]?key|認証|秘密|パスワード"
                r"|[a-z0-9+_-]{64,}|^sk-[a-z0-9_-]{12,}",
                value, re.IGNORECASE,
            ))


def _earlier_answers(stages, current, removed):
    """前段で閉じ、第10段の質問一覧から外れた回答だけを社内用に補う。"""
    rows = {}
    for stage in stages:
        submitted = stage.get("人の答え")
        if not submitted:
            continue
        for q in s10_stage._items(stage.get("questions", ()), keep_scope=True):
            number = q.get("番号")
            if not isinstance(number, str) or number not in submitted or not _report_value(number):
                continue
            answer = q.get("答え")
            invalid = ("受けなかった答え", "競合した答え", "対象外", "差し替え先")
            if (q.get("状態") != "閉じた" or not isinstance(answer, dict)
                    or any(q.get(key) for key in invalid)
                    or {**answer, **(q.get("答えの範囲") or {})} != submitted[number]
                    or answer.get("差し替え") or answer.get("ファイル")):
                rows[number] = None
                continue
            targets = (*s10_stage._ids(q.get("記録")), *s10_stage._targets(q, {}))
            if any(n in removed or (row := current.get(n)) and (
                    row.get("差し替え先") or row.get("記録の衝突") or row.get("対象外")
                    or row.get("問いの番号") not in (None, number, q.get("元の束の番号"))
                    or q.get("種類") == "通り芯" and row.get("状態") != "確定"
            ) for n in targets):
                rows[number] = None
                continue
            reply = {
                key: value for key, value in answer.items()
                if (key in ("選んだ", "文字", "数", "値", "数量", "単位", "分母", "名前", "指す物")
                    or key.endswith(("_mm", "_mm2", "_deg")) and type(value) in (int, float))
                and _report_value(value)
            }
            if not reply:
                continue
            page = _question_page(q) or q.get("頁番号") or q.get("元の束の頁")
            if not page and len(targets) == 1:
                location = current.get(targets[0], {}).get("根拠の位置") or {}
                page = location.get("図番") or location.get("頁")
            reason = q.get("理由")
            entry = {"番号": number, "状態": "閉じた", "答え": reply, "件数": 1,
                     "頁": page if _report_value(page) else None,
                     "理由": reason if _report_value(reason) else None}
            if rows.setdefault(number, entry) != entry:
                rows[number] = None  # 同じ番号の異なる回答を一方に決めない。
    return {number: entry for number, entry in rows.items() if entry}


def _question_appendix(questions, answers, earlier=None, closed=()):
    rows = {}
    earlier = dict(earlier or {})
    if earlier:
        for number in closed:
            earlier.pop(number, None)
    for q in questions:
        if earlier and (q.get("項目") or q.get("問いの項目")):
            for item in s10_stage._items([q]):
                earlier.pop(item.get("番号"), None)
        page = _question_page(q)
        rows[q["番号"]] = {
            **{key: q.get(key) for key in ("番号", "理由", "状態", "答え")},
            "頁": page,
            "件数": q.get("件数") or len(q.get("項目") or ()) or 1,
        }
    for number, answer in answers.items():
        rows.setdefault(number, {"番号": number, "状態": "回答済み", "答え": answer})
    for number, entry in earlier.items():
        rows.setdefault(number, entry)
    return list(rows.values())


def _appendix_lines(name, columns, rows, model):
    def key(i):
        if name == "質問と答え":
            _, page, reason, state, reply, count = rows[i]
            if (state in PENDING and reply is None and page not in (None, "", "不明")
                    and reason and type(count) is int and count > 0):
                return page, reason, state
        if name == "参考":
            record = model[name][i]
            location = record.get("根拠の位置") or {}
            value = _value(record)
            if rows[i][2]:
                return (location.get("頁"), location.get("図番"), record.get("状態"),
                        record.get("対象"), value.get("行き先"), value.get("影響"), *rows[i][1:3])

    for start, stop in reports.print_ranges(rows, key):
        row = rows[start]
        count = stop - start
        if count == 1:
            if name == "段ごとの門の数":
                row = [
                    f"{column}の全文はExcel「{name}」{start + 2}行"
                    if isinstance(value, str) and len(value) > reports.PDF_LONG_FIELD else value
                    for column, value in zip(columns, row)
                ]
            yield row
            continue
        link = f"Excel「{name}」{start + 2}〜{stop + 1}行"
        if name == "質問と答え":
            items = sum(rows[i][5] for i in range(start, stop))
            yield [f"未回答 {count} 件・{items} 項目", f"図番 {row[1]}", row[2], row[3], link]
        else:
            record = model[name][start]
            location = record.get("根拠の位置") or {}
            page = location.get("図番") or location.get("頁") or "不明"
            impact = "未記載" if row[1] is None else f"{row[1]} ㎡"
            yield [f"参考 {count} 件", f"図番 {page}", record.get("状態"), row[2],
                   f"1件の影響面積 {impact}", f"番号・根拠は{link}"]


def _render_internal(model, excel, pdf):
    book = load_workbook(BytesIO(excel))
    buffer = BytesIO()
    font = "HeiseiKakuGo-W5"
    pdfmetrics.registerFont(UnicodeCIDFont(font))
    text = ParagraphStyle("社内用付録", fontName=font, fontSize=9, leading=13, wordWrap="CJK")
    title = ParagraphStyle("社内用付録の見出し", parent=text, fontSize=13, leading=19)
    flow = []
    banner = model["表紙"]["頁上の印"]

    def header(canvas, doc):
        if banner:
            canvas.setFont(font, 10)
            canvas.drawString(doc.leftMargin, A4[1] - 35, banner)

    for name, columns, rows in _appendices(model):
        if not rows:
            continue
        sheet = book.create_sheet(name)
        sheet.print_title_rows = "1:1"
        if banner:
            sheet.oddHeader.center.text = banner
        if flow:
            flow.append(PageBreak())
        reports.write_appendix(sheet, columns, rows)
        heading = name
        if name in ("質問と答え", "参考") and len(rows) >= reports.PDF_GROUP_MIN:
            heading += f" {len(rows)} 件"
            if name == "質問と答え" and all(type(row[5]) is int for row in rows):
                heading += f"・{sum(row[5] for row in rows)} 項目"
        flow.append(Paragraph(heading, title))
        for row in _appendix_lines(name, columns, rows, model):
            line = " ｜ ".join(escape(str(v)) for v in row if v not in (None, ""))
            flow.append(Paragraph(line, text))
    if not flow:
        return excel, pdf
    extra = BytesIO()
    SimpleDocTemplate(extra, pagesize=A4, topMargin=62, bottomMargin=40).build(
        flow, onFirstPage=header, onLaterPages=header
    )
    writer = PdfWriter()
    writer.append(BytesIO(pdf))
    writer.append(extra)
    writer.write(buffer)
    writer.close()
    excel_buffer = BytesIO()
    book.save(excel_buffer)
    return excel_buffer.getvalue(), buffer.getvalue()


def withdraw_reports(out):
    """止まった版では前の帳票を現行の場所から履歴に移す。"""
    if out is None:
        return
    folder = Path(out)
    for edition in ("社内向け", "提出用"):
        for suffix in ("xlsx", "pdf"):
            path = folder / f"S11-{edition}.{suffix}"
            if path.is_file():
                history = folder / "履歴" / sha256(path.read_bytes()).hexdigest()
                history.mkdir(parents=True, exist_ok=True)
                path.replace(history / path.name)


def _write_reports(models, out):
    if models is None or out is None:
        if models is None:
            withdraw_reports(out)
        return {}
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rendered = {}
    for edition, model in models.items():
        excel, pdf = reports.render_report(model)
        if edition == "社内向け":
            excel, pdf = _render_internal(model, excel, pdf)
        rendered[edition] = (("Excel", "xlsx", excel), ("PDF", "pdf", pdf))
    files = {}
    for edition, documents in rendered.items():
        files[edition] = {}
        for name, suffix, data in documents:
            path = out / f"S11-{edition}.{suffix}"
            with NamedTemporaryFile(dir=out, delete=False) as stream:
                temporary = Path(stream.name)
                try:
                    stream.write(data)
                    stream.flush()
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
            files[edition][name] = path.name
    return files


def _report_source(stage, saved):
    fields = {"records"}
    if stage in ("S5", "S6"):
        fields.update(s8_stage.MEMBER_KEYS)
    elif stage == "S7":
        fields.update(("梁の高さ", "柱の高さ", "床の高さ"))
    elif stage == "S8":
        fields.add("部材の突き合わせ")
    elif stage == "S10":
        fields.update(("値の記録", "questions", "棚"))
    source = report_source(saved, fields)
    if stage != "S10" and saved.get("人の答え") and source is not saved:
        # 既に閉じた回答の照合は一巡だけ。前段の全質問をメモリに展開しない。
        source = ChainMap({"questions": read_rows(saved, "questions")}, source)
    return source


def run_saved_stages(before, ai, **options):
    """通常入口と保存記録の検証が同じ前段・審査資料を受け渡す。"""
    previous = {name: s8_stage.review_context(saved, name) for name, saved in before.items()}
    before = {name: _report_source(name, saved) for name, saved in before.items()}
    return run_stage(
        *(before[f"S{number}"] for number in range(5, 11)),
        reviewer=question_port(ai, previous_reviews=previous),
        prior_stages={f"S{number}": before[f"S{number}"] for number in range(5)},
        **options,
    )


def run_stage(
    support_result,
    shape_result,
    height_result,
    match_result,
    check_result,
    question_result,
    *,
    reviewer=None,
    answers=None,
    previous_gate=None,
    previous_result=None,
    review_facts=(),
    reread_shown=None,
    remeasure=None,
    individual_repairs=None,
    prior_stages=None,
    out=None,
    now=None,
    min_ratio=gates.EXIT_MIN_RATIO,
    max_open=gates.EXIT_MAX_OPEN,
):
    """前段と同じ保存形式を受け、数量・審査・門・帳票と答えの履歴を返す。"""
    missing = Counter()
    reasons = Counter()
    prior_stages = prior_stages or {}
    responses = {**question_result.get("人の答え", {}), **(answers or {})}
    removed = set(question_result.get("除いた記録", ()))
    current = {row["番号"]: row for row in question_result.get("値の記録", ())
               if row.get("番号") and row["番号"] not in removed}
    current.update(
        (r["番号"], r)
        for stage in (
            *prior_stages.values(),
            support_result,
            shape_result,
            height_result,
            match_result,
            check_result,
        )
        for r in stage.get("records", ())
        if r.get("状態") == "手拾い" and r["番号"] not in current and r["番号"] not in removed
    )
    manual_audit = _reconcile_s6_hand_picks(shape_result, question_result, current)
    support_result = _accepted_member_handoff("S5", support_result, question_result, current, removed)
    shape_result = _accepted_member_handoff("S6", shape_result, question_result, current, removed)
    height_result = _accepted_member_handoff("S7", height_result, question_result, current, removed)
    if removed:
        match_result = ChainMap({"部材の突き合わせ": [
            row for row in match_result.get("部材の突き合わせ", ())
            if row.get("番号") not in removed and _value(row).get("部材の番号") not in removed
        ]}, match_result)
    active, aliases = _member_sources(
        support_result, shape_result, height_result, match_result, current, missing
    )
    titles = _drawing_titles(prior_stages.get("S1", {}), current)
    for source in active.values():
        location = source["根拠の位置"]
        if title := titles.get(location.get("頁")):
            drawing, evidence = title
            source["根拠の位置"] = {**location, "図番": drawing}
            source["頼った値"] = list(dict.fromkeys([*source["頼った値"], evidence]))
    shelves = _compare_quantity_shelf(active, chain(current.values(), question_result.get("棚", ())))
    current.update(shelves)
    for n in removed:
        active.pop(aliases.get(n, n), None)
    manual = {
        r["番号"]: r
        for r in current.values()
        if r.get("状態") == "手拾い" and not r.get("差し替え先")
    }
    for n, r in manual.items():
        if n not in active and (r["段"] == "S4" or "手拾い" in _value(r)):
            active[n] = r
    question_report = question_result.get("帳票の付録", {}).get("人への質問", {})
    held_numbers = set(question_report.get("保留した記録", ()))
    held_figures = set(question_report.get("保留した図", ()))
    if held_figures:
        held_numbers.update(n for n, source in ChainMap(active, current).items()
                            if s10_stage._figures(source).intersection(held_figures))
    held_numbers.update(aliases[n] for n in held_numbers.intersection(aliases))
    if held_numbers:
        held_numbers.update(s10_stage.s10_questions._descendants(
            s10_stage.s10_questions._followers(chain(current.values(), active.values())), held_numbers,
        ))
    held_members = {
        number: source for number, source in active.items()
        if number in held_numbers or held_numbers.intersection(source["頼った値"])
    }
    for number in held_members:
        active.pop(number)
    previous_result = previous_result or {}
    tracked = {
        **{n: r for n, r in current.items() if r.get("状態") in STATES and not r.get("差し替え先")
           and (_value(r).get("行き先") not in ("関係しない", "参考として残した"))
           and ((r.get("仮置き") or {}).get("行き先") not in ("関係しない", "参考として残した"))},
        **manual, **active,
    }
    for number, source in held_members.items():
        tracked[number] = (
            {**source, "状態": "仮", "確かめ": "未", "理由": "土台の答えを待つ図の値"}
            if source["状態"] == "確定" else source
        )
    selected = question_result.get("数量への記録の番号")
    upstream_stages = (*prior_stages.values(), support_result, shape_result, height_result,
                       match_result, check_result)
    trace = {
        **{r["番号"]: r for result in upstream_stages for r in result.get("records", ()) if r["番号"] not in removed},
        **current, **tracked,
    } if selected is not None else {}
    known_questions = set(responses)
    if trace:
        known_questions.update(q["番号"] for q in s10_stage._items(question_result.get("questions", ())))
    selected_contacts = {**active, **{name: active[n] for name, n in aliases.items() if n in active}}
    held_contacts = {**held_members, **{name: held_members[n] for name, n in aliases.items() if n in held_members}}
    signatures, changed = _changed_records(previous_result, {
        **current, **selected_contacts,
        **{name: {**source, "数量を保留": True} for name, source in held_contacts.items()},
    })
    quantities, local, accepted, recalculated, cached = [], [], {}, [], {}
    remembered = (previous_result.get("計算の途中の記録", {})
                  if previous_result.get("計算記録の版") == CALCULATION_RECORD_VERSION else {})
    previous_quantities = {row["番号"]: row for row in previous_result.get("数量", ())}
    ordered_members = sorted(
        active.items(), key=lambda entry: _value(entry[1]).get("種類") not in reports.KNOWN_TYPES
    )
    for number, source in ordered_members:
        absent = []
        if source["状態"] != "手拾い":
            absent = _missing_fields(source, missing)
            if absent and source["状態"] == "確定":
                source = {**source, "状態": "仮", "確かめ": "未"}
                tracked[number] = source
        record_cache = remembered.get(number, {})
        reused = number not in changed and bool(record_cache)
        if reused:
            amount, inquiry = deepcopy((record_cache["数量"], record_cache["問い"]))
        else:
            amount, inquiry = calculation.calculate_member(source, selected_contacts)
        if trace and any(amount["値"].get(unit) is not None for unit in calculation.UNITS):
            if lost := _missing_trace(amount["頼った値"], trace, known_questions):
                reason = "数量の根拠を元の記録までたどれない"
                source = {**source, "状態": "不明", "確かめ": "未", "理由": reason}
                tracked[number] = source
                amount, inquiry = calculation.calculate_member(source, selected_contacts)
                amount["理由"] = inquiry["理由"] = reason
                amount["値"]["根拠が無い記録"] = lost
                missing["S0〜S10 数量が指す根拠の記録"] += len(lost)
        cached[number] = deepcopy({"数量": amount, "問い": inquiry})
        if absent:
            amount["不足した欄"] = absent
            if amount["状態"] == "不明" and f"{source['段']} 種類" in absent:
                amount["理由"] = "部材の種類が未確認"
                if inquiry:
                    inquiry["理由"] = amount["理由"]
        if inquiry:
            inquiry["頁"] = source["根拠の位置"].get("頁")
            source = _prepare_manual(source, inquiry)
            _show_manual_proof(source, inquiry)
            check = manual_audit.get(number)
            response = responses.get(inquiry["番号"]) if check is None or check["未回答"] else None
            if fixed := _manual_input(source, inquiry, response):
                tracked[number] = fixed
                previous_amount = previous_quantities.get(amount["番号"])
                if reused and previous_amount and response == previous_result.get("人の答え", {}).get(inquiry["番号"]):
                    amount = deepcopy(previous_amount)
                else:
                    amount, _ = calculation.calculate_member(fixed, selected_contacts)
                    reused = False
                if (
                    previous_amount
                    and previous_amount["値"] == amount["値"]
                    and previous_amount.get("差し替え")
                ):
                    amount["差し替え"] = previous_amount["差し替え"]
                else:
                    previous = previous_amount or source
                    amount["差し替え"] = {
                        "前の状態": previous["状態"],
                        "前の値": previous["値"],
                        "問いの番号": inquiry["番号"],
                        "時刻": now or datetime.now(timezone.utc).isoformat(),
                    }
                inquiry.update(状態="閉じた", 答え=response)
                accepted[inquiry["番号"]] = response
                if check is not None:
                    check.update(未回答=False, 答え=response, 問いの状態="閉じた")
            elif response is not None:
                inquiry["受けなかった答え"] = (
                    manual_quantity.TOO_LARGE
                    if isinstance(response, dict) and manual_quantity.too_large(response.get("数量"), response.get("単位"))
                    else "図番・数量・式と手拾いの証明を照合できない"
                )
            local.append(inquiry)
        if not reused and previous_result:
            recalculated.append(amount["番号"])
        quantities.append(amount)
        if amount["状態"] != "確定":
            reasons[amount["理由"]] += 1

    proof = reports.hand_pick_proofs(tracked.values())
    if manual_audit:
        proof["照合"] = manual_audit
    waiting_proofs = {
        number: check["問いの番号"] for number, check in manual_audit.items()
        if check["未回答"] and proof["不足"].get(number) == ["問いと答え"]
    }
    for number, fields in proof["不足"].items():
        missing.update(f"{tracked[number]['段']} 手拾いの証明.{field}" for field in fields)
    models = reports.format_reports(quantities, tracked.values()) if not proof["不足"] else None
    inherited = _prior_questions(question_result, {q["番号"] for q in local})
    initial = review.exit_gate(
        tracked_members := [tracked[n] for n in active],
        quantities,
        models,
        records=tracked.values(),
        questions=[*inherited, *_bundle(local)],
        pending_proofs=waiting_proofs,
        min_ratio=min_ratio,
        max_open=max_open,
    )
    confirmed = sum(row["状態"] == "確定" for row in quantities), len(active) + len(held_members)
    initial["測定"]["確定した数量"] = confirmed
    if held_members:
        n, total = initial["測定"]["部材別の数量"]
        initial["測定"]["部材別の数量"] = (n, total + len(held_members))
    initial["測定"].update({"仮": initial["仮"], "人に聞く": initial["人に聞く"], "手拾い": initial["手拾い"]})
    listing = list(_report_open_end_lines(quantities))
    end_checks = list(s9_evidence.recheck_report_open_ends(check_result.get("records", ()), listing))
    end_questions = [
        s9_checks.human_question(row, "I3", "部材の小口と帳票に計上した端を照合してください",
                                 choices=["小口", "部材に接する", "地盤に接する"])
        for row in end_checks if row["確かめ"] == "通らない"
    ]
    local.extend(end_questions)
    held_categories = {reports.category(_value(r)) for r in held_members.values()}
    facts = list(_facts(check_result, review_facts, quantities, held_categories=held_categories,
                        additional_records=end_checks))
    alternate_facts = list(_facts(check_result, (), quantities, alternate=True, held_categories=held_categories))
    alternate_records = [row for row in check_result.get("records", ())
                         if _value(row).get("検査") == "帳票の比較" and _value(row).get("読み直し用")]
    comparison_keys = {(fact.get("区分"), fact.get("単位")) for fact in facts}
    comparison_status = [
        {"区分": group["種類"], "単位": unit,
         "状態": "比較済み" if (group["種類"], unit) in comparison_keys else "未比較"}
        for group in review.review_table(quantities) for unit in s9_evidence.REPORT_COMPARISON_COLUMNS
    ]
    if alternate_records and not reread_shown:
        reread_shown = {"表": review.review_table(quantities), "門の数": initial["測定"],
                        "検算": alternate_facts}
    if not facts:
        missing["S9 帳票の行に結べる数値の照合資料"] += 1
    audited = asyncio.run(_review(
        quantities, initial, reviewer, facts, responses,
        reread_shown or check_result.get("帳票の読み直し資料"),
        alternate_facts, alternate_records,
        _review_evidence_versions(quantities, [*facts, *alternate_facts, *alternate_records],
                                  upstream_stages, signatures),
    ))
    repair_routes = _review_repairs(audited, quantities, [*facts, *alternate_facts], previous_result,
                                    responses, individual_repairs or {})
    for question in audited.human_questions:
        question["頁"] = question.get("頁") or "建物"
        if question.get("答え"):
            accepted[question["番号"]] = question["答え"]
    review_questions = audited.human_questions
    final = review.exit_gate(
        tracked_members,
        quantities,
        models,
        records=tracked.values(),
        questions=[*inherited, *_bundle([*local, *review_questions])],
        pending_proofs=waiting_proofs,
        min_ratio=min_ratio,
        max_open=max_open,
    )
    final["測定"]["確定した数量"] = confirmed
    if held_members:
        n, total = final["測定"]["部材別の数量"]
        final["測定"]["部材別の数量"] = (n, total + len(held_members))
    findings = audited.record["確認した不一致"]
    preceding = (*prior_stages.values(), support_result, shape_result, height_result,
                 match_result, check_result, question_result)
    before_gates = [result["gate"] for result in preceding if result.get("gate")]
    gate = _review_gate(
        final, before_gates, findings, [*review_questions, *end_questions], min_ratio=min_ratio,
        handoff_pending=len(held_members) or int(question_report.get("確定帳票にできる") is False),
    )
    decided, total = confirmed
    gate.update(
        {
            "審査の結果": audited.record["番号"],
            "決まった": decided,
            "全部": total,
            "割合": decided / total if total else 0,
        }
    )
    if management := gates.accept_management(
        gate,
        previous_gate,
        responses,
        records=chain((r for result in preceding for r in result.get("records", ())),
                      current.values(), tracked.values(), (audited.record,), quantities),
        facts=findings, remeasure=remeasure,
    ):
        gate["管理の問い"] = management
        if management.get("答え"):
            accepted[management["番号"]] = management["答え"]
    gate_row = review.gate_record(gate, quantities, tracked.values())
    gate_row["頼った値"].append(audited.record["番号"])

    stage_measurements = [
        *_earlier_measurements(preceding),
        *gates.internal_report([gate_row]),
    ]
    if management:
        local.append({**management, "手": "11-門"})
        if management.get("流し直す最初の段"):
            repair_routes.append({
                "段": management["流し直す最初の段"],
                "問いの番号": management["番号"], "根拠の記録": gate_row["番号"],
                "頼った値": management["原因の記録"],
                **({"再測定した段": management["再測定した段"]} if management.get("再測定した段") else {}),
            })
    questions = _bundle([*local, *review_questions])
    gate["人に聞く"] = len({q["番号"] for q in [*inherited, *questions] if q["状態"] in PENDING})
    gate["測定"].update({"仮": gate["仮"], "人に聞く": gate["人に聞く"], "手拾い": gate["手拾い"]})

    prior_answers = question_result.get("人の答え", {})
    appendix = check_result.get("帳票の付録") or question_result.get("帳票の付録") or {}
    if models:
        if gate["門"] != gates.GO:
            for model in models.values():
                if not model["表紙"]["頁上の印"]:
                    model["表紙"]["頁上の印"] = "確定していない（確認待ち）"
        models["社内向け"].update(
            {
                "質問と答え": _question_appendix(
                    [*question_result.get("questions", ()), *questions],
                    {**prior_answers, **accepted},
                    _earlier_answers(upstream_stages, current, removed),
                    question_result.get("答えで閉じた問い", ()),
                ),
                "参考": _reference(appendix.get("参考の一覧", ())),
                "段ごとの門の数": stage_measurements,
                "小口の内訳": listing,
            }
        )
    if gate["門"] == gates.STOP:
        models = None
    files = _write_reports(models, out)
    distribution = Counter(row["状態"] for row in quantities)
    reasons.update({f"欄が不足・{key}": count for key, count in missing.items()})
    reasons.update(dict(gate["上流がずれる原因"]))
    reasons.update(q["理由"] for q in review_questions if q["状態"] in PENDING)
    proof_row = _record(
        "S11-proof",
        "11-1b",
        "手拾いの一覧",
        proof,
        "不明" if proof["不足"] else "確定",
        "証明に足りない欄がある" if proof["不足"] else "手拾いの証明を確かめた",
        refs=list(dict.fromkeys([*proof["不足"], *(r["番号"] for r in proof["一覧"]),
                               *(check["回答の記録"] or check["問いの番号"] for check in manual_audit.values())])),
    )
    model_row = _record(
        "S11-reports",
        "11-2",
        "帳票の表紙と明細",
        {"行": len(quantities), "合計": models["社内向け"]["合計"] if models else None,
         "数量を保留した部材": list(held_members)},
        "不明" if models is None else "仮" if models["社内向け"]["表紙"]["頁上の印"] else "確定",
        "手拾いの証明を待つため帳票の発行を保留した" if proof["不足"] else
        "門で停止し帳票の発行を保留した" if models is None else
        "部材の数量から二種類の帳票を組んだ",
        refs=[proof_row["番号"], *(r["番号"] for r in quantities), *held_members],
    )
    file_row = _record(
        "S11-report-form",
        "11-3",
        "帳票の形",
        files,
        model_row["状態"],
        model_row["理由"],
        refs=(model_row["番号"], gate_row["番号"]),
    )
    steps = {
        "11-1": [r for r in quantities if r["手"] == "11-1"],
        "11-1b": [*(r for r in quantities if r["手"] == "11-1b"), proof_row],
        "11-2": [model_row],
        "11-2b": [audited.record, *([audited.reread_record] if audited.reread_record else [])],
        "11-3": [file_row, *listing, *end_checks],
        "11-門": [gate_row],
    }
    measured = {
        "段": "S11",
        "門": gate["門"],
        "帳票の候補行": len(quantities),
        "数量を保留した部材": len(held_members),
        "帳票の発行行": len(models["社内向け"]["明細"]) if files else 0,
        "帳票の行": {state: distribution[state] for state in STATES},
        "帳票のファイル": files,
        "決まらない理由": dict(reasons),
        "不足した欄": dict(missing),
        "前の段に足りない欄の件数": sum(missing.values()),
        "束ねる前の人への問い": sum(q["状態"] in PENDING for q in (*local, *review_questions)),
        "人への問い": gate["人に聞く"],
        "前の段の未回答": len(inherited),
        "測定": gate["測定"],
        "流し直した数量": recalculated,
        "質問の条件": {"Q12": {"評価": 1, "呼び出し": audited.record.get("今回の呼び出し", 0)}},
    }
    return {
        "gate": gate,
        "records": [r for rows in steps.values() for r in rows],
        "questions": questions,
        "手ごとの記録": steps,
        "測定": measured,
        "数量": quantities,
        "計算の入力の指紋": signatures,
        "計算記録の版": CALCULATION_RECORD_VERSION,
        "計算の途中の記録": cached,
        "手拾い": proof,
        "帳票": models,
        "帳票のファイル": files,
        "帳票の掲載行": listing,
        "小口の帳票照合": end_checks,
        "帳票の区分比較": comparison_status,
        "審査": audited.record,
        "審査の回答履歴": _review_answer_history(previous_result, review_questions),
        "棚": list(shelves.values()),
        "人の答え": {**prior_answers, **accepted},
        "答えで閉じた問い": sorted(
            q["番号"] for q in (*local, *review_questions) if q["状態"] == "閉じた"
        ),
        "審査から戻す段": audited.review_from,
        "戻す手": [
            *([{
                "段": audited.review_from,
                "根拠の記録": audited.record["番号"],
                "頼った値": list(dict.fromkeys(
                    n for finding in findings
                    for n in [finding.get("番号"), *finding.get("頼った値", ())] if n
                )),
            }] if audited.review_from else []),
            *repair_routes,
        ],
        "帳票の段別測定": stage_measurements,
    }
