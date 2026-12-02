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
            if stage_rows.keys() & changes.keys():
                # 元の手の応答が無い場合、同じ段の依存計算に訂正値は渡せない。
                return None
            result = run(stage, history, saved, saved.get("人の答え", {}))
            if result is None:
                return None
            current = {r["番号"]: r for r in result["records"] if r["番号"] in scoped}
            if current.keys() != scoped:
                return None
            refreshed.update(current)
            overrides.update(current)
            remaining.difference_update(scoped)
        history[stage] = overlay(saved, overrides)
    return list(refreshed.values()) if not remaining else None
