"""リスト、注記、伏図の符号を照合する段。幾何を決める前は文字と根拠を渡す。"""

from __future__ import annotations

import re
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
    attempts = []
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
        if shape or not check:
            break
    return (answer if not (shape or check) else None), attempts


def _section_kind(value):
    kind = value.get("部材の種類")
    if kind in ("スラブ", "壁", "柱", "基礎", "梁", "小梁", "大梁"):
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
    return [
        r
        for r in sections
        if r["値"]["符号"] == symbol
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


def read_defaults(sources, sections, *, judge=None, answers=None):
    """3-6。注記の辞書と、原文と照合済みの判断役の候補を台帳に残す。"""
    specification = ai_roles.spec("Q6")
    records, ledger, questions = [], [], []
    calls = 0
    for source in sources:
        original = source["原文"]
        if not re.search(_DEFAULT_LEAD, s1.norm(original)):
            continue
        number = f"S3-{source['番号']}-default"
        parsed = _parse_default(original)
        proposals = [parsed] if parsed else []
        attempts = []
        if not proposals and judge is not None:
            request = {
                "型": "Q6",
                "番号": f"Q6-{number}",
                "役": specification["role"],
                "問い": specification["prompt"],
                "答えの型": specification["answer"],
                "選択肢": specification["choices"],
                "資料": {k: v for k, v in source.items() if k != "読み直し資料"},
            }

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
            target = f"{number}-{index}"
            question = f"Q-{target}"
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
    return {"台帳": ledger, "records": records, "questions": questions, "呼んだ回数": calls}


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
        or bool(rule.get("階"))
        or scope == subject.get("範囲")
    )


def _section_hits(subject, sections, symbol, kind):
    hits = _matching_sections(sections, symbol, kind)
    floor = subject.get("柱の階") if kind == "柱" else subject.get("床の階")
    by_floor = [r for r in hits if r["値"].get("階") == floor]
    if kind == "柱":
        return by_floor if floor else []
    return [r for r in by_floor if floor] or [r for r in hits if r["値"].get("階") is None]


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


def thicknesses(subjects, sections, defaults, *, answers=None):
    """3-7・3-8。一区画に使う厚さを一つに決め、食い違いまたは不足は人に聞く。"""
    subjects = [s for s in subjects if s.get("種類") in ("スラブ", "壁")]
    known, pending, questions = {}, [], []
    for subject in subjects:
        number, kind, symbol = subject["番号"], subject["種類"], subject.get("符号")
        drawing = subject.get("頁")
        section = _one(
            [
                (r["値"]["断面"]["厚さ"], r["状態"], [r["番号"]])
                for r in _section_hits(subject, sections, symbol, kind)
                if r["状態"] in ("確定", "仮")
                and _positive((r["値"].get("断面") or {}).get("厚さ"))
            ]
        )
        note_rows = _rule_thickness(subject, defaults, sections)
        note = _one(note_rows)
        lines = subject.get("線の間隔_mm")
        value = section if symbol else note
        origin = "リスト" if symbol else "注記"
        warning = None
        if section and kind == "スラブ" and any(section[0] != row[0] for row in note_rows):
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
                {"厚さ_mm": selected, "階識別子": levels.floor_identifier(subject.get("床の階"))},
                state,
                origin,
                warning or "部材に厚さを一つ割り当てた",
                drawing,
                bbox=subject.get("bbox_紙pt"),
                depends=list(dict.fromkeys(value[2] + [n for row in note_rows for n in row[2]])),
                rules=("D8", "D13", "D16"),
            )
    by_number = {s["番号"]: s for s in subjects}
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
        accepted = _positive(chosen)
        if accepted:
            q.update({"状態": "閉じた", "答え": submitted})
        if not previous or accepted:
            known[number] = lists._record(
                f"{number}-thickness",
                number,
                {
                    "厚さ_mm": chosen if accepted else None,
                    "階識別子": levels.floor_identifier(subject.get("床の階")),
                },
                "確定" if accepted else "不明",
                "人" if accepted else "読めない",
                q["理由"],
                drawing,
                bbox=subject.get("bbox_紙pt"),
                question=q["番号"],
                depends=[r["番号"] for r in neighbours],
                rules=("D13", "D16", "D35" if kind == "スラブ" else "D42"),
            )
            if accepted and previous:
                known[number]["差し替え"] = {"前の値": previous["値"], "前の状態": previous["状態"]}
        else:
            previous["問いの番号"] = q["番号"]
        questions.append(q)
    return {"採用": known, "records": list(known.values()), "questions": questions}


