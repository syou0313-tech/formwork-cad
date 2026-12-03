"""仮置きの棚を仕分け、複数の手で拾った値と面を照合する。"""
from collections import defaultdict
from math import dist

from shapely.geometry import LineString, Point

from .s0_intake import HAND_PICK_PROOF
from .s5_geometry import COORDINATE_EPSILON_MM, TOLERANCE_MM

from .s8_matching import coordinates, question, record

SHELF_ROUTES = ("数量に使った", "決まりに使った", "関係しない", "参考として残した")
REFERENCE = SHELF_ROUTES[-1]
HELD = "後回し"
EVIDENCE_ORDER = ("試験・計算", "基準", "設計書・図面", "人が確定した数量と根拠", "推論")
UNMEASURED_IMPACT = "未測定（数量への影響を計算していない）"


def _fields(row):
    value = row.get("値")
    return value if isinstance(value, dict) else {}


def _shelf_destination(shelf):
    route = shelf.get("行き先") or ""
    name, bracket, suffix = route.partition("（")
    detail = suffix.removesuffix("）").strip() if bracket else ""
    if name == REFERENCE:
        detail = (shelf.get("参考の理由") or detail).strip()
    if name in (*SHELF_ROUTES, HELD) and detail:
        return name, detail
    return HELD, "行き先が決まらない"


def _shelf_comparison(first, later, step):
    """既存の段が返す比較結果は、元の読み全体と直接比べない。"""
    if later is None:
        return False, []
    if isinstance(later, dict):
        if "照合" in later:
            return later["照合"] == "食い違い", [n for n in (later.get("記録番号"),) if n]
        if "食い違う符号" in later:  # S4 の棚と伏図の符号の照合
            refs = [row["記録"] for row in later.get("異なる符号の位置") or ()]
            return bool(later["食い違う符号"]), refs
        if "一致した文字の数" in later:  # S3 の棚と升目の照合
            return bool(later.get("競合")), []
    if (isinstance(step, str) and step.split() and step.split()[-1].startswith(("5-", "6-"))
            and isinstance(first, dict)
            and isinstance(later, list) and all(isinstance(row, dict) and isinstance(row.get("記録"), str)
                                                 for row in later)):
        # 支えと形は、確かめた欄だけを元の部材番号と一緒に保存する。
        conflict = any(
            value is not None and first[key] != value
            for row in later for key, value in row.items()
            if key != "記録" and first.get(key) is not None
        )
        return conflict, list(dict.fromkeys(row["記録"] for row in later))
    return first != later, []


