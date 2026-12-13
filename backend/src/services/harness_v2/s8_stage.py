"""S8。前段の記録の突き合わせ、審査、次の手への引き渡し。"""

from collections import Counter, defaultdict
import hashlib
from itertools import chain
from math import dist, isfinite
import re

from . import gates, s0_intake, s2_levels, s2_zones, s3_stage, s4_stage, s6_stage, s8_gate, s8_handoff, s8_matching, s8_shelves
from .pipeline_ai import review_material
from .pipeline_stream import record_rows
from .question_payload import Question

OPEN = ("開いている", "直す待ち", "人の確認待ち")
MEMBER_KEYS = ("支え", "梁", "基礎", "床", "壁", "階段", "その他")
PAIR_TARGETS = ("梁のスパン", "線の対の照合保留", "線の対の行き先", "部材に使わない線の対",
                "部材の線ではない対", "線の対の探索保留")
COLUMN_FIELDS = ("種類", "棟", "柱の階", "階識別子", "位置_mm", "符号", "符号の札",
                 "断面の記録", "上下の照合番号", "通り")
READING_STEPS = ("6-9", "6-9a", "6-9b", "7-4")
DETAIL_MEMBERS = {"6-9": "階段", "6-9a": "その他"}
REFERENCE_INSTRUCTION = ("参考として残した物のうち、型枠の数量か決まりに効くのに参考にしている物だけを挙げてください。"
                         "挙げる時は、効く部材か手の番号を付けてください。")


def _review_gate(value):
    data = dict(value)
    for key in ("上流がずれる原因", "後で詰める"):
        if key in value:
            data[key] = [
                {"理由": r.get("理由"), "件数": r.get("件数")} if isinstance(r, dict)
                else {"理由": r[0], "件数": r[1]}
                for r in value[key] if isinstance(r, dict) or isinstance(r, (tuple, list)) and len(r) == 2
            ]
    return data


def _review_material(request, previous, stage):
    material = review_material(request, previous, stage)
    grouped = defaultdict(dict)
    for entry in request.get("表", ()):
        if (origin := entry.get("段")) and origin != stage:
            grouped[origin][entry["番号"]] = entry
    if grouped:
        previous = {key: dict(value) for key, value in previous.items()}
        for origin, entries in grouped.items():
            group = previous.setdefault(origin, {})
            current = {row.get("番号", row.get("行")): row for row in group.get("表", ())}
            group["表"] = list({**entries, **current}.values())
        material["前段の結果"] = previous
    rows = {row.get("番号", row.get("行")): row for row in request.get("表", ())}
    columns = ("手", "区分", "棟", "対象", "結果", "部材の番号", "頼った値", "棚の記録", "参考の理由",
               "最初の読み", "見直す観点", "効く候補", "未確定の内訳")
    for entry in material["表"]:
        original = rows.get(entry.get("番号", entry.get("行")), {})
        entry.update({key: original[key] for key in columns if key in original})
    for entry, original in zip(material["検算"], request.get("検算", ())):
        entry.update({key: original[key] for key in ("番号", "頼った値") if key in original})
    causes = _review_gate(request.get("門の数", {}))
    for key in ("門", "上流がずれる原因", "後で詰める"):
        if key in causes:
            material["門の数"][key] = causes[key]
    return material


def review_context(saved, stage):
    """前段の審査で保存した結果表と検算を、記録番号つきのままつなぐ。"""
    previous = saved.get("審査に渡した表") or {}
    # 過去の保存形式には高さの出口の審査だけが集約されている。
    if stage == "S7" and not previous.get("区分の審査を含む") and saved.get("質問の記録"):
        from .pipeline import review_summary

        receipts = {item["記録"]["番号"]: item for item in saved["質問の記録"]
                    if item.get("指示文", {}).get("型") == "Q12"}
        if receipts:
            previous = review_summary(receipts)
    material = _review_material({
        "表": previous.get("表", ()), "検算": previous.get("検算", ()),
        "門の数": {**previous.get("門の数", {}), **saved.get("gate", {})},
    }, {}, stage)
    return {key: material[key] for key in ("表", "門の数", "検算")}


def question_port(ai, *, previous_reviews=None, reference_instruction=None):
    """図を伴わない審査を既存の質問の台帳に渡す。"""
    def ask(request):
        material = _review_material(request, previous_reviews or {}, "S8")
        shown = {key: material[key] for key in ("表", "門の数", "検算", "前段の結果")}
        shown["段の名前"] = request["段の名前"]
        if request["参考の一覧"]:
            shown["参考の見直しの指示"] = reference_instruction or REFERENCE_INSTRUCTION
        question = Question(
            "Q12", request["番号"], "突き合わせ", "段の表", shown=shown,
            checks={"review_facts": shown["検算"]}, depends=tuple(request["頼った値"]),
            stage="S8", step="8-5",
        )
        reply = ai.submit(question, native=True).result()
        receipt = ai.receipts[question.number]
        calls = sum(not r.get("呼ばなかった") for r in receipt["試行"])
        answer = reply.ai_question["答え"]
        if answer is None:
            return {"失敗": reply.record["理由"], "送信回数": calls}
        return {**answer, "送信回数": calls}

    ask.checks_shape = True
    return ask


def _unique(records):
    return {r["番号"]: r for r in records}


def _data(row):
    value = row.get("値")
    return value if isinstance(value, dict) else {}


def _links(row):
    return [key for key in (_data(row).get("元の部材"), _data(row).get("部材"), *row.get("頼った値", ()))
            if isinstance(key, str)]


def _members(supports, shapes, heights):
    """形の記録を代表にし、元の部材と高さの番号を照合に使えるようにする。"""
    members, aliases, related = {}, {}, defaultdict(dict)
    for result in (supports, shapes):
        preceding = dict(aliases)
        details = defaultdict(list)
        for row in result.get("records", ()):
            if kind := DETAIL_MEMBERS.get(row.get("手")):
                if row.get("対象") in ("階段の形", "小物の形"):
                    details[kind].append(row)
        for key in MEMBER_KEYS:
            for row in result.get(key, details.get(key, ())):
                if row["対象"] in ("床の面積の検算", "床の閉じない辺", "床の輪郭待ち"):
                    continue
                number = row["番号"]
                if key == "基礎" and row["対象"] == "基礎の部材と接続順":
                    continue
                # 後から拾い直した同じ種類の部材だけを結ぶ。梁の接する柱を梁の別名にしない。
                source = next((n for n in _links(row) if n in preceding and preceding[n][1] == key), None)
                old = aliases[source][0] if source else number
                aliases[number] = old, key
                members[old] = row
                related[old][number] = row
    for key in ("梁の高さ", "柱の高さ", "床の高さ"):
        for row in heights.get(key, ()):
            number = row["番号"]
            kind = {"梁の高さ": "梁", "柱の高さ": "支え", "床の高さ": "床"}[key]
            source = next((n for n in _links(row) if n in aliases and aliases[n][1] == kind), None)
            if source:
                old = aliases[source][0]
            else:
                old = number
                members[old] = row
            aliases[number] = old, kind
            related[old][number] = row
    return members, aliases, related


def _floor_id(value):
    return (s2_levels.floor_identifier(value) or value) if isinstance(value, str) else None


def _symbol_checks(sections, observations, missing):
    """符号は種類で分け、断面に明示された適用範囲を越えて一致にしない。"""
    buckets = defaultdict(lambda: ([], []))
    unknown = ([], [])
    for section in sections:
        value = _data(section)
        code = value.get("符号")
        if not isinstance(code, str) or not code.strip():
            missing["S3 リストの符号"] += 1
            unknown[0].append(section)
            continue
        kind = value.get("種類") or s3_stage._section_kind(value)
        scope = kind, value.get("棟"), value.get("適用図"), _floor_id(value.get("階"))
        buckets[scope][0].append(section)
    scope_index = defaultdict(set)
    for scope, (rows, _) in buckets.items():
        for row in rows:
            scope_index[_data(row).get("符号")].add(scope)
    for observation in observations:
        value = _data(observation)
        code, kind = value.get("符号"), value.get("種類")
        if not isinstance(code, str) or not code.strip():
            missing["S4 伏図の符号"] += 1
            unknown[1].append(observation)
            continue
        inferred = s3_stage.symbol_kind(code)
        kind = inferred if kind in (None, "梁") and inferred else kind
        place = (kind, value.get("棟"), value.get("図"),
                 _floor_id(value.get("柱の階" if kind == "柱" else "床の階") or value.get("階識別子")))
        hits = sorted((scope for scope in scope_index[code]
                       if (scope[0] in (None, kind) or scope[0] == "梁" and kind in ("大梁", "小梁"))
                       and all(expected is None or actual == expected for expected, actual in zip(scope[1:], place[1:]))),
                      key=repr)
        if hits:
            for scope in hits:
                buckets[scope][1].append(observation)
        else:
            # 同じ範囲にある別符号も同じ台帳で出す。
            buckets[place][1].append(observation)
    # 一枚の観測が複数の適用範囲に使われた場合も、記録番号を一意にする。
    output = []
    for index, (left, right) in enumerate([*buckets.values(), unknown], 1):
        for result in s8_matching.compare_symbols(left, right):
            result["番号"] += f"-{index}"
            output.append(result)
    return output


