"""7-1〜7-3。根拠のある高さだけを同じ基準で引き算する。"""

from __future__ import annotations

import hashlib
import json
import math
import re
from copy import deepcopy
from decimal import Decimal

from . import ai_roles, gates, s0_intake, s2_levels
from .question_payload import Question, answer_schema, is_unknown, prompts, shape_problem

_NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
_POINT = r"(?:B[0-9]+|[0-9]+|R|PH[0-9]*)?(?:FL|SL)|(?:設計|S)?GL|K?BM"
_LEVEL = re.compile(rf"(?P<base>{_POINT})?(?:(?P<sign>[+\-±])?(?P<number>{_NUMBER})(?:MM)?)?")
ABSOLUTE = "高さ_1階基準_mm"
TOP = "天端_1階基準_mm"
BOTTOM = "下端_1階基準_mm"


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def positive(value):
    return finite(value) and value > 0


def difference(left, right):
    """図の十進表記を引き、二進小数の誤差を照合に持ち込まない。"""
    if type(left) is int and type(right) is int:
        return left - right
    return float(Decimal(str(left)) - Decimal(str(right)))


def fields(row):
    value = (row or {}).get("値")
    return value if isinstance(value, dict) else {}


def usable(value, row):
    return value if finite(value) and (row or {}).get("状態") in ("確定", "仮") else None


def confirmed(rows):
    return all(row and row["状態"] == "確定" for row in rows)


def record_refs(rows):
    return list(dict.fromkeys(row["番号"] for row in rows if row is not None))


def scope_values(row):
    value = fields(row)
    scope = {key: value[key] for key in ("棟", "図", "床の階") if value.get(key) is not None}
    floor = value.get("階識別子") or s2_levels.floor_identifier(value.get("床の階"))
    return {**scope, "階識別子": floor}


def make_record(number, step, target, value, state, source, rules, reason, *, anchor=None,
                refs=(), question=None, check=None, location=None):
    location = location or (anchor or {}).get("根拠の位置") or {}
    row = s0_intake.make_record(
        number, target, value, state, source, ("D16", "D73", *rules), reason,
        page=location.get("頁") or "建物", bbox_mm=location.get("bbox_mm"),
        bbox_pt=(location.get("紙の上の位置") or {}).get("bbox_pt"),
        depends=list(dict.fromkeys(refs)), question=question,
        check=check or ("通った" if state == "確定" else "未"),
    )
    return {**row, "段": "S7", "手": step}


def confirmation(anchor, step, reason, *, fields_to_enter=None, refs=(), division=None, candidates=()):
    location = (anchor or {}).get("根拠の位置") or {}
    content = fields(anchor)
    kind = "I1" if fields_to_enter else "I6"
    page = location.get("頁") or "建物"
    division = division or content.get("区分") or content.get("種類") or step
    scope = (content.get("棟"), page, division, kind, step, reason)
    key = hashlib.sha256(json.dumps(scope, ensure_ascii=False).encode()).hexdigest()[:16]
    number = f"Q-S7-{key}"
    target = anchor["番号"]
    if fields_to_enter:
        q = s0_intake.question(number, "高さ", target, "図の高さと寸法を mm で入力してください",
                               reason, candidates, "")
        q["受ける形"] = dict.fromkeys(fields_to_enter, "数値（mm）")
        q["対象ごとの候補"] = {target: list(candidates)}
    else:
        q = gates.review_question(number, "S7", step, target, reason)
    return {**q, "段": "S7", "手": step, "頁": page, "区分": division, "入力の型": kind,
            "対象の記録": [target], "頼った値": list(dict.fromkeys(refs))}


