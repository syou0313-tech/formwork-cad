"""保存済みの値を人の問いにつなぎ、答えの反映と出口を測る S10。"""

from collections import Counter, defaultdict
from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import dumps
from math import isfinite
from types import MappingProxyType

from . import gates, manual_quantity, s0_intake, s8_stage, s9_review, s10_gate, s10_inputs, s10_questions
from .pipeline_ai import review_material
from .pipeline_stream import read_rows
from .question_payload import Question

OPEN = s10_questions.OPEN_QUESTION_STATES
CLOSED = ("閉じた", "確認済み・値は保留")
FORMS = s10_questions.INPUT_FORMS
FOUNDATION = {
    "0-5", "0-6", "0-7", "0-8", "2-1", "2-2", "2-3", "2-4", "2-4b",
    "2-5", "2-6", "2-7", "2-8", "2-12",
}
VALUE_KEYS = {
    "S3": ("断面",),
    "S4": ("スパン",),
    "S5": ("支え", "梁", "基礎"),
    "S6": ("支え", "梁", "床の範囲", "床", "壁", "建具", "開口", "基礎", "階段", "その他"),
    "S7": ("梁の高さ", "柱の高さ", "床の高さ", "床の辺"),
    "S8": ("部材の突き合わせ",),
}
EVIDENCE_KEYS = {"S7": ("小口の集計",), "S9": ("帳票の掲載行",)}
REVIEW_CHECKS = {
    "寸法の和": ("読んだ長さの和_mm", "通り芯間_mm", "許す差_mm", "通り芯間"),
    "部材の長さの和": ("読んだ長さの和_mm", "通り芯間_mm", "許す差_mm", "通り芯間"),
    "面積の和": ("読めた区画の面積の和_mm2", "外形の面積_mm2", "許す差_mm2", "建物の外形"),
    "小口の件数": ("小口の件数", "帳票の件数", None, "帳票の小口"),
}


def _ids(value):
    if isinstance(value, str):
        return (value,) if value else ()
    return (
        tuple(item for item in value if isinstance(item, str) and item)
        if isinstance(value, (list, tuple))
        else ()
    )


def _value(row):
    value = row.get("値")
    return value if isinstance(value, dict) else {}


def _record(number, step, target, value, state, reason, *, source="集計", refs=(), question=None):
    row = s0_intake.make_record(
        number,
        target,
        value,
        state,
        source,
        ("D16", "D19", "D71"),
        reason,
        page="集計",
        depends=sorted(set(refs)),
        question=question,
        check="通った" if state == "確定" else "未",
    )
    return {**row, "段": "S10", "手": step}


def _source_entries(sources, prior_records, shelves):
    for row in prior_records:
        yield "S0", row, False, False
    for stage, source in sources.items():
        keys = VALUE_KEYS.get(stage, ())
        for key in ("records", *keys, *EVIDENCE_KEYS.get(stage, ())):
            for row in read_rows(source, key):
                if key == "records" and isinstance(row, dict):
                    s8_stage._take_shelf(shelves, row)
                yield stage, row, key in keys, False
        for row in read_rows(source, "棚"):
            s8_stage._take_shelf(shelves, row)
    # 照合の根拠を全段で集めてから、保存時の順序で差し替えを適用する。
    for stage, source in sources.items():
        for row in read_rows(source, "差し替えた記録"):
            yield stage, row, True, True


def _source_records(sources, prior_records, missing, shelves=None):
    if shelves is None:
        shelves = {}
    book, measured, problems = {}, set(), []
    originals, histories, rereads, shelf_rechecks = {}, {}, {}, {}
    for stage, incoming, published, replacement in _source_entries(sources, prior_records, shelves):
        if not replacement and isinstance(incoming, dict) and incoming.get("状態") == "確定" and incoming.get("確かめ") == "通った":
            if (stage == "S9" and incoming.get("手") == "9-3" and incoming.get("問いの番号")
                    and _value(incoming).get("結果") == "一致"):
                rereads[incoming["問いの番号"]] = incoming
            if (stage == "S8" and incoming.get("手") == "8-2d" and incoming.get("番号")
                    and _value(incoming).get("結果") == "参考から戻す"):
                shelf_rechecks[incoming["番号"]] = set(_ids(_value(incoming).get("再照合した記録")))
        number = incoming.get("番号") if isinstance(incoming, dict) else None
        if not isinstance(number, str) or not number:
            missing[f"{stage} 値の記録番号"] += 1
            problems.append({"段": stage, "理由": "値の記録番号が不正", "元の記録": [incoming]})
            continue
        origin = incoming.get("段") or stage
        row, filled = s0_intake.complete_record({**incoming, "段": origin})
        filled = ["根拠の位置.頁" if field == "根拠の位置" else field for field in filled]
        if not incoming.get("段"):
            filled.append("段")
        if incoming.get("値") is None and row["状態"] == "確定":
            filled.append("値")
        refs = incoming.get("頼った値")
        if not isinstance(refs, (tuple, list)) or any(not isinstance(n, str) or not n for n in refs):
            filled.append("頼った値")
        row["頼った値"] = list(_ids(refs)) if isinstance(refs, (tuple, list)) else []
        filled = list(dict.fromkeys(filled))
        measure = published or _is_exit_value(row)
        if measure or filled:
            measured.add(number)
        prior = book.get(number)
        same_fields = not filled and isinstance(refs, list) and len(row) == len(incoming)
        first = originals.setdefault(number, row if same_fields else incoming)
        if prior is not None:
            # 段別の一覧は共通台帳と同じ値を持ち、省略された任意欄だけ補った形で照合する。
            if incoming == first or incoming in histories.get(number, ()) or (not filled and row == prior):
                continue
            original_versions = histories.setdefault(number, [first])
            original_versions.append(incoming)
            change = row.get("差し替え")
            reread = rereads.get((row.get("AI の問い") or {}).get("番号")) if replacement else None
            proved = (
                row["状態"] == "確定" and row["確かめ"] == "通った"
                or reread and _value(reread).get("差し替える記録") == number and reread.get("差し替え") == change
                or stage == "S8" and replacement and isinstance(change, dict)
                and number in shelf_rechecks.get(change.get("根拠の記録"), ())
            )
            if (not filled and isinstance(change, dict)
                    and "前の値" in change and change["前の値"] == prior["値"]
                    and change.get("時刻") and "記録の衝突" not in prior and proved):
                book[number] = row if reread is None else {
                    **row, "差し替え": {**change, "根拠の記録": reread["番号"]}
                }
                continue
            if "記録の衝突" not in prior:
                reason = "同じ番号に異なる値の記録がある"
                missing[f"{origin} {reason}"] += 1
                problems.append({"段": origin, "番号": number, "理由": reason, "元の記録": original_versions})
                book[number] = {**prior, "状態": "不明", "確かめ": "未", "理由": reason,
                                "記録の衝突": True}
            measured.add(number)
            continue
        if filled:
            missing.update(f"{origin} {field}" for field in filled)
            reason = "前の段の記録に足りない欄がある"
            row.update({"状態": "不明", "確かめ": "未", "理由": reason, "不足した欄": filled})
            problems.append({"段": origin, "番号": number, "理由": reason, "元の記録": [incoming]})
        book[number] = row
    return book, measured, problems


