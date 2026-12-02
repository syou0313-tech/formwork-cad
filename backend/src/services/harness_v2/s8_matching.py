"""突き合わせのうち、符号・線・柱・工区を記録だけで照合する。"""
from collections import defaultdict
from math import dist, isfinite

from . import gates, s0_intake, s2_levels

COLUMN_TOLERANCE_MM = 20
OTHER = "どれでもない"


def record(number, step, target, value, state, reason, rows=(), *,
           source="検算", rules=(), question=None, extra_refs=(), check=None):
    """根拠の位置は元の記録から引き、複数の出どころは番号でたどれるようにする。"""
    rows = list(rows)
    position = rows[0]["根拠の位置"] if rows else s0_intake.evidence_location("集計")
    refs = list(dict.fromkeys([*(row["番号"] for row in rows), *extra_refs]))
    result = s0_intake.make_record(
        number, target, value, state, source, ["D16", *rules], reason,
        page=position["頁"], depends=refs, question=question,
        check=check or ("通った" if state == "確定" else "未"),
    )
    return {**result, "段": "S8", "手": step, "根拠の位置": dict(position)}


def question(number, step, target, ask, why, rows, *, options=(), form="I3"):
    if form == "I6":
        choices = list(gates.I6_CHOICES)
        answer = {"選んだ": choices, "理由": "空は受けない（直す時は、どこを直すか）"}
    else:
        choices = [*options, OTHER]
        answer = {"選んだ": choices, "文字": "どれでもない時は I4"}
    item = s0_intake.question(f"Q-{number}", "確認", target, ask, why, choices, target)
    return {**item, "段": "S8", "手": step, "入力の型": form, "受ける形": answer,
            "頼った値": [row["番号"] for row in rows],
            "見せる図": [row["根拠の位置"] for row in rows]}


def coordinates(value, size):
    return (isinstance(value, (list, tuple)) and len(value) == size
            and all(type(part) in (int, float) and isfinite(part) for part in value))


def compare_symbols(sections, observations):
    """8-1。S3 の断面と S4 の符号の観測を、指定された範囲で集合として比べる。"""
    sides = (defaultdict(list), defaultdict(list))
    unknown = []
    for side, rows in zip(sides, (sections, observations)):
        for row in rows:
            symbol = row["値"].get("符号")
            if isinstance(symbol, str) and symbol.strip():
                side[symbol].append(row)
            else:
                unknown.append(row)
    results = []
    for symbol in sorted(sides[0].keys() | sides[1].keys()):
        left, right = [side.get(symbol, []) for side in sides]
        label = "両方" if left and right else "リストのみ" if left else "伏図のみ"
        value = {"符号": symbol, "結果": label,
                 "リスト": [row["番号"] for row in left], "伏図": [row["番号"] for row in right]}
        certain = all(any(row["状態"] == "確定" for row in side) for side in (left, right))
        results.append(record(
            f"S8-symbol-{(left or right)[0]['番号']}", "8-1", "符号の過不足", value,
            "確定" if certain else "仮", f"符号の観測を両側で数えた（{label}）", left + right,
        ))
    for row in unknown:
        results.append(record(
            f"S8-symbol-{row['番号']}", "8-1", "符号の過不足",
            {"符号": None, "結果": "符号不明"}, "不明", "照合する符号が無い", [row],
        ))
    return results


def _line_key(row):
    value = row["値"]
    figure, lines = value.get("図"), value.get("線の対")
    interval = value.get("線の区間")
    if (not isinstance(figure, str) or not figure or not isinstance(lines, (list, tuple)) or len(lines) != 2
            or any(type(line) not in (str, int) or line == "" for line in lines)
            or lines[0] == lines[1] or (interval is not None and not isinstance(interval, str))):
        return None
    floor = value.get("階識別子") or value.get("床の階")
    return figure, frozenset(lines), interval, value.get("棟"), s2_levels.floor_identifier(floor) or floor


def _line_destination(claim, open_questions):
    value = claim["値"]
    route = value.get("行き先")
    member, reason = value.get("部材の番号"), value.get("理由")
    if route == "部材" and isinstance(member, str) and member.strip():
        return route, member
    if route == "部材でない" and isinstance(reason, str) and reason.strip():
        return route, reason
    if route == "質問" and claim.get("問いの番号") in open_questions:
        return route, claim["問いの番号"]
    return None