def group_questions(questions):
    """同じ頁・区分・理由の問いに、対象と根拠を消さずにまとめる。"""
    grouped = {}
    for q in questions:
        if q is None:
            continue
        if q["番号"] not in grouped:
            grouped[q["番号"]] = deepcopy(q)
            continue
        saved = grouped[q["番号"]]
        for key in ("対象の記録", "頼った値", "候補", "指摘"):
            if key in q:
                saved.setdefault(key, [])
                saved[key].extend(item for item in q[key] if item not in saved[key])
        saved["受ける形"].update(q["受ける形"])
        if "対象ごとの候補" in q:
            saved["対象ごとの候補"].update(q["対象ごとの候補"])
        if "行ごとの根拠の位置" in q:
            saved.setdefault("行ごとの根拠の位置", {}).update(q["行ごとの根拠の位置"])
    return list(grouped.values())


def _datum(text, floor):
    if text == "FL":
        return s2_levels.floor_identifier(floor)
    return s2_levels.point_name(text)


def _height(text, bases, floor, marker_base):
    if not isinstance(text, str):
        return None, None, "高さの文字がない"
    match = _LEVEL.fullmatch(s2_levels.norm(text))
    if not match or not any(match.groups()):
        return None, None, "高さの文字を解釈できない"
    name, sign, digits = match.group("base", "sign", "number")
    if name and digits and not sign:
        return None, None, "高さの差に符号がない"
    base_name = name or (s2_levels.norm(marker_base) if marker_base else None)
    offset = float(digits.replace(",", "")) if digits else 0
    if not finite(offset) or (sign == "±" and offset):
        return None, None, "高さの差が一つに決まらない"
    if base_name is None:
        return None, None, "高さの基準が決まらない"
    datum = bases.get(_datum(base_name, floor))
    elevation = usable(fields(datum).get(ABSOLUTE), datum)
    if elevation is None:
        return None, datum, "高さの基準が決まらない"
    return difference(elevation, offset if sign == "-" else -offset), datum, None


def height_in_mm(text, bases, *, floor=None, marker_base=None):
    """1 階の床を原点とする実寸 mm。指定のない基準や曖昧な記号は不明。"""
    return _height(text, bases, floor, marker_base)[0]


def section_depth(section, *, part="断面"):
    dims = fields(section).get(part) or {}
    raw = dims.get("せい_mm", dims.get("せい")) if isinstance(dims, dict) else None
    return usable(raw, section) if positive(raw) else None


def end_values(member, bases, top, bottom, depth, listed, method):
    scope = scope_values(member)
    datum = bases.get(scope["階識別子"])
    elevation = usable(fields(datum).get(ABSOLUTE), datum)
    value = {**scope, TOP: top, BOTTOM: bottom, "せい_mm": depth, "リストのせい_mm": listed,
             "せいの出し方": method, "床の高さ_1階基準_mm": elevation,
             "天端の床からの高さ_mm": difference(top, elevation) if top is not None and elevation is not None else None,
             "下端の床からの高さ_mm": difference(bottom, elevation) if bottom is not None and elevation is not None else None}
    return value, datum


