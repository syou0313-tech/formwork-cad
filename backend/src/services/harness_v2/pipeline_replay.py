"""元の段の計算を使い、依存する記録だけを引き継ぐ。"""


from collections import defaultdict


def dependent_ids(records, changed):
    followers = defaultdict(set)
    for row in records.values():
        for ref in row["頼った値"]:
            followers[ref].add(row["番号"])
    reached = set(changed)
    pending = list(reached)
    while pending:
        fresh = followers[pending.pop()] - reached
        reached.update(fresh)
        pending.extend(fresh)
    return reached


def overlay(value, changes):
    if isinstance(value, dict):
        if "値" in value and "段" in value and value.get("番号") in changes:
            return changes[value["番号"]]
        return {key: overlay(item, changes) for key, item in value.items()}
    if isinstance(value, list):
        return [overlay(item, changes) for item in value]
    return value


def reread_dependents(before, changes, affected, run):
    """再読で採った入力を渡し、中間値が実際に計算できた場合だけ返す。"""
    remaining = set(affected)
    history, refreshed = {}, {}
    for stage, saved in before.items():
        stage_rows = {row["番号"]: row for row in saved["records"]}
        scoped = stage_rows.keys() & remaining
        overrides = {**changes, **refreshed}
        if scoped:
            same_stage = stage_rows.keys() & changes.keys()
            active = overlay(saved, {n: changes[n] for n in same_stage}) if same_stage else saved
            result = run(stage, history, active, active.get("人の答え", {}))
            if result is None:
                return None
            computed = {r["番号"]: r for r in result["records"] if r["番号"] in scoped or r["番号"] in same_stage}
            if any(n not in computed or computed[n]["値"] != changes[n]["値"]
                   or computed[n]["確かめ"] != "通った" for n in same_stage):
                return None
            current = {n: computed[n] for n in scoped if n in computed}
            if current.keys() != scoped:
                return None
            refreshed.update(current)
            overrides.update(current)
            remaining.difference_update(scoped)
        history[stage] = overlay(saved, overrides)
    return list(refreshed.values()) if not remaining else None


def _items(questions):
    for q in questions:
        children = q.get("項目") or q.get("問いの項目")
        if children:
            yield from _items(children)
        else:
            yield q


def _answer_questions(questions, scope, roots, changed, initial):
    found = []
    for item in _items(questions):
        number = item.get("番号")
        if item.get("状態") in ("閉じた", "確認済み・値は保留"):
            continue
        targets = set(item.get("差し替える記録") or item.get("対象の記録") or ())
        direct = {n for n, row in changed.items() if number in (
            row.get("問いの番号"), row.get("項目の問いの番号"),
        )}
        monitored = (targets | direct) & scope
        if number in initial and not monitored:
            monitored = roots
        if monitored:
            found.append({**item, "対象の記録": sorted(monitored)})
    return found


def apply_question(before, plan, question, response, book, run, adapt):
    """元の答えの受け口を通し、確かめた原因と依存先の記録を返す。"""
    value = plan["値"]
    roots = set(value["差し替える記録"])
    scope = roots | set(value["流し直す順"])
    origins = defaultdict(dict)
    for item in question.get("項目", [question]):
        stage = item["段"]
        if stage not in before:
            return None
        origins[stage][item["番号"]] = adapt(item, response)
    prior_responses = defaultdict(dict)
    for record in book.values():
        correction = record.get("差し替え") or {}
        for saved in correction.get("人への問い", ()):
            prior_responses[saved["段"]][saved["番号"]] = adapt(saved, correction["答え"])
    history, changes, questions = {}, {}, []
    overrides = {n: r for n, r in book.items() if r.get("差し替え") or n in roots}
    first = min(origins, key=lambda name: int(name[1:]))
    for stage, saved in before.items():
        original = {row["番号"]: row for row in saved["records"]}
        to_check = scope & original.keys()
        submitted = origins.get(stage, {})
        active = overlay(saved, overrides) if overrides and (original.keys() & overrides.keys()) else saved
        if submitted or (to_check and int(stage[1:]) >= int(first[1:])):
            stage_answers = {**saved.get("人の答え", {}), **prior_responses[stage], **submitted}
            result = run(stage, history, active, stage_answers)
            if result is None:
                return None
            updates = {row["番号"]: row for row in [*result["records"], *result.get("差し替えた記録", ())]
                       if row["番号"] in scope}
            questions.extend(_answer_questions(result.get("questions", ()), scope, roots, updates, submitted))
            known = {row["番号"] for row in updates.values()}
            if to_check - known:
                return None
            changes.update(updates)
            overrides.update(updates)
            active = overlay(active, overrides)
        history[stage] = active
    return {"records": list(changes.values()), "questions": questions}
