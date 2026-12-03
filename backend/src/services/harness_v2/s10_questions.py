"""S10 の問いの順序、答えでたどる記録と、返事を待つ時間。"""

from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
from hashlib import sha256
from json import dumps
from os import environ

from . import gates, s0_intake


OPEN_QUESTION_STATES = ("開いている", "直す待ち", "人の確認待ち")
INPUT_FORMS = ("I1", "I2", "I3", "I4", "I5", "I6", "I7")
DEFAULT_REMIND_HOURS = 24
DEFAULT_ESCALATE_HOURS = 48


def notice_settings():
    """設計で期間が確定するまでの既定。案件の実行設定から上書きできる。"""
    return {
        "REMIND_AFTER": timedelta(hours=int(environ.get("FORMWORK_HARNESS_REMIND_HOURS", DEFAULT_REMIND_HOURS))),
        "ESCALATE_AFTER": timedelta(hours=int(environ.get("FORMWORK_HARNESS_ESCALATE_HOURS", DEFAULT_ESCALATE_HOURS))),
    }


def _indexed(rows):
    by_number = {}
    for row in rows:
        number = row["番号"]
        if number in by_number and by_number[number] != row:
            raise ValueError(f"同じ番号に異なる記録がある: {number}")
        by_number[number] = row
    return by_number


def _stage_number(stage):
    if not isinstance(stage, str) or not stage.startswith("S") or not stage[1:].isdecimal():
        raise ValueError(f"元の段の番号を確認してください: {stage}")
    return int(stage[1:])


def _followers(rows):
    followers = defaultdict(set)
    for row in rows:
        for ref in row.get("頼った値", ()):
            followers[ref].add(row["番号"])
    return followers


def _descendants(followers, roots):
    seen = set(roots)
    pending = list(seen)
    while pending:
        for number in followers.get(pending.pop(), ()):
            if number not in seen:
                seen.add(number)
                pending.append(number)
    return seen.difference(roots)


def _record(number, step, target, value, state, reason, *, position, refs, question, rules):
    row = s0_intake.make_record(
        number, target, value, state, "集計", ("D16", *rules), reason,
        page=position["頁"], depends=sorted(set(refs)), question=question,
        check="通った" if state == "確定" else "未",
    )
    return {**row, "段": "S10", "手": step, "根拠の位置": deepcopy(position)}


def _form(question):
    form = question.get("入力の型") or question.get("打ち込む型")
    return form if form in INPUT_FORMS else None


def _group_key(question, rules, targets, stage):
    form = _form(question)
    if not (rules and question.get("理由") and targets and form) or question.get("答え") is not None:
        return ("問い", question["番号"])
    scope = question.get("まとめる範囲")
    if not scope:
        # 図の位置を指す問いなどは、同じ答えを使える範囲が指定されている時だけ束ねる。
        if form in ("I2", "I5", "I6", "I7"):
            return ("問い", question["番号"])
        pages = {str(row["根拠の位置"]["頁"]) for row in targets}
        if pages & {"None", "", "不明", "集計"}:
            return ("問い", question["番号"])
        scope = (question["対象"], sorted(pages), sorted(row["番号"] for row in targets))
    answer_shape = [question.get(k) for k in ("候補", "推奨", "受ける形", "打ち込む形", "単位", "宛て", "状態")]
    return ("束", stage, form, dumps(scope, sort_keys=True), rules, question["理由"],
            dumps(answer_shape, sort_keys=True))