def member_height(member, section, mark, bases, *, part="断面", marker_base=None, basis_source=None,
                  basis_exhausted=False):
    """対応づけ済みの記号を読んで、両端とリストのせいを照合する。"""
    notation = fields(mark)
    floor = scope_values(member)["階識別子"]
    texts = [notation.get(key) for key in ("天端", "下端")]
    matches = [_LEVEL.fullmatch(s2_levels.norm(text)) for text in texts if isinstance(text, str)]
    implicit = any(match and not match.group("base") for match in matches)
    basis_source = basis_source if implicit else None
    reads = [_height(text, bases, floor, marker_base) if text else (None, None, None) for text in texts]
    (top, top_datum, top_issue), (bottom, bottom_datum, bottom_issue) = reads
    depth = section_depth(section, part=part)
    method = "天端と下端の差"
    if depth is not None and not (top_issue or bottom_issue):
        if top is not None and bottom is None:
            bottom, method = difference(top, depth), "リストから補った"
        elif bottom is not None and top is None:
            top, method = difference(bottom, -depth), "リストから補った"
    measured = difference(top, bottom) if top is not None and bottom is not None else None
    value, floor_datum = end_values(member, bases, top, bottom, measured, depth, method)
    sources = [member, section, mark, basis_source, top_datum, bottom_datum, floor_datum]
    refs = record_refs(sources)
    issues = (top_issue, bottom_issue)
    no_basis = ("高さの基準が決まらない" in issues or
                usable(fields(floor_datum).get(ABSOLUTE), floor_datum) is None)
    independent = all(texts) and method != "リストから補った"
    verified = independent and depth is not None and measured == depth
    used = [member, section, mark, *(r for r in (basis_source, top_datum, bottom_datum, floor_datum) if r)]
    state = "確定" if verified and not no_basis and confirmed(used) else "仮" if top is not None or bottom is not None else "不明"
    question = None
    if no_basis:
        state = "不明"
        reason = "高さの基準を決めてから記号を結び直す"
        if basis_exhausted:
            question = confirmation(member, "7-1", reason, fields_to_enter=(ABSOLUTE,), refs=refs)
        else:
            value["戻す手"] = "2-10b"
        if depth is not None and top is None and bottom is None and not any(texts):
            value.update({"せい_mm": depth, "せいの出し方": "リストのせい（高さの記号は未照合）"})
            state = "仮"
        value["基準の記録"] = record_refs([top_datum, bottom_datum, floor_datum])
        required = [_datum(match.group("base") or marker_base, floor)
                    for match in matches if match and (match.group("base") or marker_base)]
        value["不足する高さの基準"] = list(dict.fromkeys(
            name for name in [*required, floor]
            if name and usable(fields(bases.get(name)).get(ABSOLUTE), bases.get(name)) is None
        ))
    elif method == "リストから補った":
        reason = "片方の記号とリストから高さを仮に出した。残る端を断面で確かめる"
        value["戻す手"] = "7-2"
    elif any(issues) or not any(texts) or (measured is not None and not verified and depth is not None):
        reason = "記号を部材の高さに結べないか、天端と下端の差がリストと合わない"
        value["戻す手"] = "7-2"
    elif depth is None:
        reason = "リストのせいが決まらない"
        question = confirmation(member, "7-1", reason, fields_to_enter=("リストのせい_mm",), refs=refs)
    else:
        reason = "両端の差をリストのせいと照らした"
        if state != "確定":
            reason += "。仮の入力を引き継いだ"
    check = "通った" if verified else "通らない" if independent and measured is not None and depth is not None else "未"
    drawing = (mark or member).get("根拠の位置") or {}
    location = {**drawing, "bbox_mm": (member.get("根拠の位置") or {}).get("bbox_mm")}
    row = make_record(f"{member['番号']}-S7-ends", "7-1", "部材の高さ", value, state, "文字",
                      ("D30", "D9"), reason, location=location, refs=refs,
                      question=question["番号"] if question else None, check=check)
    return row, question


