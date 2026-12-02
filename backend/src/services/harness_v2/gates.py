"""読取のハーネス v2 の出口の門の結果（D55・D71）。どの段の門もここで 3 つの結果の 1 つにする。

| 結果 | いつ | 次の段 |
|---|---|---|
| 進める | 上流がずれる原因も、足りない数も無い | そのまま |
| 仮で進める | 決まらない物が仮・後回し・問いとして正しく残っていて、数が足りないだけ | 値は仮のまま渡す。原因と数を「後で詰める」に残す |
| 進めない | 上流がずれる（次の段に渡す値の形か、確定にした値そのものが誤っていて変わる。縮尺・座標・通り芯・階・頁の役目など） | 止めて、管理（翔さん）宛ての I6 の問いを出す |

門の数はプログラムが数える（AI に判断させない・D71）。原因の切り分けは記録（D16）から行う。
"""
from __future__ import annotations

from graphlib import TopologicalSorter
from typing import Any, Iterable

GO = "進める"
PROVISIONAL = "仮で進める"
STOP = "進めない"
RESULTS = (GO, PROVISIONAL, STOP)

EXIT_MIN_RATIO = 0.95          # D55: 決まった割合の下限（設計書の既定）
EXIT_MAX_OPEN = 20             # D55: 仮・人に聞く・手拾いの件数の上限（設計書に既定が無い・decided.md）
I6_CHOICES = ("直す", "このままでよい")


def _counts(causes: dict[str, int] | Iterable[tuple[str, int]]) -> list[tuple[str, int]]:
    items: list[tuple[str, int]] = list(causes.items()) if isinstance(causes, dict) else list(causes)
    return sorted(((str(k), int(v)) for k, v in items if v), key=lambda kv: -kv[1])


def outcome(upstream: dict[str, int] | Iterable[tuple[str, int]],
            shortfall: dict[str, int] | Iterable[tuple[str, int]]) -> dict[str, Any]:
    """上流がずれる原因（件数）と、数が足りないだけの原因（件数）から門の結果を決める（D71）。
    上流がずれる原因が 1 つでもあれば 進めない、無くて足りない数があれば 仮で進める、どちらも無ければ 進める。
    「進める」の欄は互換のための真偽（進めない でない時に真＝次の段のコードを書き進めてよい）"""
    up = _counts(upstream)
    short = _counts(shortfall)
    result = STOP if up else PROVISIONAL if short else GO
    return {"門": result, "進める": result != STOP, "上流がずれる原因": up, "後で詰める": short}


def later_line(gate: dict[str, Any]) -> str:
    """board-done の「後で詰める:」の行の中身（原因と数）。無ければ「なし」"""
    items = gate.get("後で詰める") or []
    return "・".join(f"{k} {v}" for k, v in items) if items else "なし"


def ask_reviewer(reviewer: Any, request: dict[str, Any]) -> dict[str, Any]:
    """審査役（Q12）を呼ぶ。例外・辞書でない答え・並びでない指摘は流しを止めず「失敗」の答えにし、不明の記録へつなぐ
    （after.json ①・D16）。どの段の審査もここを通す"""
    try:
        answer = reviewer(request)
    except Exception as exc:  # noqa: BLE001
        return {"ありえない": [], "失敗": f"審査役を呼べない（{type(exc).__name__}: {exc}）"}
    if not isinstance(answer, dict):
        return {"ありえない": [], "失敗": "審査役の答えが辞書でない", "受けた答え": answer}
    if not answer.get("失敗") and not isinstance(answer.get("ありえない", []), list):
        return {"ありえない": [], "失敗": "審査役の答えの「ありえない」が並びでない", "受けた答え": answer}
    return answer


def review_attempts(reviewer, request):
    """Q12 の形を検査し、呼出側が済ませていない場合だけ問い直す。"""
    from src.services.harness_v2.ai_roles import shape_problem

    attempts = []
    for trial in (1, 2):
        answer = ask_reviewer(reviewer, {**request, "試行": trial})
        attempts.append(answer)
        problem = answer.get("失敗") or shape_problem("Q12", answer)
        if not problem or getattr(reviewer, "checks_shape", False):
            break
    if problem:
        answer = {"ありえない": [], "失敗": problem}
    return answer, attempts


def i6_answer(chosen: Any, reason: Any, who: str) -> dict[str, Any]:
    """I6（指摘を確かめる・inputs.json）の答えの形を確かめる: 「直す」／「このままでよい」の 2 つと、空でない理由"""
    if chosen not in I6_CHOICES:
        raise ValueError(f"選べるのは {I6_CHOICES}: {chosen}")
    text = str(reason or "").strip()
    if not text:
        raise ValueError("理由の欄が空（I6 は理由を受けてから閉じる。直す時は、どこを直すか）")
    return {"選んだ": chosen, "理由": text, "答えた人": who}


def review_question(number, stage, step, target, reason):
    """審査ができない時に残す、答え待ちで後段を止めない I6。"""
    return {"番号": number, "段": stage, "手": step, "種類": "審査", "対象": target,
            "問い": "審査の資料と記録を確かめてください", "理由": reason,
            "候補": list(I6_CHOICES), "止める範囲": "", "状態": "開いている", "答え": None,
            "入力の型": "I6", "受ける形": {"選んだ": list(I6_CHOICES), "理由": "空でない理由"}}