def check_line_destinations(pairs, claims, *, open_questions=()):
    """8-2。探索した線の対を出発点に、確かめた行き先か具体的な問いを残す。"""
    known = {row["番号"] for row in open_questions
             if row["状態"] in ("開いている", "直す待ち", "人の確認待ち")}
    inventory, destinations = defaultdict(list), defaultdict(list)
    for pair in pairs:
        inventory[_line_key(pair) or (None, pair["番号"])].append(pair)
    for claim in claims:
        destinations[_line_key(claim) or (None, claim["番号"])].append(claim)

    output, questions = [], []
    for key in dict.fromkeys([*inventory, *destinations]):
        observed, assigned = inventory[key], destinations[key]
        sources = observed + assigned
        item = sources[0]
        number = f"S8-line-{item['番号']}"
        found = [_line_destination(claim, known) for claim in assigned]
        routes = set(found)
        justified = bool(key[0] and observed and len(routes) == 1 and None not in routes)
        value = {k: item["値"].get(k) for k in ("図", "線の対", "線種", "線の区間", "棟", "階識別子", "床の階")}
        if "原線" in item["値"]:
            value["原線"] = item["値"]["原線"]
        value["行き先の候補"] = {row["番号"]: row["値"] for row in assigned}
        member_refs = [route[1] for route in found if route and route[0] == "部材"]
        query = None
        if justified:
            route, detail = next(iter(routes))
            field = {"部材": "部材の番号", "部材でない": "理由", "質問": "問い"}[route]
            value.update({"行き先": route, field: detail})
            query = detail if route == "質問" else None
            why = "根拠つきの行き先が一つに決まった" if not query else "既存の問いで確認を待つ"
        else:
            why = ("元の線の対を確かめられない" if not observed or not key[0]
                   else "部材・対象外の理由・既存の問いのいずれにも一意に結べない")
            q = question(number, "8-2", item["番号"], "この線の対の行き先を確かめてください",
                         why, sources, options=("部材", "部材でない（理由を入力）"))
            questions.append(q)
            query = q["番号"]
            value.update({"行き先": "質問", "問い": query})
        certain = justified and not query and all(row["状態"] == "確定" for row in sources)
        output.append(record(number, "8-2", "線の対の行き先", value, "確定" if certain else "仮",
                             why, sources, question=query, extra_refs=member_refs))
    return {"records": output, "questions": questions}


def _column_choices(column, others, tolerance_mm):
    value = column["値"]
    key = value.get("上下の照合番号")
    # 通り芯等から対応が明示されている時は、その根拠を優先する。
    if key:
        return [other for other in others if other["値"].get("上下の照合番号") == key]
    # 明示された別の対応先を位置の近さだけで取り直さない。
    candidates = [other for other in others if not other["値"].get("上下の照合番号")]
    grid = value.get("通り")
    if isinstance(grid, dict) and grid.get("X") and grid.get("Y"):
        same_grid = [other for other in candidates if other["値"].get("通り") == grid]
        if same_grid:
            return same_grid
    same_code = [other for other in candidates if other["値"]["符号"] == value["符号"]]
    close = [other for other in candidates
             if dist(value["位置_mm"], other["値"]["位置_mm"]) <= tolerance_mm]
    return [other for other in close if other in same_code] or close or same_code


def _column_position(row):
    value = row["値"]
    return (row["状態"] == "確定" and value.get("符号")
            and coordinates(value.get("位置_mm"), 2))


def _column_symbol(value, sections):
    symbol = value.get("符号")
    if isinstance(symbol, str) and symbol.strip():
        return symbol, ()
    labels = {label for label in value.get("符号の札") or () if isinstance(label, str) and label.strip()}
    if labels:
        return (next(iter(labels)) if len(labels) == 1 else None), ()
    hits = [sections[code] for code in value.get("断面の記録") or () if code in sections]
    symbols = {row["値"]["符号"] for row in hits}
    return (next(iter(symbols)) if len(symbols) == 1 else None), hits