def _is_exit_value(row):
    step = str(row.get("手") or "")
    if step.endswith("-門") or row["番号"].endswith("-gate") or row.get("仮置き"):
        return False
    if row.get("出どころ") == "集計":
        return step in ("9-1", "9-2", "9-2b", "9-3")
    return True


def _items(questions, *, keep_scope=False, parent=None):
    for q in questions:
        children = q.get("項目") or q.get("問いの項目")
        if children:
            yield from _items(children, keep_scope=keep_scope, parent=q)
        elif keep_scope and parent:
            yield {**q, "元の束の番号": parent.get("番号"), "元の束の頁": parent.get("頁")}
        else:
            yield q


def _targets(question, linked):
    explicit = _ids(question.get("対象の記録")) or _ids(question.get("差し替える記録"))
    native = [question[key] for key in ("辺の元記録", "読み直した元記録")
              if isinstance(question.get(key), str) and question[key]]
    return sorted(set(explicit or linked.get(question["番号"], ())) | set(native))


def _normalize_questions(sources, prior_questions, book, missing):
    linked = defaultdict(set)
    for row in book.values():
        for number in (row.get("項目の問いの番号"), row.get("問いの番号")):
            if number:
                linked[number].add(row["番号"])
    raw = {}
    closed = set()
    for stage, questions in [
        ("S0", prior_questions),
        *((stage, read_rows(s, "questions")) for stage, s in sources.items()),
    ]:
        for q in _items(questions, keep_scope=True):
            number = q.get("番号")
            if not number:
                missing[f"{stage} 問いの番号"] += 1
                continue
            if q.get("状態") in CLOSED:
                closed.add(number)
                continue
            raw[number] = {**q, "段": q.get("段") or stage}
    normalized = {}
    for number, q in raw.items():
        if number in closed:
            continue
        stage = q["段"]
        form = (q.get("入力の型") or q.get("打ち込む型")
                or s10_inputs.INPUT_BY_STEP.get(q.get("手") or q.get("種類")))
        if form not in FORMS:
            missing[f"{stage} 入力の型"] += 1
            form = None
        if q.get("状態") not in OPEN:
            missing[f"{stage} 問いの状態"] += 1
        roots = _targets(q, linked)
        known = [book[n] for n in roots if n in book]
        crops = q.get("見せる図") or [row["根拠の位置"] for row in known]
        if isinstance(crops, dict):
            crops = [crops]
        crops = [
            {**crop, "bbox_紙pt": crop["紙の上の位置"]["bbox_pt"]}
            if (isinstance(crop, dict) and not crop.get("bbox_紙pt")
                and isinstance(crop.get("紙の上の位置"), dict)
                and crop["紙の上の位置"].get("bbox_pt")) else crop
            for crop in crops
        ]
        pages = {
            str(c["頁"])
            for c in crops
            if isinstance(c, dict) and c.get("頁") not in (None, "", "不明", "集計")
        }
        evidence = list(_ids(q.get("頼った値")))
        page = q.get("頁")
        if page in (None, "", "不明", "集計"):
            if not pages:
                pages = {
                    str(book[n]["根拠の位置"]["頁"])
                    for n in evidence
                    if n in book and book[n]["根拠の位置"]["頁"] not in (None, "", "不明", "集計")
                }
            page = next(iter(pages)) if len(pages) == 1 else q.get("元の束の頁")
        if q.get("種類") not in ("審査", "門") and form != "I6":
            if not roots or len(known) < len(roots):
                missing[f"{stage} 問いが決める値の番号"] += 1
            if page in (None, "", "不明", "集計"):
                missing[f"{stage} 問いの頁"] += 1
            if not any(
                isinstance(c, dict) and (c.get("bbox_紙pt") or c.get("bbox_mm")) for c in crops
            ):
                missing[f"{stage} 根拠の切り出し位置"] += 1
        normalized[number] = {
            **q,
            "対象": q.get("対象") or number,
            "入力の型": form,
            "打ち込む型": form,
            "頁": page,
            "理由": q.get("理由") or "前の段の問いの理由が不明",
            "状態": q["状態"] if q.get("状態") in OPEN else "開いている",
            "対象の記録": roots,
            "頼った値": evidence,
            "見せる図": crops,
        }
    return normalized


def _ordered(book, questions):
    ordered = s10_questions.order_questions(book.values(), questions.values())
    for row in ordered:
        if row["状態"] == "仮" and any(
            q.get("入力の型") != "I6"
            and (not q["対象の記録"] or any(n not in book for n in q["対象の記録"]))
            for q in row["値"]["元の問い"]
        ):
            row.update({"状態": "不明", "理由": "問いが決める値の記録が揃わない"})
    return ordered


def _display(row):
    value = row["値"]
    items = value["元の問い"]
    question = {**items[0], "番号": row["問いの番号"]}
    if len(items) > 1:
        question.update({
            "項目": items,
            "対象の記録": value["対象の記録"],
            "見せる図": [crop for item in items for crop in item["見せる図"]],
        })
    return {
        **question,
        "後ろの問いの件数": value["後ろの問いの件数"],
        "後ろの問いの候補": value["後ろの問いの候補"],
        "頼った値": row["頼った値"],
        "質問の記録": row["番号"],
    }


def _plan(book, q, question_refs):
    item = {
        "番号": q.get("質問の記録", f"S10-item-{q['番号']}"),
        "対象": q["対象"],
        "問いの番号": q["番号"],
        "頼った値": q["頼った値"],
        "根拠の位置": s0_intake.evidence_location(q.get("頁")),
        "値": {
            "元の問いの番号": [item["番号"] for item in q.get("項目", [q])],
            "対象の記録": q["対象の記録"],
            "原因の段": min(
                (book[n]["段"] for n in q["対象の記録"] if n in book),
                key=s10_questions._stage_number,
                default=q["段"],
            ),
        },
    }
    return s10_questions.answer_plan(book.values(), [item], q["番号"], question_refs=question_refs)


def _input_fingerprint(book, question, input_version):
    roots = [*question["対象の記録"], *question["頼った値"]]
    rows = _first_stages(roots, book)
    payload = dumps([input_version, question, rows], sort_keys=True, ensure_ascii=False, default=str)
    return sha256(payload.encode()).hexdigest()