def classify_shelves(shelves, *, comparison_records=(), source_records=(), member_numbers=None,
                     section_uses=None, line_uses=None):
    """8-2b。棚の原記録を残し、行き先と未解決の食い違いを別の記録にする。"""
    proofs = defaultdict(list)
    sources = {r["番号"]: r for r in source_records}
    for proof in comparison_records:
        for depends in proof["頼った値"]:
            proofs[depends].append(proof)
    counts = dict.fromkeys((*SHELF_ROUTES, HELD), 0)
    rows, questions = [], []
    section_uses = section_uses or {}
    line_uses = line_uses or {}
    for original in shelves:
        origin = original["番号"]
        number = f"S8-shelf-{origin}"
        shelf = original.get("仮置き") or {}
        name, detail = _shelf_destination(shelf)
        first, later = shelf.get("最初の読み"), shelf.get("後の読み")
        conflict, comparison_refs = _shelf_comparison(first, later, shelf.get("使う段の手"))
        answered = bool(shelf.get("人の確認") or isinstance(later, dict) and later.get("人の確認"))
        claimed = list(dict.fromkeys(shelf.get("使用先の記録") or ()))
        confirmed = {n: r for n in claimed if (r := sources.get(n)) and r.get("手")
                     and r["状態"] == "確定" and origin in r["頼った値"]}
        quantity = {n: [] for n in confirmed if name == "数量に使った"}
        section_targets, used_words = section_uses.get(origin, ({}, set()))
        for targets in (section_targets, line_uses.get(origin, {})):
            for n, refs in targets.items():
                quantity.setdefault(n, []).extend(refs)
        word_count = 1
        if isinstance(first, dict):
            word_count = max(first.get("文字の数", 0), len(first.get("文字") or ()), 1)
        missing_words = word_count - len(used_words.intersection(range(word_count)))
        partial = bool(section_targets and word_count > 1 and missing_words and name != "数量に使った")
        destinations = []
        for n in quantity:
            if member_numbers is not None and n not in member_numbers:
                continue
            member = n if member_numbers is None else member_numbers[n]
            use = {"手": sources[n]["手"], "部材の番号": member}
            if member != n:
                use["記録番号"] = n
            destinations.append(use)
        rule_uses = []
        if name == "決まりに使った" and confirmed and len(confirmed) == len(claimed):
            rule_uses = [{"手": r["手"], "記録番号": n} for n, r in confirmed.items()]
        if conflict and not answered:
            name, detail = HELD, "最初の読みと後の読みが食い違う"
        elif partial:
            name, detail = HELD, "一部を部材に結んだが、棚の残りの読みを確認できない"
        elif destinations and len(destinations) == len(quantity) and (
            name != "数量に使った" or len(confirmed) == len(claimed)
        ):
            name = "数量に使った"
            detail = "、".join(f"{entry['手']}・{entry['部材の番号']}" for entry in destinations)
        elif name == "数量に使った":
            name, detail = HELD, "数量に使った手と部材を確認できない"
        elif name == "決まりに使った" and not rule_uses:
            name, detail = HELD, "使った決まりと元の記録を確認できない"
        counts[name] += 1
        evidence = [original, *proofs[origin]]
        refs = [*comparison_refs, *confirmed, *quantity, *(r for refs in quantity.values() for r in refs),
                *(use["部材の番号"] for use in destinations)]
        why = detail
        inquiry = None
        value = {"棚の記録": original["番号"], "行き先": name, "行き先の内訳": detail,
                 "最初の読み": first, "後の読み": later, "食い違い": conflict,
                 "参考の理由": detail if name == REFERENCE else None,
                 "保留の理由": detail if name == HELD else None, "仮の仕分け": name == HELD}
        if name == "数量に使った":
            value["数量の使用先"] = destinations
        elif partial:
            value.update({"確認した利用先": destinations, "未確認の文字数": missing_words})
        if name == "決まりに使った":
            value["決まりの使用先"] = rule_uses
        if shelf.get("人の確認"):
            value["確認の問い"] = shelf["人の確認"]
            if shelf.get("確認した記録"):
                refs.append(shelf["確認した記録"])
        if conflict and not answered:
            value["影響"] = UNMEASURED_IMPACT
            q = question(number, "8-2b", original["番号"], "棚の二つの読みを確かめてください",
                         why, evidence, form="I6")
            q.update({"宛て": "管理", "比較": value,
                      "頼った値": list(dict.fromkeys([*q["頼った値"], *refs]))})
            questions.append(q)
            inquiry = q["番号"]
        row = record(number, "8-2b", "棚の行き先", value, "仮" if name == HELD else "確定",
                     why, evidence, question=inquiry, extra_refs=refs, rules=("D67", "D63", "D69"))
        row["仮置き"] = {**shelf, "前の行き先": shelf.get("行き先"), "行き先": f"{name}（{detail}）"}
        rows.append(row)
    return {"records": rows, "questions": questions, "counts": counts}


def _reading_hand(row):
    hand = (row.get("仮置き") or {}).get("読んだ段と手") or row.get("手")
    return hand.split()[-1] if hand and hand.strip() else None


def _reading_value(row):
    shelf = row.get("仮置き")
    return row.get("照合値", shelf.get("最初の読み") if shelf else row["値"])


def _reading_position(row):
    location = row["根拠の位置"]
    page = location.get("頁")
    if not page or page in ("建物", "不明", "集計"):
        return None
    figure = row.get("図") or (row["値"].get("図") if isinstance(row["値"], dict) else None)
    real = location.get("bbox_mm")
    paper = location.get("bbox_紙pt") or (location.get("紙の上の位置") or {}).get("bbox_pt")
    if coordinates(paper, 4):
        return page, figure, "紙pt", tuple(paper)
    if coordinates(real, 4):
        return page, figure, "mm", tuple(real)
    return None