def _dashed_shelf(row):
    return row.get("対象") in ("破線の 2 本線", "下に隠れた部材の 2 本線")


def _held_lines(inventory, base):
    """保存された原線と相手候補を展開し、一つの対に両側の根拠を残す。"""
    figures = (base.get("図の土台") or {}).get("渡す図", {})
    prefixes = {f"S4-{figure}-{link['床の階']}": figure for figure, definition in figures.items()
                for link in definition.get("階の対応", ()) if link.get("床の階")}
    grouped = defaultdict(list)
    for row in inventory:
        if row["対象"] != "線の対の探索保留":
            continue
        value = _data(row)
        job = row["番号"].partition("-excluded-line-")[0]
        figure = value.get("図") or prefixes.get(job)
        if not isinstance(figure, str) or not figure:
            matches = [key for key in figures if job.startswith(f"S4-{key}-")]
            if len(matches) == 1:
                figure = matches[0]
        origin = value.get("原線")
        candidates = value.get("候補") or {}
        if isinstance(candidates, dict):
            candidates = candidates.get("候補") or ()
        partners = {c["相手"] if isinstance(c, dict) and type(c.get("相手")) in (str, int)
                    and c["相手"] != origin else None: None for c in candidates}
        for partner in partners or (None,):
            pair = [origin, partner] if all(type(line) in (str, int) for line in (origin, partner)) else None
            key = (value.get("棟"), figure, value.get("床の階"), frozenset(pair)) if figure and pair else (row["番号"], partner)
            grouped[key].append((row, figure, pair))
    proofs = []
    for grouped_rows in grouped.values():
        first, figure, pair = grouped_rows[0]
        suffix = hashlib.sha256(repr(pair).encode()).hexdigest()[:16]
        proofs.append(s8_matching.record(
            f"{first['番号']}-pair-{suffix}", "8-2", "探索を保留した対",
            {"棟": _data(first).get("棟"), "図": figure, "床の階": _data(first).get("床の階"),
             "線の対": pair, "原線": pair or [_data(first).get("原線")]},
            "不明", first["理由"], [r for r, _, _ in grouped_rows],
            question=first.get("問いの番号"),
        ))
    return proofs


def _line_rows(base, symbols, shelves, members, aliases, open_ids, missing):
    explicit = base.get("破線の対", ())
    inventory = _unique([*explicit, *symbols.get("線の対", ()), *symbols.get("スパン", ()),
                         *(r for r in symbols.get("records", ()) if r["対象"] in PAIR_TARGETS),
                         *(r for r in shelves if _dashed_shelf(r))])
    held = _held_lines(inventory.values(), base)
    archive = []
    for row in [*(r for r in inventory.values() if r["対象"] != "線の対の探索保留"), *held]:
        value = _data(row)
        if _dashed_shelf(row):
            original = (row.get("仮置き") or {}).get("最初の読み")
            source = original if isinstance(original, dict) else value
            lines = source.get("線の対") or source.get("線")
            value = {**value, "図": source.get("図"), "線の対": lines, "線種": source.get("種類") or "破線"}
            if len(lines or ()) != 2:
                value.update({"原線": lines, "線の対": None})
        # 手拾いの範囲は対の出どころが明記されている時だけ、この台帳でも数える。
        if row["対象"] == "手拾いの範囲" and "線の対" not in value:
            continue
        archive.append({**row, "値": value})
    shapes = [r for r in members.values() if "線の対" in _data(r)]
    # 同じ原線から別々の区間を取った時だけ、実寸の端から区間を区別する。
    intervals = defaultdict(set)
    for row in archive:
        value = row["値"]
        key = s8_matching._line_key(row)
        ends = _line_ends(value)
        if key and ends:
            intervals[key[:2]].add(ends)

    def with_interval(row):
        key = s8_matching._line_key(row)
        if key and key[2] is None and len(intervals.get(key[:2], ())) > 1:
            ends = _line_ends(_data(row))
            if ends:
                return {**row, "値": {**row["値"], "線の区間": str(ends)}}
        return row

    archive = [with_interval(r) for r in archive]
    confirmed = defaultdict(list)
    for basis in shapes:
        row = with_interval(basis)
        key = s8_matching._line_key(row)
        if key:
            confirmed[key].append(row)
        else:
            missing[f"{row['段']} 部材の線の対の原線番号と図"] += 1
            archive.append(row)
    claims, represented = [], {s8_matching._line_key(r) for r in archive}
    for row in archive:
        value = row["値"]
        key = s8_matching._line_key(row)
        if key is None:
            missing[f"{row['段']} 線の対の原線番号と図"] += 1
        if value.get("行き先"):
            if value["行き先"] == "部材":
                linked = aliases.get(value.get("部材の番号"))
                if linked and any(candidate["番号"] == members[linked[0]]["番号"] for candidate in confirmed.get(key, ())):
                    # 下の形の記録を唯一の行き先にする。
                    continue
                missing[f"{row['段']} 線の対が指す部材の記録"] += 1
                claims.append({**row, "値": {**value, "行き先": None}})
            else:
                claims.append(row)
        elif (value.get("対象外") is True or row["対象"] == "部材の線ではない対") and row["状態"] == "確定":
            claims.append({**row, "値": {**value, "行き先": "部材でない", "理由": row["理由"]}})
        elif key and confirmed.get(key):
            continue
        elif row.get("問いの番号") in open_ids:
            claims.append({**row, "値": {**value, "行き先": "質問"}})
        else:
            missing[f"{row['段']} 線の対の行き先の記録"] += 1
    for key, rows in confirmed.items():
        for row in rows:
            if key not in represented:
                missing["S4 部材の線の対に対応する探索台帳"] += 1
            claims.append({**row, "値": {**row["値"], "行き先": "部材", "部材の番号": row["番号"]}})
    return archive, claims, held


def _line_ends(value):
    rails = value.get("線の端_mm")
    if isinstance(rails, (list, tuple)) and len(rails) == 2 and all(
        isinstance(rail, (list, tuple)) and len(rail) == 2
        and all(s8_matching.coordinates(p, 2) for p in rail) for rail in rails
    ):
        return tuple(sorted(tuple(sorted(tuple(p) for p in rail)) for rail in rails))
    return None


def _ordered_floors(base):
    """土台の実際の高さ台帳から、記録をたどれる隣接の階だけを渡す。"""
    roots = _unique(base.get("records", ()))
    pairs = []
    for building, heights in base.get("高さ", {}).items():
        tag = re.sub(r"[^0-9A-Za-z]+", "", building) or "all"
        levels = heights.get("階", {})
        for link in heights.get("階高", {}):
            lower, arrow, upper = link.partition("→")
            if not arrow or lower not in levels or upper not in levels:
                continue
            refs = []
            for name in (lower, upper):
                entry = levels[name]
                keys = (entry.get("記録"), f"S2-height-{building}-{name}-answer", f"S2-height-{tag}-{name}")
                original = next((roots[n] for n in keys if n in roots and roots[n]["状態"] == "確定"
                                 and _data(roots[n]).get("高さ_1階基準_mm") == entry.get("高さ_1階基準_mm")), None)
                if original:
                    refs.append(original)
            if len(refs) == 2 and refs[0]["番号"] != refs[1]["番号"]:
                pairs.append(s8_matching.record(
                    f"S8-floor-{refs[0]['番号']}-{refs[1]['番号']}", "8-3", "照合する隣り合う階",
                    {"棟": building, "下階": lower, "上階": upper}, "確定", "階の台帳の並びを使う", refs,
                ))
    return pairs