def review_failure_question(source, stage, step, target, reason):
    q = review_question(f"{source}-human", stage, step, target, reason)
    q["前の問い"] = source
    return q


def take_review_answer(question, answers):
    submitted = answers.get(question["番号"])
    if not isinstance(submitted, dict):
        return
    try:
        answer = i6_answer(submitted.get("選んだ"), submitted.get("理由"), submitted.get("答えた人", "人"))
    except ValueError as error:
        question["受けなかった答え"] = str(error)
        return
    question.update({"答え": answer, "状態": "直す待ち" if answer["選んだ"] == "直す" else "閉じた"})


def count_pending_reviews(questions):
    return sum(q["状態"] in ("開いている", "直す待ち") for q in questions)


def management_question(number: str, stage: str, target: str, gate: dict[str, Any]) -> dict[str, Any] | None:
    """門で止まった段の、管理（翔さん）宛ての I6 の問い（inputs.json の I6「門で止まった段は翔さん（管理）宛て」）。
    進めない時だけ作る。答えの形は「直す（どこを）」／「このままでよい（理由）」で、理由の欄は空を受けない"""
    if gate.get("門") != STOP:
        return None
    causes = "・".join(f"{k} {v}" for k, v in gate.get("上流がずれる原因") or [])
    return {"番号": number, "段": stage, "種類": "門", "対象": target, "宛て": "管理",
            "問い": f"{target} の出口の門で止めました（{causes}）。直しますか",
            "理由": "上流がずれる原因がある（次の段に渡す値が変わる・D71）。原因の候補は門の記録の「上流がずれる原因」",
            "候補": list(I6_CHOICES), "止める範囲": f"{stage} の次の段", "状態": "開いている", "答え": None,
            "入力の型": "I6", "受ける形": {"選んだ": list(I6_CHOICES), "理由": "空は受けない（直す時は、どこを直すか）"}}


def accept_management(gate, previous_gate, answers, *, records=(), facts=(), remeasure=None):
    """再測定した門と以前の門を照合し、管理の回答の履歴を返す。"""
    current = gate.get("管理の問い")
    prior = (previous_gate or {}).get("管理の問い")
    source = current or prior
    if source is None:
        return None
    submitted = (answers or {}).get(source["番号"])
    if not isinstance(submitted, dict):
        return current
    question = dict(source)
    try:
        answer = i6_answer(submitted.get("選んだ"), submitted.get("理由"),
                           submitted.get("答えた人", "人"))
    except ValueError as error:
        if current:
            question["受けなかった答え"] = str(error)
            return question
        return None
    causes = (previous_gate or gate)["上流がずれる原因"]
    refs = {r["番号"]: r for r in records}
    identified = tuple((previous_gate or gate).get("原因の記録") or ())
    links = {f["行"] for f in facts if f.get("行")} | set(identified)
    if not links:
        stage = str(source.get("段", ""))
        links = {n for n in refs if n.endswith("-gate") and n < f"{stage}-gate"}
    affected = set(links)
    while links:
        for dependency in refs.get(links.pop(), {}).get("頼った値", ()):
            if dependency in refs and dependency not in affected:
                affected.add(dependency)
                links.add(dependency)
    order = sorted({refs[n]["段"] for n in affected if n in refs and refs[n].get("段")},
                   key=lambda name: int(name[1:]) if name[1:].isdigit() else 99)
    approved = answer["選んだ"] == "このままでよい"
    measurement = gate
    if identified and not approved and remeasure and order:
        measurement = remeasure(order[0], identified)
        if "保存済みの修正" in measurement:
            checked = measurement["保存済みの修正"]
            measurement = {**gate, "再測定した段": checked} if checked else {"門": STOP}
            if checked:
                answer["直した記録"] = [n for trace in checked.values() for n in trace["修正した記録"]]
    waiting = bool(current) or bool(identified and not approved and (
        remeasure is None or measurement.get("門") not in (GO, PROVISIONAL)
    ))
    question.update({"答え": answer, "状態": ("確認済み・値は保留" if approved else "直す待ち") if current else "閉じた",
                     "再測定の門": measurement["門"], "流し直す原因": causes,
                     "原因の記録": sorted(affected), "流し直す最初の段": order[0] if order and not approved else None})
    if measurement.get("再測定した段"):
        question["再測定した段"] = measurement["再測定した段"]
    if waiting and not approved:
        question["状態"] = "直す待ち"
    return question


def recalculate_dependents(records, changed, recalculate):
    """値を差し替えた後、依存する行だけを根拠から順に計算し直す。"""
    by_id = {row["番号"]: row for row in records}
    changed_by_id = {row["番号"]: row for row in changed}
    by_id.update(changed_by_id)
    graph = TopologicalSorter({
        n: [d for d in row.get("頼った値", ()) if d in by_id]
        for n, row in by_id.items()
    })
    affected = set(changed_by_id)
    for number in graph.static_order():
        row = by_id[number]
        if number not in changed_by_id and affected.intersection(row.get("頼った値", ())):
            by_id[number] = recalculate(row, by_id)
            affected.add(number)
    return list(by_id.values())


def internal_report(records):
    """社内帳票の入口へ、段別の測定・審査状態・根拠を渡す。"""
    return [{"段": row["段"], "門の記録": row["番号"], "測定": row["値"],
             "根拠": list(row["頼った値"])}
            for row in records if row["番号"] == f"{row['段']}-gate"]