def order_questions(records, questions):
    """10-1。開いた人への問いを束ね、元の段と依存先にある問いの数で並べる。

    「対象の記録」で更新先を指定できる。省略時は値の「問いの番号」から逆引きする。
    問いの「頼った値」は根拠にも使われるため、それだけでは更新先にしない。
    """
    rows = _indexed(records)
    followers = _followers(rows.values())
    linked = defaultdict(set)
    for row in rows.values():
        if row.get("問いの番号"):
            linked[row["問いの番号"]].add(row["番号"])

    groups = defaultdict(list)
    for number, question in sorted(_indexed(questions).items()):
        if question["状態"] not in OPEN_QUESTION_STATES:
            continue
        roots = set(question.get("対象の記録", linked.get(number, ())))
        targets = [rows[ref] for ref in sorted(roots) if ref in rows]
        stage = min((row["段"] for row in targets), key=_stage_number, default=question["段"])
        rules = tuple(sorted({rule for row in targets for rule in row["決まり"]}))
        key = _group_key(question, rules, targets, stage)
        groups[key].append((question, roots, stage))

    by_number = {}
    asking_about = defaultdict(set)
    citing = defaultdict(set)

    @lru_cache(maxsize=16)
    def downstream(roots):
        return _descendants(followers, roots)
    for members in groups.values():
        numbers = [q["番号"] for q, _, _ in members]
        number = numbers[0] if len(numbers) == 1 else (
            "Q-S10-group-" + sha256(dumps(numbers, ensure_ascii=False).encode()).hexdigest()[:20]
        )
        roots = set().union(*(targets for _, targets, _ in members))
        refs = set().union(*(set(q.get("頼った値", ())) for q, _, _ in members))
        by_number[number] = (members, roots, refs)
        for ref in roots:
            asking_about[ref].add(number)
        for ref in refs - roots:
            citing[ref].add(number)

    @lru_cache(maxsize=32)
    def prerequisites(targets, roots):
        known, pending = set(targets | roots), list(targets - roots)
        while pending:
            number = pending.pop()
            if number in rows:
                links = set(rows[number]["頼った値"]) - known
                known.update(links)
                pending.extend(links)
        return known.difference(targets)

    ordered = []
    for number, (members, roots, evidence) in by_number.items():
        first, _, stage = members[0]
        dependent = downstream(frozenset(roots))
        affected = roots | dependent
        candidates = set()
        for ref in dependent:
            candidates.update(asking_about.get(ref, ()))
        for ref in affected:
            candidates.update(citing.get(ref, ()))
        candidates.discard(number)
        closing = []
        for candidate in candidates:
            others, targets, refs = by_number[candidate]
            if not targets or not targets <= dependent:
                continue
            proofs = [q.get("答えで決まる根拠", {}) for q, _, _ in others]
            if not all(proof.get("頼った値") or q.get("答えで決まる") is True
                       for proof, (q, _, _) in zip(proofs, others)):
                continue
            required = {ref for proof in proofs for ref in proof.get("頼った値", ())}
            needed = (refs | required | prerequisites(frozenset(targets), frozenset(roots))) - roots
            external = needed - affected
            other_inputs = set()
            for ref in needed & dependent:
                other_inputs.update(asking_about.get(ref, ()))
            if (all(n in rows and rows[n]["状態"] == "確定" and rows[n]["確かめ"] == "通った"
                    and not rows[n].get("問いの番号") for n in external)
                and all(q.get("答えで決まる") is True or q.get("答えで決まる根拠") for n in other_inputs
                        for q, _, _ in by_number[n][0])):
                closing.append(candidate)

        position = next((rows[ref]["根拠の位置"] for ref in sorted(roots) if ref in rows),
                        s0_intake.evidence_location(first.get("頁") or "不明"))
        refs = roots | evidence
        value = {**first, "番号": number, "入力の型": _form(first), "原因の段": stage, "対象の記録": sorted(roots),
                 "元の問いの番号": [q["番号"] for q, _, _ in members],
                 "元の問い": [q for q, _, _ in members],
                 "後ろの問いの候補": sorted(candidates), "後ろの問いの件数": len(closing),
                 "答えで消える問い": sorted(closing)}
        state, reason = "仮", "答えを待つ問いを、元の段と、その答えに頼る後ろの問いの数で並べた"
        if value["入力の型"] is None:
            state, reason = "不明", "問いの入力の型が確認できない"
        ordered.append(_record(
            f"S10-question-{number}", "10-1", first["対象"], value, state, reason,
            position=position, refs=refs, question=number, rules=("D9", "D19", "D32", "D59", "D73"),
        ))
    return sorted(ordered, key=lambda row: (_stage_number(row["値"]["原因の段"]),
                                            -row["値"]["後ろの問いの件数"], row["問いの番号"]))