def _column_checks(base, supports, aliases, members, sections, reread_failed, missing, *, confirmed_pairs=None):
    columns = [r for r in supports.get("支え", ()) if _data(r).get("種類") in (None, "柱", "基礎柱", "柱脚")]
    represented = {aliases[r["番号"]][0] for r in columns}
    columns.extend(r for n, r in members.items() if n not in represented and
                   (_data(r).get("種類") in ("柱", "基礎柱", "柱脚") or r["対象"] == "種類が未確認の支え"
                    or aliases[r["番号"]][1] == "支え" and not _data(r).get("種類")))
    generated = [] if base.get("上下の階") else _ordered_floors(base)
    pairs = base.get("上下の階") or generated
    # 柱の階を床の階とは区別し、形の記録の根拠がある欄だけ補う。
    by_floor, pending = defaultdict(list), []
    normalized = []
    for origin in columns:
        number = origin["番号"]
        shape = members[aliases[number][0]]
        value = {}
        evidence = {}
        for source in (origin, shape):
            for key in COLUMN_FIELDS:
                field = _data(source).get(key)
                if field is not None and field != "":
                    value[key] = field
                    evidence[key] = {"記録": source["番号"], "状態": source["状態"]}
        floor = _floor_id(value.get("柱の階") or value.get("階識別子"))
        if "柱の階" in evidence:
            evidence["階識別子"] = evidence["柱の階"]
        value["階識別子"] = floor
        state = "確定" if evidence and all(r["状態"] == "確定" for r in evidence.values()) else "仮"
        adapted = {**origin, "値": value, "状態": state, "欄の根拠": evidence}
        normalized.append(adapted)
        if not value.get("種類"):
            pending.append((adapted, "支えの種類が未確認"))
            missing["S5 支えの種類"] += 1
            continue
        absent = []
        if not value.get("棟") or not floor:
            absent.append("柱の棟と階")
        if not s8_matching.coordinates(value.get("位置_mm"), 2):
            absent.append("柱の位置_mm")
        if not value.get("符号") and not value.get("符号の札") and not value.get("断面の記録"):
            absent.append("柱の符号の札または断面の記録")
        for name in absent:
            missing[f"S5 {name}"] += 1
        by_floor[value.get("棟"), floor].append(adapted)

    output, questions, associated = [], [], set()
    for pair in pairs:
        value = _data(pair)
        lower, upper = value.get("下階"), value.get("上階")
        if not lower or not upper or lower == upper or not value.get("棟"):
            pending.append((pair, "上下の階の区別が確認できない"))
            missing["S2 隣り合う上下の階と棟"] += 1
            continue
        floors = _floor_id(lower), _floor_id(upper)
        if floors[0] == floors[1]:
            pending.append((pair, "上下の階の区別が確認できない"))
            missing["S2 隣り合う上下の階と棟"] += 1
            continue
        pair = {**pair, "値": {**value, "下階": floors[0], "上階": floors[1]}}
        rows = [r for floor in floors for r in by_floor[value["棟"], floor]]
        if not rows:
            continue
        associated.update(r["番号"] for r in rows)
        compared = s8_matching.compare_columns(
            pair, rows, sections=sections, reread_failed=reread_failed,
            confirmed_pairs=(confirmed_pairs or {}).get(pair["番号"], ()),
        )
        output.extend(compared["records"])
        questions.extend(compared["questions"])
    for rows in by_floor.values():
        for row in rows:
            if row["番号"] not in associated:
                pending.append((row, "上下の階の組が未確認"))
                missing["S2 隣り合う上下の階と棟"] += 1
    for row, reason in pending:
        number = f"S8-column-pending-{row['番号']}"
        inquiry = None
        if number in reread_failed or row["番号"] in reread_failed:
            inquiry = s8_matching.question(number, "8-3", row["番号"], "柱が続く階を確かめてください", reason, [row])
            questions.append(inquiry)
        output.append(s8_matching.record(number, "8-3", "上下の柱の照合",
                                         {"結果": reason, "柱": [row["番号"]], "戻す手": None if inquiry else "9-3"},
                                         "不明", reason, [row], question=inquiry["番号"] if inquiry else None))
    expected = _unique([*normalized, *(r for r, _ in pending)])
    for row in output:
        evidence = {n: expected[n]["欄の根拠"] for n in row["値"]["柱"]
                    if n in expected and "欄の根拠" in expected[n]}
        row["値"]["柱の欄の根拠"] = evidence
        row["頼った値"] = list(dict.fromkeys([*row["頼った値"], *(
            value["記録"] for fields in evidence.values() for value in fields.values())]))
    return output, questions, list(expected.values()), generated


def _verified_column_answers(columns, questions, answers, inventory, floors, sections):
    """確認した候補の柱だけを、上下の階と位置を再計算して結ぶ。"""
    found = {r["問いの番号"]: r for r in columns if r.get("問いの番号")}
    members = _unique(inventory)
    levels = _unique(floors)
    selections, memberships = defaultdict(list), defaultdict(set)
    for q in questions:
        submitted = answers.get(q["番号"])
        if not isinstance(submitted, dict) or not isinstance(peer := submitted.get("選んだ"), str):
            continue
        original = found.get(q["番号"])
        if original is None or peer not in q["候補"] or q["対象"] not in members or peer not in members:
            continue
        floor = next((levels[n] for n in original["頼った値"] if n in levels), None)
        if floor is None:
            continue
        floor = {**floor, "値": {**floor["値"], **{
            key: _floor_id(floor["値"].get(key)) for key in ("下階", "上階")
        }}}
        pair = (q["対象"], peer)
        results = s8_matching.compare_columns(floor, [members[n] for n in pair], sections=sections)["records"]
        if len(results) != 1 or results[0]["状態"] != "確定":
            continue
        key = floor["番号"], frozenset(pair)
        selections[key].append((tuple(results[0]["値"]["柱"]), original, q, submitted))
        for n in pair:
            memberships[floor["番号"], n].add(key)
    return {key: detail for key, detail in selections.items()
            if all(len(memberships[key[0], n]) == 1 for n in key[1])}


def _column_rereads(reread_result, preliminary, available):
    checks = _unique(preliminary)
    replacements = _unique(reread_result.get("差し替えた記録", ()))
    adopted, by_check, previous = {}, {}, {}
    for receipt in reread_result.get("records", ()):
        if receipt.get("手") != "9-3":
            continue
        refs = receipt.get("頼った値", ())
        finding = next((checks[n] for n in refs if n in checks), None)
        if not finding or not _data(finding).get("戻す手"):
            continue
        number = finding["番号"]
        by_check[number] = receipt
        previous[number] = finding
        target = _data(receipt).get("差し替える記録")
        replacement = replacements.get(target)
        original = available.get(target)
        if (receipt["状態"] == "確定" and receipt["確かめ"] == "通った"
                and target in finding["頼った値"] and original and replacement
                and replacement.get("段") == original["段"]
                and (replacement.get("差し替え") or {}).get("前の値") == original["値"]):
            adopted[target] = {**replacement, "頼った値": list(dict.fromkeys(
                [*replacement["頼った値"], *original["頼った値"]]))}
    return adopted, by_check, previous


def _zone_member_points(member, kind):
    data = _data(member)
    point = data.get("位置_mm")
    if (kind == "支え" and data.get("種類") == "柱"
            and s8_matching.coordinates(point, 2)):
        return [point]
    rails = data.get("線の端_mm")
    if kind not in ("梁", "壁") or not isinstance(rails, (list, tuple)) or len(rails) != 2:
        return []
    if not all(isinstance(line, (list, tuple)) and len(line) == 2
               and all(s8_matching.coordinates(p, 2) for p in line) for line in rails):
        return []
    first, second = rails
    if dist(first[0], second[0]) + dist(first[1], second[1]) > dist(first[0], second[1]) + dist(first[1], second[0]):
        second = second[::-1]
    return [tuple((a + b) / 2 for a, b in zip(left, right)) for left, right in zip(first, second)]


def _zone_checks(base, shapes, heights, members, aliases, missing):
    assignments = _unique([
        *base.get("工区の割当", ()), *shapes.get("工区の割当", ()), *heights.get("工区の割当", ()),
        *base.get("部材の工区", {}).get("records", ()),
        *(r for r in base.get("records", ()) if r.get("手") == "2-8" or _data(r).get("境の上")),
    ])
    zone = next((r for r in base.get("records", ()) if r["番号"] == "S2-zone"), None)
    candidates = {r["番号"]: r for r in members.values() if _data(r).get("境の通り芯")}
    definition = _data(zone) if zone else {}
    boundaries = definition.get("境") or ()
    verified_geometry = set()
    if zone and zone["状態"] == "確定" and boundaries and all(
        b.get("軸") in ("X", "Y") and type(b.get("位置_mm")) in (int, float) and isfinite(b["位置_mm"])
        for b in boundaries
    ):
        located = []
        for member in members.values():
            kind = aliases[member["番号"]][1]
            if member["状態"] == "確定" and (points := _zone_member_points(member, kind)):
                located.append({"番号": member["番号"], "種類": kind, "点": points})
        assignments_from_geometry = s2_zones.assign_members(located, {**definition, "状態": "確定"})["members"]
        by_number = {member["番号"]: member for member in members.values()}
        for number, assignment in assignments_from_geometry.items():
            if assignment.get("境の上"):
                verified_geometry.add(number)
                member = by_number[number]
                candidates[number] = {**member, "値": {**_data(member), "境の通り芯": assignment["境の通り芯"]}}
    legacy = {f"S2-{n}-zone": n for n in aliases}
    relevant = []
    for row in assignments.values():
        value = _data(row)
        link = value.get("部材の番号") or legacy.get(row["番号"])
        if link in aliases:
            member = members[aliases[link][0]]
            number = member["番号"]
            if number in candidates or value.get("境の上"):
                edge = _data(candidates.get(number) or member).get("境の通り芯") or value.get("境の通り芯")
                candidates[number] = {**member, "値": {**_data(member), "境の通り芯": edge}}
                relevant.append({**row, "値": {**value, "部材の番号": number}})
        elif value.get("境の上") or value.get("境の通り芯"):
            relevant.append(row)
    if zone is None or zone["状態"] != "確定":
        missing["S2 2-7 の確定した工区の境と既定"] += len(candidates) or bool(relevant)
    if zone is None:
        zone = s8_matching.record("S8-zone-source", "8-4", "工区の台帳", {}, "不明", "2-7 の記録がない")
    if _data(zone).get("境") and not candidates and not relevant:
        check = s8_matching.record("S8-zone-inventory", "8-4", "工区の境の照合", {"結果": "境の台帳が無い"},
                                   "不明", "境に載る部材の台帳がない", [zone])
        missing["S6 工区の境に載る部材の台帳"] += 1
        return [check], [zone], [], [], []
    reconciled = s8_matching.reconcile_zone_boundary(candidates.values(), relevant, zone)
    checked = reconciled["records"]
    for row in checked:
        value = row["値"]
        if "部材の番号" in value and not value["境の通り芯"]:
            missing["S6 部材が載る境の通り芯"] += 1
        if value.get("結果") == "漏れ":
            missing["S6 境の部材の工区の割当"] += 1
        value["境の位置を再測定した"] = value.get("部材の番号") in verified_geometry
    replacements = reconciled["工区の仮の割当"]
    return (checked, [*candidates.values(), *relevant],
            [*replacements, *([zone] if zone["段"] == "S8" else [])], reconciled["有効な工区の割当"],
            reconciled["確認待ちの工区の割当"])