def _receive_management(question, answer, repair, book, replay, now, question_refs):
    if not isinstance(answer, dict):
        return False
    try:
        s10_inputs.validate_answer(question, answer)
    except ValueError as error:
        question["受けなかった答え"] = str(error)
        return False
    question.pop("受けなかった答え", None)
    question["答え"] = answer
    if answer["選んだ"] == "このままでよい":
        question["状態"] = "確認済み・値は保留"
        return True
    route = question["原因の手"]
    original = question["元の問い"]
    correction = answer.get("訂正した答え")
    if correction is not None and replay:
        try:
            s10_inputs.validate_answer(original, correction)
            plan = _plan(book, original, question_refs)
            result = replay(plan, original, correction, MappingProxyType(deepcopy(book))) if plan["状態"] == "確定" else None
        except (TypeError, ValueError) as error:
            question["受けなかった答え"] = str(error)
            result = None
    else:
        result = repair(route, answer) if repair else None
    if isinstance(result, Mapping):
        changes = result.get("records", ())
        roots = set(original["対象の記録"])
        scope = set(route["頼った値"]) | set(s10_questions._descendants(
            s10_questions._followers(book.values()), set(route["頼った値"])
        ))
        unresolved = any(set(q.get("対象の記録") or ()) & roots or q["番号"] in question["元の問いの番号"]
                         for q in _items(result.get("questions", ())) if q.get("状態", "開いている") in OPEN)
        fixed = {row["番号"] for row in changes if row["確かめ"] == "通った"
                 and row["状態"] in ("確定", "手拾い") and row["番号"] in book
                 and (row["状態"], row["値"]) != (book[row["番号"]]["状態"], book[row["番号"]]["値"])}
        if roots and roots <= fixed and not unresolved and all(row["番号"] in book and row["番号"] in scope
                                                                for row in changes):
            changed_at = (s10_questions._utc_time(now) or datetime.now(timezone.utc)).isoformat()
            question["差し替えた値"] = {
                row["番号"]: {**row, "差し替え": {"前の値": book[row["番号"]]["値"],
                              "前の状態": book[row["番号"]]["状態"], "時刻": changed_at,
                              "答えた人": answer.get("答えた人", "人"), "管理の問い": question["番号"]}}
                for row in changes
            }
            question["状態"] = "閉じた"
            return True
    question["状態"] = "直す待ち"
    return False


def _answer_manual_proof(question, answer, book):
    number, = question["対象の記録"]
    row = book[number]
    saved = row.get("手拾いの証明")
    entered = answer.get("手拾いの証明")
    proof = {**(saved if isinstance(saved, dict) else {}), **(entered if isinstance(entered, dict) else {})}
    location, evidence, routes = proof.get("場所"), answer["根拠"], proof.get("試した道")
    unit, amount = answer.get("単位"), answer["数量"]
    crop = location.get("切り出し", {}) if isinstance(location, dict) else {}
    has_crop = isinstance(crop, dict) and (crop.get("画像の参照") or manual_quantity.png_crop(crop.get("画像_png")))
    if not (isinstance(location, dict) and isinstance(evidence, dict) and location.get("図番")
            and location["図番"] == evidence.get("図番")
            and (has_crop or manual_quantity.png_crop(location.get("切り出し画像")))
            and location.get("通り") and row.get("手") and proof.get("手") == row["手"]
            and isinstance(routes, list) and len(routes) == 3 and all(
                isinstance(r, dict) and r.get("道") == name and (r.get("理由") or r.get("足りない物"))
                for r, name in zip(routes, ("通常", "代替", "最後"))
            )
            and unit in ("㎡", "m³")
            and manual_quantity.matches(evidence.get("計算式"), amount)):
        raise ValueError("図番・切り出し画像・通り・元の手・三つの経路・数量の式を確認してください")
    entry = {"数量": amount, "単位": unit, "根拠": evidence}
    proof["問いと答え"] = {"問いの番号": question["番号"], "答え": entry}
    return {"records": [{**row, "確かめ": "通った", "手拾いの証明": proof, "問いの番号": question["番号"],
                         "値": {**_value(row), "手拾い": entry}}]}