def _evidence_source(row):
    location = row["根拠の位置"]
    value = _fields(row)
    method = row.get("読み方") or row["出どころ"]
    # 文字・注記・リストを同じ図の同じ位置から読んだ場合は一つの出どころ。
    known_methods = {"線": "線", "文字": "文字", "注記": "文字", "リスト": "文字"}
    return location.get("頁"), row.get("図") or value.get("図"), known_methods.get(method, "方法不明")


def _independent_count(rows):
    sources = defaultdict(set)
    for row in rows:
        page, figure, method = _evidence_source(row)
        if row["状態"] == "確定":
            sources[page, figure].add(method)
    return sum(len(methods - {"方法不明"}) or 1 for methods in sources.values())


def _strength(row):
    kind = row.get("根拠の種類")
    if not kind and _reading_position(row):
        if row["出どころ"] in ("線", "文字", "注記", "リスト"):
            kind = "設計書・図面"
        elif row["出どころ"] == "人" and row["状態"] == "確定" and row.get("頼った値"):
            kind = "人が確定した数量と根拠"
    return EVIDENCE_ORDER.index(kind) if kind in EVIDENCE_ORDER else len(EVIDENCE_ORDER)


def _compare_group(group, values=None, extra_refs=(), *, number=None, location=None):
    """違う値が来た時は、強さが同じ根拠を残し、数量の影響は測ってから添える。"""
    number = number or f"S8-reading-{group[0]['番号']}"
    candidates = values if values is not None else {row["番号"]: _reading_value(row) for row in group}
    first, *later = candidates.values()
    conflict = any(value != first for value in later)
    roots = _independent_count(group) if not conflict else None
    why = "同じ値を照合した"
    winners = []
    q = None
    certain = not conflict and roots >= 2 and first is not None
    if not conflict:
        winners = [row["番号"] for row in group] if certain else []
        if not certain:
            why = "同じ値だが確定できる別の根拠が二つそろわない"
    else:
        strength = min(_strength(row) for row in group)
        strongest = [row for row in group if _strength(row) == strength]
        best = candidates[strongest[0]["番号"]]
        certain = (strength < EVIDENCE_ORDER.index("推論") and best is not None
                   and all(candidates[row["番号"]] == best for row in strongest)
                   and any(row["状態"] == "確定" for row in strongest))
        if certain:
            winners = [row["番号"] for row in strongest if row["状態"] == "確定"]
            why = "より強く確定している根拠の値を採った"
        else:
            why = "同じ強さで割れたか、確定に使える根拠が足りない"
            q = question(number, "8-2c", group[0]["対象"], "食い違う読みを確かめてください",
                         why, group, form="I6")
            q.update({"宛て": "管理", "候補の値": candidates, "影響": UNMEASURED_IMPACT})
            if values is not None:
                q.update({"照合した欄": list(first), "取り合い": location})
            q["頼った値"] = list(dict.fromkeys([*q["頼った値"], *extra_refs]))

    compared = {"結果": why, "候補": candidates, "独立した根拠の数": roots, "採った番号": winners,
                "食い違い": conflict}
    if values is not None:
        compared.update({"照合した欄": list(first), "取り合い": location})
    if conflict:
        compared["影響"] = UNMEASURED_IMPACT
    return record(number, "8-2c", "複数の手の読みの照合", compared, "確定" if certain else "仮",
                  why, group, question=q["番号"] if q else None, extra_refs=extra_refs,
                  rules=("D63", "D68", "D69")), q


def _contact_edge(contact):
    ends = contact.get("辺")
    if (not isinstance(ends, (tuple, list)) or len(ends) != 2 or
            not (all(coordinates(end, 2) for end in ends) or all(coordinates(end, 3) for end in ends))):
        return None
    a, b = sorted(tuple(point) for point in ends)
    return (a, b) if a != b else None


def _contacts(row):
    return row.get("辺ごとの接する物") or _fields(row).get("辺ごとの接する物") or ()