def _question_items(results):
    for result in results:
        for group in result.get("questions", ()):
            yield group
            yield from group.get("項目") or group.get("問いの項目") or ()


def _bundle(questions, records, *, bind=True):
    affected = defaultdict(list)
    for row in records:
        if row.get("問いの番号"):
            affected[row["問いの番号"]].append(row)
    groups = defaultdict(list)
    for q in questions:
        location = (q.get("見せる図") or [{}])[0]
        rows = affected[q["番号"]]
        page = q.get("頁") or location.get("頁") or (rows[0]["根拠の位置"]["頁"] if rows else None)
        groups[page, q["理由"], q["入力の型"]].append(
            {**q, "頁": page, "差し替える記録": [r["番号"] for r in rows]})
    bundled = []
    for key, items in groups.items():
        first, *rest = items
        if not rest:
            bundled.append(first)
            continue
        number = "S8-確認-" + hashlib.sha256(repr(key).encode()).hexdigest()[:20]
        state = next((s for s in OPEN if any(q["状態"] == s for q in items)), first["状態"])
        bundled.append({**first, "番号": number, "状態": state, "対象": "同じ頁と理由の確認", "答え": None,
                        "項目": items, "受ける形": {"項目": "各箇所の番号で回答"}})
        for item in items if bind else ():
            # 解決済みの個別項目は別の未解決項目と混同しない。
            if item["状態"] in OPEN:
                for row in affected[item["番号"]]:
                    row["項目の問いの番号"] = item["番号"]
                    row["問いの番号"] = number
                    if row["手"] == "8-2" and row["値"].get("行き先") == "質問":
                        row["値"]["問い"] = number
    return bundled


def _item_answers(answers, questions, records):
    selected = dict(answers)
    for group in _bundle(questions, records, bind=False):
        submitted = answers.get(group["番号"])
        if not isinstance(submitted, dict):
            continue
        items = submitted.get("項目")
        if isinstance(items, list):
            items = {entry["番号"]: entry.get("答え") for entry in items if isinstance(entry, dict)
                     and isinstance(entry.get("番号"), str)}
        if not isinstance(items, dict):
            continue
        for item in group.get("項目", ()):
            if item["番号"] in items:
                selected.setdefault(item["番号"], items[item["番号"]])
    return selected


def _same_line_source(row, source):
    left, right = s8_matching._line_key(row), s8_matching._line_key(source)
    a, b = _data(row), _data(source)
    floors = [_floor_id(data.get("階識別子") or data.get("床の階")) for data in (a, b)]
    return bool(left and left == right and a.get("棟") and a["棟"] == b.get("棟")
                and floors[0] is not None and floors[0] == floors[1])


def _apply_line_answers(lines, answers, members, aliases, related):
    table = {row["問いの番号"]: row for row in lines["records"] if row.get("問いの番号")}
    # 図・順不同の線の対・区間で絞る。棟と階は回答を受ける時と同じ判定を通す。
    # 同じ部材を示す複数の記録をまとめ、related の順序で候補を一度ずつ表示する。
    by_pair = defaultdict(dict)
    if table and lines["questions"]:
        for old, sources in related.items():
            if old not in members:
                continue
            for source in sources.values():
                key = s8_matching._line_key(source)
                if key is not None:
                    by_pair[key[:3]].setdefault(old, []).append(source)
    for inquiry in lines["questions"]:
        inquiry["受ける形"]["部材の番号"] = "部材を選ぶ時は部材の台帳の番号"
        if (line := table.get(inquiry["番号"])) is not None:
            key = s8_matching._line_key(line)
            candidates = by_pair.get(key[:3], {}) if key is not None else {}
            inquiry["部材の候補"] = [
                members[old]["番号"] for old, sources in candidates.items()
                if any(_same_line_source(line, source) for source in sources)
            ]
        answer = answers.get(inquiry["番号"])
        if not isinstance(answer, dict):
            continue
        row = table[inquiry["番号"]]
        selected = answer.get("選んだ")
        who = answer.get("答えた人") or "人"
        if not isinstance(who, str):
            continue
        registered = members.get(aliases.get(answer.get("部材の番号"), (None,))[0]) if (
            isinstance(answer.get("部材の番号"), str)) else None
        written = answer.get("文字")
        proof = {}
        refs = []
        verified = (registered and any(_same_line_source(row, source)
                    for source in related[aliases[registered["番号"]][0]].values()))
        if selected == "部材" and verified:
            proof = {"行き先": "部材", "部材の番号": registered["番号"]}
            refs = [registered["番号"]]
        elif selected == "部材でない（理由を入力）" and isinstance(written, str) and written.strip():
            proof = {"行き先": "部材でない", "理由": written.strip()}
        if not proof:
            inquiry["受けなかった答え"] = "線の対と部材を台帳で確かめるか、対象外の理由を入力してください"
            continue
        previous, previous_state = row["値"], row["状態"]
        now = answer.get("時刻") or s3_stage._now()
        kept = {k: v for k, v in previous.items() if k not in ("行き先", "問い")}
        row.update({"値": {**kept, **proof}, "状態": "確定", "確かめ": "通った", "出どころ": "人",
                    "理由": "人が線の対の行き先を確かめた",
                    "頼った値": list(dict.fromkeys([*row["頼った値"], *refs])),
                    "差し替え": {"前の値": previous, "前の状態": previous_state, "時刻": now, "答えた人": who}})
        inquiry.update({"答え": {**answer, "答えた人": who, "時刻": now}, "状態": "閉じた"})


def _reference_candidates(shelves, reference, sources):
    """元の参照か、図と場所と同じ測定値が確かめられる所だけを候補にする。"""
    place_index = defaultdict(list)
    note_index = defaultdict(list)
    by_direct_reference = defaultdict(list)
    numbers = {row["値"]["棚の記録"] for row in reference["値"]["参考の一覧"]}

    def position(row, value):
        location = row.get("根拠の位置") or {}
        bounds = location.get("bbox_mm") or (location.get("建物の上の位置") or {}).get("bbox_mm")
        if isinstance(value.get("図"), str) and s8_matching.coordinates(bounds, 4):
            return value["図"], tuple(bounds)
        return None

    for row in sources.values():
        if not row.get("手"):
            continue
        value = _data(row)
        if key := position(row, value):
            place_index[key].append(row)
        if row.get("手") in ("2-11b", "2-11c") and row["状態"] == "確定":
            face = value.get("採用した面") or {}
            if isinstance(value.get("原文"), str) and isinstance(face.get("図"), str):
                note_index[face["図"], value["原文"]].append(row)
        for number in numbers.intersection(row["頼った値"]):
            by_direct_reference[number].append(row)

    matches = {}
    for number in numbers:
        original = shelves[number]
        first = (original.get("仮置き") or {}).get("最初の読み")
        data = {**_data(original), **(first if isinstance(first, dict) else {})}
        candidates = list(by_direct_reference[number])
        if isinstance(data.get("図"), str) and isinstance(data.get("原文"), str):
            candidates.extend(note_index[data["図"], data["原文"]])
        for row in place_index.get(position(original, data), ()):
            values = _data(row)
            numeric_fields = [key for key, value in data.items() if key.endswith("_mm")
                              and type(value) in (int, float) and type(values.get(key)) in (int, float)]
            if numeric_fields and all(data[key] == values[key] for key in numeric_fields):
                candidates.append(row)
        matches[number] = list(_unique(candidates).values())
    return matches


def _take_shelf(inventory, row):
    """後段の未処理の写しで、同じ原本の照合結果を消さない。"""
    if shelf := row.get("仮置き"):
        number = row["番号"]
        if (number not in inventory or shelf.get("後の読み") is not None or
                s8_shelves._shelf_destination(shelf)[1] != "行き先が決まらない"):
            inventory[number] = row


def _shelf_inventory(records):
    inventory = {}
    for row in records:
        _take_shelf(inventory, row)
    return inventory