def column_height(column, lower, upper, beam_section, *, alternatives=(), part="断面"):
    """柱の上にあることが確かめられた梁のリスト候補を受け取る。"""
    lo, hi = (usable(fields(row).get(ABSOLUTE), row) for row in (lower, upper))
    storey = difference(hi, lo) if lo is not None and hi is not None else None
    depth = section_depth(beam_section, part=part)
    fallback = depth is None or beam_section["状態"] != "確定"
    candidates = [(section_depth(row, part=part), row) for row in alternatives] if fallback else []
    candidates = [(size, row) for size, row in candidates if size is not None]
    if fallback and depth is not None:
        candidates.append((depth, beam_section))
    if candidates:
        depth = max(size for size, _ in candidates)
    height = difference(storey, depth) if storey is not None and depth is not None else None
    valid = positive(height)
    sources = [column, lower, upper, beam_section, *(row for _, row in candidates)]
    refs = record_refs(sources)
    if valid and not fallback and confirmed(sources):
        state, reason, missing = "確定", "階高から上の階の梁のリストのせいを引いた", []
    else:
        state = "仮" if valid else "不明"
        if not positive(storey):
            reason, missing = "柱の階高が決まらない", ["階高_mm"]
            if depth is None:
                missing.append("上の梁のせい_mm")
        elif depth is None:
            reason, missing = "柱の上の梁のせいが決まらない", ["上の梁のせい_mm"]
        elif not valid:
            reason, missing = "階高から梁のせいを引いた高さが正にならない", ["階高_mm", "上の梁のせい_mm"]
        elif fallback:
            reason, missing = "柱の上の梁が一つに決まらず、確認できた候補の最大のせいを仮に使った", ["上の梁のせい_mm"]
        else:
            reason, missing = "階高か梁のせいが仮", ["階高_mm", "上の梁のせい_mm"]
    lower_floor = fields(lower).get("階識別子") or s2_levels.floor_identifier(
        fields(column).get("柱の階") or fields(column).get("階識別子") or fields(column).get("床の階"))
    value = {**scope_values(column), "階識別子": lower_floor, "階高_mm": storey, "上の梁のせい_mm": depth,
             "柱の高さ_mm": height if valid else None, "床の高さ_1階基準_mm": lo,
             "天端の床からの高さ_mm": height if valid and lo is not None else None,
             "下端の床からの高さ_mm": 0 if lo is not None else None,
             TOP: difference(lo, -height) if lo is not None and valid else None, BOTTOM: lo}
    options = [{key: value[key] for key in missing if value[key] is not None}] if missing else []
    q = confirmation(column, "7-3", reason, fields_to_enter=missing, refs=refs, division="柱",
                     candidates=[item for item in options if item]) if missing else None
    row = make_record(f"{column['番号']}-S7-height", "7-3", "柱の高さ", value, state,
                      "リスト", ("D10", "D30", "D9"), reason, anchor=column, refs=refs,
                      question=q["番号"] if q else None,
                      check="通った" if valid else "通らない" if height is not None else "未")
    return row, q


def section_request(member, section, *, crops, literal=None, evidence=(), part="断面", step="7-2"):
    """切り出しの取得と送信は呼出側。crops は対象を色で示す Crop の並び。"""
    symbol = fields(member).get("符号") or member["対象"]
    evidence = tuple(evidence)
    drawing = (evidence[0] if evidence else member)["根拠の位置"].get("頁") or "建物"
    return Question("Q10", f"Q10-{member['番号']}-{step}", member["対象"], drawing,
                    crops=tuple(crops), literal=dict(literal or {}), shown={"符号": symbol},
                    depends=tuple(record_refs([member, section, *evidence])),
                    checks={"list_depth_mm": section_depth(section, part=part)}, stage="S7", step=step)


def answer_attempt(request, answer, problem):
    system, user = prompts(request)
    instructions = ai_roles.spec(request.qid)["prompt"] if request.qid == "Q11" else ""
    spec = ai_roles.spec(request.base)
    prompt = ai_roles._read("Q10-floor.md") if request.base == "Q10" and request.step == "7-4" else spec["prompt"]
    version = hashlib.sha256(f"{system}\n{prompt}\n{instructions}".encode()).hexdigest()
    crops = request.reread_crops if request.qid == "Q11" else request.crops
    return {"番号": request.number, "型": request.qid, "指示文の版": version,
            "見せた資料": {"問いの文": user, "読み直しの指示": instructions, "図番": request.drawing,
                        "切り出し": [{"頁": crop.page, "bbox_紙pt": crop.box_pt, "印_紙pt": crop.marks}
                                 for crop in crops]},
            "頼った値": list(request.depends), "答え": deepcopy(answer), "形": problem, "採った": False}


