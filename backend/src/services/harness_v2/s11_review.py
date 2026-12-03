"""S11 の審査へ渡す数字と、帳票から測る出口の門。"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from hashlib import sha256

from . import gates
from . import s0_intake as s0
from .s11_calculation import UNITS, quantity
from .s11_reports import AMOUNT_COLUMNS, amount_totals, category, hand_pick_proofs


def _by_category(quantities):
    groups = {}
    for row in quantities:
        groups.setdefault(category(row["値"]), []).append(row)
    return groups


def review_table(quantities):
    """区分は行番号で示す。片方だけ数量がある部材も、それぞれの件数と合計に残す。"""
    table = []
    for number, (kind, rows) in enumerate(_by_category(quantities).items(), 1):
        details = [
            {column: row["値"][unit] for unit, column in AMOUNT_COLUMNS.items()} for row in rows
        ]
        totals = amount_totals(details)
        table.append(
            {
                "行": number,
                "種類": kind,
                "面積対体積比": (totals["㎡"] / totals["m³"]
                           if totals["㎡"] is not None and totals["m³"] else None),
                "型枠面積_㎡": totals["㎡"],
                "コンクリート体積_m³": totals["m³"],
                "部材数": len(rows),
                "仮": sum(row["状態"] == "仮" for row in rows),
                "手拾い": sum(row["状態"] == "手拾い" for row in rows),
                "面積あり": sum(quantity(row["値"]["㎡"]) for row in rows),
                "体積あり": sum(quantity(row["値"]["m³"]) for row in rows),
            }
        )
    return table


def _compare_reports(reports):
    """二つの帳票の現在の明細と印字する合計を、面積・体積ごとに照らす。"""
    views = [(reports or {}).get(edition, {}) for edition in ("社内向け", "提出用")]
    totals = [view.get("合計") or {} for view in views]
    measured = [amount_totals(view["明細"]) if "明細" in view else {} for view in views]
    comparison = {}
    for unit, column in AMOUNT_COLUMNS.items():
        well_formed = all(
            "明細" in view
            and all(
                column in row and (row[column] is None or quantity(row[column]))
                for row in view["明細"]
            )
            for view in views
        )
        equal = (
            well_formed
            and all(unit in total for total in totals)
            and measured[0][unit] == measured[1][unit] == totals[0][unit] == totals[1][unit]
        )
        comparison[unit] = None if equal and measured[0][unit] is None else equal
    return comparison


def exit_gate(
    members,
    quantities,
    reports,
    *,
    records=(),
    questions=(),
    pending_proofs=None,
    min_ratio=gates.EXIT_MIN_RATIO,
    max_open=gates.EXIT_MAX_OPEN,
):
    """部材・数量行・帳票を独立に受け取り、D55・D71 の門を返す。"""
    sources = {row["番号"]: row for row in members}
    all_records = {**sources, **{row["番号"]: row for row in records}}
    checked_proofs = hand_pick_proofs(all_records.values())
    upstream, pending, held = Counter(), Counter(), Counter()
    matched, present = 0, set()
    waiting = {
        number: question for number, question in (pending_proofs or {}).items()
        if checked_proofs["不足"].get(number) == ["問いと答え"]
    }
    causes = [number for number in checked_proofs["不足"] if number not in waiting]
    broken_proofs = len(causes)
    for row in quantities:
        value = row["値"]
        number = value.get("部材の記録")
        source = sources.get(number)
        if source is None or number in present:
            upstream["元の部材がないか重複する数量"] += 1
            causes.append(row["番号"])
            continue
        present.add(number)
        amounts = [value.get(unit) for unit in UNITS]
        comparable = quantity(value.get("㎡")) and bool(value.get("計算の根拠"))
        if (
            number not in row["頼った値"]
            or any(unit not in value for unit in UNITS)
            or (row["状態"] == "確定" and (
                not comparable or not quantity(value.get("m³")) or source["状態"] != "確定"
            ))
            or any(amount is not None and not quantity(amount) for amount in amounts)
            or (row["状態"] == "不明" and any(amount is not None for amount in amounts))
        ):
            upstream["数量・状態・根拠の食い違い"] += 1
            causes.append(row["番号"])
        elif comparable:
            matched += 1
        else:
            held[row["理由"]] += 1

    missing = sources.keys() - present
    if missing:
        upstream["部材の数量行が無い"] = len(missing)
        causes.extend(sorted(missing))
    if broken_proofs:
        upstream["手拾いの証明の不足"] = broken_proofs
    if waiting:
        pending["手拾いの証明が回答待ち"] = len(waiting)

    comparison = (
        dict.fromkeys(UNITS) if reports is None and waiting and not broken_proofs else _compare_reports(reports)
    )
    failed_totals = sum(equal is False for equal in comparison.values())
    if failed_totals:
        upstream["帳票を組めない" if reports is None else "帳票の合計が一致しない"] = failed_totals
        causes.extend(row["番号"] for row in quantities)
    pending_totals = sum(equal is None for equal in comparison.values())
    if pending_totals:
        reason = "帳票の保留で合計を比較できない単位" if reports is None else "合計が未計算の単位"
        pending[reason] = pending_totals

    tracked = dict(all_records)
    for row in quantities:
        number = row["値"].get("部材の記録")
        if number and (number not in tracked or tracked[number]["状態"] == "確定"):
            tracked[number] = row
    provisional = sum(row["状態"] == "仮" for row in tracked.values())
    open_questions = len({q["番号"] for q in questions if q["状態"] in ("開いている", "直す待ち", "人の確認待ち")})
    n_manual = len(checked_proofs["一覧"]) + len(checked_proofs["不足"])
    measured = {
        "部材別の数量": (matched, len(sources)),
        "手拾いの証明": (len(checked_proofs["一覧"]), n_manual),
        "帳票の合計": (sum(equal is True for equal in comparison.values()), len(UNITS)),
    }
    if provisional + open_questions + n_manual > max_open:
        pending["仮・人に聞く・手拾いが上限を超える"] = provisional + open_questions + n_manual
    if sources and matched / len(sources) < min_ratio:
        pending.update(held)
    gate = {
        **gates.outcome(upstream, pending),
        "測定": measured,
        "帳票の単位別の一致": comparison,
        "仮": provisional,
        "人に聞く": open_questions,
        "手拾い": n_manual,
        "原因の記録": list(dict.fromkeys(causes)),
    }
    if waiting:
        gate["帳票の保留"] = {"管理の確認": "Q-S11-gate", "未回答の問い": waiting}
    gate["管理の問い"] = gates.management_question("Q-S11-gate", "S11", "計算と帳票", gate)
    return gate


def gate_record(gate, quantities, records):
    """帳票の社内向けと審査から同じ門の記録を番号で引けるようにする。"""
    state = {gates.GO: "確定", gates.PROVISIONAL: "仮", gates.STOP: "不明"}[gate["門"]]
    depends = [row["番号"] for row in quantities]
    depends.extend(row["番号"] for row in records if row["状態"] == "手拾い")
    depends.extend(gate["原因の記録"])
    question = gate["管理の問い"]
    record = s0.make_record(
        "S11-gate",
        "計算と帳票の出口の門",
        gate,
        state,
        "検算",
        ["D16", "D55", "D71"],
        gate["門"],
        page="建物",
        check="通った" if state == "確定" else "未",
        depends=list(dict.fromkeys(depends)),
        question=question["番号"] if question else None,
    )
    return {**record, "段": "S11", "手": "11-門"}


async def review_report(quantities, gate, ask, *, review_facts=(), reread_shown=None, answers=None,
                        alternate_facts=(), alternate_records=(), evidence_versions=None):
    """審査は一度組み立て、答えの形・再試行・検算は既存の問いの処理へ渡す。"""
    from .question_flow import Question

    review_facts = list(review_facts)
    shown = {"段の名前": "計算と帳票", "表": review_table(quantities), "門の数": gate["測定"]}
    fact_columns = ("行", "何", "数字", "計算値", "照合値", "許容差", "合わない相手", "原因の段")
    shown["検算"] = [
        {key: fact[key] for key in fact_columns if key in fact} for fact in review_facts
    ]
    question = Question(
        "Q12",
        "S11-review",
        "帳票全体の審査",
        "建物",
        shown=shown,
        checks={"review_facts": review_facts},
        reread_shown={"段の名前": "計算と帳票", **reread_shown} if reread_shown else None,
        depends=tuple(dict.fromkeys(["S11-gate", *(row["番号"] for row in quantities),
                     *(n for fact in review_facts for n in [fact.get("番号"), *fact.get("頼った値", ())] if n)])),
        stage="S11",
        step="11-2b",
    )
    result = await ask(question)
    if question.reread_shown and any(finding["確かめ"] == "未" for finding in result.findings):
        original = result.ai_question.get("答え")
        if original:
            alternate_refs = [n for fact in [*alternate_facts, *alternate_records]
                              for n in [fact.get("番号"), *fact.get("頼った値", ())] if n]
            reread = await ask(replace(question.for_reread(original),
                                       checks={"review_facts": alternate_facts},
                                       depends=tuple(dict.fromkeys([*question.depends, *alternate_refs]))))
            result.reread_question = reread.ai_question
            result.reread_record = reread.record
            result.record["読み直し"] = reread.record["番号"]
            result.record["読み直しの呼び出し"] = reread.record.get("今回の呼び出し", 0)
            result.record["頼った値"].append(reread.record["番号"])
            for index, finding in enumerate(result.findings, 1):
                if finding["確かめ"] != "未":
                    continue
                match = next((item for item in reread.findings if item["指摘"] == finding["指摘"]
                              and item["検算"] is not None and item["確かめ"] != "未"), None)
                if match is not None:
                    finding.update(match)
                    result.human_questions[:] = [q for q in result.human_questions
                                                  if q["番号"] != f"{question.number}-human-{index}"]
                else:
                    finding["読み直しの記録"] = reread.record["番号"]
                    finding["読み直しの根拠"] = list(dict.fromkeys(alternate_refs))
    result.record["依頼の番号"] = question.number
    result.record["AI の問い"] = {"番号": result.ai_question["番号"]}
    if result.reread_record and result.reread_question:
        result.reread_record["依頼の番号"] = result.reread_record["番号"]
        result.reread_record["AI の問い"] = {"番号": result.reread_question["番号"]}
    result.record["区分の対応"] = list(_by_category(quantities))
    result.record["決まり"] = list(dict.fromkeys([*result.record["決まり"], "D6", "D39", "D55"]))
    result.record["確認した不一致"] = [
        finding["検算"]
        for finding in result.findings
        if finding["確かめ"] == "通った" and finding["検算"] is not None
    ]
    by_initial_number = {
        f"{question.number}-human-{index}": item
        for index, item in enumerate(result.findings, 1)
        if item["確かめ"] == "未"
    }
    people = {}
    groups = {str(i): (kind, rows) for i, (kind, rows) in enumerate(_by_category(quantities).items(), 1)}
    evidence_versions = evidence_versions or {}
    for human in result.human_questions:
        if finding := by_initial_number.get(human["番号"]):
            point = finding["指摘"]
            category_name, rows = groups.get(point["行"], (None, []))
            members = sorted(row["値"]["部材の記録"] for row in rows)
            refs = sorted({n for row in rows for n in row["頼った値"]} | set(members)
                          | {n for fact in [*review_facts, *alternate_facts] if fact["行"] == point["行"]
                             for n in [fact.get("番号"), *fact.get("頼った値", ())] if n}
                          | set(finding.get("読み直しの根拠", ())))
            identity = repr((category_name, members, [(n, evidence_versions.get(n)) for n in refs],
                             point["数字"], point["合わない相手"]))
            human["番号"] = f"{question.number}-I6-{sha256(identity.encode()).hexdigest()[:16]}"
            human["指摘"] = point
            human["対象の区分"] = category_name
            human["対象の部材"] = members
            human["比較の根拠"] = refs
            facts = [fact for fact in review_facts if fact["行"] == point["行"]
                     and fact["何"] == point["合わない相手"]]
            if len(facts) == 1:
                human["比較の単位"] = facts[0].get("単位")
                human["独立資料の記録"] = [facts[0]["番号"]] if facts[0].get("番号") else []
            if "読み直しの記録" in finding:
                human["読み直しの記録"] = finding["読み直しの記録"]
            finding["問いの番号"] = human["番号"]
        human.update(
            {
                "入力の型": "I6",
                "候補": list(gates.I6_CHOICES),
                "受ける形": {"選んだ": list(gates.I6_CHOICES), "理由": "空は受けない",
                             "直すとき": {"元の問いの番号": "上流の問いの番号",
                                         "訂正した答え": "元の問いの入力の型"}},
                "頼った値": [result.record["番号"], *([human["読み直しの記録"]] if human.get("読み直しの記録") else [])],
            }
        )
        people[human["番号"]] = human
    result.human_questions[:] = people.values()
    apply_review_answers(result, answers or {})
    return result


def apply_review_answers(result, answers):
    """保存した審査の問いを番号で閉じる。審査役への問い合わせは発生しない。"""
    for human in result.human_questions:
        if isinstance(answer := answers.get(human["番号"]), dict):
            try:
                checked = gates.i6_answer(answer.get("選んだ"), answer.get("理由"), "人")
                human.update(
                    {
                        "答え": checked,
                        "状態": "閉じた" if checked["選んだ"] == "このままでよい" else "直す待ち",
                    }
                )
            except ValueError as error:
                human["受けなかった答え"] = str(error)
    update_review_state(result)
    return result


def update_review_state(result):
    waiting = [person for person in result.human_questions if person["状態"] != "閉じた"]
    if result.record["状態"] != "不明":
        result.record.update(
            {
                "状態": "仮" if waiting else "確定",
                "確かめ": "未" if waiting else "通った",
                "理由": "数で照合できない指摘の確認待ち"
                if waiting
                else "審査の指摘と検算・人の答えを記録した",
            }
        )
    if result.human_questions:
        result.record["問いの番号"] = (waiting or result.human_questions)[0]["番号"]
    return result