def _section_shelf_uses(shelves, proofs, sections, members, sources):
    """紙面の位置を照合した升目から、実際に採った断面と部材へつなぐ。"""
    adopted = defaultdict(list)
    sections = {r["番号"]: r for r in sections if r["状態"] == "確定"}
    for number in members:
        row = sources[number]
        selected = _data(row).get("断面の記録")
        if isinstance(selected, (tuple, list)):
            selected = selected[0] if len(selected) == 1 else None
        if (row["状態"] == "確定" and row.get("手") and isinstance(selected, str) and
                selected in sections and selected in row["頼った値"]):
            for cell in sections[selected]["頼った値"]:
                adopted[cell].append((number, selected))
    uses = defaultdict(lambda: (defaultdict(list), set()))
    for proof in proofs:
        origin = _data(proof).get("棚")
        if (proof["対象"] != "棚と初回の読みの照合" or proof["状態"] != "確定"
                or origin not in shelves or origin not in proof["頼った値"]):
            continue
        value = _data(proof)
        for cell in value.get("位置の合う升目", ()):
            if cell in proof["頼った値"] and cell in sources and sources[cell]["状態"] == "確定":
                for target, section in adopted[cell]:
                    targets, words = uses[origin]
                    targets[target].extend((proof["番号"], cell, section))
                    position = value.get("位置の合う文字", {}).get(cell)
                    if type(position) is int and position >= 0:
                        words.add(position)
    return uses


def _line_shelf_uses(shelves, checks, aliases, related, sources):
    """同じ図の元の線の対を、確定した部材が使ったスパンに結ぶ。"""
    origins = {n for n, shelf in shelves.items() if _dashed_shelf(shelf)}
    uses = defaultdict(dict)
    for check in checks:
        value = _data(check)
        number = value.get("部材の番号")
        if value.get("行き先") != "部材" or number not in aliases:
            continue
        referenced = origins.intersection(check["頼った値"])
        if not referenced:
            continue
        member = sources[number]
        if member["状態"] != "確定" or not member.get("手"):
            continue
        used_refs = {ref for row in related[aliases[number][0]].values() if row["状態"] == "確定"
                     for ref in row["頼った値"]}
        spans = [ref for ref in check["頼った値"] if ref in used_refs and ref in sources
                 and sources[ref]["状態"] == "確定" and sources[ref]["対象"] == "梁のスパン"]
        if spans:
            for origin in referenced:
                uses[origin][number] = [check["番号"], *spans]
    return uses


def _shelf_inputs(shelves, base, comparison_records, source_records, member_numbers, section_uses, line_uses):
    """土台で確認した棚の使い道を、元の記録と照合の番号で結ぶ。"""
    for proof in base.get("records", ()):
        value = _data(proof)
        reading = value.get("読み")
        step = proof.get("手") or next((hand for hand in ("2-4b", "2-11c")
                                       if proof["番号"].endswith(f"-{hand}")), None)
        if proof["状態"] != "確定":
            continue
        route, used = None, []
        if step == "2-4b" and value.get("比べ") == "合う（根拠が 2 つ）":
            route, used = "決まりに使った（D67・縮尺を照合）", [proof["番号"]]
        elif step == "2-11c":
            if (value.get("行き先") == "関係しない" or value.get("種類") == "関係しない"
                    or isinstance(reading, dict) and reading.get("種類") == "関係しない"):
                route = f"関係しない（仕分けの印 {proof['番号']}）"
            elif value.get("行き先") == "決まり" and isinstance(reading, dict):
                route, used = "決まりに使った（D69・標準図の読みを登録）", [proof["番号"]]
        if route is None:
            continue
        for number in proof["頼った値"]:
            if number in shelves:
                original = shelves[number]
                shelf = original["仮置き"]
                first = shelf.get("最初の読み")
                # 一つの文字を仕分けただけで、同じ棚の別の文字や寸法を外さない。
                if isinstance(first, dict) and (first.get("文字の数", 0) > 1 or len(first.get("文字") or ()) > 1):
                    continue
                if shelf.get("使用先の記録") or shelf.get("後の読み") is not None:
                    continue
                if not proof.get("手"):
                    proof = {**proof, "手": step}
                    source_records[proof["番号"]] = proof
                comparison_records.append(proof)
                shelves[number] = {**original, "仮置き": {**shelf, "行き先": route, "使用先の記録": used}}
    return s8_shelves.classify_shelves(shelves.values(), comparison_records=comparison_records,
                                       source_records=source_records.values(), member_numbers=member_numbers,
                                       section_uses=section_uses, line_uses=line_uses)


def _review_input(interim, checked, member_rows, reference, reference_uses):
    table, facts, summaries = [], [], []
    for step, counts in interim["値"]["手ごとの数"].items():
        rows = checked.get(step, [reference] if step == "8-2d" else ())
        summary = Counter(r["理由"] for r in rows if r["状態"] != "確定")
        number = f"S8-count-{step}"
        value = {"件数": counts["件数"], "確定": counts["確定"],
                 "未確定": counts["未確定"], "未確定の内訳": dict(summary)}
        summaries.append(s8_matching.record(number, step, "審査に渡した数", value,
                                            "確定", "照合の記録を数えた", rows))
        table.append({"番号": number, "手": step, "頼った値": [r["番号"] for r in rows], **value})
    for row in [*(r for group in checked.values() for r in group), *member_rows]:
        value = _data(row)
        table.append({**{k: row[k] for k in ("番号", "手", "対象", "状態", "頼った値")},
                      **{k: value[k] for k in ("結果", "部材の番号", "比較", "ずれ_mm", "許容差_mm",
                                              "入れ直した後の件数") if k in value}})
    # 既に検算で観測された数字と相手だけを、審査の指摘の裏取りに使う。
    proofs = {}
    def add_fact(row, field, actual, expected, *, stop=False):
        number = row["番号"]
        details = {"番号": number, "手": row["手"], "状態": row["状態"], "頼った値": row["頼った値"],
                   "計算値": actual, "照合値": expected}
        table.append(details)
        facts.append({"番号": number, "行": number, "何": field, "数字": str(actual),
                      "合わない相手": str(expected), "理由": row["理由"], "頼った値": row["頼った値"],
                      "計算値": actual, "照合値": expected, "許容差": 0})
        proofs[number, str(actual), str(expected)] = {
            "記録": number, "上流がずれる": stop, "計算値": actual, "照合値": expected,
        }

    for row in checked["8-2c"]:
        if row["対象"] == "二重に拾った面":
            add_fact(row, "同じ面を拾った手の数", len(row["値"]["手"]), 1)
    for row in checked["8-3"]:
        if row["値"]["結果"] == "位置の食い違い":
            add_fact(row, "上下の柱の許容差_mm", row["値"]["ずれ_mm"], row["値"]["許容差_mm"])
    for row in checked["8-4"]:
        actual = len(row["値"].get("実際に拾った工区", ()))
        expected = row["値"].get("入れ直した後の件数")
        if expected is not None and actual != expected:
            add_fact(row, "境の部材を拾う回数", actual, expected,
                     stop=row["値"].get("境の位置を再測定した") is True
                     and row["値"].get("元の割当を確認した") is True)
    reference_row = reference["値"]
    if reference_row["上限超過"]:
        add_fact(reference, "棚の参考の割合の上限", reference_row["割合"], reference_row["上限"])
    for ref in reference_row["参考の一覧"]:
        shelf_number = ref["値"]["棚の記録"]
        for source in reference_uses.get(shelf_number, ()):
            number = source["番号"]
            facts.append({"番号": number, "行": ref["番号"], "数字": "1", "合わない相手": number,
                          "頼った値": [shelf_number, number],
                          "理由": "元の記録の参照か、同じ場所と寸法で効く部材または決まりを確かめた"})
            proof = {"記録": number, "戻す手": source.get("手"), "棚の記録": shelf_number}
            if proof["戻す手"] not in ("2-11b", "2-11c"):
                proof["部材の番号"] = number
            impact = _data(source).get("影響面積_m2")
            if type(impact) in (int, float):
                proof["影響面積_m2"] = impact
            proofs[ref["番号"], "1", number] = proof
    return table, facts, proofs, summaries


def _previous_numeric_table(records):
    table = []
    for row in records:
        numbers = {key: value for key, value in _data(row).items()
                   if type(value) in (int, float) and isfinite(value)}
        if numbers:
            table.append({"番号": row["番号"], "段": row["段"], "手": row.get("手"),
                          "状態": row["状態"], "対象": row["対象"], "値": numbers})
    return table


def _previous_numeric_proof(point, available):
    source = available.get(point["行"])
    if source is None or source["状態"] != "確定":
        return None
    result = s6_stage._review_geometry(point, source, available) if isinstance(source.get("値"), dict) else None
    if result is None and source["段"] == "S4":
        result = next((fact for fact in s4_stage._span_facts([source])
                       if (fact["数字"], fact["合わない相手"]) ==
                          (point["数字"], point["合わない相手"])), None)
    if result is not None:
        refs = result.get("検算の根拠", ())
        state = all(number in available and available[number]["状態"] == "確定" for number in refs)
        return {**result, "記録": source["番号"], "上流がずれる": state}
    return None