def _floor_sources(row, sources):
    """高さの区画番号から、辺を拾った形の記録まで戻す。"""
    for number in _fields(row).get("両側の区画") or ():
        origin = sources.get(number)
        if not origin:
            continue
        if origin["対象"] == "区画の床の高さ":
            floor = sources.get(_fields(origin).get("区画"))
            if floor and floor["対象"] == "床の範囲" and floor["番号"] in origin.get("頼った値", ()):
                yield floor, (number, floor["番号"])
        elif origin["対象"] == "床の範囲":
            yield origin, (number,)


def _face_number(contact):
    return contact.get("面の番号") or contact.get("面")


def _edges_overlap(left, right):
    if left is None or right is None:
        return False
    return LineString(left).intersection(LineString(right)).length > COORDINATE_EPSILON_MM


def _face_locations(row, contact, edge, floor_sources, aliases):
    member = contact.get("部材の番号")
    face = _face_number(contact)
    if member and face:
        return [(aliases.get(member, (member,))[0], face, ())]
    if face and (row["対象"] == "床の範囲" or row["番号"] in aliases):
        return [(aliases.get(row["番号"], (row["番号"],))[0], face, ())]
    found = []
    for floor, refs in floor_sources:
        if contact.get("区画") and contact["区画"] not in refs:
            continue
        matched = {
            _face_number(border)
            for border in _contacts(floor) if _edges_overlap(_contact_edge(border), edge) and _face_number(border)
        }
        if len(matched) == 1:
            member = aliases.get(floor["番号"], (floor["番号"],))[0]
            found.append((member, next(iter(matched)), refs))
    return found


def _compare_faces(readings, sources, aliases):
    faces = defaultdict(dict)
    unresolved = []
    for row in readings:
        floor_sources = list(_floor_sources(row, sources)) if row["対象"] == "床の辺の高さ" else []
        for index, contact in enumerate(_contacts(row), 1):
            edge = _contact_edge(contact)
            locations = _face_locations(row, contact, edge, floor_sources, aliases) if edge and _reading_hand(row) else []
            if not locations:
                unresolved.append(record(
                    f"S8-face-location-{row['番号']}-{index}", "8-2c", "面の照合先が不明",
                    {"元の記録": row["番号"], "辺の順番": index, "辺": contact}, "不明",
                    "床・辺の根拠から照合する部材と面を一つに結べない", [row],
                    extra_refs=[n for _, refs in floor_sources for n in refs], rules=("D68", "D73"),
                ))
            for member, face, refs in locations:
                _, edges, basis = faces[member, face].setdefault(row["番号"], (row, [], []))
                edges.append({"辺_mm": edge, "接する物": contact.get("接する物")})
                basis.extend(refs)
    duplicates = []
    for (member, face), claims in faces.items():
        rows = [row for row, _, _ in claims.values()]
        hands = {_reading_hand(row) for row in rows}
        if len(hands) < 2:
            continue
        why = "同じ部材の同じ面を複数の手が拾った"
        duplicates.append(record(
            f"S8-face-{rows[0]['番号']}-{member}-{face}", "8-2c", "二重に拾った面",
            {"部材の番号": member, "面の番号": face, "手": sorted(hands),
             "各記録の辺ごとの接する物": {key: edges for key, (_, edges, _) in claims.items()}},
            "仮", why, rows, extra_refs=[n for _, _, refs in claims.values() for n in refs], rules=("D68", "D73"),
        ))
    return duplicates, unresolved


def _figure_basis(row):
    value = _fields(row)
    return row["根拠の位置"].get("頁"), value.get("図"), value.get("棟"), value.get("床の階")


def _column_face_at_joint(column, edge):
    # 位置の採用で移動する前の、元の図の輪郭を使う。
    value = _fields(column)
    ring = value.get("図面の外周_mm") or value.get("外周_mm")
    if not isinstance(ring, (list, tuple)) or len(ring) < 3 or not all(coordinates(p, 2) for p in ring):
        return None
    ends = [Point(p) for p in edge]
    segments = [tuple(sorted((tuple(a), tuple(b)))) for a, b in zip(ring, [*ring[1:], ring[0]])
                if tuple(a) != tuple(b)]
    matches = [segment for segment in segments
               if all(LineString(segment).distance(p) <= COORDINATE_EPSILON_MM for p in ends)]
    return matches[0] if len(matches) == 1 else None