def compare_columns(floors, columns, *, sections=(), tolerance_mm=COLUMN_TOLERANCE_MM, reread_failed=(),
                    confirmed_pairs=()):
    """8-3。下階と上階を通ると確認した柱の、平面上のずれと符号を照合する。"""
    if not isfinite(tolerance_mm) or tolerance_mm < 0:
        raise ValueError("上下の柱の許容差は 0 以上の実寸 mm")
    value = floors["値"]
    if value["下階"] == value["上階"]:
        raise ValueError("上下の階には異なる識別子を指定する")
    sections = {row["番号"]: row for row in sections if row["状態"] == "確定"
                and isinstance(row["値"].get("符号"), str) and row["値"]["符号"].strip()}
    symbol_sources = {}
    joinable, pending = defaultdict(list), []
    for original in columns:
        symbol, symbol_sources[original["番号"]] = _column_symbol(original["値"], sections)
        data = {**original["値"], "符号": symbol}
        column = {**original, "値": data}
        if (floors["状態"] == "確定" and data.get("棟") == value["棟"]
                and data.get("階識別子") in (value["下階"], value["上階"]) and _column_position(column)):
            joinable[data["階識別子"]].append(column)
        else:
            pending.append(column)
    lower, upper = joinable[value["下階"]], joinable[value["上階"]]
    choices = {column["番号"]: _column_choices(column, others, tolerance_mm)
               for side, others in ((lower, upper), (upper, lower)) for column in side}

    by_number = {column["番号"]: column for column in (*lower, *upper)}
    paired = dict(confirmed_pairs)
    paired.update((b, a) for a, b in confirmed_pairs)
    if paired:
        choices = {
            n: [by_number[paired[n]]] if paired.get(n) in by_number else
            [other for other in candidates if other["番号"] not in paired]
            for n, candidates in choices.items()
        }

    output, questions = [], []
    reread_failed = set(reread_failed)

    def append(column, others, label, *, offset=None):
        rows = [floors, column, *others]
        proof = [source for row in rows[1:] for source in symbol_sources[row["番号"]]]
        number = f"S8-column-{floors['番号']}-{column['番号']}"
        matched = label == "一致"
        qid = None
        if not matched and (number in reread_failed or any(row["番号"] in reread_failed for row in rows[1:])):
            inquiry = question(number, "8-3", column["番号"], "上下の階でこの柱が続くか確かめてください",
                               label, [*rows, *proof], options=[other["番号"] for other in others])
            questions.append(inquiry)
            qid = inquiry["番号"]
        results = {"結果": label, "柱": [row["番号"] for row in rows[1:]],
                   "符号": [row["値"].get("符号") for row in rows[1:]],
                   "ずれ_mm": offset, "許容差_mm": tolerance_mm, "戻す手": None if matched or qid else "9-3"}
        output.append(record(number, "8-3", "上下の柱の照合", results,
                             "確定" if matched else "仮", label, [*rows, *proof], question=qid, rules=("D10", "D73")))

    matched_upper = set()
    for column in lower:
        possible = choices[column["番号"]]
        if len(possible) == 1 and choices[possible[0]["番号"]] == [column]:
            other = possible[0]
            matched_upper.add(other["番号"])
            offset = dist(column["値"]["位置_mm"], other["値"]["位置_mm"])
            label = ("位置の食い違い" if offset > tolerance_mm else "符号の食い違い"
                     if column["値"]["符号"] != other["値"]["符号"] else "一致")
            append(column, [other], label, offset=offset)
        else:
            append(column, possible, "相手が複数" if possible else "相手が見つからない")
    for column in upper:
        if column["番号"] not in matched_upper:
            possible = choices[column["番号"]]
            append(column, possible, "相手が複数" if possible else "相手が見つからない")
    for column in pending:
        append(column, [], "位置または符号不明")
    return {"records": output, "questions": questions}


def _zone_assignments(members, assignments):
    joined = defaultdict(list)
    by_legacy_number = {f"S2-{m['番号']}-zone": m["番号"] for m in members}
    for assignment in assignments:
        code = assignment["値"].get("部材の番号") or by_legacy_number.get(assignment["番号"])
        joined[code].append(assignment)
    return joined