def recheck_saved_comparison(point, source, available):
    """照合で数えた工区と柱の位置を、記録の参照から再計算する。"""
    data = _data(source)
    rows = [available[n] for n in source["頼った値"] if n in available]
    if len(rows) != len(set(source["頼った値"])):
        return None
    if source["手"] == "8-4":
        member = available.get(data.get("部材の番号"))
        zone = next((r for r in rows if r["番号"] == "S2-zone"), None)
        recorded = [r for r in rows if r["番号"] in data.get("割当の記録", ())]
        if not member or not zone or member["番号"] not in source["頼った値"]:
            return None
        kind = "支え" if _data(member).get("種類") == "柱" else "梁"
        members = {member["番号"]: member}
        aliases = {member["番号"]: (member["番号"], kind)}
        check, *_ = _zone_checks({"records": [zone], "工区の割当": recorded}, {}, {}, members, aliases, Counter())
        measurement = next((_data(r) for r in check if _data(r).get("部材の番号") == member["番号"]), {})
        actual = len(measurement.get("実際に拾った工区", ()))
        expected = measurement.get("入れ直した後の件数")
        definite = (measurement.get("元の割当を確認した") is True
                    and measurement.get("境の位置を再測定した") is True)
    elif source["手"] == "8-3":
        columns = [available.get(number) for number in data.get("柱", ()) if number in source["頼った値"]]
        if len(columns) != 2 or not all(row and s8_matching._column_position(row) for row in columns):
            return None
        actual = dist(*(_data(row)["位置_mm"] for row in columns))
        expected = data.get("許容差_mm")
        definite = False
    else:
        return None
    if expected is None or point["数字"] != str(actual) or point["合わない相手"] != str(expected):
        return None
    mismatch = actual > expected if source["手"] == "8-3" else actual != expected
    return {"記録": source["番号"], "計算値": actual, "照合値": expected, "許容差": 0,
            "結果": "食い違う" if mismatch else "合う",
            "上流がずれる": definite and mismatch, "頼った値": source["頼った値"]}


def _member_checks(members, aliases, related, checks):
    by_member = defaultdict(dict)
    for row in checks:
        for number in row["頼った値"]:
            if number in aliases:
                by_member[aliases[number][0]][row["番号"]] = row
    output = []
    for root, member in members.items():
        results = list(by_member[root].values())
        evidence = [r for r in related[root].values()
                    if r is member or r["段"] == "S7"]
        failed = {r["理由"] for r in results if r["状態"] != "確定"}
        positive = any(r["状態"] == "確定" and
                       (r["手"] != "8-2c" or bool(r["値"].get("採った番号"))) for r in results)
        pending = (
            *("部材の形・種類または高さが未確認" for r in evidence if r["状態"] != "確定"),
            *sorted(failed), *(() if positive else ("部材を確かめる相手または根拠が足りない",)),
        )
        reasons = list(dict.fromkeys(pending))
        number = member["番号"]
        output.append(s8_matching.record(
            f"S8-member-{number}", "8-5", "部材の突き合わせ",
            {"部材の番号": number, "照合の記録": [r["番号"] for r in results], "決まらない理由": reasons},
            "確定" if not reasons else "仮", "。".join(reasons) if reasons else "部材に結んだ照合を確かめた",
            [member, *results], extra_refs=[r["番号"] for r in evidence],
        ))
    return output