def _apply_answers(book, questions, answers, replay, now, initial, previous, repair, input_version, question_refs):
    plans, accepted, closed, management, receipts = [], {}, set(), {}, {}
    needed = set(answers) | previous.get("答えの記録", {}).keys()
    needed.update(saved["元の回答の問い"] for saved in previous.get("管理への引き渡し", ()))
    inputs = {row["問いの番号"]: _display(row) for row in initial if row["問いの番号"] in needed}
    old_plans = {
        row["番号"]: row for row in previous.get("手ごとの記録", {}).get("10-2", ())
    }
    for number, receipt in previous.get("答えの記録", {}).items():
        original = inputs.get(number)
        if original is None or _input_fingerprint(book, original, input_version) != receipt["入力の指紋"]:
            continue
        if number in answers and answers[number] != receipt["答え"]:
            continue
        added = set(receipt.get("追加した記録", ()))
        if any(n not in book and n not in added for n in receipt["差し替えた値"]):
            continue
        # 先の答えで変わった値に、後の答えが依存する場合も受理した順に戻す。
        receipts[number] = receipt
        book.update(receipt["差し替えた値"])
        for n in receipt.get("除いた記録", ()):
            book.pop(n, None)
        for n in receipt["閉じた問い"]:
            questions.pop(n, None)
        questions.update(receipt.get("残った問い", {}))
        accepted[number] = receipt["答え"]
        closed.update(receipt["閉じた問い"])
        if plan := old_plans.get(receipt.get("計画の記録")):
            plans.append(plan)

    for saved in previous.get("管理への引き渡し", ()):
        pending = deepcopy(saved)
        original = inputs.get(pending["元の回答の問い"])
        if (original is None or _input_fingerprint(book, original, input_version) != pending["入力の指紋"]
                or (pending["元の回答の問い"] in answers
                    and answers[pending["元の回答の問い"]] != pending["反映できなかった答え"])):
            continue
        number = pending["番号"]
        for n in pending["元の問いの番号"]:
            questions.pop(n, None)
        submitted = answers.get(number, pending.get("答え"))
        if pending["状態"] not in CLOSED:
            _receive_management(pending, submitted, repair, book, replay, now, question_refs)
        if pending["状態"] in CLOSED:
            book.update(pending.get("差し替えた値", {}))
            accepted[number] = pending["答え"]
            closed.add(number)
        management[number] = pending
        if plan := old_plans.get(pending["原因の手"]["根拠の記録"]):
            plans.append(plan)

    for number, submitted in answers.items():
        original = inputs.get(number)
        if original is None or number in receipts or not isinstance(submitted, dict):
            continue
        members = original.get("項目", [original])
        if not all(item["番号"] in questions for item in members):
            continue
        q = {**original, "質問の記録": f"{original['質問の記録']}-before-answer"}
        fingerprint = _input_fingerprint(book, original, input_version)
        plan = _plan(book, q, question_refs)
        value = plan["値"]
        plans.append(plan)
        problem = None
        if q["入力の型"] is None:
            problem = "答えの入力の型が未確認"
        elif plan["状態"] == "不明":
            problem = plan["理由"]
        elif replay is None and not q.get("証明の不足"):
            problem = "前の段で答えを検査して保存する入口が未接続"
        if problem:
            plan.update({"状態": "不明", "確かめ": "未", "理由": problem})
            if pending := value.get("管理の問い"):
                management[pending["番号"]] = _management_context(
                    pending, q, plan, book, fingerprint, submitted
                )
                for item in members:
                    questions.pop(item["番号"], None)
            continue

        try:
            s10_inputs.validate_answer(q, submitted)
            if q.get("証明の不足") and q["入力の型"] == "I7" and len(q["対象の記録"]) == 1:
                result = _answer_manual_proof(q, submitted, book)
            else:
                result = replay(plan, q, submitted, MappingProxyType(deepcopy(book)))
        except ValueError as error:
            result = None
            plan["値"]["入力検査の理由"] = str(error)
        if not isinstance(result, Mapping):
            plan.update(
                {"状態": "不明", "確かめ": "未", "理由": "前の段の入力検査を通った値を受け取れない"}
            )
            continue
        roots = set(value["差し替える記録"])
        scope = roots.union(value["流し直す順"])
        changes = {row["番号"]: row for row in result.get("records", ())}
        added = changes.keys() - book.keys()
        removed = set(result.get("除いた記録", ()))
        figures = {figure for n in roots for figure in _figures(book[n])}
        if (not changes.keys() <= scope | added or not removed <= scope - roots
                or not all(_figures(row) and _figures(row) <= figures for row in (
                    *(changes[n] for n in added), *(book[n] for n in removed)))):
            plan.update(
                {"状態": "不明", "確かめ": "未", "理由": "答えに頼っていない値の変更が返った"}
            )
            continue
        scope.update(added)
        linked = defaultdict(set)
        for row in changes.values():
            if row.get("問いの番号"):
                linked[row["問いの番号"]].add(row["番号"])
        updates = [
            {**updated, "対象の記録": _targets(updated, linked),
             "段": updated.get("段") or q["段"], "状態": updated.get("状態", "開いている")}
            for updated in _items(result.get("questions", ())) if updated.get("状態", "開いている") in OPEN
        ]
        scope_values = {n: changes[n] if n in changes else book[n] for n in scope - removed}
        new_questions = _normalize_questions({}, updates, scope_values, Counter())
        if any(set(item["対象の記録"]) - scope for item in new_questions.values()):
            plan.update(
                {"状態": "不明", "確かめ": "未", "理由": "答えに頼っていない値への問いが返った"}
            )
            continue
        repeated = [
            item["番号"]
            for item in new_questions.values()
            if item["番号"] not in value["元の問いの番号"]
            and item["段"] == q["段"]
            and (
                roots.intersection(item["対象の記録"])
                or (item.get("頁"), item.get("対象")) == (q.get("頁"), q.get("対象"))
            )
        ]
        if repeated:
            reason = "答えた箇所に新しい問いが戻った"
            pending = gates.review_question(
                f"Q-S10-return-{number}", "S10", "10-2", q["対象"], reason
            )
            pending.update(
                {
                    "宛て": "管理",
                    "戻った問い": [*value["元の問いの番号"], *sorted(repeated)],
                    "対象の記録": [],
                    "頼った値": sorted(roots),
                }
            )
            management[pending["番号"]] = _management_context(
                pending, q, plan, book, fingerprint, submitted
            )
            value["元の問い"] = q
            value["戻った問い"] = [new_questions[n] for n in repeated]
            for item in members:
                questions.pop(item["番号"], None)
            plan.update({"状態": "不明", "確かめ": "未", "理由": reason})
            continue

        decided = {
            n
            for n, row in changes.items()
            if row["状態"] in ("確定", "手拾い") and row["確かめ"] == "通った"
        }
        if not roots <= decided or set(value["元の問いの番号"]) & new_questions.keys():
            plan.update(
                {
                    "状態": "不明",
                    "確かめ": "未",
                    "理由": "答えで対象の値が決まったことを確認できない",
                }
            )
            continue
        changed_at = (s10_questions._utc_time(now) or datetime.now(timezone.utc)).isoformat()
        for n, row in changes.items():
            previous = book.get(n)
            book[n] = (
                {
                    **row,
                    "出どころ": "人",
                    "差し替え": {
                        "前の値": previous["値"],
                        "前の状態": previous["状態"],
                        "時刻": changed_at,
                        "答えた人": submitted.get("答えた人", "人"),
                        "元の候補": q.get("候補", []),
                        "人への問い": [
                            {key: item[key] for key in ("段", "番号", "手", "入力の型", "受ける形") if key in item}
                            for item in members
                        ],
                        "答え": submitted,
                    },
                }
                if n in roots
                else row
            )
        downstream = set(value["流し直す順"])
        resolved = {
            n for n, item in questions.items()
            if n not in new_questions and (n in value["元の問いの番号"] or (
                item["対象の記録"] and set(item["対象の記録"]) <= ((decided & downstream) | removed)
            ))
        }
        for n in resolved:
            questions.pop(n)
        questions.update(new_questions)
        closed.update(resolved)
        accepted[number] = submitted
        for n in removed:
            book.pop(n)
        value["閉じた問い"] = sorted(resolved)
        receipts[number] = {
            "入力の指紋": fingerprint, "答え": submitted,
            "答えた人": submitted.get("答えた人", "人"), "時刻": changed_at,
            "元の候補": q.get("候補", []), "元の問いの番号": value["元の問いの番号"],
            "差し替えた値": {n: book[n] for n in changes}, "閉じた問い": sorted(resolved),
            "追加した記録": sorted(added), "除いた記録": sorted(removed),
            "追加の引き渡し": {
                stage: {key: [n for n in numbers if n in added] for key, numbers in columns.items()
                        if key in VALUE_KEYS.get(stage, ())}
                for stage, columns in result.get("追加の引き渡し", {}).items()
            },
            "残った問い": new_questions, "計画の記録": plan["番号"],
        }
    questions.update((n, q) for n, q in management.items() if q["状態"] in OPEN)
    return plans, accepted, sorted(closed), receipts, list(management.values())


def _management_context(pending, question, plan, book, fingerprint, submitted):
    roots = plan["値"]["差し替える記録"]
    origin = min((book[n] for n in roots if n in book),
                 key=lambda row: s10_questions._stage_number(row["段"]), default=question)
    return {
        **pending, "対象の記録": [], "元の回答の問い": question["番号"],
        "受ける形": {**pending["受ける形"], "訂正した答え": question.get("受ける形") or question.get("入力の型")},
        "元の問いの番号": plan["値"]["元の問いの番号"], "元の問い": question,
        "入力の指紋": fingerprint,
        "原因の手": {"段": origin["段"], "手": origin.get("手") or question.get("手"),
                     "頼った値": plan["頼った値"], "根拠の記録": plan["番号"]},
        "反映できなかった答え": submitted,
    }


def _notice_state(previous, opened_at, sent_notices):
    issued, new_issues = s10_questions.issued_notice_times(previous, opened_at)
    history = [entry for entry in previous.get("知らせの履歴", ()) if entry[0] not in new_issues]
    return issued, [*history, *sent_notices]


def _waiting(ordered, missing, now, opened_at, remind_after, escalate_after, sent_notices, notify):
    waiting, notices = [], []
    history = {tuple(item) for item in sent_notices}
    configured = (
        isinstance(remind_after, timedelta) and isinstance(escalate_after, timedelta)
        and timedelta(0) < remind_after < escalate_after
    )
    if ordered and not configured:
        missing["S10 再通知と管理への通知の時間設定"] += 1
    for row in ordered:
        for question in row["値"]["元の問い"]:
            number = question["番号"]
            if configured:
                item = {**row, "問いの番号": number, "値": {"元の問い": [question]}}
                status = s10_questions.waiting_status(
                    item, opened_at=opened_at.get(number), now=now,
                    remind_after=remind_after, escalate_after=escalate_after,
                )
                if status["状態"] == "不明":
                    missing["S10 問いの発行時刻または測定時刻"] += 1
            else:
                status = _record(
                    f"S10-wait-{number}", "10-3", row["対象"], {"判定": "不明"}, "不明",
                    "通知時間の設定が不明", refs=[row["番号"]], question=number,
                )
            waiting.append(status)
            decision = status["値"]["判定"]
            if decision in ("管理に上げる", "積算者に知らせる") and (number, decision) not in history:
                notice = {
                    "問いの番号": number, "判定": decision,
                    "宛て": "管理" if decision == "管理に上げる" else "積算者",
                    "根拠の記録": status["番号"],
                }
                notices.append(notice)
                if notify and notify(notice) is True:
                    history.add((number, decision))
    return waiting, notices, sorted(history)