def answer_plan(records, questions, question_number, *, question_refs=()):
    """10-2。開いた問いの番号から変更元と、その値に頼る記録を順に返す。"""
    item = next((q for q in questions if question_number == q["問いの番号"] or question_number in q["値"]["元の問いの番号"]), None)
    if item is None:
        raise ValueError(f"開いた問いの番号を確認してください: {question_number}")
    rows = _indexed(records)
    roots = set(item["値"]["対象の記録"])
    refs = {item["番号"], *item["頼った値"]}
    dependent = _descendants(_followers(rows.values()), roots)
    affected = roots | dependent
    missing = roots.difference(rows)
    question_refs = set(question_refs)
    missing.update(ref for n in affected if n in rows for ref in rows[n].get("頼った値", ())
                   if ref not in rows and ref not in question_refs)
    problem = None
    order = None
    if not roots:
        problem = "問いがどの値を決めるか記録されていない"
    elif missing:
        problem = "問いが決める値か、その根拠の記録が足りない"
        refs.update(missing)
    elif any(rows[n].get("記録の衝突") or "頼った値" in rows[n].get("不足した欄", ()) for n in affected):
        problem = "流し直す記録の値か依存が決まっていない"
    else:
        def sort_key(ref):
            return _stage_number(rows[ref]["段"]), ref

        graph = {}
        for ref in sorted(affected, key=sort_key):
            graph[ref] = sorted(affected.intersection(rows[ref].get("頼った値", ())), key=sort_key)
        try:
            order = [ref for ref in TopologicalSorter(graph).static_order() if ref not in roots]
        except CycleError as error:
            problem = "流し直す記録の依存が一周する"
            refs.update(error.args[1])

    management = None
    if problem:
        management = s0_intake.question(
            f"Q-S10-plan-{item['問いの番号']}", "確認", item["対象"],
            "この答えを反映する箇所を確かめてください", problem, gates.I6_CHOICES, item["対象"],
        )
        management.update({
            "段": "S10", "手": "10-2", "宛て": "管理", "入力の型": "I6",
            "受ける形": {"選んだ": list(gates.I6_CHOICES), "理由": "空は受けない"},
            "頼った値": sorted(refs | affected),
        })
    value = {"答えた問いの番号": question_number, "元の問いの番号": list(item["値"]["元の問いの番号"]),
             "差し替える記録": sorted(roots), "足りない記録": sorted(missing), "流し直す順": order,
             "最初の段": item["値"]["原因の段"] if problem is None else None, "管理の問い": management}
    return _record(
        f"S10-plan-{item['問いの番号']}", "10-2", item["対象"], value, "不明" if problem else "確定",
        problem or "答えた値を作った段から、その値を使った記録だけを根拠から順に並べた",
        position=item["根拠の位置"], refs=refs | affected, question=question_number, rules=("D3", "D19", "D32"),
    )


def _utc_time(value):
    if isinstance(value, datetime) and value.utcoffset() is not None:
        return value.astimezone(timezone.utc)
    return None


def issued_notice_times(previous, opened_at=None):
    issued, renewed = {}, set()
    for number, value in previous.get("問いの発行時刻", {}).items():
        try:
            time = _utc_time(datetime.fromisoformat(value))
        except (TypeError, ValueError):
            continue
        if time is not None:
            issued[number] = time
    for number, value in (opened_at or {}).items():
        if (time := _utc_time(value)) is not None:
            if number in issued and time != issued[number]:
                renewed.add(number)
            issued[number] = time
    return issued, renewed


def waiting_status(item, *, opened_at, now, remind_after, escalate_after):
    """10-3。発行からの累積時間で判定する。時刻はタイムゾーン付き、設定は時間差。"""
    if (not isinstance(remind_after, timedelta) or not isinstance(escalate_after, timedelta)
            or not timedelta(0) < remind_after < escalate_after):
        raise ValueError("経過時間の設定は 0 < REMIND_AFTER < ESCALATE_AFTER にする")
    questions = item["値"]["元の問い"]
    started, checked = _utc_time(opened_at), _utc_time(now)
    elapsed = None
    if all(q["状態"] not in OPEN_QUESTION_STATES or q.get("答え") is not None for q in questions):
        result, reason = "対象外", "答えを受けたか閉じたため、返事を待つ時間は測らない"
    elif started is None or checked is None or checked < started:
        result, reason = "不明", "問いを出した時刻か現在の時刻を確認できない"
    else:
        elapsed = checked - started
        if elapsed >= escalate_after:
            result, reason = "管理に上げる", "発行から管理へ知らせる時間に達した"
        elif elapsed >= remind_after:
            result, reason = "積算者に知らせる", "発行から積算者に再度知らせる時間に達した"
        else:
            result, reason = "待つ", "発行から積算者に再度知らせる時間に達していない"

    return _record(
        f"S10-wait-{item['問いの番号']}", "10-3", item["対象"],
        {"判定": result, "経過時間_秒": elapsed.total_seconds() if elapsed is not None else None},
        "不明" if result == "不明" else "確定", reason, position=item["根拠の位置"],
        refs=[item["番号"], *item["頼った値"]], question=item["問いの番号"], rules=("D20",),
    )