def _wall_edge_at_joint(raw, edge):
    rails = _fields(raw).get("線の端_mm")
    if not isinstance(rails, (list, tuple)) or len(rails) != 2 or not all(_contact_edge({"辺": r}) for r in rails):
        return None
    contact = LineString(edge)
    nearby = [
        points for points in zip(*rails)
        if all(contact.distance(Point(point)) <= TOLERANCE_MM for point in points)
    ]
    return nearby[0] if len(nearby) == 1 else None


def _joint_values(face, end):
    a, b = face
    length = dist(a, b)
    normal = ((b[1] - a[1]) / length, (a[0] - b[0]) / length)
    projection = [sum(coord * axis for coord, axis in zip(point, normal)) for point in (a, *end)]
    face_value, *wall_values = projection
    wall_values = [
        face_value if abs(value - face_value) <= COORDINATE_EPSILON_MM else value for value in wall_values
    ]
    if abs(wall_values[0] - wall_values[1]) <= COORDINATE_EPSILON_MM:
        return face_value, wall_values[0]
    return face_value, sorted(wall_values)


def _compare_column_wall_joints(readings, sources, aliases):
    for wall in readings:
        if wall["対象"] != "壁の形":
            continue
        basis = _figure_basis(wall)
        raw_readings = [
            sources[n] for n in wall.get("頼った値", ()) if n in sources and sources[n].get("段") == "S4"
            and _fields(sources[n]).get("種類") == "壁" and _fields(sources[n]).get("線の端_mm")
        ]
        if len(raw_readings) != 1 or not all(basis[:2]):
            continue
        raw = raw_readings[0]
        if _figure_basis(raw) != basis or not _reading_hand(raw):
            continue
        for index, contact in enumerate(_contacts(wall), 1):
            if not str(_face_number(contact)).startswith("側面"):
                continue
            target = contact.get("接する物")
            column = sources.get(aliases.get(target, (target,))[0])
            if not column or column.get("段") != "S5" or _fields(column).get("種類") != "柱":
                continue
            if _figure_basis(column) != basis or not _reading_hand(column):
                continue
            edge = _contact_edge(contact)
            if edge is None or len(edge[0]) != 2:
                continue
            face, end = _column_face_at_joint(column, edge), _wall_edge_at_joint(raw, edge)
            if face is None or end is None:
                continue
            field = "取り合い面の位置_mm"
            left, right = _joint_values(face, end)
            values = {column["番号"]: {field: left}, raw["番号"]: {field: right}}
            yield _compare_group(
                [column, raw], values, extra_refs=[wall["番号"], target],
                number=f"S8-joint-{wall['番号']}-{index}", location={"辺_mm": edge, "図": basis[1]},
            )


def _reading_key(row, position):
    if key := row.get("照合対象"):
        return "照合対象", key
    value = _fields(row)
    place = value.get("取り合いの位置_mm")
    if position[1] and coordinates(place, 2) and isinstance(row.get("照合値"), dict):
        return "取り合い", position[:2], value.get("棟"), value.get("階識別子"), tuple(place)
    return row["対象"], position


def _compare_by_field(key, group, open_questions):
    """全部の値を一つに比べず、同じ測定項目を拾った手だけを組にする。"""
    by_field = defaultdict(list)
    for row in group:
        for field, value in row["照合値"].items():
            if value is not None:
                by_field[field].append(row)
    by_readings = defaultdict(list)
    for field, rows in by_field.items():
        if len({_reading_hand(row) for row in rows}) > 1:
            by_readings[tuple(row["番号"] for row in rows)].append(field)
    location = {"照合対象": key[1]} if key[0] == "照合対象" else {"図": key[1][1], "位置_mm": key[-1]}
    for index, (numbers, fields) in enumerate(by_readings.items(), 1):
        chosen = [row for row in group if row["番号"] in numbers]
        values = {row["番号"]: {field: row["照合値"][field] for field in sorted(fields)} for row in chosen}
        yield _compare_group(chosen, values, number=f"S8-reading-{group[0]['番号']}-comparison-{index}",
                             location=location)
    compared = {number for numbers in by_readings for number in numbers}
    for row in group:
        if row["番号"] not in compared:
            yield from _one_hand_comparisons([row], open_questions)