def _is_zone_pick(row):
    value = row["値"]
    return value.get("結果") == "拾う" and isinstance(value.get("工区"), str)


def check_zone_boundary(members, assignments, zone):
    """8-4。境に載る部材の台帳と、実際に拾った工区の記録を照合する。"""
    members = list(members)
    joined = _zone_assignments(members, assignments)

    results = []
    picked = set(zone["値"].get("拾う工区") or ())
    configured = set(zone["値"].get("工区") or ())
    default = zone["値"].get("境の部材")
    if zone["状態"] != "確定" or not picked or not picked <= configured or default not in configured:
        default = None
    edges = {edge["通り芯"]: set(edge["両側"]) for edge in zone["値"].get("境") or ()}
    for member in members:
        code = member["番号"]
        rows = joined.pop(code, [])
        counted = [r["値"]["工区"] for r in rows if _is_zone_pick(r)]
        edge = member["値"].get("境の通り芯")
        selected = default if default and default in edges.get(edge, ()) else None
        outside = selected is not None and selected not in picked
        label = ("二重" if len(counted) > 1 else "工区の根拠が不明" if selected is None
                 else "範囲外" if outside and not counted else "漏れ" if not counted
                 else "拾う工区の食い違い" if outside or counted != [selected] else "一致")
        certain = label in ("一致", "範囲外") and all(r["状態"] == "確定" for r in [member, *rows])
        value = {"部材の番号": code, "境の通り芯": edge, "実際に拾った工区": counted, "結果": label,
                 "工区の既定": selected, "割当の記録": [r["番号"] for r in rows],
                 "入れ直す工区": selected if not outside and not certain else None,
                 "元の割当を確認した": (selected is not None and bool(rows)
                                      and all(r["状態"] == "確定" for r in [member, *rows])),
                 "戻す手": "2-7" if selected is None else None}
        results.append(record(f"S8-zone-{code}", "8-4", "工区の境の照合", value,
                              "確定" if certain else "仮" if selected else "不明", label,
                              [member, *rows, zone], rules=("D29",)))
    for rows in joined.values():
        for row in rows:
            results.append(record(
                f"S8-zone-assign-{row['番号']}", "8-4", "工区の境の照合",
                {"結果": "境の部材を確認できない", "割当": row["値"], "入れ直す工区": None,
                 "割当の記録": [row["番号"]], "戻す手": "2-7"},
                "不明", "割当を境の部材の台帳に結べない", [row, zone], rules=("D29",),
            ))
    return results


def reconcile_zone_boundary(members, assignments, zone):
    """元の二重・漏れを残し、境の部材の有効な割当を既定で入れ直して数える。"""
    members, assignments = list(members), list(assignments)
    checks = check_zone_boundary(members, assignments, zone)
    picked = set(zone["値"].get("拾う工区") or ())
    replacements, superseded = [], set()
    for check in checks:
        value = check["値"]
        default = value.get("工区の既定")
        if default is None or value["結果"] in ("一致", "範囲外"):
            continue
        replaced = value["割当の記録"]
        superseded.update(replaced)
        replacement = {"部材の番号": value["部材の番号"], "工区": default,
                       "結果": "拾う" if default in picked else "外す", "差し替える割当": replaced}
        replacements.append(record(f"{check['番号']}-assignment", "8-4", "工区の仮の割当", replacement,
                                   "仮", "2-7 の既定の工区に入れ直した", [check, zone], rules=("D29",)))

    pending = {number for row in checks if row["値"].get("戻す手")
               for number in row["値"]["割当の記録"]}
    active = [row for row in [*assignments, *replacements]
              if row["番号"] not in superseded and row["番号"] not in pending and _is_zone_pick(row)]
    after = _zone_assignments(members, active)
    for check in checks:
        value = check["値"]
        kept = ([r["値"]["工区"] for r in after[value["部材の番号"]]]
                if value.get("工区の既定") is not None else None)
        value["入れ直した後の工区"] = kept
        value["入れ直した後の件数"] = len(kept) if kept is not None else None
    return {"records": checks, "工区の仮の割当": replacements, "有効な工区の割当": active,
            "確認待ちの工区の割当": [row for row in assignments if row["番号"] in pending]}