def _figures(row):
    location = row.get("根拠の位置") or {}
    data = _value(row)
    figures = set(_ids(row.get("図")) + _ids(location.get("図")) + _ids(data.get("図"))
                  + _ids(data.get("図の番号")) + _ids(data.get("figure_id")))
    if "下流へ" in data and row["番号"].endswith("-foundation"):
        figures.add(row["番号"].removesuffix("-foundation"))
    return figures


def _holds(book, questions, missing):
    followers = s10_questions._followers(book.values())
    by_figure = defaultdict(set)
    for row in book.values():
        for figure in _figures(row):
            by_figure[figure].add(row["番号"])
    holds = []
    for q in questions:
        if q.get("手") not in FOUNDATION:
            continue
        roots = set(q["対象の記録"])
        figures = set(_ids(q.get("図")))
        figures.update(figure for n in roots if n in book for figure in _figures(book[n]))
        if not figures:
            missing[f"{q['段']} 保留する土台の図番号"] += 1
            continue
        roots.update(n for figure in figures for n in by_figure[figure])
        holds.append({
            "問いの番号": q["番号"], "図": sorted(figures),
            "頼った値": sorted(roots | s10_questions._descendants(followers, roots)),
        })
    return holds


def _missing_hand_pick_proof(row):
    proof = row.get("手拾いの証明") or {}
    return [key for key in s0_intake.HAND_PICK_PROOF if not isinstance(proof, dict) or not proof.get(key)]


def _quantity_records(book, measured, holds):
    reasons = {n: "土台の答えを待つ図の値" for hold in holds for n in hold["頼った値"]}
    incomplete = {n for n, row in book.items() if row["状態"] == "手拾い" and _missing_hand_pick_proof(row)}
    if incomplete:
        followers = s10_questions._followers(book.values())
        for number in incomplete | s10_questions._descendants(followers, incomplete):
            reasons[number] = "証明が足りない手拾いに頼る値"
    selected = [
        {**book[n], "状態": "仮", "理由": reasons[n]}
        if n in reasons and book[n]["状態"] == "確定" else book[n]
        for n in sorted(measured)
    ]
    return selected, reasons.keys()


def _finite(value):
    return type(value) in (int, float) and isfinite(value)


def _facts(book, previous_reviews):
    known = set()
    for row in book.values():
        value = _value(row)
        labels = REVIEW_CHECKS.get(value.get("検査"))
        if row["確かめ"] not in ("通った", "通らない"):
            continue
        if labels is None:
            if comparison := s9_review.comparison(row):
                known.add((row["番号"], comparison["数字"], comparison["合わない相手"]))
                yield {"番号": row["番号"], **comparison}
            continue
        actual, expected, tolerance = (
            value.get(labels[0]),
            value.get(labels[1]),
            value.get(labels[2]) if labels[2] else 0,
        )
        if all(_finite(v) for v in (actual, expected, tolerance)) and tolerance >= 0:
            known.add((row["番号"], str(actual), labels[3]))
            yield {
                "番号": row["番号"],
                "行": row["番号"],
                "数字": str(actual),
                "何": labels[3],
                "合わない相手": labels[3],
                "計算値": actual,
                "照合値": expected,
                "許容差": tolerance,
            }
    for review in previous_reviews.values():
        for fact in review.get("検算", ()):
            number, actual = fact.get("行"), fact.get("数字")
            comparison = fact.get("合わない相手") or fact.get("何")
            key = (number, actual, comparison)
            values = (fact.get("計算値"), fact.get("照合値"), fact.get("許容差", 0))
            if (
                number in book
                and isinstance(actual, str)
                and isinstance(comparison, str)
                and key not in known
                and all(_finite(v) for v in values)
                and values[2] >= 0
                and actual == str(values[0])
            ):
                verified = s9_review.verify(
                    {"行": number, "数字": actual, "合わない相手": comparison},
                    {}, book, {number: [fact]},
                )
                if verified is None:
                    continue
                known.add(key)
                yield {
                    "番号": number,
                    "行": number,
                    "数字": actual,
                    "何": comparison,
                    "合わない相手": comparison,
                    **verified,
                    "照合元の記録": list(_ids(verified.get("頼った値"))),
                }


def _review_numbers(row):
    value = _value(row)
    return {
        key: number for key, number in value.items()
        if key.endswith(("_mm", "_mm2", "_mm3")) and _finite(number)
    }


def _cited_fact(point, book):
    source = book.get(point["行"])
    reference, separator, field = point["合わない相手"].rpartition(":")
    peer = book.get(reference)
    if not separator or not source or not peer or reference not in source["頼った値"]:
        return None
    if peer["状態"] != "確定" or peer["確かめ"] != "通った":
        return None
    actual, expected = _review_numbers(source).get(field), _review_numbers(peer).get(field)
    if actual is None or expected is None or str(actual) != point["数字"]:
        return None
    return {
        "行": source["番号"], "数字": str(actual), "合わない相手": point["合わない相手"],
        "計算値": actual, "照合値": expected, "許容差": 0, "照合元の記録": reference,
    }


def question_port(ai, *, previous_reviews=None):
    """Q12 のみを、画像を持たない共通の質問台帳に接続する。"""

    def ask(request):
        material = review_material(
            request, previous_reviews or request.get("前段の結果") or {}, "S10"
        )
        shown = {k: material[k] for k in ("表", "門の数", "検算", "前段の結果", "段の名前")}
        question = Question(
            "Q12",
            request["番号"],
            "人への質問",
            "段の表",
            shown=shown,
            checks={"review_facts": shown["検算"]},
            depends=tuple(request["頼った値"]),
            stage="S10",
            step="10-門",
        )
        reply = ai.submit(question, native=True).result()
        calls = sum(not trial.get("呼ばなかった") for trial in ai.receipts[question.number]["試行"])
        answer = reply.ai_question["答え"]
        return {
            **(answer if answer is not None else {"失敗": reply.record["理由"]}),
            "送信回数": calls,
        }

    ask.checks_shape = True
    return ask


def _review_mismatch(fact):
    if "結果" in fact:
        return fact["結果"] == "食い違う"
    return abs(fact["計算値"] - fact["照合値"]) > fact["許容差"]