def _one_hand_comparisons(group, open_questions):
    """手拾いは元の一件ごとに引き渡す。別の読みの証明を共用しない。"""
    ordinary = []
    for row in group:
        if row["状態"] != "手拾い":
            ordinary.append(row)
            continue
        number = f"S8-reading-{row['番号']}"
        proof = row.get("手拾いの証明") or {}
        complete = all(proof.get(field) for field in HAND_PICK_PROOF)
        reply = proof.get("問いと答え")
        pending = isinstance(reply, dict) and not reply.get("答え")
        original_question = row.get("問いの番号")
        linked = (pending and original_question in open_questions
                  and (reply.get("番号") or reply.get("問いの番号")) == original_question)
        reason, state = "一つの手で拾った", "手拾い"
        inquiry = None
        question_id = None
        if complete and linked:
            reason, state = "元の手拾いの数量と根拠が回答待ち", "仮"
            question_id = original_question
        elif not complete or pending:
            reason, state = "元の手拾いの証明に不足がある", "不明"
            inquiry = question(number, "8-2c", row["番号"], "元の手拾いの証明を確かめてください",
                               reason, [row], form="I6")
            inquiry["宛て"] = "管理"
            question_id = inquiry["番号"]
        compared = record(number, "8-2c", "複数の手の読みの照合",
                          {"結果": reason, "採った番号": [], "元の状態": ["手拾い"]},
                          state, reason, [row], rules=("D50", "D68"), question=question_id)
        if complete:
            compared["手拾いの証明"] = dict(proof)
        yield compared, inquiry

    if ordinary:
        why = "一つの手で拾った"
        states = {row["状態"] for row in group}
        state = next(iter(states)) if len(states) == 1 else "仮"
        yield record(
            f"S8-reading-{ordinary[0]['番号']}", "8-2c", "複数の手の読みの照合",
            {"結果": why, "採った番号": [], "元の状態": sorted(states)}, state, why, group, rules=("D68",),
        ), None


def compare_readings(readings, *, source_records=(), aliases=None, open_questions=()):
    """8-2c。同じ所の複数の読みと、面の二重の拾いを別々に数える。"""
    readings = list(readings)
    aliases = aliases or {}
    sources = {r["番号"]: r for r in source_records}
    sources.update((r["番号"], r) for r in readings)
    groups = defaultdict(list)
    unlocated = {}
    for row in readings:
        position = _reading_position(row)
        if not position or not _reading_hand(row):
            unlocated[row["番号"]] = row
            continue
        groups[_reading_key(row, position)].append(row)
    records, questions = [], []
    for key, group in groups.items():
        if key[0] in ("取り合い", "照合対象") and all(isinstance(row.get("照合値"), dict) for row in group):
            comparisons = _compare_by_field(key, group, open_questions)
        elif len({_reading_hand(row) for row in group}) > 1:
            comparisons = [_compare_group(group)]
        else:
            comparisons = _one_hand_comparisons(group, open_questions)
        for compared, inquiry in comparisons:
            records.append(compared)
            if inquiry:
                questions.append(inquiry)
    for compared, inquiry in _compare_column_wall_joints(readings, sources, aliases):
        records.append(compared)
        if inquiry:
            questions.append(inquiry)
    duplicates, unknown_faces = _compare_faces(readings, sources, aliases)
    review = [
        record(f"S8-reading-location-{row['番号']}", "8-2c", "照合する位置が不明",
               {"元の記録": row["番号"], "読み": _reading_value(row)}, "不明",
               "読みの位置・手または面の根拠が足りないため別の物として残した", [row], rules=("D68", "D73"))
        for row in unlocated.values()
    ]
    review.extend(unknown_faces)
    return {"records": [*records, *duplicates, *review], "questions": questions, "review_rows": review}