def run_stage(base, list_result, symbol_result, support_result, shape_result, height_result, *,
              reader=None, reviewer=None, answers=None, previous_gate=None, prior_records=(), remeasure=None,
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN,
              reference_max_ratio=s8_gate.REFERENCE_MAX_RATIO, reread_failed=(),
              evidence_records=None, fingerprint=None, reread_result=None, reapply_reference=None):
    """S2〜S7の保存形式を受け、S9に渡す照合の記録を返す。読み直しは9-3へ渡す。"""
    answers = answers or {}
    sources = (base, list_result, symbol_result, support_result, shape_result, height_result)
    upstream = dict(evidence_records or {})
    available = _unique(chain(prior_records, *(record_rows(result) for result in sources)))
    upstream.update(available)
    shelves = _shelf_inventory(chain(prior_records, (
        row for result in sources for key in ("records", "棚") for row in result.get(key, ())
    )))
    previous_questions = [q for q in _question_items(sources) if q.get("状態") in OPEN]
    open_ids = {q["番号"] for q in previous_questions}
    missing = Counter()
    support_result = s6_stage.member_supports(support_result, shape_result)
    members, aliases, related = _members(support_result, shape_result, height_result)
    sections = list_result.get("断面", ())
    observations = symbol_result.get("符号", ())
    if not sections:
        missing["S3 比べられる断面の台帳"] += len(observations)
    if not observations:
        missing["S4 比べられる伏図の符号の台帳"] += len(sections)
    symbols = _symbol_checks(sections, observations, missing)

    pairs, claims, held = _line_rows(base, symbol_result, shelves.values(), members, aliases, open_ids, missing)
    lines = s8_matching.check_line_destinations(pairs, claims, open_questions=previous_questions)
    for row in lines["records"]:
        if row["状態"] != "確定" and row["値"]["行き先"] in ("部材", "部材でない"):
            row["理由"] = "行き先の候補は一つだが元の記録が未確認"
    answers = _item_answers(answers, lines["questions"], lines["records"])
    _apply_line_answers(lines, answers, members, aliases, related)
    carried_ids = {r["問いの番号"] for r in lines["records"] if r.get("問いの番号")} & open_ids
    carried = [q for q in previous_questions if q["番号"] in carried_ids]
    shelf_proofs = [*list_result.get("照合", ()),
                    *(r for r in available.values() if r["対象"] in
                      ("棚と初回の読みの照合", "棚の符号と伏図の照合", "棚と支えの照合"))]
    member_numbers = {n: members[root]["番号"] for n, (root, _) in aliases.items()}
    section_uses = _section_shelf_uses(shelves, shelf_proofs, sections, member_numbers, available)
    line_uses = _line_shelf_uses(shelves, lines["records"], aliases, related, available)
    classification = _shelf_inputs(shelves, base, shelf_proofs, available, member_numbers,
                                   section_uses, line_uses)
    upstream.update((r["番号"], r) for r in shelf_proofs)
    for row in classification["records"]:
        if row["値"]["仮の仕分け"]:
            original = shelves[row["値"]["棚の記録"]]
            missing[f"{original['段']} 棚を使った手と行き先"] += 1

    readings = _unique([*shelves.values(), *(r for group in related.values() for r in group.values()),
                        *shape_result.get("床の辺", ()), *height_result.get("床の辺", ()),
                        *(r for r in available.values() if r.get("手") in READING_STEPS
                          or r.get("辺ごとの接する物") or _data(r).get("辺ごとの接する物") or "照合値" in r
                          or r.get("対象") == "床の輪郭待ち")])
    for number, row in readings.items():
        nested = _data(row).get("辺ごとの接する物")
        if nested and not row.get("辺ごとの接する物"):
            readings[number] = {**row, "辺ごとの接する物": nested}
    compared = s8_shelves.compare_readings(readings.values(), source_records=available.values(),
                                           aliases=aliases, open_questions=open_ids)
    for row in compared["review_rows"]:
        original = readings[row["値"]["元の記録"]]
        field = "面の照合先" if row["対象"] == "面の照合先が不明" else "照合の位置・手または面の番号"
        missing[f"{original['段']} {field}"] += 1
    columns, column_questions, column_inventory, floor_rows = _column_checks(
        base, support_result, aliases, members, sections, reread_failed, missing)
    prior_column_checks = {}
    column_choice_history = []
    supports = support_result
    failed_columns = set(reread_failed)
    if reread_result:
        adopted, rereads, prior_column_checks = _column_rereads(reread_result, columns, available)
        if rereads:
            supports = {**support_result, "支え": [
                adopted.get(r["番号"], r) for r in support_result.get("支え", ())]}
            updated_members = {key: adopted.get(r["番号"], r) for key, r in members.items()}
            upstream.update((r["番号"], r) for r in rereads.values())
            upstream.update(adopted)
            for key, group in related.items():
                related[key].update((n, adopted[n]) for n in group.keys() & adopted.keys())
            for key in missing.copy():
                if key.startswith(("S5 柱の", "S5 支えの種類", "S2 隣り合う上下の階と棟")):
                    del missing[key]
            failed_columns.update(rereads)
            columns, column_questions, column_inventory, floor_rows = _column_checks(
                base, supports, aliases, updated_members, sections, failed_columns, missing)
            traced = {q["番号"]: q for q in column_questions}
            for row in columns:
                if receipt := rereads.get(row["番号"]):
                    # 読み直し前の照合を番号で残し、照合し直した行を別番号にする。
                    row["番号"] += "-reread"
                    row["頼った値"].append(receipt["番号"])
                    if question := traced.get(row["問いの番号"]):
                        question["頼った値"].append(receipt["番号"])
            members = updated_members
    if column_questions and answers:
        answers = _item_answers(answers, column_questions, columns)
        choices = _verified_column_answers(columns, column_questions, answers, column_inventory,
                                           base.get("上下の階") or floor_rows, sections)
        if choices:
            pairs_by_floor = defaultdict(list)
            for (floor, _), selections in choices.items():
                pairs_by_floor[floor].append(selections[0][0])
            recount = Counter()
            updated, inquiries, _, _ = _column_checks(
                base, supports, aliases, members, sections, failed_columns, recount,
                confirmed_pairs=pairs_by_floor,
            )
            remaining = {q["番号"]: q for q in inquiries}
            previously_read = {r["番号"].removesuffix("-reread"): r for r in columns}
            for item in updated:
                key = item["頼った値"][0], frozenset(_data(item).get("柱", ()))
                if item["状態"] == "確定" and (choice := choices.get(key)):
                    for _, original, q, submitted in choice:
                        previous_number = f"{original['番号']}-before-confirmation"
                        column_choice_history.append({**original, "番号": previous_number})
                        item["頼った値"].append(previous_number)
                        remaining[q["番号"]] = {**q, "状態": "閉じた", "答え": submitted}
                    _, original, q, _ = choice[0]
                    item.update({"出どころ": "人", "問いの番号": q["番号"],
                                 "差し替え": {"前の値": original["値"], "前の状態": original["状態"],
                                              "前の記録": f"{original['番号']}-before-confirmation", "時刻": s3_stage._now()}})
                elif previous := previously_read.get(item["番号"]):
                    # 再読を渡した証拠は、候補の選択と無関係な照合にも保持する。
                    if previous["値"] == item["値"] and previous["状態"] == item["状態"]:
                        item.update(previous)
            columns, column_questions = updated, list(remaining.values())
    zones, zone_inventory, proposals, effective_zones, pending_zones = _zone_checks(
        base, shape_result, height_result, members, aliases, missing)
    checked = dict(zip(s8_gate.CHECKED_STEPS, (symbols, lines["records"], classification["records"],
                                              compared["records"], columns, zones)))
    expected = dict(zip(s8_gate.CHECKED_STEPS, ([*sections, *observations], [*pairs, *claims], list(shelves.values()),
                                               list(readings.values()), column_inventory, zone_inventory)))
    required = (
        ("8-1 断面の台帳", "断面" in list_result), ("8-1 伏図の符号の台帳", "符号" in symbol_result),
        ("8-2 探索した線の対の台帳", any(k in symbol_result for k in ("records", "線の対", "スパン"))),
        ("8-2b 棚の台帳", bool(shelves) or any("棚" in result for result in sources)),
        ("8-2c 部材の台帳", any(k in shape_result for k in MEMBER_KEYS)),
        ("8-3 支えの台帳", "支え" in support_result),
        ("8-4 工区の台帳", any(k in base for k in ("部材の工区", "工区の割当"))
         or any(r["番号"] == "S2-zone" for r in base.get("records", ()))),
    )
    unconnected = [name for name, present in required if not present]
    for name in unconnected:
        step = name.split()[0]
        if not expected.get(step):
            expected.pop(step, None)
    records = [r for rows in checked.values() for r in rows]
    member_rows = _member_checks(members, aliases, related, records)
    member_ledger = member_rows if (member_rows or "支え" in support_result
                                    or any(key in shape_result for key in MEMBER_KEYS)) else None
    questions = [*lines["questions"], *classification["questions"], *compared["questions"], *column_questions]
    reference = s8_gate.measure_references(classification["records"], reference_max_ratio=reference_max_ratio,
                                           include_held=True)

    manual = [r for r in available.values() if r["状態"] == "手拾い"]
    upstream_proofs = [s8_matching.record(
        f"S8-proof-{r['番号']}", "8-門", "手拾いの証明", {"上流がずれる": True, "元の記録": r["番号"]},
        "確定", "手拾いの証明に不足があり、後の手へ渡せない", [r], rules=("D50", "D55"))
        for r in manual if not all((r.get("手拾いの証明") or {}).get(k) for k in s0_intake.HAND_PICK_PROOF)]
    for name, source in zip(("S2", "S3", "S4", "S5", "S6", "S7"), sources):
        if (source.get("gate") or {}).get("門") == gates.STOP:
            upstream_proofs.append(s8_matching.record(
                f"S8-{name}-upstream", "8-門", "前の段の門", {"上流がずれる": True}, "確定",
                f"{name} の門が止まっている", extra_refs=[f"{name}-gate"]))
    def gate_for(inquiries, review=None):
        return s8_gate.exit_gate(checked, expected=expected, questions=inquiries, reference=reference, review=review,
                                 verified_upstream=upstream_proofs, members=member_ledger, unconnected=unconnected, manual=manual,
                                 min_ratio=min_ratio, max_open=max_open)

    interim = gate_for([*questions, *carried])
    uses = _unique([*(r for group in related.values() for r in group.values()),
                    *(r for r in available.values() if r.get("手") in ("2-11b", "2-11c"))])
    reference_uses = _reference_candidates(shelves, reference, uses)
    table, facts, proofs, summaries = _review_input(interim, checked, member_rows, reference, reference_uses)
    table.extend(_previous_numeric_table(available.values()))
    request = s8_gate.review_request(table, interim["値"], facts, reference=reference)
    reference_rows = {r["番号"]: r["値"] for r in request["参考の一覧"]}
    for entry in request["表"]:
        if original := reference_rows.get(entry["番号"]):
            number = original["棚の記録"]
            entry.update({"棚の記録": number, "参考の理由": original["参考の理由"],
                          "最初の読み": original["最初の読み"],
                          "効く候補": [{"番号": r["番号"], "手": r["手"]} for r in reference_uses[number]]})
    request["頼った値"].extend(r["番号"] for r in summaries)
    if reviewer is None:
        reply, attempts = None, []
    else:
        reply, attempts = gates.review_attempts(reviewer, request)
    review = s8_gate.accept_review(
        request, reply, attempts=attempts,
        verify=lambda p: proofs.get((p["行"], p["数字"], p["合わない相手"])) or _previous_numeric_proof(p, available),
    )
    applied, reapplied_members, before_reference_review = {}, {}, []
    shelf_replacements = {}
    if reapply_reference:
        for finding in review["records"]:
            proof = _data(finding).get("検算", {})
            if not (number := proof.get("棚の記録")) or number in applied:
                continue
            source = uses[proof["記録"]]
            confirmed = reapply_reference(shelves[number], source)
            if confirmed is None:
                continue
            revised = confirmed.get("再照合した部材", source)
            new, = s8_shelves.classify_shelves([confirmed], comparison_records=[finding],
                                              source_records=[revised], member_numbers=member_numbers)["records"]
            if new["状態"] != "確定" or new["値"]["行き先"] not in ("数量に使った", "決まりに使った"):
                continue
            applied[number] = new
            changed = [revised, *confirmed.get("再照合した依存", ())]
            adopted = []
            for corrected in changed:
                record_number = corrected["番号"]
                reapplied_members[record_number] = corrected
                prior = available.get(record_number)
                if prior is None or prior == corrected:
                    continue
                shelf_replacements[record_number] = {
                    **corrected,
                    "差し替え": {"前の値": prior["値"], "前の状態": prior["状態"],
                               "時刻": s3_stage._now(), "根拠の記録": finding["番号"]},
                }
                adopted.append(record_number)
            finding["値"]["再照合した記録"] = adopted
            finding["値"]["照合後の影響"] = s8_shelves.UNMEASURED_IMPACT
    if applied:
        for index, row in enumerate(classification["records"]):
            if new := applied.get(row["値"]["棚の記録"]):
                before_number = f"{row['番号']}-before-review"
                before_reference_review.append({**row, "番号": before_number})
                for finding in review["records"]:
                    if _data(finding).get("検算", {}).get("棚の記録") == row["値"]["棚の記録"]:
                        finding["頼った値"] = [before_number if n == row["番号"] else n
                                                 for n in finding["頼った値"]]
                new["差し替え"] = {"前の値": row["値"], "前の状態": row["状態"], "時刻": s3_stage._now(),
                                   "前の記録": before_number}
                classification["records"][index] = new
                if row["値"]["仮の仕分け"]:
                    missing[f"{shelves[row['値']['棚の記録']]['段']} 棚を使った手と行き先"] -= 1
        records = [r for rows in checked.values() for r in rows]
        for number, revised in reapplied_members.items():
            if number not in aliases:
                continue
            root = aliases[number][0]
            related[root][number] = revised
            if members[root]["番号"] == number:
                members[root] = revised
        upstream.update(reapplied_members)
        member_rows = _member_checks(members, aliases, related, records)
        if member_ledger is not None:
            member_ledger = member_rows
        reference = s8_gate.measure_references(classification["records"], reference_max_ratio=reference_max_ratio,
                                           include_held=True)
        review["summary"]["値"]["参考の一覧"] = [
            row for row in review["summary"]["値"]["参考の一覧"] if row["値"]["棚の記録"] not in applied]
    if review["summary"]["値"]["失敗"]:
        failure = gates.review_failure_question(request["番号"], "S8", "8-5", "突き合わせ",
                                                review["summary"]["理由"])
        questions.append(failure)
    checked_by_id = _unique(records)
    upstream.update((r["番号"], r) for r in column_choice_history)
    for row in review["records"]:
        original = checked_by_id.get(row["値"]["指摘"]["行"])
        if original:
            row["根拠の位置"] = original["根拠の位置"]
    questions.extend(review["questions"])
    answers = _item_answers(answers, questions, [*records, *review["records"]])
    for inquiry in questions:
        if inquiry.get("入力の型") == "I6":
            gates.take_review_answer(inquiry, answers)
        # 線や柱そのものを直す時は元の手に戻す。記録はここで確定にしない。
        elif (inquiry.get("手") != "8-2" and inquiry["状態"] != "閉じた"
              and isinstance(answer := answers.get(inquiry["番号"]), dict)):
            selected = answer.get("選んだ")
            text = answer.get("文字")
            if isinstance(selected, str) and selected in inquiry["候補"] and (
                selected not in (s8_matching.OTHER, "部材でない（理由を入力）") or isinstance(text, str) and text.strip()
            ):
                inquiry.update({"答え": answer, "状態": "直す待ち"})
    bundled = _bundle(questions, [*records, *review["records"]])
    # 確定した元記録とその引渡し先は、番号だけでなく元資料までたどれる必要がある。
    confirmed = [r for r in (*available.values(), *records, *member_rows) if r["状態"] == "確定"]
    evidence_questions = {q["番号"]: q for q in _question_items([*sources, {"questions": bundled}])}
    evidence_questions[request["番号"]] = {"番号": request["番号"], "段": "S8", "手": "8-5"}
    gaps = s8_handoff.evidence_index(confirmed, upstream, questions=evidence_questions)["見つからない記録"]
    for number, users in gaps.items():
        upstream_proofs.append(s8_matching.record(
            f"S8-missing-evidence-{number}", "8-門", "確定値の根拠の欠落",
            {"上流がずれる": True, "元の記録": number, "参照している記録": users},
            "確定", "確定値の根拠を元の記録までたどれない", extra_refs=users, rules=("D16", "D55")))
    # レビューの問いは束ねた後に一度だけ数える。
    gate_row = gate_for([*bundled, *carried], {**review, "questions": []})
    gate = gate_row["値"]
    gate["原因の記録"] = list(dict.fromkeys([
        *(n for item in gate["手ごとの数"].values() for n in item["漏れの記録"]),
        *(r["番号"] for r in [*upstream_proofs, *review["records"]] if _data(r).get("上流がずれる")),
        *(_data(r)["元の記録"] for r in upstream_proofs if _data(r).get("元の記録")),
        *reference["値"]["理由が無い"], *reference["値"]["形が合わない"],
    ]))
    management = gates.accept_management(
        gate, previous_gate, answers, records=[*available.values(), *records, reference, *upstream_proofs,
                                               *review["records"]], remeasure=remeasure)
    if management:
        bundled.append(management)
        if gate["管理の問い"]:
            gate["管理の問い"] = management

    member_total = [sum(r["状態"] == "確定" for r in member_rows), len(member_rows)]
    reasons = Counter(r["理由"] for r in records if r["状態"] != "確定")
    member_reasons = Counter(reason for r in member_rows for reason in r["値"]["決まらない理由"])
    question_counts = {"Q12": {"評価": 1, "呼び出し": sum(a.get("送信回数", 1) for a in attempts)}}
    gate.update({"決まった": gate["決まった割合"]["件数"], "全部": gate["決まった割合"]["対象件数"],
                 "審査": review["summary"]["状態"], "不足した欄": dict(+missing), "質問の条件": question_counts,
                 "未接続の台帳": unconnected})
    measurement = {
        "段": "S8", "門": gate["門"], "突き合わせが済んだ部材": member_total,
        "決まった照合": [gate["決まった"], gate["全部"]], "黙って落ちる物": gate["漏れの件数"],
        "黙って落ちる物の対象": gate["黙って落ちる物"]["対象件数"],
        "手拾い": len(manual),
        "決まらない理由": dict(reasons), "部材が決まらない理由": dict(member_reasons),
        "不足した欄の件数": sum(missing.values()), "不足した欄": dict(+missing),
        "人への問い": sum(q["状態"] in OPEN for q in bundled), "前の段の問いを参照": len(carried),
        "束ねる前の人への問い": sum(q["状態"] in OPEN for q in questions),
        "質問の条件": question_counts, "参考": reference["値"]["比較"], "未接続の台帳": unconnected,
        "棚の内訳": {k: reference["値"][k] for k in (
            "棚の総数", "対象件数", "参考の件数", "保留の件数", "利用済みの件数", "関係しない件数",
            "行き先別の件数", "参考の理由別の件数", "保留の理由別の件数", "形が合わない", "上限", "上限超過",
        )},
        "上流がずれる原因": gate["上流がずれる原因"], "後で詰める": gate["後で詰める"],
    }
    dispositions = defaultdict(Counter)
    for row in classification["records"]:
        value = row["値"]
        dispositions[shelves[value["棚の記録"]]["段"]][value["行き先"]] += 1
    measurement["棚の段別内訳"] = {stage: dict(counts) for stage, counts in dispositions.items()}
    routes = [{"手": "9-3", "根拠の記録": r["番号"], "頼った値": r["頼った値"]}
              for r in columns if _data(r).get("戻す手") == "9-3"]
    routes.extend({"段": "S2", "手": "2-7", "根拠の記録": row["番号"], "頼った値": row["頼った値"]}
                  for row in zones if _data(row).get("戻す手") == "2-7")
    human_updates = [row for row in [*lines["records"], *columns] if row.get("差し替え")]
    review_returns = [row for row in review["records"] if _data(row).get("結果") == "参考から戻す"]
    scopes = s8_handoff.dependent_numbers([*available.values(), *records, *member_rows], [
        *(row["番号"] for row in human_updates), *(_data(r)["検算"]["記録"] for r in review_returns),
    ]) if human_updates or review_returns else {}
    for row in review["records"]:
        proof = _data(row).get("検算", {})
        if _data(row).get("結果") == "参考から戻す":
            source = uses[proof["記録"]]
            routes.append({"段": source["段"], "手": proof["戻す手"], "部材の番号": proof.get("部材の番号"),
                           "棚の記録": proof["棚の記録"],
                           "反映の状態": "照合済み" if proof["棚の記録"] in applied else "戻し待ち",
                           "影響": _data(row).get("照合後の影響", s8_shelves.UNMEASURED_IMPACT),
                           "流し直す記録": scopes[proof["記録"]],
                           "根拠の記録": row["番号"], "頼った値": row["頼った値"]})
        elif proof.get("上流がずれる") and (source := available.get(proof.get("記録"))):
            routes.append({"段": source["段"], "手": source.get("手"), "根拠の記録": row["番号"],
                           "頼った値": [source["番号"], *proof.get("検算の根拠", ())]})
        elif source := checked_by_id.get(proof.get("記録")):
            causes = [upstream[n] for n in source["頼った値"] if n in upstream]
            if causes:
                first = min(causes, key=lambda r: r["段"])
                routes.append({"段": first["段"], "手": first.get("手"), "根拠の記録": row["番号"],
                               "頼った値": row["頼った値"]})
    for inquiry in questions:
        if inquiry["状態"] == "直す待ち":
            roots = [upstream[n] for n in inquiry.get("頼った値", ()) if n in upstream]
            if roots:
                first = min(roots, key=lambda r: int(r["段"][1:]))
                routes.append({"段": first["段"], "手": first.get("手"), "問いの番号": inquiry["番号"],
                               "頼った値": [r["番号"] for r in roots]})
    rows = [*records, *before_reference_review, *prior_column_checks.values(), *column_choice_history,
            *held, *floor_rows, *proposals, *upstream_proofs,
            reference, *summaries, *review["records"],
            review["summary"], *member_rows, gate_row]
    returned_records = [s0_intake.complete_record(r)[0] for r in rows]
    if reread_result:
        for q in reread_result.get("questions", ()):
            upstream.setdefault(q["番号"], q)
    question_links = {q["番号"]: q for q in _question_items([*sources, {"questions": bundled}])}
    question_links[request["番号"]] = {
        **review["summary"]["AI の問い"], "段": "S8", "手": "8-5", "頼った値": request["頼った値"],
    }
    index = s8_handoff.evidence_index(returned_records, upstream, fingerprint=fingerprint, questions=question_links)
    measurement.update({
        "探索を保留した対": len(held),
        "根拠をたどれる記録": len(index["記録"]),
        "見つからない根拠の番号": len(index["見つからない記録"]),
        "境の部材の有効な工区の割当": len(effective_zones),
        "境の部材の確認待ちの工区の割当": len(pending_zones),
    })
    return {
        "gate": gate, "records": returned_records, "questions": bundled,
        "根拠の索引": index, "境の部材の有効な工区の割当": effective_zones,
        "境の部材の確認待ちの工区の割当": pending_zones,
        "人の答え": {q["番号"]: q["答え"] for q in questions if q.get("答え") and q["状態"] in ("閉じた", "直す待ち")},
        "人の答えで差し替えた記録": [{"記録": row["番号"], "流し直す記録": scopes[row["番号"]]}
                               for row in human_updates],
        "手ごとの記録": checked, "部材の突き合わせ": member_rows, "棚": classification["records"],
        "工区の仮の割当": [r for r in proposals if r["対象"] == "工区の仮の割当"],
        "手拾いの記録": manual, "棚を再照合した部材": list(reapplied_members.values()),
        "差し替えた記録": list(shelf_replacements.values()),
        "参考の見直し": reference, "審査": review["summary"], "戻す手": routes, "測定": measurement,
        "帳票の付録": {k: review["summary"]["値"][k] for k in ("参考の一覧", "表紙の注記")},
        "帳票の段別測定": [*height_result.get("帳票の段別測定", ()), *gates.internal_report([gate_row])],
    }