def _review_question_id(prefix, *evidence):
    return prefix + "-" + sha256(dumps(evidence, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


def _review(request, reviewer, facts, book, input_version):
    attempts = []
    if reviewer is None:
        answer = {"失敗": "審査役が未接続"}
    else:
        answer, attempts = gates.review_attempts(reviewer, request)
    checks = {(f["行"], f["数字"], f["合わない相手"]): f for f in facts}
    rows, questions = [], {}
    without_number = 0
    for i, point in enumerate(answer.get("ありえない", ()), 1):
        if not any(char.isdecimal() for char in point["数字"]):
            without_number += 1
        number = f"S10-review-{i}"
        source = book.get(point["行"])
        fact = checks.get((point["行"], point["数字"], point["合わない相手"])) or _cited_fact(point, book)
        mismatch = fact is not None and _review_mismatch(fact)
        is_upstream = bool(mismatch and fact.get("上流がずれる", _value(source).get("上流がずれる")) is True)
        status = (
            ("食い違う" if mismatch else "合う") if fact is not None else "計算で確かめられない"
        )
        qid = request["番号"]
        if fact is None:
            qid = _review_question_id("Q-S10-review", input_version, point, source)
            q = gates.review_question(qid, "S10", "10-門", point["行"], status)
            q.update({"対象の記録": [number], "頼った値": [number], "指摘": point, "宛て": "管理"})
            questions[q["番号"]] = q
            qid = q["番号"]
        row = _record(
            number,
            "10-門",
            point["行"],
            {"指摘": point, "結果": status, "検算": fact, "上流がずれる": is_upstream},
            "確定" if fact is not None else "不明",
            status,
            source="AI:Q12",
            refs=[source["番号"], *(_ids(fact.get("照合元の記録")) if fact else ())] if source else (),
            question=qid,
        )
        rows.append({**row, "AI の答え": point})
    problem = answer.get("失敗")
    if problem:
        q = gates.review_failure_question(
            _review_question_id(request["番号"], input_version, problem),
            "S10", "10-門", "人への質問の審査", problem
        )
        questions[q["番号"]] = {**q, "対象の記録": ["S10-review"], "頼った値": ["S10-review"]}
    summary = _record(
        "S10-review",
        "10-門",
        "人への質問の審査",
        {"指摘の数": len(rows), "数字が無い指摘の数": without_number, "失敗": problem},
        "不明" if problem else "仮" if questions else "確定",
        problem or "審査の答えを検算の記録と照合した",
        source="AI:Q12",
        refs=[r["番号"] for r in rows],
        question=request["番号"],
    )
    summary.update(
        {
            "AI の答え": answer,
            "AI の試行": attempts,
            "審査の依頼": request,
            "AI の問い": {"番号": request["番号"], "状態": "不明" if problem else "閉じた"},
        }
    )
    return summary, rows, questions


def _first_stages(source_ids, book):
    found, seen, pending = [], set(source_ids), list(source_ids)
    while pending:
        number = pending.pop()
        if (row := book.get(number)) is not None:
            found.append(row)
            refs = set(row["頼った値"]) - seen
            seen.update(refs)
            pending.extend(refs)
    return sorted(found, key=lambda row: (s10_questions._stage_number(row["段"]), row["番号"]))


def _repair_review(finding, book, previous_reviews, repair, now, answer=None):
    point = finding["値"]["指摘"]
    first_fact = finding["値"]["検算"] or {"行": point["行"], "合わない相手": point["合わない相手"]}
    origins = _first_stages(finding["頼った値"], book)
    reference = first_fact.get("照合元の記録")
    suspect = book.get(first_fact["行"])
    if suspect and suspect.get("手") and (isinstance(reference, str) or answer and ":" in point["合わない相手"]):
        origins = [suspect]
    if not origins:
        return None
    route = {"段": origins[0]["段"], "手": origins[0].get("手"), "根拠の記録": finding["番号"],
             "頼った値": [row["番号"] for row in origins]}
    result = repair(route, answer) if repair else None
    if not isinstance(result, Mapping):
        return route
    roots = set(route["頼った値"])
    scope = roots | set(s10_questions._descendants(s10_questions._followers(book.values()), roots))
    changes = {row["番号"]: row for row in result.get("records", ())}
    if (not roots.intersection(changes) or not changes.keys() <= scope or not changes.keys() <= book.keys()
            or any(row["状態"] != "確定" or row["確かめ"] != "通った" for row in changes.values())):
        return route
    if answer and any(q["番号"] == answer.get("元の問いの番号")
                      for q in _items(result.get("questions", ())) if q.get("状態", "開いている") in OPEN):
        return route
    candidate = {**book, **changes}
    if isinstance(reference, str) or answer and ":" in point["合わない相手"]:
        field = point["合わない相手"].rpartition(":")[2]
        current = _review_numbers(candidate[first_fact["行"]]).get(field)
        checked = _cited_fact({**point, "数字": str(current)}, candidate)
    else:
        checked = next((fact for fact in _facts(candidate, previous_reviews)
                        if fact["行"] == first_fact["行"]
                        and fact["合わない相手"] == first_fact["合わない相手"]), None)
    if not checked or _review_mismatch(checked):
        return route
    timestamp = s10_questions._utc_time(now) or datetime.now(timezone.utc)
    for number, row in changes.items():
        book[number] = {**row, "差し替え": {
            "前の値": book[number]["値"], "時刻": timestamp.isoformat(), "根拠の記録": finding["番号"],
            **({"答えた人": answer.get("答えた人", "人"), "答え": answer} if answer else {}),
        }}
    finding["値"].update({"再検算": checked, "結果": "再検算で合う", "上流がずれる": False})
    finding["理由"] = "元の手で読み直し、再検算で合う"
    finding.update(状態="確定", 確かめ="通った")
    route["結果"] = "再検算で合う"
    if answer and answer.get("元の問いの番号"):
        route["閉じた問い"] = answer["元の問いの番号"]
        route["管理への答え"] = answer
        route["照合した指摘"] = point
    return route


def _upstream_stops(sources, previous_reviews, book):
    gate_rows = defaultdict(list)
    for row in book.values():
        if row["番号"].endswith("-gate") or str(row.get("手")).endswith("-門"):
            gate_rows[row["段"]].append(row)
    for stage, source in sources.items():
        gate = source.get("gate") or next(
            (_value(row) for row in gate_rows[stage] if "門" in _value(row)),
            previous_reviews.get(stage, {}).get("門の数", {}),
        )
        if gate.get("門") != gates.STOP:
            continue
        causes = s9_review._positive_causes(gate.get("上流がずれる原因"))
        recorded = next((row for row in gate_rows[stage] if _value(row).get("門") == gates.STOP
                         and s9_review._positive_causes(_value(row).get("上流がずれる原因")) == causes), None)
        refs = _ids(gate.get("原因の記録")) or _ids(_value(recorded or {}).get("原因の記録"))
        refs = refs or _ids((recorded or {}).get("頼った値"))
        refs = [n for n in refs if n in book and n != (recorded or {}).get("番号")]
        verified = bool(causes and recorded and refs)
        yield _record(
            f"S10-upstream-{stage}", "10-門", stage,
            {"上流がずれる": verified, "前段の停止": stage, "原因": causes},
            "確定" if verified else "不明",
            f"{stage} の門で停止" if verified else f"{stage} の停止の原因を元の記録で確かめられない",
            refs=refs,
        )


def run_stage(
    base,
    list_result,
    symbol_result,
    support_result,
    shape_result,
    height_result,
    match_result,
    check_result,
    *,
    reviewer=None,
    answers=None,
    previous_gate=None,
    previous_result=None,
    input_version=None,
    prior_records=(),
    prior_questions=(),
    prior_stages=None,
    previous_reviews=None,
    replay=None,
    repair=None,
    notify=None,
    now=None,
    opened_at=None,
    remind_after=None,
    escalate_after=None,
    sent_notices=(),
    time_settings=None,
    issue_unstamped=False,
    min_ratio=gates.EXIT_MIN_RATIO,
    max_open=gates.EXIT_MAX_OPEN,
):
    """S2〜S9 と受付・頁の記録を受けて、問いとその答えの反映、段の測定を返す。

    replay(計画, 元の問い, 答え, 値の台帳) は元の段の検査を通った変更行と残る問いを返す。
    変更を受理した値の台帳と答えは戻り値に入り、呼出側の保存と同じ単位で扱える。
    """
    sources = {
        **(prior_stages or {}),
        **dict(
            zip(
                (f"S{i}" for i in range(2, 10)),
                (
                    base,
                    list_result,
                    symbol_result,
                    support_result,
                    shape_result,
                    height_result,
                    match_result,
                    check_result,
                ),
            )
        ),
    }
    missing = Counter({f"{name} 前段の停止で実行待ち": 1 for name, source in sources.items() if source.get("実行待ち")})
    previous_reviews = previous_reviews or {}
    shelves = {}
    book, measured, problems = _source_records(sources, prior_records, missing, shelves)
    stops = list(_upstream_stops(sources, previous_reviews, book))
    questions = _normalize_questions(sources, prior_questions, book, missing)
    for stop in stops:
        if stop["状態"] != "確定":
            question = gates.review_question(f"Q-{stop['番号']}", "S10", "10-門", stop["対象"], stop["理由"])
            questions[question["番号"]] = {**question, "頼った値": [], "対象の記録": [], "見せる図": []}
    manual_questions = {n for q in questions.values() if q["入力の型"] == "I7" for n in q["対象の記録"]}
    for row in book.values():
        if row["状態"] != "手拾い":
            continue
        absent = _missing_hand_pick_proof(row)
        missing.update(f"S10 手拾いの証明.{key}" for key in absent)
        if absent and row["番号"] not in manual_questions:
            question = s0_intake.question(f"Q-S10-proof-{row['番号']}", "手拾い", row["対象"],
                                          "手拾いの数量と図番・計算式を確かめてください",
                                          "手拾いの証明に不足した欄がある", [], row["対象"])
            questions[question["番号"]] = {**question, "段": "S10", "手": "10-1", "入力の型": "I7",
                                           "対象の記録": [row["番号"]], "頼った値": [row["番号"]],
                                           "見せる図": [row["根拠の位置"]], "証明の不足": absent,
                                           "手拾いの証明": row.get("手拾いの証明") or {}}
    previous_result = previous_result or {}
    if previous_result.get("入力の版") != input_version:
        previous_result = {}
    initial_items = len(questions)
    initial = _ordered(book, questions) if answers or previous_result else []
    question_refs = {item["番号"] for source in sources.values()
                     for item in _items(read_rows(source, "questions")) if item.get("番号")}
    question_refs.update(questions)
    for row in book.values():
        question = row.get("AI の問い")
        if isinstance(question, dict):
            question_refs.update(_ids(question.get("番号")))
        elif isinstance(question, list):
            question_refs.update(_ids(question))
    plans, accepted, closed, answer_records, management_history = _apply_answers(
        book, questions, answers or {}, replay, now, initial, previous_result, repair, input_version, question_refs
    )
    initial_count = len(initial)
    planned_refs = {n for row in plans for n in row["頼った値"]}
    history_rows = [
        {**row, "番号": f"{row['番号']}-before-answer"}
        for row in initial
        if f"{row['番号']}-before-answer" in planned_refs
    ]
    # 済んだ上流の回答だけなら、依存順も表示する問いも変わらない。
    ordered = initial if initial and not (plans or answer_records or management_history) else None
    del initial
    measured.intersection_update(book)
    removed = {n for receipt in answer_records.values() for n in receipt.get("除いた記録", ()) if n not in book}
    measured.update(n for receipt in answer_records.values() for n in receipt.get("追加した記録", ()) if n in book)
    handoffs = defaultdict(lambda: defaultdict(list))
    for receipt in answer_records.values():
        for stage, columns in receipt.get("追加の引き渡し", {}).items():
            for key, numbers in columns.items():
                handoffs[stage][key].extend(n for n in numbers if n in book)
    measured.update(n for q in questions.values() for n in q["対象の記録"] if n in book)
    measured.update(n for n, row in book.items() if row["状態"] == "手拾い")
    hold_questions = list(questions.values())
    hold_questions.extend(
        original for q in management_history if q["状態"] != "閉じた"
        for original in _items([q["元の問い"]])
    )
    holds = _holds(book, hold_questions, missing)
    selected, held = _quantity_records(book, measured, holds)
    proof_rows = [*book.values(), *stops]
    if ordered is None:
        ordered = _ordered(book, questions)
    initial_gate = s10_gate.exit_gate(
        "人への質問",
        selected,
        ordered,
        upstream_evidence=proof_rows,
        min_ratio=min_ratio,
        max_open=max_open,
    )
    facts = list(_facts(book, previous_reviews))
    totals = defaultdict(Counter)
    for row in book.values():
        totals[row["段"], row.get("手") or "記録"][row["状態"]] += 1
    table = [
        {"番号": f"S10-total-{stage}-{step}", "集計": dict(counts)}
        for (stage, step), counts in sorted(totals.items())
    ]
    for row in selected:
        if numbers := _review_numbers(row):
            table.append({
                "番号": row["番号"], "行": row["番号"], "状態": row["状態"], "数字": numbers,
            })
    table.extend(facts)
    request = s10_gate.review_request(initial_gate, table, facts)
    request["前段の結果"] = previous_reviews
    review, reviewed, review_questions = _review(request, reviewer, facts, book, input_version)
    previous_management = (previous_gate or {}).get("管理の問い") or {}
    submitted = (answers or {}).get(previous_management.get("番号"))
    if (not isinstance(submitted, dict) or submitted.get("選んだ") != "直す" or not submitted.get("理由")
            or previous_gate and previous_gate.get("入力の版") != input_version):
        submitted = None
    prior_causes = set((previous_gate or {}).get("原因の記録") or ())
    prior_repairs = {route["根拠の記録"]: route for route in previous_result.get("戻す手", ())
                     if route.get("管理への答え") and route.get("結果") == "再検算で合う"}

    def response_for(row):
        if row["番号"] in prior_causes and submitted and submitted.get("訂正した答え"):
            return submitted
        saved = prior_repairs.get(row["番号"], {})
        return saved.get("管理への答え") if saved.get("照合した指摘") == row["値"]["指摘"] else None

    routes = [route for row in reviewed if row["値"]["結果"] == "食い違う"
              if (route := _repair_review(row, book, previous_reviews, repair, now, response_for(row))) is not None]
    for row in reviewed:
        q = review_questions.get(row["問いの番号"])
        answer = (answers or {}).get(row["問いの番号"])
        if not q or not isinstance(answer, dict) or answer.get("選んだ") != "直す" or not answer.get("理由"):
            continue
        route = _repair_review(row, book, previous_reviews, repair, now, answer)
        if route:
            routes.append(route)
            if route.get("結果") == "再検算で合う":
                q.update({"状態": "閉じた", "答え": answer})
    for route in routes:
        if number := route.get("閉じた問い"):
            questions.pop(number, None)
            closed.append(number)
    if any(route.get("結果") == "再検算で合う" for route in routes):
        selected, held = _quantity_records(book, measured, holds)
        proof_rows = [*book.values(), *stops]
        ordered = _ordered(book, questions)
    for q in review_questions.values():
        if q["状態"] != "閉じた":
            gates.take_review_answer(q, answers or {})
        if q["状態"] in OPEN:
            questions[q["番号"]] = q
        else:
            accepted[q["番号"]] = q["答え"]
            closed.append(q["番号"])
    if review_questions:
        ordered = _ordered({**book, **{r["番号"]: r for r in [review, *reviewed]}}, questions)
    else:
        review_questions = {}
    time_settings = time_settings or {}
    if remind_after is None:
        remind_after = time_settings.get("REMIND_AFTER")
    if escalate_after is None:
        escalate_after = time_settings.get("ESCALATE_AFTER")
    issued, sent = _notice_state(previous_result, opened_at, sent_notices)
    if issue_unstamped and (timestamp := s10_questions._utc_time(now)) is not None:
        for row in ordered:
            for item in row["値"]["元の問い"]:
                issued.setdefault(item["番号"], timestamp)
    waiting, notices, history = _waiting(
        ordered,
        missing,
        now,
        issued,
        remind_after,
        escalate_after,
        sent,
        notify,
    )
    proof_rows.extend(reviewed)
    final = s10_gate.exit_gate(
        "人への質問",
        selected,
        ordered,
        upstream_evidence=proof_rows,
        min_ratio=min_ratio,
        max_open=max_open,
    )
    gate = final["値"]
    reasons = Counter(
        r["理由"]
        for r in [*selected, *ordered, *plans, *waiting, *reviewed]
        if r["状態"] != "確定" or _value(r).get("結果") == "食い違う"
    )
    if review["状態"] == "不明" and any(q["状態"] in OPEN for q in review_questions.values()):
        reasons[review["理由"]] += 1
    reasons.update({f"欄が不足・{key}": count for key, count in missing.items()})
    shortfalls = dict(gate["後で詰める"])
    if (shortfalls or missing or review_questions or any(row["状態"] == "不明" for row in plans)
            or any(row["値"].get("結果") == "食い違う" for row in reviewed)):
        shortfalls.update(reasons)
    gate.update(gates.outcome(dict(gate["上流がずれる原因"]), shortfalls))
    final.update(
        {
            "状態": {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[gate["門"]],
            "確かめ": "通った" if gate["門"] == gates.GO else "未",
            "理由": gate["門"],
            "頼った値": sorted({*final["頼った値"], review["番号"]}),
        }
    )
    count = gate["確定した件数"]
    gate.update(
        {
            "決まった": count["件数"],
            "全部": count["対象件数"],
            "割合": count["割合"],
            "審査の結果": review["番号"],
            "入力の版": input_version,
        }
    )
    visible = [_display(row) for row in ordered]
    if gate["管理の問い"] and (prior_stops := [r for r in proof_rows if _value(r).get("前段の停止")]):
        scope = "、".join(sorted({_value(r)["前段の停止"] for r in prior_stops}))
        gate["管理の問い"]["止める範囲"] = f"{scope} の原因に頼る範囲"
    repaired = any(route.get("結果") == "再検算で合う" and route["根拠の記録"] in prior_causes for route in routes)
    if management := gates.accept_management(
        gate, previous_gate, answers, records=proof_rows,
        remeasure=(lambda *_: gate) if repaired and gate["門"] != gates.STOP else None,
    ):
        gate["管理の問い"] = management
        visible.append(management)
        if management.get("答え"):
            accepted[management["番号"]] = management["答え"]

    routed = set(gate["原因の記録"]) - {route["根拠の記録"] for route in routes}
    for evidence in sorted((row for row in proof_rows if row["番号"] in routed), key=lambda r: r["番号"]):
        n = evidence["番号"]
        origins = _first_stages(evidence["頼った値"], book)
        if origins:
            first = origins[0]
            route = {"段": first["段"], "手": first.get("手"), "根拠の記録": n,
                     "頼った値": [r["番号"] for r in origins]}
            routes.append(route)
    inputs = defaultdict(list)
    for q in visible:
        form = q.get("入力の型")
        if form in FORMS and q["状態"] in OPEN:
            inputs[form].append(q["番号"])
    answer_ports = {
        form: {"問いの番号": sorted(set(numbers)), "件数": len(set(numbers))}
        for form, numbers in sorted(inputs.items())
    }
    stops = [r for r in proof_rows if _value(r).get("前段の停止")]
    steps = {"10-1": ordered, "10-2": plans, "10-3": waiting, "10-門": [*stops, *reviewed, review, final]}
    open_visible = sum(q["状態"] in OPEN for q in visible)
    open_items = len(questions) + bool(gate["管理の問い"] and gate["管理の問い"]["状態"] in OPEN)
    measurement = {
        "段": "S10",
        "門": gate["門"],
        "束ねる前の人への問い": open_items,
        "人への問い": open_visible,
        "答えの入口の種類": len(answer_ports),
        "答えの入口の型": list(answer_ports),
        "決まらない理由": dict(reasons),
        "前の段に足りない欄の件数": sum(
            count for name, count in missing.items() if not name.startswith("S10 ")
        ),
        "不足した欄の件数": sum(missing.values()),
        "不足した欄": dict(missing),
        "質問の条件": {
            "Q12": {
                "評価": 1,
                "呼び出し": sum(trial.get("送信回数", 1) for trial in review["AI の試行"]),
            }
        },
        "仮": gate["仮"],
        "答えの前後の問い": [initial_count if answers else len(ordered), open_visible],
        "答えの前後の問いの項目": [initial_items if answers else open_items, open_items],
        "答えで閉じた問いの件数": len(closed),
        "図の保留": len(holds),
        "上流がずれる原因": gate["上流がずれる原因"],
        "後で詰める": gate["後で詰める"],
    }
    unsettled = [r["番号"] for r in selected if r["状態"] != "確定"]
    provisional = gate["門"] != gates.GO or bool(unsettled or held or open_visible)
    cover = f"仮 {len(unsettled)} 件・確定していない" if provisional else "確定"
    return {
        "gate": gate,
        "入力の版": input_version,
        "records": [
            s0_intake.complete_record(row)[0]
            for rows in (*steps.values(), history_rows)
            for row in rows
        ],
        "questions": visible,
        "手ごとの記録": steps,
        "測定": measurement,
        "審査": review,
        "答えの入口": answer_ports,
        "値の記録": list(book.values()),
        "棚": list(shelves.values()),
        "値の記録の問題": problems,
        "数量への記録の番号": [r["番号"] for r in selected if r["番号"] not in held],
        "人の答え": accepted,
        "答えの記録": answer_records,
        "管理への引き渡し": management_history,
        "答えで閉じた問い": sorted(closed),
        "知らせ": notices,
        "知らせの履歴": history,
        "問いの発行時刻": {n: time.isoformat() for n, time in issued.items()},
        "図の保留": holds,
        "戻す手": routes,
        "除いた記録": sorted(removed),
        "追加の引き渡し": {stage: {key: list(dict.fromkeys(numbers)) for key, numbers in columns.items()}
                     for stage, columns in handoffs.items()},
        "帳票の付録": {
            **check_result.get("帳票の付録", {}),
            "人への質問": {
                "門の記録": final["番号"], "審査の記録": review["番号"],
                "確定の件数": gate["決まった"], "仮・不明・手拾いの記録": unsettled,
                "保留した図": sorted({figure for hold in holds for figure in hold["図"]}),
                "保留した記録": sorted(held), "表紙": cover, "確定帳票にできる": not provisional,
            },
        },
        "帳票の段別測定": [
            *check_result.get("帳票の段別測定", ()),
            *gates.internal_report([final]),
        ],
    }
