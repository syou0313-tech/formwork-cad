"""元の段の計算を使い、依存する記録だけを引き継ぐ。"""


from collections import defaultdict

from . import s2_notes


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


def _publish_foundation(saved, changes):
    foundations = {n.removesuffix("-foundation"): r for n, r in changes.items()
                   if n.endswith("-foundation") and isinstance(r["値"], dict) and "下流へ" in r["値"]}
    if not foundations or "図の土台" not in saved:
        return saved
    foundation = saved["図の土台"]
    ready = {k: v for k, v in foundation.get("渡す図", {}).items() if k not in foundations}
    ready.update({k: r["値"]["下流へ"] for k, r in foundations.items() if r["値"]["下流へ"] is not None})
    details = {**foundation.get("図", {}), **{k: {name: v for name, v in r["値"].items() if name != "下流へ"}
                                                for k, r in foundations.items()}}
    return {**saved, "図の土台": {**foundation, "図": details, "渡す図": ready}}


def _merge_figure_records(old, new, touched):
    """段が専用の欄に載せる部材行も、対象図で増減した分を引き継ぐ。"""
    if isinstance(new, list) and isinstance(old, list) and all(
        isinstance(r, dict) and "番号" in r and "値" in r for r in (*old, *new)
    ):
        return [r for r in old if r["番号"] not in touched] + [r for r in new if r["番号"] in touched]
    if isinstance(new, dict) and isinstance(old, dict) and "値" not in new:
        return {**old, **{k: _merge_figure_records(old.get(k, [] if isinstance(v, list) else {}), v, touched)
                          for k, v in new.items()}}
    return old


def _without_records(value, removed):
    if isinstance(value, dict):
        return {key: _without_records(item, removed) for key, item in value.items()}
    if isinstance(value, list):
        return [_without_records(item, removed) for item in value
                if not (isinstance(item, dict) and "値" in item and item.get("番号") in removed)]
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
        updated = overlay(saved, overrides)
        history[stage] = s2_notes.publish_reapplied_notes(updated, overrides) if stage == "S2" else updated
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


def apply_question(before, plan, question, response, book, run, adapt, figures_for=None):
    """元の答えの受け口を通し、確かめた原因と依存先の記録を返す。"""
    value = plan["値"]
    roots = set(value["差し替える記録"])
    scope = roots | set(value["流し直す順"])
    figures = {n for root in roots for n in figures_for(book[root])} if figures_for else set()
    publish = bool(figures)
    foundation = any(root.endswith("-foundation") for root in roots)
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
    history, changes, questions, removed, handoffs = {}, {}, [], set(), {}
    overrides = {n: r for n, r in book.items() if r.get("差し替え") or n in roots}
    first = min(origins, key=lambda name: int(name[1:]))
    newly_ready = False
    for stage, saved in before.items():
        original = {row["番号"]: row for row in saved["records"]}
        to_check = scope & original.keys()
        submitted = origins.get(stage, {})
        active = overlay(saved, overrides) if overrides and (original.keys() & overrides.keys()) else saved
        if stage == "S2":
            active = _publish_foundation(active, overrides)
        if submitted or ((to_check or newly_ready) and int(stage[1:]) >= int(first[1:])):
            stage_answers = {**saved.get("人の答え", {}), **prior_responses[stage], **submitted}
            result = run(stage, history, active, stage_answers)
            if result is None:
                return None
            computed = {row["番号"]: row for row in [*result["records"], *result.get("差し替えた記録", ())]}
            if publish:
                dependencies = scope if foundation else dependent_ids(computed, scope)
                scoped_new = {n for n, row in computed.items()
                              if n not in original and (foundation or n in dependencies)
                              and figures_for(row) and figures_for(row) <= figures}
                missing = to_check - computed.keys()
                if any(n in roots or not figures_for(original[n]) or figures_for(original[n]) - figures for n in missing):
                    return None
                removed.update(missing)
                for number in missing:
                    overrides.pop(number, None)
                    changes.pop(number, None)
                scope.update(scoped_new)
                to_check -= missing
                if scoped_new:
                    handoffs[stage] = {
                        key: [r["番号"] for r in items if isinstance(r, dict) and r.get("番号") in scoped_new]
                        for key, items in result.items() if key != "records" and isinstance(items, list)
                    }
            updates = {n: row for n, row in computed.items() if n in scope}
            questions.extend(_answer_questions(result.get("questions", ()), scope, roots, updates, submitted))
            known = {row["番号"] for row in updates.values()}
            if to_check - known:
                return None
            changes.update(updates)
            overrides.update(updates)
            if publish:
                active = _merge_figure_records(active, result, updates.keys() | removed)
                if removed:
                    active = _without_records(active, removed)
            active = overlay(active, overrides)
            if stage == "S2":
                active = _publish_foundation(active, overrides)
                newly_ready = publish and any(
                    n in active.get("図の土台", {}).get("渡す図", {})
                    and n not in saved.get("図の土台", {}).get("渡す図", {}) for n in figures
                )
        history[stage] = active
    return {"records": list(changes.values()), "questions": questions, "除いた記録": sorted(removed),
            "追加の引き渡し": handoffs}