def _wider_crop(box, raw):
    if not box:
        return {}
    dx, dy = [(b - a) * ai_roles.REREAD_CROP_MARGIN for a, b in zip(box[:2], box[2:])]
    wide = [box[0] - dx, box[1] - dy, box[2] + dx, box[3] + dy]
    return {
        "bbox_紙pt": wide,
        "周辺の文字": [w["text"] for w in s0._words_in(raw.words, wide)] if raw else [],
    }


def _plan_dimensions(question, observations, affected):
    symbols = set(question["符号"])
    if len(symbols) != 1:
        return {}
    rows = [row for row in observations if row.get("符号") in symbols]
    floors = {record["値"].get("階") for record in affected}
    if floors != {None}:
        rows = [r for r in rows if r.get("柱の階") in floors]
    out = {}
    for key in ("幅", "せい", "厚さ"):
        values = {r[f"{key}_mm"] for r in rows if _positive(r.get(f"{key}_mm"))}
        if len(values) == 1:
            out[key] = next(iter(values))
    return out


def answer_cells(read, raw_by_page, observations, reader):
    """3-5。升目の回答は対応する位置の断面だけに反映する。"""
    calls = 0
    section_by_id = {
        r["番号"]: r for r in read["records"] if isinstance(r.get("値"), dict) and "断面" in r["値"]
    }
    cell_by_id = {r["番号"]: r for r in read["records"]}
    for question in list(read["questions"]):
        if question.get("型") != "Q5" or reader is None:
            continue
        affected = [section_by_id[k] for k in question["反映先"] if k in section_by_id]
        plan = _plan_dimensions(question, observations, affected)
        literal = (cell_by_id[question["頼った値"][0]]["値"] or "").strip()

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
        request = {**question, "文字データ": literal}
        wider = _wider_crop(location["bbox_pt"], raw)
        answer, attempts = _ask(
            reader, "Q5", request, validate, {"見せる図": {**location, **wider}}
        )
        calls += len(attempts)
        if answer is None:
            shape_ok = next((r["答え"] for r in reversed(attempts) if not r["形"]), None)
            answer = shape_ok or {"幅": None, "せい": None, "見えた文字": "", "根拠": ""}
        accepted = lists.accept_q5(question, answer, plan_mm=plan)
        proof = accepted["record"]
        proof["AI の試行"] = attempts
        proof["AI の答え"] = attempts[-1]["答え"]
        question.update(accepted["question"])
        read["records"].append(proof)
        if accepted["review"]:
            read["questions"].append(accepted["review"])
        for target in affected:
            position = question.get("反映位置", {}).get(target["番号"])
            value = target["値"]
            if position and position != "共通":
                value.setdefault(position, {})
                current = value[position]
            else:
                current = value.get("断面") or {}
                value["断面"] = current
            before = dict(current)
            for key, n in proof["値"].items():
                if n is not None:
                    current.setdefault(key, n)
            target["頼った値"] = [*target["頼った値"], proof["番号"]]
            target["差し替え"] = {"前の値": before, "前の状態": target["状態"]}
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
                )
                value.update(split)
                target.update({"状態": split["状態"], "確かめ": split["確かめ"]})
            elif ready and not position and target.get("問いの番号") == question["番号"]:
                target.update(
                    {"状態": proof["状態"], "確かめ": proof["確かめ"], "理由": proof["理由"]}
                )
            if target["状態"] != "確定" and not accepted["review"]:
                open_question = _question(
                    f"Q-{target['番号']}-section",
                    "3-2",
                    target["対象"],
                    "断面の寸法を mm で入力してください",
                    proof["理由"],
                    location["頁"],
                    form="I3",
                    box=location["bbox_pt"],
                    options=[_TYPE_DEFAULT],
                )
                read["questions"].append(open_question)
                target["問いの番号"] = open_question["番号"]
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


