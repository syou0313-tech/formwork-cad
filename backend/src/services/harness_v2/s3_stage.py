"""リスト、注記、伏図の符号を照合する段。幾何を決める前は文字と根拠を渡す。"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from collections import Counter, defaultdict

from . import ai_roles, gates
from . import s0_intake as s0
from . import s1_page_roles as s1
from . import s2_foundation as foundation
from . import s2_grid as grid
from . import s2_levels as levels
from . import s3_lists as lists

_EXIT = "伏図の符号が全部リストか既定の部材にある"
_DEFAULT_LEAD = r"(?:特記|指示|指定)(?:なき|無き|のない|の無い|なし|無し)"
_NOTE_KIND = {
    "床版": "スラブ",
    "床": "スラブ",
    "土間": "スラブ",
    "壁": "壁",
    "小梁": "小梁",
    "大梁": "大梁",
    "梁": "梁",
    "スラブ": "スラブ",
    "柱": "柱",
    "基礎": "基礎",
}
_DIM_FIELDS = {
    k: f"{k}_mm" for k in ("幅", "せい", "厚さ", "端部の長さ", "中央の長さ", "内法の長さ")
}
_MEMBER = re.compile(r"^(FG|FB|F|B|G|C|S|W|CW|EW|SB|CS|CG|CB|P)[0-9]", re.IGNORECASE)
_RAISE_OR_DROP = re.compile(r"[(（][-+−]?\d+(?:\.\d+)?[)）]$")
_NO_DEFAULT = "既定の部材ではない"
_ACCEPT_DEFAULT = "この読みでよい"
_TYPE_DEFAULT = "どれでもない（入力する）"


def _positive(value):
    return lists._positive_number(value)


def _dimension_mm(value):
    if isinstance(value, list):
        return [_dimension_mm(row) for row in value]
    if isinstance(value, dict):
        return {_DIM_FIELDS.get(k, k): _dimension_mm(v) for k, v in value.items()}
    return value


def _question(number, step, target, ask, reason, page, *, form, options=(), box=None):
    item = s0.question(number, "確認", target, ask, reason, options, f"{target}に頼る値")
    item.update(
        {
            "段": "S3",
            "手": step,
            "入力の型": form,
            "頁": page,
            "見せる図": {"頁": page, "bbox_紙pt": box},
        }
    )
    return item


def _ask(role, qid, request, validate, wider):
    """型の再試行と検算後の読み直しを区別し、各原回答を保存する。"""
    from .question_payload import is_unknown

    attempts = []
    verify = getattr(role, "verify", None)
    for active in (qid, "Q11"):
        draft = (
            request
            if active == qid
            else {
                **request,
                **wider,
                "型": "Q11",
                "元の型": qid,
                "読み直し": True,
                "番号": f"Q11-{request['番号']}",
                "読み直しの型": ai_roles.spec("Q11")["prompt"],
            }
        )
        for trial in (1, 2):
            try:
                answer = role({**draft, "試行": trial})
            except Exception as error:
                answer = {"失敗": type(error).__name__}
            shape, check = validate(answer)
            if verify and not shape:
                verdict = "通らない" if check else "未" if is_unknown(qid, answer) else "通った"
                if verify(draft, answer, verdict, check) == "通らない" and not check:
                    check = "元の答えと読み直しの答えが食い違う"
            attempts.append(
                {
                    "型": active,
                    "番号": draft["番号"],
                    "試行": trial,
                    "答え": answer,
                    "形": shape,
                    "検算": check,
                }
            )
            if not shape or getattr(role, "checks_shape", False):
                break
        if shape or not check or is_unknown(qid, answer):
            break
    return (answer if not (shape or check) else None), attempts


def _section_kind(value):
    kind = value.get("部材の種類")
    if kind in ("スラブ", "壁", "柱", "基礎", "梁", "小梁", "大梁", "鉄骨"):
        return kind
    return symbol_kind(value.get("符号") or "")


def symbol_kind(symbol):
    found = _MEMBER.match(symbol)
    kind = found[1].upper() if found else ""
    if kind in ("C",):
        return "柱"
    if kind in ("F", "P"):
        return "基礎"
    if kind in ("W", "CW", "EW"):
        return "壁"
    if kind in ("S", "CS", "SB"):
        return "スラブ"
    if kind in ("B", "CB"):
        return "小梁"
    if kind in ("FG", "FB", "G", "CG"):
        return "大梁"
    return None


def _matching_sections(sections, symbol, kind=None):
    compatible = {"大梁": {"大梁", "梁"}, "小梁": {"小梁", "梁"}, "梁": {"梁", "大梁", "小梁"}}
    symbol = lists._norm(symbol)
    return [
        r
        for r in sections
        if r["値"]["符号"].upper() == symbol
        and (not kind or _section_kind(r["値"]) in compatible.get(kind, {kind}))
    ]


def _default_dimensions(text, kind):
    if not isinstance(text, str):
        return None
    normalized = lists._norm(text)
    if kind in ("壁", "スラブ"):
        normalized = re.sub(r"^(?:THK[.=]?|T[=:]?|厚さ|厚)", "", normalized)
        value = lists._number(normalized)
        return {"厚さ": value} if type(value) is int else None
    dimensions = lists._number(normalized)
    return dict(zip(("幅", "せい"), dimensions)) if isinstance(dimensions, tuple) else None


def _parse_default(original):
    matched = re.search(
        rf"(?:{_DEFAULT_LEAD})(?P<kind>{'|'.join(_NOTE_KIND)})(?:の断面|の寸法|の厚さ)?(?:は|を|=|：|:)"
        rf"(?P<value>.+?)(?:とする|による)?[。.;；]?$",
        s1.norm(original),
        re.IGNORECASE,
    )
    if not matched:
        return None
    kind = _NOTE_KIND[matched["kind"]]
    value = matched["value"].strip()
    dimensions = _default_dimensions(value, kind)
    tokens = lists._symbol_tokens(value)
    if not dimensions and len(tokens) != 1:
        return None
    return {
        "部材": kind,
        "範囲": s1.norm(original)[: matched.start()].strip("、,：: "),
        "符号": None if dimensions else tokens[0].upper(),
        "断面": dimensions,
        "原文": original,
    }


def _bind_default(proposal, source, sections):
    value = {
        **proposal,
        "棟": source.get("棟"),
        "適用図": source.get("適用図"),
        "階": s1.floors_of(proposal["範囲"], s1.load_synonyms()),
        "注記の図": source.get("図"),
    }
    linked = (
        _matching_sections(sections, value.get("符号"), value["部材"]) if value.get("符号") else []
    )
    value["断面の記録"] = [r["番号"] for r in linked]
    return value, linked


def read_defaults(sources, sections, *, judge=None, answers=None, meanings=()):
    """3-6。注記の辞書と、原文と照合済みの判断役の候補を台帳に残す。"""
    specification = ai_roles.spec("Q6")
    records, ledger, questions, learned = [], [], [], []
    calls = 0
    work = []
    for source in sources:
        original = source["原文"]
        entry = next((row for row in meanings
                      if row.get("言い回し") == original and row.get("状態") == "確定"
                      and (not row.get("適用図") or source.get("図") in row["適用図"])
                      and (not row.get("注記の番号") or row["注記の番号"] == source["番号"])), None)
        remembered = entry["意味"] if entry else None
        if remembered is None and not (re.search(_DEFAULT_LEAD, s1.norm(original))
                or source.get("既定の候補") or source.get("注記の範囲")
                or any(kind in original for kind in _NOTE_KIND) and re.search(r"原則|通常|共通|記載|別記|全般", original)):
            continue
        number = f"S3-{source['番号']}-default"
        parsed = remembered or _parse_default(original)
        request = None
        if not parsed and judge is not None:
            request = {
                "型": "Q6", "番号": f"Q6-{number}", "役": specification["role"],
                "問い": specification["prompt"], "答えの型": specification["answer"],
                "選択肢": specification["choices"],
                "資料": {k: v for k, v in source.items() if k != "読み直し資料"},
            }
            if getattr(judge, "prefetch", None):
                judge.prefetch(request)
        work.append((source, original, entry, remembered, number, parsed, request))
    for source, original, entry, remembered, number, parsed, request in work:
        previous_question = (entry or {}).get("問いの番号")
        previous_answer = (answers or {}).get(previous_question)
        confirmed_here = bool(entry and entry.get("注記の番号") == source["番号"]
                              and isinstance(previous_answer, dict))
        if remembered == {"対象外": True}:
            target = entry["根拠の記録"] if confirmed_here else number
            proof = [source.get("記録番号", source["番号"])] if confirmed_here else (
                [entry["根拠の記録"]] if entry["根拠の記録"] else [])
            why = "人が注記を対象外と確かめた"
            if confirmed_here:
                q = _question(previous_question, "3-6", target, "この注記を使うか確かめてください", why,
                              source["頁"], form="I3", options=[_NO_DEFAULT], box=source.get("範囲_紙pt"))
                q.update({"状態": "閉じた", "答え": previous_answer})
                questions.append(q)
                learned.append(entry)
            records.append(lists._record(target, "注記の適用なし", {"原文": original, "対象外": True},
                                         "確定", "人", why, source["頁"],
                                         depends=proof, bbox=source.get("範囲_紙pt"),
                                         question=previous_question if confirmed_here else None, check="通った",
                                         rules=("D16", "D19", "D41")))
            continue
        proposals = [parsed] if parsed else []
        attempts = []
        if request is not None:
            def validate(answer):
                shape = ai_roles.shape_problem("Q6", answer)
                if shape:
                    return shape, None
                for row in answer["既定"]:
                    if not row["原文"].strip() or row["原文"] not in original:
                        return "原文が注記に一字一句ない", None
                    if row["範囲"] and row["範囲"] not in row["原文"]:
                        return "適用範囲が原文にない", None
                    if bool(row["符号"]) == bool(row["断面"]):
                        return "符号か断面を一つ指定してください", None
                    if row["断面"] and (
                        row["断面"] not in row["原文"]
                        or not _default_dimensions(row["断面"], row["部材"])
                    ):
                        return "断面の書き写しを確かめられない", None
                    if row["符号"] and (
                        row["符号"] not in row["原文"]
                        or not _matching_sections(sections, lists._norm(row["符号"]), row["部材"])
                    ):
                        return None, "符号が対象のリストで確かめられない"
                return None, None

            wider = {**request["資料"], **source.get("読み直し資料", {})}
            answer, attempts = _ask(judge, "Q6", request, validate, {"資料": wider})
            calls += len(attempts)
            if answer is not None:
                proposals = [
                    {
                        **row,
                        "符号": lists._norm(row["符号"]) if row["符号"] else None,
                        "断面": _default_dimensions(row["断面"], row["部材"]),
                    }
                    for row in answer["既定"]
                ]
        for index, candidate in enumerate(proposals or [None], 1):
            target = entry["根拠の記録"] if confirmed_here else f"{number}-{index}"
            question = previous_question if confirmed_here else f"Q-{target}"
            q = None
            linked = []
            value = {"原文": original}
            if candidate is not None:
                value, linked = _bind_default(candidate, source, sections)
            undecided = candidate is None or (candidate.get("符号") and not linked)
            state = "不明" if undecided else "仮" if attempts else "確定"
            origin = "AI:Q6" if attempts else "注記"
            why = (
                "注記の原文と適用範囲を照合した"
                if state == "確定"
                else (
                    "注記の言い回しまたはリストの符号が決まらない"
                    if undecided
                    else "人が注記の読みを確認するまで候補"
                )
            )
            if confirmed_here and state == "確定":
                origin, why = "人", "人が注記を確認した"
                q = _question(question, "3-6", target, "この注記を使うか確かめてください", why,
                              source["頁"], form="I3", options=[_ACCEPT_DEFAULT], box=source.get("範囲_紙pt"))
                q.update({"状態": "閉じた", "答え": previous_answer})
                questions.append(q)
                learned.append(entry)
            if state != "確定":
                q = _question(
                    question,
                    "3-6",
                    target,
                    "符号のない部材にどの断面を使いますか",
                    why,
                    source["頁"],
                    form="I3",
                    options=[_ACCEPT_DEFAULT, _NO_DEFAULT, _TYPE_DEFAULT]
                    if candidate
                    else [_NO_DEFAULT, _TYPE_DEFAULT],
                    box=source.get("範囲_紙pt"),
                )
                submitted = (answers or {}).get(question)
                if isinstance(submitted, dict):
                    chosen = submitted.get("選んだ")
                    typed = submitted.get("文字")
                    if chosen == _TYPE_DEFAULT and isinstance(typed, str):
                        corrected = _parse_default(typed)
                        if corrected:
                            value, linked = _bind_default(
                                {**corrected, "原文": original}, source, sections
                            )
                            if value.get("断面") or linked:
                                chosen = _ACCEPT_DEFAULT
                                undecided = False
                    if (chosen == _ACCEPT_DEFAULT and not undecided) or chosen == _NO_DEFAULT:
                        q.update({"状態": "閉じた", "答え": submitted})
                        origin, state, why = "人", "確定", "人が注記を確認した"
                        if chosen == _NO_DEFAULT:
                            value = {"原文": original, "対象外": True}
                        keys = ("部材", "符号", "断面", "範囲", "原文")
                        learned.append({"種類": "既定の部材", "言い回し": original,
                                        "意味": {"対象外": True} if chosen == _NO_DEFAULT else
                                        {k: value.get(k) for k in keys},
                                        "状態": "確定", "根拠の記録": target,
                                        "問いの番号": question, "注記の番号": source["番号"],
                                        "適用図": [source["図"]] if source.get("図") else []})
                questions.append(q)
            record = lists._record(
                target,
                "注記の既定の部材",
                value,
                state,
                origin,
                why,
                source["頁"],
                bbox=source.get("範囲_紙pt"),
                check="通った" if state == "確定" else "未",
                depends=[source.get("記録番号", source["番号"]), *[r["番号"] for r in linked]],
                question=question if q else None,
                rules=("D13", "D16", "D41", "D54"),
            )
            if attempts:
                record.update(
                    {
                        "AI の試行": attempts,
                        "AI の答え": attempts[-1]["答え"],
                        "AI の問い": [a["番号"] for a in attempts],
                    }
                )
            records.append(record)
            if value.get("部材") and state in ("仮", "確定"):
                ledger.append(record)
    return {"台帳": ledger, "records": records, "questions": questions, "呼んだ回数": calls, "意味の辞書": learned}


def _applies(rule, subject):
    if rule.get("棟") and rule["棟"] != subject.get("棟"):
        return False
    if rule.get("階") and subject.get("床の階") not in rule["階"]:
        return False
    if rule.get("適用図") and rule["適用図"] != subject.get("図"):
        return False
    scope = rule.get("範囲") or ""
    return (
        not scope
        or scope in ("全体", "共通")
        or (_floor_only_scope(scope, rule["階"]) if rule.get("階") else False)
        or scope == subject.get("範囲")
    )


def _floor_only_scope(scope, floors):
    phrase = s1.norm(scope)
    for floor in floors:
        rank = s1.floor_rank(floor)
        aliases = [floor]
        if rank is not None and float(rank).is_integer():
            aliases.append(f"{int(rank)}F")
        for alias in aliases:
            phrase = phrase.replace(alias, "")
    return not phrase.strip("・、, /及びと")


def _section_hits(subject, sections, symbol, kind):
    hits = [r for r in _matching_sections(sections, symbol, kind)
            if all(not r["値"].get(key) or r["値"][key] == subject.get(field)
                   for key, field in (("棟", "棟"), ("適用図", "図")))]
    floor = subject.get("柱の階") if kind == "柱" else subject.get("床の階")
    by_floor = [r for r in hits if floor and r["値"].get("階") == floor]
    eligible = by_floor or ([] if kind == "柱" else [r for r in hits if r["値"].get("階") is None])
    if any(r["状態"] == "確定" for r in eligible):
        eligible = [r for r in eligible if not r.get("表の役目の確認待ち")]
    specificity = lambda r: (bool(r["値"].get("適用図")), bool(r["値"].get("棟")))
    best = max(map(specificity, eligible), default=None)
    eligible = [r for r in eligible if specificity(r) == best]
    original = subject.get("原文の符号") or subject.get("原文")
    if len(eligible) > 1 and isinstance(original, str):
        tokens = lists._symbol_tokens(re.sub(r"\([^()]*\)", "", s1.norm(original)))
        if len(tokens) == 1:
            exact = [r for r in eligible if r["値"].get("原文の符号") == tokens[0]]
            if exact:
                return exact
    return eligible


def _rule_thickness(subject, defaults, sections):
    out = []
    for rule in defaults:
        value = rule["値"]
        if value.get("部材") != subject["種類"] or not _applies(value, subject):
            continue
        if value.get("断面", None):
            out.append((value["断面"]["厚さ"], rule["状態"], [rule["番号"]]))
        elif value.get("符号"):
            for section in _section_hits(subject, sections, value["符号"], subject["種類"]):
                thickness = (section["値"].get("断面") or {}).get("厚さ")
                if _positive(thickness) and section["状態"] in ("確定", "仮"):
                    state = "確定" if rule["状態"] == section["状態"] == "確定" else "仮"
                    out.append((thickness, state, [rule["番号"], section["番号"]]))
    return out


def _one(thicknesses):
    if not thicknesses or len({row[0] for row in thicknesses}) != 1:
        return None
    return (
        thicknesses[0][0],
        "確定" if any(row[1] == "確定" for row in thicknesses) else "仮",
        list(dict.fromkeys(n for row in thicknesses for n in row[2])),
    )


def thicknesses(subjects, sections, defaults, *, answers=None, measurements=()):
    """3-7・3-8。一区画に使う厚さを一つに決め、食い違いまたは不足は人に聞く。"""
    subjects = [s for s in subjects if s.get("種類") in ("スラブ", "壁")]
    known, pending, questions = {}, [], []
    for subject in subjects:
        number, kind, symbol = subject["番号"], subject["種類"], subject.get("符号")
        drawing = subject.get("頁")
        section = _one(
            [
                (size, r["状態"], [r["番号"]])
                for r in _section_hits(subject, sections, symbol, kind)
                if r["状態"] in ("確定", "仮")
                and _positive(size := _dimension_mm(r["値"].get("断面") or {}).get("厚さ_mm"))
            ]
        )
        note_rows = _rule_thickness(subject, defaults, sections)
        note = _one(note_rows)
        lines = subject.get("線の間隔_mm")
        value = section if symbol else note
        origin = "リスト" if symbol else "注記"
        warning = None
        if section and any(abs(section[0] - row[0]) > 0 for row in note_rows):
            warning = "厚さが注記と食い違う。リストの厚さを採用"
        if (
            section
            and kind == "壁"
            and _positive(lines)
            and abs(section[0] - lines) > lists._SETTINGS["plan_tolerance_mm"]
        ):
            warning = "厚さが伏図の線の間隔と食い違う。リストの厚さを採用"
        if value is None and kind == "壁" and _positive(lines):
            value, origin = (lines, "仮", subject.get("頼った値", [])), "線"
            warning = warning or "壁の2本線の間隔を仮の厚さにした"
        if value is None or warning or value[1] == "仮":
            pending.append((subject, warning, drawing, note_rows))
        if value is not None:
            selected, state, refs = value
            known[number] = lists._record(
                f"{number}-thickness",
                number,
                {"厚さ_mm": selected, "階識別子": levels.floor_identifier(subject.get("床の階")),
                 "照合した厚さ_mm": {**({"リスト": section[0]} if section else {}),
                                     **{f"注記 {i}": row[0] for i, row in enumerate(note_rows, 1)},
                                     **({"線": lines} if _positive(lines) else {})}},
                state,
                origin,
                warning or "部材に厚さを一つ割り当てた",
                drawing,
                bbox=subject.get("bbox_紙pt"),
                depends=list(dict.fromkeys(value[2] + [n for row in note_rows for n in row[2]])),
                rules=("D8", "D13", "D16"),
            )
    by_number = {s["番号"]: s for s in subjects}
    measured = {row["番号"]: row for row in measurements}
    for subject, warning, drawing, note_rows in pending:
        number, kind = subject["番号"], subject["種類"]
        neighbours = []
        for n in subject.get("隣の部材", []):
            if n not in known or n not in by_number:
                continue
            other = by_number[n]
            if (
                not subject.get("床の階")
                or subject["床の階"] != other.get("床の階")
                or kind != other["種類"]
                or subject.get("棟") != other.get("棟")
            ):
                continue
            if kind == "壁" and (
                subject.get("角度") is None
                or other.get("角度") is None
                or abs((subject["角度"] - other["角度"] + 90) % 180 - 90) > grid.ANGLE_TOL_DEG
            ):
                continue
            neighbours.append(known[n])
        options = [known[number]["値"]["厚さ_mm"]] if number in known else []
        options.extend(r["値"]["厚さ_mm"] for r in neighbours)
        options.extend(row[0] for row in note_rows)
        if _positive(subject.get("線の間隔_mm")):
            options.append(subject["線の間隔_mm"])
        q = _question(
            f"Q-{number}-thickness",
            "3-7" if kind == "スラブ" else "3-8",
            number,
            "厚さを mm で入力してください",
            warning or "図面から厚さが一つに決まらない",
            drawing,
            form="I1",
            options=list(dict.fromkeys(options)),
            box=subject.get("bbox_紙pt"),
        )
        previous = known.get(number)
        submitted = (answers or {}).get(q["番号"])
        chosen = submitted.get("寸法_mm") if isinstance(submitted, dict) else None
        tolerance = lists._SETTINGS["plan_tolerance_mm"]
        trusted = previous["値"]["厚さ_mm"] if previous and previous["出どころ"] == "リスト" else None
        explanation = submitted.get("根拠") if isinstance(submitted, dict) else None
        evidence = subject.get("図面の厚さ_mm")
        independent = None
        if isinstance(explanation, dict) and isinstance(explanation.get("計測の記録"), str):
            independent = measured.get(explanation["計測の記録"])
        bounds = subject.get("bbox_紙pt")
        position = (independent or {}).get("根拠の位置", {})
        measured_value = (independent or {}).get("値") or {}
        measured_width = measured_value.get("厚さ_mm") if isinstance(measured_value, dict) else None
        measured_box = position.get("bbox_紙pt") or (position.get("紙の上の位置") or {}).get("bbox_pt")
        linked = (
            independent and independent.get("状態") == "確定" and independent.get("確かめ") == "通った"
            and independent.get("出どころ") in ("線", "検算") and isinstance(measured_value, dict)
            and measured_value.get("図") == subject.get("図")
            and subject.get("図") and explanation.get("頁") == position.get("頁") == drawing
            and all(isinstance(b, (tuple, list)) and len(b) == 4
                    and all(type(v) in (int, float) and math.isfinite(v) for v in b)
                    and b[0] < b[2] and b[1] < b[3] for b in (bounds, measured_box))
            and all(bounds[i] <= measured_box[i] and measured_box[i + 2] <= bounds[i + 2] for i in (0, 1))
            and explanation.get("bbox_紙pt") == measured_box and explanation.get("単位") == "mm"
            and _positive(measured_width) and _positive(chosen) and abs(chosen - measured_width) <= tolerance
        )
        confirmed = _positive(chosen) and (
            chosen == trusted or trusted is None and chosen in options
            or _positive(evidence) and chosen == evidence or not options and linked
        )
        q["受ける形"] = {"寸法_mm": "数", "単位": "mm",
                           "根拠": {"頁": "図番", "bbox_紙pt": "図面上の位置", "計測の記録": "照合した計測の番号", "単位": "mm"}}
        accepted = confirmed and submitted.get("単位", "mm") == "mm" and (not options or any(abs(chosen - n) <= tolerance for n in options) or chosen == evidence)
        if submitted is not None and not accepted:
            q["受けなかった答え"] = "図面・リスト・注記の厚さと桁を確かめ、根拠を指定してください"
        if accepted:
            q.update({"状態": "閉じた", "答え": submitted})
        if not previous or accepted:
            known[number] = lists._record(
                f"{number}-thickness",
                number,
                {
                    "厚さ_mm": chosen if accepted else None,
                    "照合した厚さ_mm": (previous or {}).get("値", {}).get("照合した厚さ_mm"),
                    "確認の根拠": explanation if accepted else None,
                    "階識別子": levels.floor_identifier(subject.get("床の階")),
                },
                "確定" if accepted else "不明",
                "人" if accepted else "読めない",
                q["理由"],
                drawing,
                bbox=subject.get("bbox_紙pt"),
                question=q["番号"],
                depends=list(dict.fromkeys([*subject.get("頼った値", ()),
                                              *(previous or {}).get("頼った値", ()),
                                              *[n for row in note_rows for n in row[2]],
                                              *[r["番号"] for r in neighbours],
                                              *([independent["番号"]] if accepted and linked else [])])),
                rules=("D13", "D16", "D35" if kind == "スラブ" else "D42"),
            )
            if accepted and previous:
                known[number]["差し替え"] = {"前の値": previous["値"], "前の状態": previous["状態"], "時刻": _now()}
        else:
            previous["問いの番号"] = q["番号"]
        questions.append(q)
    return {"採用": known, "records": list(known.values()), "questions": questions}


def thickness_handoff(shapes, sections, defaults, *, answers=None, measurements=()):
    """配置段の無符号の区画・壁を、符号付きと同じ厚さの処理へ渡す。"""
    subjects = [dict(r) for r in shapes]
    areas = defaultdict(list)
    for row in subjects:
        if row.get("bbox_mm") and row.get("床の階"):
            areas[row.get("棟"), row["床の階"], row["種類"]].append(row)
    tolerance = lists._SETTINGS["plan_tolerance_mm"]
    for rows in areas.values():
        for row in rows:
            a = row["bbox_mm"]
            near = []
            for other in rows:
                b = other["bbox_mm"]
                if row is other:
                    continue
                gaps = [max(a[i], b[i]) - min(a[i + 2], b[i + 2]) for i in range(2)]
                if min(gaps) < 0 and max(gaps) <= tolerance:
                    near.append(other["番号"])
            row["隣の部材"] = list(dict.fromkeys([*row.get("隣の部材", []), *near]))
    return thicknesses(subjects, sections, defaults, answers=answers, measurements=measurements)


def _wider_crop(box, raw):
    if not box:
        return {}
    dx, dy = [(b - a) * ai_roles.REREAD_CROP_MARGIN for a, b in zip(box[:2], box[2:])]
    wide = [box[0] - dx, box[1] - dy, box[2] + dx, box[3] + dy]
    return {
        "bbox_紙pt": wide,
        "周辺の文字": [w["text"] for w in s0._words_in(raw.words, wide)] if raw else [],
    }


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _plan_dimensions(question, observations, affected, *, depends=None):
    symbols = set(question["符号"])
    if len(symbols) != 1:
        return {}
    rows = [row for row in observations if row.get("符号") in symbols]
    rows = [r for r in rows if not affected or any(
        (not value.get("階") or r.get("柱の階" if _section_kind(value) == "柱" else "床の階") == value["階"])
        and (not value.get("棟") or value["棟"] == r.get("棟"))
        and (not value.get("適用図") or value["適用図"] == r.get("図"))
        for value in (record["値"] for record in affected)
    )]
    out = {}
    for key in ("幅", "せい", "厚さ"):
        field = f"{key}_mm"
        measured = [r for r in rows if _positive(r.get(field))]
        values = {r[field] for r in measured}
        if len(values) == 1:
            out[key] = next(iter(values))
            if depends is not None:
                depends.extend(r["番号"] for r in measured)
    return out


def answer_cells(read, raw_by_page, observations, reader):
    """3-5。升目の回答は対応する位置の断面だけに反映する。"""
    calls = 0
    section_by_id = {
        r["番号"]: r for r in read["records"] if isinstance(r.get("値"), dict) and "断面" in r["値"]
    }
    cell_by_id = {r["番号"]: r for r in read["records"]}
    work = []
    for question in list(read["questions"]):
        if question.get("型") != "Q5" or reader is None:
            continue
        affected = [section_by_id[k] for k in question["反映先"] if k in section_by_id]
        dependencies = []
        plan = _plan_dimensions(question, observations, affected, depends=dependencies)
        literal = (cell_by_id[question["頼った値"][0]]["値"] or "").strip()

        request = {**question, "文字データ": literal}
        work.append((question, affected, dependencies, plan, literal, request))
        if getattr(reader, "prefetch", None):
            reader.prefetch(request)
    for question, affected, dependencies, plan, literal, request in work:

        def validate(answer):
            try:
                candidate = lists.accept_q5(question, answer, plan_mm=plan)
            except ValueError as error:
                return str(error), None
            seen = answer["見えた文字"]
            if literal and lists._number(literal) and seen.strip() != literal:
                return "升目の文字と答えの原文が合わない", None
            return None, candidate["review"]["理由"] if candidate["review"] else None

        location = question["見せる図"]
        raw = raw_by_page.get(question.get("頁番号"))
        wider = _wider_crop(location["bbox_pt"], raw)
        answer, attempts = _ask(
            reader, "Q5", request, validate, {"見せる図": {**location, **wider, "bbox_pt": wider.get("bbox_紙pt", location["bbox_pt"])}}
        )
        calls += len(attempts)
        if answer is None:
            rejected = next((r["答え"] for r in reversed(attempts) if not r["形"]), None)
            answer = {"幅": None, "せい": None, "見えた文字": "", "根拠": ""}
        else:
            rejected = None
        accepted = lists.accept_q5(question, answer, plan_mm=plan)
        proof = accepted["record"]
        proof["AI の試行"] = attempts
        proof["AI の答え"] = attempts[-1]["答え"]
        proof["頼った値"] = list(dict.fromkeys([*proof["頼った値"], *dependencies]))
        if rejected is not None:
            proof["確かめ"] = "通らない"
            proof["理由"] = "読み直した答えも伏図と食い違う。独立して読んだ寸法だけを仮に残す"
        question.update(accepted["question"])
        if rejected is not None:
            question["答え"] = attempts[-1]["答え"]
        read["records"].append(proof)
        if accepted["review"]:
            read["questions"].append(accepted["review"])
        for target in affected:
            position = question.get("反映位置", {}).get(target["番号"])
            value = target["値"]
            if position and position not in ("端部", "中央", "共通"):
                slots = lists._position_slots(position)
                positioned = value.setdefault("位置ごとの断面", {})
                attached = {slot: positioned.setdefault(slot, {}) for slot in slots if slot}
                if None in slots:
                    value["断面"] = value.get("断面") or {}
                    attached["共通"] = value["断面"]
                # 位置別の値は保持する。両側の形や長さは揃った時点で別に検算する。
                current = {}
                before = {slot: dict(dimensions) for slot, dimensions in attached.items()}
                destinations = attached.values()
            elif position and position != "共通":
                value.setdefault(position, {})
                current = value[position]
                before = dict(current)
                destinations = (current,)
            else:
                current = value.get("断面") or {}
                value["断面"] = current
                before = dict(current)
                destinations = (current,)
            for dimensions in destinations:
                for key, n in proof["値"].items():
                    if n is not None:
                        dimensions.setdefault(key, n)
            target["頼った値"] = [*target["頼った値"], proof["番号"]]
            target["差し替え"] = {"前の値": before, "前の状態": target["状態"], "時刻": _now()}
            needed = {"厚さ"} if _section_kind(value) in ("スラブ", "壁") else {"幅", "せい"}
            waiting = target.get("待っている升目の問い", [])
            ready = needed <= current.keys() and all(
                n == question["番号"]
                or any(
                    r.get("番号") == f"{n}-answer" and r.get("状態") == "確定"
                    for r in read["records"]
                )
                for n in waiting
            )
            if position in ("端部", "中央") and all(
                {"幅", "せい"} <= (value.get(part) or {}).keys() for part in ("端部", "中央")
            ):
                split = lists.beam_parts(
                    value["端部"],
                    value["中央"],
                    clear_span_mm=value.get("内法の長さ"),
                    end_mm=value.get("端部の長さ"),
                    middle_mm=value.get("明記された中央の長さ_mm", value.get("明記された中央の長さ")),
                    detail_conflicts=value.get("端部長さの候補", value.get("端部長さの候補_mm", ())),
                )
                value.update(split)
                position_states = target.setdefault("升目の確かめ", {})
                position_states[question["番号"]] = proof["状態"]
                verified = all(position_states.get(n) == "確定" for n in waiting)
                target.update({"状態": split["状態"] if verified else "仮",
                               "確かめ": split["確かめ"] if verified else proof["確かめ"]})
                value.update({"状態": target["状態"], "確かめ": target["確かめ"]})
            elif ready and not position and target.get("問いの番号") == question["番号"]:
                target.update(
                    {"状態": proof["状態"], "確かめ": proof["確かめ"], "理由": proof["理由"]}
                )
            if target["状態"] != "確定" and not accepted["review"]:
                open_question = _question(
                    f"Q-{target['番号']}-section",
                    "3-5" if rejected is not None else "3-2",
                    target["対象"],
                    "断面の寸法を mm で入力してください",
                    proof["理由"],
                    location["頁"],
                    form="I3",
                    box=location["bbox_pt"],
                    options=[_TYPE_DEFAULT],
                )
                if rejected is not None:
                    open_question["候補"] = [
                        trial["答え"] for trial in attempts if not trial["形"]
                    ]
                    open_question["伏図の照合寸法_mm"] = plan
                    open_question["AI の試行"] = attempts
                    proof["問いの番号"] = open_question["番号"]
                read["questions"].append(open_question)
                target["問いの番号"] = open_question["番号"]
            _keep_role_wait(target)
    return calls


def _measured_width(raw, box, word, scale):
    """符号の両側をまたぐ、同じ向きの輪郭線が一組だけある時に限って測る。"""
    if not scale or not box:
        return None
    cx, cy = lists._centre(word)
    # 探す範囲は紙上の字の高さを基準にし、建物の寸法値で絞らない。
    reach = grid.MARK_END_GAP_MM / s0.PT_MM + (word["bbox"][3] - word["bbox"][1])
    paired = []
    for along, center, across in ((0, cx, cy), (1, cy, cx)):
        groups = {False: [], True: []}
        angle = 0 if along == 0 else 90
        for idx, line in enumerate(raw.segments):
            if line[5] or grid._angle(line) != angle:
                continue
            pos = (line[1 - along] + line[3 - along]) / 2
            a, b = sorted((line[along], line[along + 2]))
            if (
                a < center < b
                and 0 < abs(pos - across) <= reach
                and lists._inside(box, (line[0] + line[2]) / 2, (line[1] + line[3]) / 2)
            ):
                groups[pos > across].append((pos, idx, line[4], line[6]))
        for left in groups[False]:
            for right in groups[True]:
                if left[2:] == right[2:]:
                    paired.append(((right[0] - left[0]) * scale, [left[1], right[1]]))
    return paired[0] if len(paired) == 1 else None


def page_grid_circles(raw):
    """切り出す前の頁で閉じた丸。寸法の止め印などは受付と同じ径で除く。"""
    return [box for box in s0._closed_round_marks(raw.curves)
            if min(box[2] - box[0], box[3] - box[1]) * s0.PT_MM >= s0.SMALL_NAMED_MARK_MIN_PAPER_MM
            and max(box[2] - box[0], box[3] - box[1]) * s0.PT_MM <= s0.MARK_MAX_PAPER_MM]


def _boundary_grid_marks(figure, placement, circles, readings):
    bounds = figure.get("bbox_pt")
    if not bounds or not placement or not circles:
        return
    for box in circles:
        left, top, right, bottom = box
        if right < bounds[0] or left > bounds[2] or bottom < bounds[1] or top > bounds[3]:
            continue
        if lists._inside(bounds, left, top) and lists._inside(bounds, right, bottom):
            continue
        # 切り出しで円弧が欠けても、原頁の丸を同名の確定通り芯が通ることを確かめる。
        labels = [name for _, name, point in readings if lists._inside(box, *point)]
        if len(labels) != 1:
            continue
        name = labels[0]
        start = foundation.building_point(placement, left, top)
        end = foundation.building_point(placement, right, bottom)
        if not start or not end:
            continue
        for axis, positions in placement["通り芯_mm"].items():
            low, high = sorted((start[f"{axis}_mm"], end[f"{axis}_mm"]))
            if any(lists._norm(label) == name and low <= pos <= high for label, pos in positions.items()):
                yield {"文字": name, "範囲_紙pt": list(box)}
                break


def grid_label_sources(figure, placement, words, *, members=(), circles=()):
    """Exclude only the text at an intake grid mark, preserving a homonym elsewhere."""
    marks = (figure.get("通り芯の根拠") or {}).get("丸の候補")
    if marks is None:
        marks = (figure.get("data") or {}).get("grid_marks", ())
    if not marks and not circles:
        return {}
    names = {
        lists._norm(name) for axis in (placement or {}).get("通り芯_mm", {}).values()
        for name in axis
    }
    readings = [
        (index, lists._norm(word["text"]), lists._centre(word))
        for index, word in enumerate(words) if grid.parse_name(word["text"])
    ]
    excluded = {}
    for mark in (*marks, *_boundary_grid_marks(figure, placement, circles, readings)):
        box = mark.get("範囲_紙pt")
        sign = lists._norm(mark.get("文字") or "")
        if not box or not sign:
            continue
        inside = sorted(
            (point, index, name) for index, name, point in readings
            if name in sign and lists._inside(box, *point)
        )
        if "".join(name for _, _, name in inside) != sign:
            # 小径の丸は、同じ範囲にある文字から通り名だけを保存している。
            inside = [item for item in inside if item[2] == sign]
            if len(inside) != 1:
                continue
        for _, index, name in inside:
            on_grid = name in names
            if on_grid or (name not in members and symbol_kind(name) is None):
                excluded[index] = (mark, on_grid)
    return excluded


def _plan_records(truth, s1_result, s2_result, raw_by_page, known_symbols, *, grid_records=None):
    """伏図の符号の一つ一つを紙面に結ぶ。座標は確定した土台からだけ渡す。"""
    known_symbols = dict(known_symbols)
    roles = s2_result.get("図の役目") or s1.foundation_inputs(s1_result["pages"])["figures"]
    page_roles = {p["page"]: p for p in s1_result["pages"]}
    read_pages = s2_result.get("頁の図") or truth["pages"]
    scope = (s2_result.get("範囲") or {}).get("figures", {})
    ready = (s2_result.get("図の土台") or {}).get("渡す図", {})
    observations = []
    pending = Counter()
    for page in read_pages:
        p = page["page"]
        raw = raw_by_page.get(p)
        role_row = page_roles.get(p, {})
        if role_row.get("版の保留"):
            continue
        if role_row.get("役目") in s1.PLAN_ROLES and not page.get("figures"):
            pending["伏図の役目・階の確かめ待ち"] += 1
        owners = s0.page_owners(raw, page) if raw else None
        circles = None
        joined, unclear, tails = lists.split_tag_tails(raw.words) if raw and not raw.error else ({}, {}, set())
        for fig in page.get("figures", []):
            number = fig["number"]
            role = roles.get(number) or {}
            if role.get("対象外") or scope.get(number, {}).get("結果") == "範囲外":
                continue
            if role.get("役目") not in s1.PLAN_ROLES:
                if not role.get("役目") and role_row.get("役目") in s1.PLAN_ROLES:
                    pending["伏図の役目・階の確かめ待ち"] += 1
                continue
            if not role["読む"] or not role["階の対応"]:
                pending["伏図の役目・階の確かめ待ち"] += 1
                continue
            if not raw or raw.error:
                pending["元の紙面を読めない伏図"] += 1
                continue
            if circles is None:
                circles = page_grid_circles(raw)
            grid_words = grid_label_sources(fig, ready.get(number), raw.words, members=known_symbols, circles=circles)
            for i, word in enumerate(raw.words):
                center = lists._centre(word)
                tied = owners["words"][i] == number and owners["tied"]["words"][i]
                inside = owners["words"][i] == number
                if not inside and not owners["words"][i] and not re.search(r"-[fb]\d+$", number):
                    inside = lists._inside(fig["bbox_pt"], *center)
                if not inside:
                    continue
                if i in tails:
                    continue  # 斜めの札の続きの切れ端。前半の語につないで 1 つの符号として読む
                join = joined.get(i)
                split_doubt = unclear.get(i)
                if join:
                    word = {**word, "text": join["原文"], "bbox": join["bbox"], "dir": join["角度"]}
                    center = lists._centre(word)
                original = word["text"]
                tokens = lists._symbol_tokens(_RAISE_OR_DROP.sub("", s1.norm(original)))
                if i in grid_words:
                    if tokens and grid_records is not None:
                        mark, on_grid = grid_words[i]
                        grid_records.append(lists._record(
                            f"S3-{number}-grid-word-{i + 1}", "部材の候補から外した通り芯の文字",
                            {"原文": original, "原文の位置": i, "範囲_紙pt": mark["範囲_紙pt"]},
                            "確定", "文字と線", "通り芯の丸の位置・文字に一致", f"p{p}",
                            bbox=word["bbox"], check="通った",
                            depends=[f"S0-{truth['source_sha256'][:12]}-p{p}-raw",
                                     f"S0-{truth['source_sha256'][:12]}-p{p}-split",
                                     *([f"{number}-foundation"] if on_grid else [])],
                        ))
                    continue
                for label in (token.upper() for token in tokens):
                    kind = known_symbols.get(label) or symbol_kind(label)
                    measured = (
                        _measured_width(
                            raw, fig.get("bbox_pt"), word, ready[number]["縮尺_mm_per_紙pt"]
                        )
                        if number in ready and not tied and not join and kind in ("梁", "小梁", "大梁", "壁")
                        else None
                    )
                    for link in role["階の対応"]:
                        observations.append(
                            {
                                "番号": f"S3-{number}-word-{i + 1}-{label}-{link['床の階']}",
                                "種類": kind,
                                "符号": label,
                                "原文": original,
                                "原文の位置": i,
                                "文字の向き": word.get("dir"),
                                "所属の保留": tied,
                                **({"割れた文字をつないだ": {
                                    "つないだ文字の番号": [f"word-{k + 1}" for k in join["番号"]],
                                    "並びの角度_紙面deg": join["角度"],
                                    "理由": "斜めの札の文字が取り出しで割れていた（前の文字の終わりと次の文字の始まりが接し、"
                                            "並びが水平でも垂直でもない）ので、つないで 1 つの符号の原文にした"}}
                                   if join else {}),
                                **({"切れ端の疑い": split_doubt} if split_doubt else {}),
                                "図": number,
                                "頁": f"p{p}",
                                "棟": role.get("棟"),
                                "床の階": link["床の階"],
                                "柱の階": link["支える柱"],
                                "bbox_紙pt": word["bbox"],
                                "位置_mm": foundation.building_point(ready.get(number), *center) if not tied else None,
                                **(
                                    {
                                        "幅_mm": measured[0],
                                        "線の番号": measured[1],
                                        **({"線の間隔_mm": measured[0], "厚さ_mm": measured[0]} if kind == "壁" else {}),
                                    }
                                    if measured
                                    else {}
                                ),
                                "頼った値": [
                                    f"{role['記録番号']}-floor",
                                    f"S0-{truth['source_sha256'][:12]}-p{p}-raw",
                                ]
                                + ([f"{number}-foundation"] if number in ready else []),
                            }
                        )
    return observations, pending


def _link_symbol(subject, sections, defaults):
    if subject.get("所属の保留"):
        return None, None
    symbol, kind = subject.get("符号"), subject.get("種類")
    candidates = _section_hits(subject, sections, symbol, kind) if symbol else []
    if not candidates:
        rules = [
            r
            for r in defaults
            if _applies(r["値"], subject)
            and r["値"]["部材"] == kind
            and (not symbol or lists._norm(r["値"].get("符号")) == lists._norm(symbol))
        ]
        if len(rules) == 1:
            rule = rules[0]
            wanted = rule["値"].get("符号")
            if wanted:
                candidates = _section_hits(subject, sections, wanted, kind)
            elif rule["値"].get("断面"):
                candidates = [rule]
            if len(candidates) == 1:
                return candidates[0], rule
    return (candidates[0], None) if len(candidates) == 1 else (None, None)


def _section_wait(section, rule, questions):
    """すでにある問いを参照し、断面をもう一度入力させない。"""
    for row in (rule, section):
        if row:
            for number in (row.get("表の役目の確認待ち"), row.get("問いの番号"),
                           *row.get("待っている升目の問い", ())):
                if number in questions and questions[number].get("型") != "Q5":
                    return questions[number]
    return None


def _link_wait_reason(subject, section, cell, sections):
    if subject.get("所属の保留"):
        return "字の所属する伏図が一つに決まらない"
    if cell:
        answer = cell.get("答え")
        return "升目の寸法の回答を人に確認する" if answer else "升目の読み取りの回答待ち"
    if section:
        return section["理由"]
    hits = _matching_sections(sections, subject["符号"], subject.get("種類"))
    return ("符号の階・図・部材の種類に合う断面を一つに決められない" if hits
            else "同じ符号の断面が台帳にない")


def review_stage(reviewer, table, gate, facts):
    """3-9。検算に合う指摘だけが確定値を止める根拠になる。"""
    if reviewer is None:
        return {
            "状態": "未測定",
            "records": [],
            "questions": [],
            "呼んだ回数": 0,
            "上流がずれる原因": {},
        }
    qid = "Q12-S3"
    request = {
        "型": "Q12",
        "番号": qid,
        "役": "審査役",
        "問い": ai_roles.spec("Q12")["prompt"],
        "表": table,
        "門の数": gate,
        "検算": facts,
    }
    answer, attempts = gates.review_attempts(reviewer, request)
    found, questions = [], []
    for i, point in enumerate(answer["ありえない"], 1):
        matched = next(
            (
                row
                for row in facts
                if all(row[k] == point[k] for k in ("行", "数字", "合わない相手"))
            ),
            None,
        )
        if not matched:
            q = _question(
                f"Q-S3-review-{i}",
                "3-9",
                point["行"],
                "指摘された寸法と図面を確かめてください",
                point["理由"],
                None,
                form="I6",
                options=gates.I6_CHOICES,
            )
            questions.append(q)
            found.append({**point, "問いの番号": q["番号"], "確かめ": "未"})
        else:
            found.append({**point, "検算": matched["番号"], "確かめ": "通った"})
    failure = answer.get("失敗")
    failure_question = None
    if failure:
        failure_question = gates.review_failure_question(qid, "S3", "3-9", "リスト", failure)
        questions.append(failure_question)
    status = "不明" if failure else "仮" if questions else "確定"
    record = lists._record(
        "S3-review",
        "リストの審査",
        found,
        status,
        "AI:Q12",
        failure or "指摘を検算の記録と照合した",
        "建物",
        depends=[f["番号"] for f in facts],
        question=failure_question["番号"] if failure_question else qid,
        rules=("D6", "D16", "D38", "D54"),
    )
    record.update({"AI の答え": attempts[-1], "AI の試行": attempts})
    return {
        "状態": status,
        "records": [record],
        "questions": questions,
        "呼んだ回数": len(attempts),
        "上流がずれる原因": Counter(p["合わない相手"] for p in found if p.get("検算")),
    }


def exit_gate(
    observations,
    questions,
    records,
    upstream,
    *,
    pending=None,
    ai_count=0,
    min_ratio=gates.EXIT_MIN_RATIO,
    max_open=gates.EXIT_MAX_OPEN,
):
    """3-門。一つずつの照合結果と、保留の件数から門の結果を決める。"""
    checks = [r for r in observations if r["値"].get("符号")]
    decided = sum(r["状態"] == "確定" for r in checks)
    count = len(checks)
    ratio = decided / count if count else 0
    hand = [r for r in records if r["状態"] == "手拾い"]
    invalid_hand = sum(
        not all((row.get("手拾いの証明") or {}).get(k) for k in s0.HAND_PICK_PROOF) for row in hand
    )
    open_questions = len({q["番号"] for q in questions if q["状態"] in ("開いている", "直す待ち")})
    assumptions = sum(r["状態"] == "仮" and not r.get("仮置き") for r in records)
    shortfall = Counter(pending or {})
    if ratio < min_ratio:
        shortfall["リスト・既定の断面が決まらない符号" if count else "測れる伏図の符号なし"] += (
            count - decided if count else 1
        )
    if open_questions + assumptions + len(hand) > max_open:
        shortfall["仮・確認待ち・手拾い"] += open_questions + assumptions + len(hand)
    up = Counter(upstream)
    up["証明の不足した手拾い"] += invalid_hand
    gate = {
        **gates.outcome(up, shortfall),
        _EXIT: [decided, count],
        "決まった割合": ratio,
        "AI に聞いた回数": ai_count,
        "手拾い": len(hand),
        "仮": assumptions,
        "開いた問い": open_questions,
    }
    gate["管理の問い"] = gates.management_question("Q-S3-gate", "S3", "リストと注記", gate)
    return gate


def _facts(sections):
    findings = []
    widths = defaultdict(dict)

    def finding(row, name, number, cause):
        findings.append({"番号": f"{row['番号']}-{name}-check", "行": row["番号"],
                         "数字": str(number), "合わない相手": cause, "対象": name})

    for row in sections:
        if row["状態"] != "確定":
            continue
        value = row["値"]
        needed = ("厚さ",) if _section_kind(value) in ("スラブ", "壁") else ("幅", "せい")
        parts = ("端部", "中央") if any(value.get(k) for k in ("端部", "中央")) else ("断面",)
        for name in parts:
            dims = value.get(name) or {}
            for key in needed:
                dim = dims.get(key, dims.get(f"{key}_mm"))
                if not _positive(dim):
                    finding(row, f"{name}-{key}", dim, "確定した断面に無効か不足の寸法")
            for key in ("幅", "厚さ"):
                dim = dims.get(key, dims.get(f"{key}_mm"))
                if _positive(dim):
                    scope = tuple(value.get(k) for k in ("符号", "階", "棟", "適用図"))
                    widths[(*scope, name, key)][row["番号"]] = (dim, row)
        if parts == ("端部", "中央"):
            end, middle, total = (value.get(key, value.get(f"{key}_mm"))
                                  for key in ("端部の長さ", "中央の長さ", "内法の長さ"))
            if all(_positive(n) for n in (end, middle, total)) and 2 * end + middle != total:
                finding(row, "内法の長さ", f"{2 * end + middle} / {total}", "端部と中央の和が内法と違う")
    for scope, scoped in widths.items():
        if len({w for w, _ in scoped.values()}) > 1:
            key = scope[-1]
            for width, row in scoped.values():
                finding(row, f"同じ符号の{key}", width, f"同じ範囲の符号に異なる{key}")
                findings[-1]["照合した記録"] = sorted(scoped)
    return findings


def _known_symbols(sections):
    names = {r["値"]["符号"] for r in sections}
    result = []
    for name in names:
        kinds = {_section_kind(r["値"]) for r in sections if r["値"]["符号"] == name} - {None}
        result.append((name, next(iter(kinds)) if len(kinds) == 1 else None))
    return sorted(result)


def _compare_shelves(shelves, records):
    """同じ位置で読みを比べ、一致と競合の両方を残す。"""
    cells_by_page = defaultdict(list)
    for record in records:
        if record["対象"] == "升目の文字" and record["値"]:
            cells_by_page[record["根拠の位置"].get("頁番号")].append(record)
    compared, questions, updated = [], [], {}
    for saved in shelves:
        shelf = saved.get("仮置き") or {}
        first = shelf.get("最初の読み")
        location = saved["根拠の位置"]
        page = re.search(r"p(\d+)$", str(location.get("頁") or ""))
        box = (location.get("紙の上の位置") or {}).get("bbox_pt")
        if not (isinstance(first, dict) and page and box):
            continue
        old_words = [w for w in first.get("文字", []) if isinstance(w, dict) and w.get("文字")]
        # 書き出し済みの受付の写しでは、頁原点の実寸と明記した縮尺から紙の位置に戻す。
        scale = re.fullmatch(r"算出済み（1pt＝([0-9.]+) mm）", location.get("実寸") or "")
        ratio = float(scale[1]) if scale else None
        positions = [w.get("bbox_紙pt") or w.get("bbox_pt") or (
            [v / ratio for v in w["bbox_mm"]] if ratio and w.get("bbox_mm") else None
        ) for w in old_words]
        old = {w["文字"] for w in old_words} | set(first.get("数") or [])
        matches, located, conflicts = [], {}, []
        for cell in cells_by_page[int(page[1])]:
            bounds = cell["根拠の位置"].get("bbox_紙pt")
            if not bounds:
                continue
            x, y = (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2
            if not lists._inside(box, x, y):
                continue
            positional = [(index, w["文字"]) for index, (w, place) in enumerate(zip(old_words, positions))
                          if place and lists._inside(bounds, (place[0] + place[2]) / 2,
                                                    (place[1] + place[3]) / 2)]
            words = [word for _, word in positional]
            if cell["値"] in (words or old):
                matches.append(cell)
                if len(positional) == 1 and cell["状態"] == "確定":
                    located[cell["番号"]] = positional[0][0]
            elif positional:
                conflicts.append((cell, words))
        if not matches and not conflicts:
            continue
        number = f"{saved['番号']}-check-S3"
        result = {"棚": saved["番号"], "一致した文字の数": len(matches),
                  "位置の合う升目": list(located), "位置の合う文字": located,
                  "出どころが別か": False}
        reason = "同じ紙面の升目の文字と照合した"
        for cell, words in conflicts:
            questions.append(_question(f"Q-{cell['番号']}-{saved['番号']}-shelf", "3-5", cell["番号"],
                                      "この升目の文字を確かめてください", "同じ位置の読みが異なる",
                                      location["頁"], form="I3", options=[*words, cell["値"]],
                                      box=cell["根拠の位置"].get("bbox_紙pt")))
        if conflicts:
            result["競合"] = [{"最初の読み": words, "後の読み": cell["値"]} for cell, words in conflicts]
            reason = "同じ位置の読みが異なるので両方残した"
        refs = [saved["番号"], *[r["番号"] for r in matches], *[r["番号"] for r, _ in conflicts]]
        compared.append({**lists._record(number, "棚と初回の読みの照合", result,
                                       "不明" if conflicts else "確定", "検算", reason,
                                       location["頁"], bbox=box, depends=refs,
                                       question=questions[-1]["番号"] if conflicts else None,
                                       rules=("D16", "D67")), "手": "3-5"})
        updated[saved["番号"]] = {**saved, "仮置き": {**shelf, "後の読み": result,
            "出どころが別か": False, "行き先": "後回し（升目を確認）" if conflicts else shelf["行き先"]}}
    return compared, questions, updated


def _as_answer(question, subject, answers):
    submitted = (answers or {}).get(question["番号"])
    if not isinstance(submitted, dict):
        return None
    section = _default_dimensions(submitted.get("文字"), subject.get("種類") or "")
    if section is None or (subject.get("種類") == "柱" and not subject.get("柱の階")):
        question["受けなかった答え"] = "部材の種類と階を確認し、断面を mm で入力してください"
        return None
    question.update({"状態": "閉じた", "答え": submitted})
    return section


def _take_table_answers(finished, answers):
    sections = {r["問いの番号"]: r for r in finished["sections"] if r.get("問いの番号")}
    for q in finished["questions"]:
        r = sections.get(q["番号"])
        supplied = (answers or {}).get(q["番号"])
        if (r is None or q["番号"] == r.get("表の役目の確認待ち")
                or not isinstance(supplied, dict) or q.get("型") == "Q5"):
            continue
        value = r["値"]
        kind = _section_kind(value)
        if kind == "鉄骨" or r["理由"] == "両端の断面が異なる":
            continue
        updates = {}
        if q["手"] == "3-4":
            candidate = supplied.get("文字") or supplied.get("選んだ")
            floor = lists._floor(candidate) if isinstance(candidate, str) else None
            wanted = {"厚さ"} if kind in ("スラブ", "壁") else {"幅", "せい"}
            if floor and wanted <= (value.get("断面") or {}).keys():
                updates["階"] = floor
        elif q["手"] in ("3-2", "3-5"):
            section = _default_dimensions(supplied.get("文字"), kind)
            if section:
                updates["断面"] = section
        elif q["手"] == "3-3":
            end = supplied.get("寸法_mm")
            total = value.get("内法の長さ") or supplied.get("内法の長さ_mm")
            if _positive(end) and _positive(total) and value.get("端部") and value.get("中央"):
                parts = lists.beam_parts(
                    value["端部"], value["中央"], clear_span_mm=total, end_mm=end
                )
                if parts["状態"] == "確定":
                    updates.update(parts)
        if not updates:
            q["受けなかった答え"] = "断面、階、または長さが必要です。元の図と照らしてください"
            continue
        q.update({"状態": "閉じた", "答え": supplied})
        r["差し替え"] = {"前の値": value, "前の状態": r["状態"]}
        r.update({"値": {**value, **updates}, "状態": "確定", "出どころ": "人", "確かめ": "通った"})
        _keep_role_wait(r)


def _keep_role_wait(row):
    if row.get("状態") == "確定" and (number := row.get("表の役目の確認待ち")):
        row.update({"状態": "仮", "確かめ": "未", "問いの番号": number,
                    "理由": "リストの寸法を読んだ。表の役目か境界の確認待ち"})


def _scoped_notes(truth, roles, notes, *, figures=None):
    available = figures or s1.foundation_inputs(roles["pages"])["figures"]
    by_page = {r["page"]: r for r in roles["pages"]}
    source_regions = {item["number"]: item for p in truth["pages"] for item in p.get("blocks", [])}
    result = []
    for note in notes:
        if note.get("前提の問い"):
            continue
        page = re.search(r"p(\d+)$", str(note.get("頁", "")))
        row = by_page.get(int(page[1]), {}) if page else {}
        if not row.get("使う", True) or row.get("版の保留"):
            continue
        number = note.get("図")
        attached = note.get("所属する図") or (source_regions.get(number) or {}).get("attached_to")
        target = attached if attached in available else number
        role = available.get(target)
        if role and role.get("対象外"):
            continue
        if role and role.get("役目") in s1.PLAN_ROLES:
            result.append({**note, "適用図": target, "棟": role.get("棟")})
        else:
            result.append(note)
    return result


def _read_detail_end_lengths(truth, roles, raw_by_page, saved):
    """詳細図の原文に符号と端部長さの両方がある場合に結び付ける。"""
    assigned = s1.foundation_inputs(roles["pages"])["figures"]
    candidates = defaultdict(list)
    records = []
    for p in truth["pages"]:
        raw = raw_by_page.get(p["page"])
        if not raw:
            continue
        for f in p.get("figures", []):
            owner = assigned.get(f["number"]) or {}
            if not owner.get("読む") or owner.get("役目") != "詳細図":
                continue
            words = s0._words_in(raw.words, f["bbox_pt"])
            for index, word in enumerate(words, 1):
                written = lists._norm(word["text"])
                match = re.fullmatch(
                    r"((?:F?G|F?B)[0-9]+[A-Z]?)(?:の)?端部(?:の)?長さ[:=]?([0-9]+)(?:MM)?", written
                )
                if not match or not int(match[2]):
                    continue
                code, length = match[1], int(match[2])
                number = f"S3-{f['number']}-end-{index}"
                floors = [r["床の階"] for r in owner.get("階の対応") or []] or [None]
                records.append(
                    lists._record(
                        number,
                        "詳細図の端部長さ",
                        {"符号": code, "端部の長さ_mm": length, "原文": word["text"]},
                        "確定",
                        "文字",
                        "詳細図に符号と端部長さが明記されている",
                        f"p{p['page']}",
                        bbox=word["bbox"],
                        check="通った",
                        depends=[f"{owner['記録番号']}-split"],
                        rules=("D16", "D34"),
                    )
                )
                for floor in floors:
                    candidates[code, owner.get("棟"), floor, owner.get("適用図")].append((length, number))
    for row in saved:
        code = row.get("部材の符号")
        if code and _positive(row.get("端部の長さ_mm")):
            candidates[code, row.get("棟"), row.get("階"), row.get("適用図")].append(
                (row["端部の長さ_mm"], row["記録番号"]))
    return candidates, records


def _boundary_traces(s1_result, finished):
    """採用した境目から、各表の罫線・升目・断面の記録番号までを結ぶ。"""
    splits = defaultdict(set)
    for record in s1_result.get("records", ()):
        if record["番号"].endswith("-split") and record.get("出どころ") == "人":
            splits[record.get("問いの番号")].add(record["番号"])
    traces = []
    for q in s1_result.get("questions", ()):
        if q.get("種類") == "図の分け方" and q.get("状態") == "閉じた":
            refs = splits[q["番号"]] | {f"{q['番号']}-answer"}
            traces.append({"番号": q["番号"], "頁": q.get("頁"), "境界の記録": sorted(refs), "表": []})
    for q in finished["questions"]:
        if q.get("手") == "3-1" and q.get("状態") == "閉じた":
            traces.append({"番号": q["番号"], "頁": q.get("頁番号"),
                           "境界の記録": [f"{q['番号']}-answer"], "表": []})

    details = defaultdict(lambda: {"升目": [], "断面": [], "未確定の理由": []})
    tables = []
    for row in finished["records"]:
        value = row.get("値")
        number = row["番号"]
        if row["対象"] == "表の升目" and isinstance(value, dict) and "行" in value:
            tables.append(row)
        parent = next((ref for ref in row["頼った値"] if ref.endswith("-grid")), None)
        if parent:
            info = details[parent]
            if row["対象"] == "升目の文字":
                info["升目"].append(number)
            elif isinstance(value, dict) and value.get("符号"):
                info["断面"].append(number)
            if row["状態"] != "確定" and row.get("問いの番号"):
                info["未確定の理由"].append(row["理由"])
    for trace in traces:
        refs = set(trace["境界の記録"])
        for table in tables:
            if refs.intersection(table["頼った値"]):
                number = table["番号"]
                info = details[number]
                trace["表"].append({"表の記録": number, **info,
                                     "未確定の理由": dict(Counter(info["未確定の理由"]))})
        if not trace["表"]:
            trace["理由"] = "この境界に依存する表の升目を回収できなかった"
    return traces


def _legend_symbol_evidence(waiting, finished):
    """照会理由に使える表の範囲と、原文から確認できた符号を図ごとに照合する。"""
    grids, symbols, incomplete = {}, defaultdict(list), set()
    has_unresolved_tables = any(p["unresolved_tables"] for p in finished["pages"])
    for record in finished["records"]:
        number = record["番号"]
        value = record.get("値") or {}
        if record["対象"] == "表の升目" and isinstance(value, dict) and "行" in value:
            grids[number] = record
        if record["対象"] in ("部材の符号", "表の符号の見出し") and record["状態"] != "確定":
            incomplete.update(r for r in record["頼った値"] if r.endswith("-grid"))
            incomplete.add(number.rsplit("-heading", 1)[0] + "-grid" if number.endswith("-heading")
                           else number.rsplit("-r", 1)[0] + "-grid")
        if not isinstance(value, dict) or not value.get("符号") or value.get("候補"):
            continue
        for reference in record["頼った値"]:
            if reference in grids:
                symbols[reference].append(record)
                break

    def applies(scope, source):
        return all(not scope.get(key) or scope[key] == source.get(field)
                   for key, field in (("棟", "棟"), ("適用図", "図")))

    by_drawing = defaultdict(dict)
    for row in waiting:
        source = row["資料"]
        drawing, floors = source["図"], set(source.get("階", ()))
        names = {lists._norm(text).upper() for text in source["文字"]}
        for name in names - by_drawing[drawing].keys():
            positives, covered, unfinished = [], [], False
            for number, record in grids.items():
                scope = record["値"]
                if scope.get("表の役目") == "使わない" or not applies(scope, source):
                    continue
                if scope.get("部材の種類") not in (None, "梁"):
                    continue
                available = [r for r in symbols[number] if applies(r["値"], source)
                             and (r["値"].get("階") is None or r["値"]["階"] in floors)]
                if record["状態"] != "確定" or record["確かめ"] != "通った":
                    unfinished = True
                    continue
                positives.extend(r["番号"] for r in available
                                 if lists._norm(r["値"]["符号"]).upper() == name)
                # 部材の種類・読んだ表の範囲・符号の系列の根拠がそろった所だけ「無い」と言える。
                family = re.match(r"^[A-Z]+", name)
                series = [r["値"] for r in available if family
                          and (start := re.match(r"^[A-Z]+", r["値"]["符号"].upper())) and start[0] == family[0]]
                series_floors = {r.get("階") for r in series}
                if (scope.get("部材の種類") == "梁" and number not in incomplete and series
                        and (None in series_floors or floors <= series_floors)
                        and (scope.get("適用図") or not has_unresolved_tables)):
                    covered.append(number)
            if positives:
                by_drawing[drawing][name] = {"有無": True, "記録": sorted(set(positives))}
            elif covered and not unfinished:
                by_drawing[drawing][name] = {"有無": False, "記録": sorted(covered)}
    return by_drawing


def run_stage(
    truth,
    s1_result,
    s2_result,
    raw_by_page,
    *,
    plan_observations=(),
    shelves=(),
    reader=None,
    judge=None,
    reviewer=None,
    legend_judge=None,
    answers=None,
    beam_details=None,
    meanings=(),
    previous_gate=None,
    hand_picks=(),
    min_ratio=gates.EXIT_MIN_RATIO,
    max_open=gates.EXIT_MAX_OPEN,
    parts=None,
):
    """S3 の入口。前段の確定値、図面に実在する符号、人の答えだけを読み取る。"""
    details = {symbol: dict(value) for symbol, value in (beam_details or {}).items()}
    end_lengths, detail_records = _read_detail_end_lengths(
        truth, s1_result, raw_by_page, s2_result.get("標準図の寸法", ())
    )
    for scope, rows in end_lengths.items():
        details[scope] = {"候補_mm": sorted({length for length, _ in rows}),
                          "頼った値": [number for _, number in rows]}
    finished = lists.run_lists(
        truth, s1_result["pages"], raw_by_page, beam_details=details, answers=answers,
        role_questions=s1_result.get("questions", ()), parts=parts,
    )
    sections = finished["sections"]
    grid_records = []
    seen, pending = _plan_records(
        truth, s1_result, s2_result, raw_by_page, _known_symbols(sections), grid_records=grid_records
    )
    subjects = list({r["番号"]: r for r in (*seen, *plan_observations)}.values())
    read_calls = answer_cells(finished, raw_by_page, subjects, reader)
    _take_table_answers(finished, answers)
    legend_waiting = s2_result.get("凡例の符号待ち", ())
    legend = foundation.notes.recheck_legend(
        legend_waiting, _legend_symbol_evidence(legend_waiting, finished), legend_judge)
    foundation._apply_meaning_answers(legend, answers or {})
    notes = _scoped_notes(truth, s1_result, s2_result.get("注記の原文") or [],
                          figures=s2_result.get("図の役目"))
    defaults = read_defaults(notes, sections, judge=judge, answers=answers, meanings=meanings)
    walls_and_slabs = thickness_handoff(subjects, sections, defaults["台帳"], answers=answers)
    questions = [*finished["questions"], *defaults["questions"], *walls_and_slabs["questions"],
                 *foundation.group_questions(legend["questions"], legend["records"])]
    carried_sections, shelf_questions, used_shelves = _compare_shelves(shelves, finished["records"])
    questions.extend(shelf_questions)
    measurements = [lists._record(
        row["番号"], "伏図の符号の観測", row, "仮" if row.get("所属の保留") or row.get("切れ端の疑い") else "確定",
        "文字", row.get("切れ端の疑い") or row.get("割れた文字をつないだ", {}).get("理由")
        or "符号と、その位置で測れた値を分けて記録", row.get("頁") or "建物",
        bbox=row.get("bbox_紙pt"), depends=row.get("頼った値", []), rules=("D16", "D73"))
                    for row in subjects]
    records = [
        *measurements,
        *grid_records,
        *finished["records"],
        *legend["records"],
        *detail_records,
        *carried_sections,
        *defaults["records"],
        *walls_and_slabs["records"],
        *hand_picks,
    ]
    links = []
    all_questions = {q["番号"]: q for q in questions}
    open_questions = {number: q for number, q in all_questions.items() if q["状態"] != "閉じた"}
    shared_links = {}
    for subject in subjects:
        section, rule = _link_symbol(subject, sections, defaults["台帳"])
        value = subject.copy()
        refs = list(subject.get("頼った値", []))
        reason = "該当する符号と階の断面が見つからない"
        state = "不明"
        if section and section["状態"] in ("確定", "仮"):
            value.update(
                {
                    k: section["値"][k]
                    for k in ("断面", "端部", "中央", "端部の長さ", "中央の長さ")
                    if k in section["値"]
                }
            )
            value["断面の記録"] = section["番号"]
            refs.append(section["番号"])
            state = section["状態"]
            if rule:
                refs.append(rule["番号"])
                if rule["状態"] != "確定":
                    state = "仮"
            reason = "符号と階を断面の台帳に照合した"
        question_no = f"Q-{subject['番号']}-list"
        q = _section_wait(section, rule, open_questions) if state != "確定" else None
        human_section = None
        if state != "確定":
            cells = [all_questions[n] for n in (section or {}).get("待っている升目の問い", ())
                     if n in all_questions and all_questions[n]["状態"] != "閉じた"]
            reason = _link_wait_reason(subject, section, cells[0] if cells else None, sections)
            refs.extend(r["番号"] for r in (section, rule) if r and r["番号"] not in refs)
        if state == "不明" and (not q or question_no in (answers or {})) and subject.get("符号"):
            scope = tuple(subject.get(key) for key in ("棟", "図", "床の階", "柱の階", "種類", "符号"))
            if subject.get("所属の保留"):
                scope = (*scope, subject["番号"])
            q = _question(
                question_no,
                "3-2",
                subject["番号"],
                "この符号の断面を教えてください",
                reason,
                subject.get("頁"),
                form="I3",
                box=subject.get("bbox_紙pt"),
                options=[_TYPE_DEFAULT],
            )
            shared = shared_links.get(scope)
            human = None if subject.get("所属の保留") else _as_answer(q, subject, answers)
            if human is None and shared:
                q, human_section = shared
                human = human_section["値"]["断面"] if human_section else None
            else:
                questions.append(q)
            if human:
                if human_section is None:
                    human_section = lists._record(
                        f"{subject['番号']}-confirmed-section",
                        "人が確かめた断面",
                        {
                            "符号": subject["符号"],
                            "棟": subject.get("棟"), "適用図": subject.get("図"),
                            "階": subject.get("柱の階") if subject.get("種類") == "柱" else subject.get("床の階"),
                            "断面": human,
                            "部材の種類": subject.get("種類"),
                        },
                        "確定",
                        "人",
                        "図に載る断面を人が確かめた",
                        subject.get("頁"),
                        bbox=subject.get("bbox_紙pt"),
                        depends=refs,
                        question=q["番号"],
                        rules=("D16", "D59"),
                    )
                    records.append(human_section)
                value.update({"断面": human, "断面の記録": human_section["番号"]})
                refs.append(human_section["番号"])
                state, reason = "確定", "人が入力した断面をこの符号に割り当てた"
            if not shared:
                shared_links[scope] = q, human_section
            q.setdefault("反映先", []).append(f"{subject['番号']}-link")
        if subject.get("切れ端の疑い") and state == "確定":
            state, reason = "仮", f"符号の文字の隣に切れ端がある（{subject['切れ端の疑い']}）ので確定にしない"
        floor = subject.get("柱の階") if subject.get("種類") == "柱" else subject.get("床の階")
        value["階識別子"] = levels.floor_identifier(floor)
        rec = lists._record(
            f"{subject['番号']}-link",
            "伏図の符号とリストの照合",
            value,
            state,
            "人" if human_section else "注記" if rule else "リスト" if section else "文字",
            reason,
            subject.get("頁"),
            bbox=subject.get("bbox_紙pt"),
            depends=refs,
            question=q["番号"] if q else None,
            rules=("D8", "D13", "D16", "D73"),
        )
        links.append(rec)
    records.extend(links)
    facts = _facts(sections)
    thickness_facts = []
    for row in walls_and_slabs["records"]:
        value = row["値"]
        comparisons = value.get("照合した厚さ_mm") or {}
        if len(set(comparisons.values())) > 1:
            thickness_facts.append({"行": row["番号"], "数字": " / ".join(map(str, comparisons.values())),
                                    "合わない相手": "厚さの資料が食い違う", "照合した記録": row["頼った値"]})
    for fact in facts:
        records.append(
            lists._record(
                fact["番号"],
                "断面寸法の検算",
                fact,
                "不明",
                "検算",
                fact["合わない相手"],
                "建物",
                check="通らない",
                depends=[fact["行"]],
            )
        )
    upstream = Counter(f["合わない相手"] for f in facts)
    previous = s2_result.get("gate") or {}
    if previous.get("門") == gates.STOP:
        upstream.update(dict(previous.get("上流がずれる原因") or []))
        if not upstream:
            upstream["土台の門が止まっている"] += 1
    options = {"pending": pending, "min_ratio": min_ratio, "max_open": max_open}
    ai_count = read_calls + defaults["呼んだ回数"] + len({
        (attempt["番号"], attempt["試行"]) for row in legend["records"] for attempt in row.get("AI の試行", ())
    })
    gate = exit_gate(links, questions, records, upstream, ai_count=ai_count, **options)
    table = [
        {"番号": r["番号"], "状態": r["状態"], "値": _dimension_mm(r["値"])}
        for r in sections + links
    ]
    table.extend({"番号": r["番号"], "状態": r["状態"], "値": r["値"]} for r in walls_and_slabs["records"])
    review = review_stage(reviewer, table, gate, facts + thickness_facts)
    for q in review["questions"]:
        gates.take_review_answer(q, answers or {})
    records.extend(review["records"])
    questions.extend(review["questions"])
    pending["審査の確認待ち"] += gates.count_pending_reviews(review["questions"])
    gate = exit_gate(
        links, questions, records, upstream, ai_count=ai_count + review["呼んだ回数"], **options
    )
    gate["審査"] = review["状態"]
    management = gates.accept_management(gate, previous_gate, answers, records=records, facts=facts)
    if management:
        questions.append(management)
        if gate["管理の問い"]:
            gate["管理の問い"] = management
    records.append(
        lists._record(
            "S3-gate",
            "リストの出口の門",
            gate,
            {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[gate["門"]],
            "検算",
            gate["門"],
            "建物",
            depends=list(dict.fromkeys(
                (["S2-gate"] if previous else []) +
                [r["番号"] for r in links + review["records"]] +
                [r["番号"] for r in records if r["状態"] != "確定" and r.get("問いの番号")] +
                [f["番号"] for f in facts]
            )),
            question=(gate["管理の問い"] or {}).get("番号"),
            rules=("D16", "D55", "D71"),
        )
    )
    for record in records:
        if record is not records[-1] and record.get("段") == "S3":
            record["値"] = _dimension_mm(record["値"])
    unused = [used_shelves.get(r["番号"], r) for r in shelves]
    return {
        "gate": gate,
        "帳票の段別測定": list(s2_result.get("帳票の段別測定", [])) + gates.internal_report(records),
        "意味の辞書": defaults["意味の辞書"],
        "records": list({r["番号"]: r for r in records}.values()),
        "questions": questions,
        "頁": finished["pages"],
        "断面": sections + [r for r in records if r["対象"] == "人が確かめた断面"],
        "既定の部材": defaults["台帳"],
        "照合": links,
        "厚さ": walls_and_slabs["採用"],
        "棚": unused + [r for r in records if r.get("仮置き")],
        "審査": review,
        "凡例の再照合": {"符号表待ち": len(legend["符号待ち"]), "照合した線": len(legend["records"]),
                     "人が確かめた辞書": legend.get("確定した辞書", [])},
        "表の境界からの追跡": _boundary_traces(s1_result, finished),
    }