def accept_section(request, answer, member, section, bases, *, default_top=None, part="断面",
                   marker_base=None, basis_source=None, retried_shape=False, attempts=()):
    """Q10 の答えを受け、次に必要な試行か、高さと確認待ちを返す。"""
    problem = shape_problem(request, answer, answer_schema("Q10"))
    trace = [*attempts, answer_attempt(request, answer, problem)]
    if problem and not retried_shape and not any(item["番号"] == request.number for item in attempts):
        return {"次": request, "記録": None, "問い": None, "試行": trace}

    depth = section_depth(section, part=part)
    mismatch = False
    result = None
    anchor = member
    if request.crops:
        crop = (request.reread_crops if request.qid == "Q11" and request.reread_crops else request.crops)[0]
        anchor = {**member, "根拠の位置": s0_intake.evidence_location(
            request.drawing, crop.marks[0] if crop.marks else None,
            bbox_mm=(member.get("根拠の位置") or {}).get("bbox_mm"))}
    if not problem and not is_unknown("Q10", answer):
        top_text, bottom_text, stated_depth = (answer[key] for key in ("天端", "下端", "せい"))
        if top_text is not None and bottom_text is not None:
            mark = {**anchor, "値": {"天端": top_text, "下端": bottom_text}}
            result, _ = member_height(member, section, mark, bases, part=part, marker_base=marker_base,
                                      basis_source=basis_source)
            measured = result["値"]["せい_mm"]
            mismatch = measured is None or measured != depth or (stated_depth is not None and measured != stated_depth)
        else:
            mismatch = top_text is not None or bottom_text is not None or depth is None or stated_depth != depth
        if mismatch and request.qid != "Q11":
            trace[-1]["検算"] = "断面の答えがリストまたは高さの基準と合わない"
            return {"次": request.for_reread(answer), "記録": None, "問い": None, "試行": trace}

    refs = [*request.depends, *((result or {}).get("頼った値", ()))]
    if result and not mismatch and result["状態"] == "確定":
        value, state, reason, q, check = result["値"], "確定", "断面の両端の差がリストのせいと合った", None, "通った"
    else:
        preserved = result and not mismatch and not problem
        default = usable(fields(default_top).get(ABSOLUTE), default_top)
        if preserved:
            value = {key: v for key, v in result["値"].items() if key != "戻す手"}
        else:
            bottom = difference(default, depth) if default is not None and depth is not None else None
            value, datum = end_values(member, bases, default, bottom, depth, depth,
                                      "高さ台帳の既定とリスト" if bottom is not None else "リスト")
            refs.extend(record_refs([default_top if default is not None else None, datum]))
        state = "仮" if depth is not None or preserved else "不明"
        reason = problem or "断面から両端を確定できない。リストのせいと使える高さの候補を残した"
        check = "通らない" if mismatch else "未"
        q = confirmation(member, "7-1", reason, fields_to_enter=(TOP, BOTTOM), refs=refs,
                         candidates=[{key: value[key] for key in (TOP, BOTTOM) if value[key] is not None}]
                         if any(value[key] is not None for key in (TOP, BOTTOM)) else ())
    trace[-1]["検算"] = check
    trace[-1]["採った"] = state == "確定"
    trace[-1]["頼った値"] = list(dict.fromkeys(refs))
    row = make_record(f"{member['番号']}-S7-ends", request.step, "部材の高さ", value, state,
                      f"AI:{request.qid}", ("D14", "D30", "D54", "D9"),
                      reason, anchor=anchor, refs=refs, question=q["番号"] if q else request.number, check=check)
    row.update({"AI の答え": trace[-1]["答え"], "AI の試行": trace,
                "AI の問い": {"番号": request.number, "型": request.qid,
                             "状態": "閉じた" if state == "確定" else "人の確認待ち"}})
    if request.qid == "Q11" and state == "確定":
        row["差し替え"] = {"前の答え": deepcopy(request.previous), "前の問い": request.number.removesuffix("-Q11")}
    phrases = {key: answer[key] for key in ("天端", "下端") if state == "確定" and answer[key] is not None}
    row["意味の候補"] = [{"言い回し": text, "種類": "高さの記号", "状態": "候補"}
                       for text in dict.fromkeys(phrases.values())]
    return {"次": None, "記録": row, "問い": q, "試行": trace}