def _plan_records(truth, s1_result, s2_result, raw_by_page, known_symbols):
    """伏図の符号の一つ一つを紙面に結ぶ。座標は確定した土台からだけ渡す。"""
    known_symbols = dict(known_symbols)
    roles = s1.foundation_inputs(s1_result["pages"])["figures"]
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
        if not role_row.get("使う", True):
            continue
        if role_row.get("役目") in s1.PLAN_ROLES and not page.get("figures"):
            pending["伏図の役目・階の確かめ待ち"] += 1
        owners = s0.page_owners(raw, page) if raw else None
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
            for i, word in enumerate(raw.words):
                center = lists._centre(word)
                inside = owners["words"][i] == number and not owners["tied"]["words"][i]
                if not inside and not owners["words"][i] and not re.search(r"-[fb]\d+$", number):
                    inside = lists._inside(fig["bbox_pt"], *center)
                if not inside:
                    continue
                original = word["text"]
                tokens = lists._symbol_tokens(_RAISE_OR_DROP.sub("", s1.norm(original)))
                for label in (token.upper() for token in tokens):
                    if not symbol_kind(label) and label not in known_symbols:
                        continue
                    kind = known_symbols.get(label) or symbol_kind(label)
                    measured = (
                        _measured_width(
                            raw, fig.get("bbox_pt"), word, ready[number]["縮尺_mm_per_紙pt"]
                        )
                        if number in ready and kind in ("梁", "小梁", "大梁", "壁")
                        else None
                    )
                    for link in role["階の対応"]:
                        observations.append(
                            {
                                "番号": f"S3-{number}-word-{i + 1}-{label}-{link['床の階']}",
                                "種類": kind,
                                "符号": label,
                                "原文": original,
                                "図": number,
                                "頁": f"p{p}",
                                "棟": role.get("棟"),
                                "床の階": link["床の階"],
                                "柱の階": link["支える柱"],
                                "bbox_紙pt": word["bbox"],
                                "位置_mm": foundation.building_point(ready.get(number), *center),
                                **(
                                    {
                                        "幅_mm": measured[0],
                                        "線の番号": measured[1],
                                        **({"線の間隔_mm": measured[0]} if kind == "壁" else {}),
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
    symbol, kind = subject.get("符号"), subject.get("種類")
    candidates = _section_hits(subject, sections, symbol, kind) if symbol else []
    if not candidates:
        rules = [
            r
            for r in defaults
            if _applies(r["値"], subject)
            and r["値"]["部材"] == kind
            and (not symbol or r["値"].get("符号") == symbol)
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
    status = "不明" if answer.get("失敗") else "仮" if questions else "確定"
    record = lists._record(
        "S3-review",
        "リストの審査",
        found,
        status,
        "AI:Q12",
        answer.get("失敗") or "指摘を検算の記録と照合した",
        "建物",
        depends=[f["番号"] for f in facts],
        question=qid,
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
    for row in sections:
        if row["状態"] != "確定":
            continue
        value = row["値"]
        for name in ("断面", "端部", "中央"):
            for key, dim in (value.get(name) or {}).items():
                if not _positive(dim):
                    findings.append(
                        {
                            "番号": f"{row['番号']}-{name}-{key}-check",
                            "行": row["番号"],
                            "数字": str(dim),
                            "合わない相手": "確定した断面に無効な寸法",
                            "対象": key,
                        }
                    )
    return findings


def _known_symbols(sections):
    names = {r["値"]["符号"] for r in sections}
    result = []
    for name in names:
        kinds = {_section_kind(r["値"]) for r in sections if r["値"]["符号"] == name} - {None}
        result.append((name, next(iter(kinds)) if len(kinds) == 1 else None))
    return sorted(result)


def _compare_shelves(shelves, records):
    """同じ紙面に残った最初の文字を照合し、同じ元資料であることを保つ。"""
    cells_by_page = defaultdict(list)
    for record in records:
        if record["対象"] == "升目の文字" and record["値"]:
            location = record["根拠の位置"]
            cells_by_page[location.get("頁番号")].append(record)
    compared = []
    for saved in shelves:
        shelf = saved.get("仮置き") or {}
        first = shelf.get("最初の読み")
        location = saved["根拠の位置"]
        page = re.search(r"p(\d+)$", str(location.get("頁") or ""))
        box = (location.get("紙の上の位置") or {}).get("bbox_pt")
        if not (isinstance(first, dict) and page and box):
            continue
        old_words = [
            w["文字"] for w in first.get("文字", []) if isinstance(w, dict) and w.get("文字")
        ]
        old_words.extend(first.get("数") or [])
        if not old_words:
            continue
        old = set(old_words)
        matches = []
        for cell in cells_by_page[int(page[1])]:
            bounds = cell["根拠の位置"].get("bbox_紙pt")
            if (
                bounds
                and lists._inside(box, (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
                and cell["値"] in old
            ):
                matches.append(cell)
        if matches:
            number = f"{saved['番号']}-check-S3"
            result = {
                "棚": saved["番号"],
                "一致した文字の数": len(matches),
                "出どころが別か": False,
            }
            compared.append(
                lists._record(
                    number,
                    "棚と初回の読みの照合",
                    result,
                    "確定",
                    "検算",
                    "同じ紙面の升目の文字と照合した",
                    location["頁"],
                    bbox=box,
                    depends=[saved["番号"], *[r["番号"] for r in matches]],
                    rules=("D16", "D67"),
                )
            )
    return compared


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
        if r is None or not isinstance(supplied, dict) or q.get("型") == "Q5":
            continue
        value = r["値"]
        kind = _section_kind(value)
        updates = {}
        if q["手"] == "3-4":
            candidate = supplied.get("文字") or supplied.get("選んだ")
            floor = lists._floor(candidate) if isinstance(candidate, str) else None
            wanted = {"厚さ"} if kind in ("スラブ", "壁") else {"幅", "せい"}
            if floor and wanted <= (value.get("断面") or {}).keys():
                updates["階"] = floor
        elif q["手"] == "3-2":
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


def _scoped_notes(truth, roles, notes):
    available = s1.foundation_inputs(roles["pages"])["figures"]
    by_page = {r["page"]: r for r in roles["pages"]}
    source_regions = {item["number"]: item for p in truth["pages"] for item in p.get("blocks", [])}
    result = []
    for note in notes:
        page = re.search(r"p(\d+)$", str(note.get("頁", "")))
        row = by_page.get(int(page[1]), {}) if page else {}
        if not row.get("使う", True) or row.get("版の保留"):
            continue
        number = note.get("図")
        attached = (source_regions.get(number) or {}).get("attached_to")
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
                candidates[code].append((length, number))
    for row in saved:
        code = row.get("部材の符号")
        if code and _positive(row.get("端部の長さ_mm")):
            candidates[code].append((row["端部の長さ_mm"], row["記録番号"]))
    return candidates, records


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
    answers=None,
    beam_details=None,
    hand_picks=(),
    min_ratio=gates.EXIT_MIN_RATIO,
    max_open=gates.EXIT_MAX_OPEN,
):
    """S3 の入口。前段の確定値、図面に実在する符号、人の答えだけを読み取る。"""
    details = {symbol: dict(value) for symbol, value in (beam_details or {}).items()}
    end_lengths, detail_records = _read_detail_end_lengths(
        truth, s1_result, raw_by_page, s2_result.get("標準図の寸法", ())
    )
    for symbol, rows in end_lengths.items():
        prior = details.setdefault(symbol, {})
        values = {length for length, _ in rows}
        if prior.get("端部長さ"):
            values.add(prior["端部長さ"])
        prior["端部長さ"] = next(iter(values)) if len(values) == 1 else None
        prior["頼った値"] = [*prior.get("頼った値", ()), *[number for _, number in rows]]
    finished = lists.run_lists(
        truth, s1_result["pages"], raw_by_page, beam_details=details, answers=answers
    )
    sections = finished["sections"]
    seen, pending = _plan_records(
        truth, s1_result, s2_result, raw_by_page, _known_symbols(sections)
    )
    subjects = list({r["番号"]: r for r in (*seen, *plan_observations)}.values())
    read_calls = answer_cells(finished, raw_by_page, subjects, reader)
    _take_table_answers(finished, answers)
    notes = _scoped_notes(truth, s1_result, s2_result.get("注記の原文") or [])
    defaults = read_defaults(notes, sections, judge=judge, answers=answers)
    walls_and_slabs = thicknesses(subjects, sections, defaults["台帳"], answers=answers)
    questions = [*finished["questions"], *defaults["questions"], *walls_and_slabs["questions"]]
    carried_sections = _compare_shelves(shelves, finished["records"])
    records = [
        *finished["records"],
        *detail_records,
        *carried_sections,
        *defaults["records"],
        *walls_and_slabs["records"],
        *hand_picks,
    ]
    links = []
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
        q = None
        human_section = None
        if state == "不明" and subject.get("符号"):
            q = _question(
                f"Q-{subject['番号']}-list",
                "3-2",
                subject["番号"],
                "この符号の断面を教えてください",
                reason,
                subject.get("頁"),
                form="I3",
                box=subject.get("bbox_紙pt"),
                options=[_TYPE_DEFAULT],
            )
            human = _as_answer(q, subject, answers)
            if human:
                human_section = lists._record(
                    f"{subject['番号']}-confirmed-section",
                    "人が確かめた断面",
                    {
                        "符号": subject["符号"],
                        "階": subject.get("柱の階") or subject.get("床の階"),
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
            questions.append(q)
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
    ai_count = read_calls + defaults["呼んだ回数"]
    gate = exit_gate(links, questions, records, upstream, ai_count=ai_count, **options)
    table = [
        {"番号": r["番号"], "状態": r["状態"], "値": _dimension_mm(r["値"])}
        for r in sections + links
    ]
    review = review_stage(reviewer, table, gate, facts)
    for q in review["questions"]:
        submitted = (answers or {}).get(q["番号"])
        if isinstance(submitted, dict):
            try:
                answer = gates.i6_answer(submitted.get("選んだ"), submitted.get("理由"), "人")
                q.update(
                    {
                        "状態": "閉じた" if answer["選んだ"] == "このままでよい" else "直す待ち",
                        "答え": answer,
                    }
                )
            except ValueError as error:
                q["受けなかった答え"] = str(error)
    records.extend(review["records"])
    questions.extend(review["questions"])
    gate = exit_gate(
        links, questions, records, upstream, ai_count=ai_count + review["呼んだ回数"], **options
    )
    gate["審査"] = review["状態"]
    if gate["管理の問い"]:
        questions.append(gate["管理の問い"])
    records.append(
        lists._record(
            "S3-gate",
            "リストの出口の門",
            gate,
            {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[gate["門"]],
            "検算",
            gate["門"],
            "建物",
            depends=[r["番号"] for r in links + review["records"]],
            question=(gate["管理の問い"] or {}).get("番号"),
            rules=("D16", "D55", "D71"),
        )
    )
    for record in records:
        if record is not records[-1] and record.get("段") == "S3":
            record["値"] = _dimension_mm(record["値"])
    unused = list(shelves)
    return {
        "gate": gate,
        "records": list({r["番号"]: r for r in records}.values()),
        "questions": questions,
        "頁": finished["pages"],
        "断面": sections,
        "既定の部材": defaults["台帳"],
        "照合": links,
        "厚さ": walls_and_slabs["採用"],
        "棚": unused + [r for r in records if r.get("仮置き")],
        "審査": review,
    }
