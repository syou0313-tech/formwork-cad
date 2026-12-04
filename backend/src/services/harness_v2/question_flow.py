"""読取役の呼出しから D16 の記録、確認・流し直しまでの入口。"""

from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict, deque
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from . import ai_roles, gates, s0_intake, s2_levels
from .question_payload import (
    Crop,
    Question,
    answer_schema,
    fits,
    is_unknown,
    make_image,
    normalize_list_answer,
    prompts,
    shape_problem,
)
from .question_receipt import RECEIVE, STEPS, Receipt, fallback

__all__ = ["Crop", "Question", "QuestionFlow", "QuestionLedger"]

AFTER = json.loads(Path(__file__).with_name("question_after.json").read_text(encoding="utf-8"))[
    "after"
]


class _ReservedAttempt(ai_roles._Attempt):
    def __init__(self, ledger, model, bound):
        super().__init__(ledger, model)
        self.bound = bound

    async def receive_progress(self, chunks, usage, final):
        if self.closed:
            return
        if trace := getattr(self, "trace", None):
            trace.update({"状態": "受信中", "原文": "".join(chunks), "途中の使用量": dict(usage)})
            if final:
                # 最終使用量と費用を同じ取引で確定する。全文の受理は message_stop の後。
                await self.settle(usage)
            else:
                self.ledger.persist(*self.ledger.wire.get())

    def receive_raw(self, raw, result=None):
        if trace := getattr(self, "trace", None):
            trace["原文"] = raw
            if result is not None:
                trace["確定した応答"] = result
                if self.closed:
                    self.ledger.persist(*self.ledger.wire.get())

    async def settle(self, usage):
        if not self.closed:
            await super().settle(usage)
            self.ledger.reserved -= self.bound
            if self.ledger.last_usage["米ドル"] is None:
                self.ledger.uncertain += self.bound
            self.ledger._wake_reservations()
            self.ledger.attempt_closed(self, "応答")

    async def release(self):
        if not self.closed:
            await super().release()
            self.ledger.reserved -= self.bound
            self.ledger._wake_reservations()
            self.ledger.attempt_closed(self, "送信不成立")

    async def unknown(self):
        if not self.closed:
            await super().unknown()
            self.ledger.reserved -= self.bound
            self.ledger.uncertain += self.bound
            self.ledger._wake_reservations()
            self.ledger.attempt_closed(self, "実額不明")


class QuestionLedger(ai_roles.AiLedger):
    """既存の再送、使用量・単価・集計を使い、質問ごとの検査と送信前の予約を加える。"""

    def __init__(self, cap_usd=ai_roles.COST_CAP_USD, max_failures=ai_roles.MAX_FAILURES):
        super().__init__(cap_usd, max_failures)
        if not self.cap.is_finite() or self.cap < 0:
            raise ValueError("費用の上限には有限の非負の値が必要です")
        self.reserved = Decimal(0)
        self.uncertain = Decimal(0)
        self.reservation_waiters = set()

    def can_send(self):
        return not self.stopped and self.spent + self.uncertain < self.cap

    def may_attempt(self):
        return self.can_send()

    async def reserve(self, model, bound):
        # 同じイベントループ内で予約と決済を更新する。応答待ちの間は他の問いが予約できる。
        while (bound.is_finite() and bound >= 0 and self.can_send()
               and self.spent + self.uncertain + bound <= self.cap):
            if self.spent + self.uncertain + self.reserved + bound <= self.cap:
                self.reserved += bound
                return _ReservedAttempt(self, model, bound)
            waiting = asyncio.get_running_loop().create_future()
            self.reservation_waiters.add(waiting)
            try:
                await waiting
            finally:
                self.reservation_waiters.discard(waiting)
        self.stopped = self.stopped or f"この要求の費用を予約すると上限 {self.cap} 米ドルに達する"
        raise ai_roles.CostLimitReached({"code": "E_AI_COST_LIMIT", "message": self.stopped})

    def _wake_reservations(self):
        for waiting in self.reservation_waiters:
            if not waiting.done():
                waiting.set_result(None)

    def attempt_closed(self, attempt, state):
        pass

    def summary(self):
        return {
            **super().summary(),
            "予約中の米ドル": str(self.reserved),
            "実額不明分の予約額": str(self.uncertain),
        }

    def skip(self, q, reason):
        self.calls.append(
            {
                "型": q.qid,
                "番号": q.number,
                "元の型": q.origin,
                "成功": False,
                "呼ばなかった": True,
                "理由": reason,
            }
        )

    async def _ask_once(self, service, qid, page, image, system, user, use_pro, tags, literal=None):
        q: Question = literal
        entry = {
            "型": qid,
            "頁": page,
            **{k: v for k, v in tags.items() if v is not None},
            "成功": False,
        }
        if not self.may_attempt():
            self.stopped = self.stopped or f"費用が上限 {self.cap} 米ドルに達した"
            self.skip(q, self.stopped)
            return None, False
        self.last_usage = None
        schema = answer_schema(q.base, q.checks.get("選択肢"))
        started = time.monotonic()
        try:
            raw = await service.analyze_with_prompt(
                image, system, user, use_pro=use_pro, response_schema=schema, mime_type="image/png"
            )
        except ai_roles.CostLimitReached:
            raw = {"success": False, "error_code": "E_AI_COST_LIMIT"}
        except (OSError, TimeoutError) as exc:
            raw = {"success": False, "error_code": type(exc).__name__}
        result = raw if isinstance(raw, dict) else {}
        entry.update(
            {
                "秒": round(time.monotonic() - started, 1),
                "使用量": None,
                "米ドル": None,
                **(self.last_usage or {}),
                "モデル": result.get("model_used") or (self.last_usage or {}).get("モデル"),
            }
        )
        if result.get("success"):
            answer = {
                k: v
                for k, v in result.items()
                if k not in {"success", "raw_response", "model_used", "model_fallback"}
            }
            normalized = normalize_list_answer(q.base, answer)
            if normalized != answer:
                entry["原文"] = result.get("raw_response") or json.dumps(answer, ensure_ascii=False)
                answer = normalized
            problem = shape_problem(q, answer, schema)
            if not problem:
                self.failures_in_row = 0
                self.calls.append({**entry, "成功": True, "答え": answer})
                return answer, False
            entry.update({"壊れた答え": answer, "理由": f"形の検査が通らない: {problem}"})
            retry = True
        else:
            code = result.get("error_code") or "E_AI_PARSE"
            entry["理由"] = str(code)
            retry = code in ai_roles.SHAPE_ERRORS
            if code == "E_AI_COST_LIMIT":
                entry["呼ばなかった"] = True
                self.stopped = self.stopped or f"費用が上限 {self.cap} 米ドルに達した"
        self.failures_in_row += 1
        if self.failures_in_row >= self.max_failures and not self.stopped:
            self.stopped = f"続けて {self.failures_in_row} 回失敗した"
        self.calls.append(entry)
        return None, retry and self.stopped is None


@dataclass
class Outcome:
    record: dict
    ai_question: dict
    human_questions: list[dict]
    candidates: list[dict]
    onward: list[str]
    findings: list[dict]
    reread_record: dict | None = None
    reread_question: dict | None = None
    shelves: list[dict] = field(default_factory=list)
    review_from: str | None = None
    base: str | None = None


def _review_start(findings):
    stages = {f"S{number}": number for number in range(12)}
    origins = [row["検算"].get("原因の段") for row in findings
               if row["確かめ"] == "通った" and row["検算"]]
    return min((stage for stage in origins if stage in stages), key=stages.get, default=None)


def _shelves(q, result, answer):
    if "8-2" not in result.onward:
        return []
    source = q.checks.get("line_evidence") or {"線種": q.checks.get("line_kind"), "答え": answer}
    record = s0_intake.shelf_record(
        f"{q.number}-shelf",
        q.target,
        source,
        f"{q.stage or 'S2'} {q.step or '2-11'}",
        "8-2",
        "数量への行き先を確かめる",
        "破線または隠れた部材の二本線を記録する",
        q.drawing,
        _position(q),
        [q.number],
        mm_per_pt=q.mm_per_pt,
    )
    record["段"] = q.stage or "S2"
    return [record]


def _same_value(first, second):
    return {k: v for k, v in first.items() if k != "根拠"} == {
        k: v for k, v in second.items() if k != "根拠"
    }


def _position(q):
    crops = q.reread_crops if q.qid == "Q11" else q.crops
    return next((crop.box_pt for crop in crops if crop.box_pt), None)


def _human(q, number, reason, options, *, input_type=None):
    stage, step, input_kind, _ = STEPS[q.qid]
    if q.base == "Q12":
        item = gates.review_question(number, q.stage or stage, q.step or step, q.target, reason)
        if options:
            item["指摘"] = options[0]
        return item
    result = s0_intake.question(
        number,
        ai_roles.spec(q.qid)["name"],
        q.target,
        AFTER[q.qid]["通らない時"],
        reason,
        options,
        stops=q.target,
    )
    result.update(
        {
            "段": q.stage or stage,
            "手": q.step or step,
            "打ち込む型": input_type or input_kind,
            "見せる図": {
                "図番": q.drawing,
                "頁": q.crops[0].page if q.crops else None,
                "bbox_pt": _position(q),
            },
        }
    )
    return result


def _record(q, result, answer, human, *, previous=None):
    stage, step, _, rules = STEPS[q.qid]
    record = s0_intake.make_record(
        q.number,
        q.target,
        result.value,
        result.state,
        f"AI:{q.qid}",
        ["D16", "D54", *rules],
        result.problem
        or ("独立の検査を通した候補" if result.state == "仮" else "独立の検査を通した答え"),
        page=q.drawing,
        bbox_pt=_position(q),
        mm_per_pt=q.mm_per_pt,
        check=result.comparison,
        depends=q.depends,
        question=human[0]["番号"] if human else f"{q.number}-ai",
    )
    record.update({"段": q.stage or stage, "手": q.step or step, "AI の答え": answer})
    if previous is not None:
        record["差し替え"] = {"前の値": previous, "時刻": datetime.now(timezone.utc).isoformat()}
    return record


def _direct_dependents(changed: str, book):
    """変更した記録より後ろを依存順に返す。循環は値を変える前に検出する。"""
    children = defaultdict(list)
    for number, record in book.items():
        for parent in dict.fromkeys(record.get("頼った値", ())):
            children[parent].append(number)
    found, pending = set(), [changed]
    while pending:
        for child in children[pending.pop()]:
            if child not in found:
                found.add(child)
                pending.append(child)
    indegree = {key: len(set(book[key].get("頼った値", ())) & found) for key in found}
    ready = deque(key for key in book if key in found and indegree[key] == 0)
    ordered = []
    while ready:
        parent = ready.popleft()
        ordered.append(parent)
        for child in children[parent]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if len(ordered) != len(found):
        raise ValueError("頼った値が循環するため流し直せません")
    return ordered


class QuestionFlow:
    def __init__(
        self,
        service,
        ledger: QuestionLedger,
        render: Callable | None,
        sizes,
        *,
        use_pro=True,
        tolerance_mm=s0_intake.ACTUAL_TOLERANCE_MM,
    ):
        self.service, self.ledger, self.render, self.sizes = service, ledger, render, sizes
        self.use_pro, self.tolerance = use_pro, tolerance_mm

    async def _send(self, q):
        start = len(self.ledger.calls)
        answer, stopped = None, None
        try:
            if not self.ledger.may_attempt():
                self.ledger.stopped = self.ledger.stopped or "費用の上限に達した"
                raise ValueError(self.ledger.stopped)
            if q.qid == "Q11":
                if q.base in {"Q12", "Q16"} and not q.reread_shown:
                    raise ValueError("読み直しで見せる別の文字資料がない")
                if (
                    q.base not in {"Q2", "Q4", "Q12", "Q16"} or any(c.box_pt for c in q.crops)
                ) and (q.base not in {"Q12", "Q16"} and q.crops == q.reread_crops):
                    raise ValueError("読み直しで切り出しを変えていない")
            system, user = prompts(q)
            image = make_image(q, self.render, self.sizes)
        except (KeyError, OSError, ValueError, ZeroDivisionError) as exc:
            stopped = (
                str(exc)
                if isinstance(exc, ValueError)
                else f"見せる資料がそろわない（{type(exc).__name__}）"
            )
            self.ledger.skip(q, stopped)
        else:
            page = q.crops[0].page if q.crops else None
            answer = await self.ledger.ask(
                self.service,
                q.qid,
                page,
                image,
                system,
                user,
                self.use_pro,
                number=q.number,
                origin=q.origin,
                literal=q,
            )
        attempts = [row for row in self.ledger.calls[start:] if row.get("番号") == q.number]
        return answer, {
            "番号": f"{q.number}-ai",
            "型": q.qid,
            "状態": "閉じた",
            "答え": answer,
            "試行": attempts,
            "理由": stopped or (attempts[-1].get("理由") if attempts else None),
        }

    def _check(self, q, answer, why):
        if answer is None:
            return Receipt(
                state="不明", ask=True, problem=why or "答えが得られない", comparison="未"
            )
        if is_unknown(q.base, answer):
            return Receipt(state="不明", ask=True, problem="読めないという答え", comparison="未")
        return RECEIVE[q.base](q, answer, self.tolerance)

    async def ask(
        self,
        q: Question,
        *,
        book: MutableMapping | None = None,
        recalculate: Callable | None = None,
    ):
        if (book is None) != (recalculate is None):
            raise ValueError("流し直しには値の台帳と計算の入口が必要です")
        if q.base == "Q16" and q.checks.get("confirmed_floor"):
            value = q.checks["confirmed_floor"]
            self.ledger.skip(q, "この階は確認済み")
            fixed = Receipt(value)
            record = _record(q, fixed, None, [])
            record.update({"出どころ": "人", "理由": "確認済みの階を保持した", "問いの番号": None})
            return Outcome(
                record,
                {"番号": f"{q.number}-ai", "型": q.qid, "状態": "呼ばなかった"},
                [],
                [],
                [],
                [],
            )
        answer, ai_question = await self._send(q)
        initial_answer = answer
        result = self._check(q, answer, ai_question["理由"])
        reread_record = reread_question = None
        used = q
        if q.qid == "Q11" and not self._reread_agrees(q, answer, result):
            result = Receipt(
                state="不明",
                ask=True,
                problem="読み直しの答えが元の値と一致しないか、確かめが通らない",
                comparison="通らない",
            )
        elif q.qid != "Q11" and result.comparison == "通らない":
            used = q.for_reread(answer)
            again, reread_question = await self._send(used)
            checked = self._check(used, again, reread_question["理由"])
            if self._reread_agrees(used, again, checked):
                answer, result = again, checked
            else:
                result.problem += "。読み直しで一致と独立の確かめがそろわない"
                result.options = [value for value in (initial_answer, again) if value is not None]
            reread_record = _record(
                replace(used, depends=(*q.depends, f"{q.number}-before-reread")),
                checked,
                again,
                [],
                previous=initial_answer,
            )
            first_receipt = self._check(q, initial_answer, ai_question["理由"])
            reread_record["読み直す前の記録"] = _record(
                replace(q, number=f"{q.number}-before-reread"), first_receipt, initial_answer, []
            )
        if result.problem and q.qid != "Q11":
            result = fallback(q, result, initial_answer, self.tolerance)
        human = []
        if result.ask:
            options = list(result.options)
            if result.value is not None and result.value not in options:
                options.insert(0, result.value)
            reason = result.problem or "候補を原図と照らして確かめる"
            item = _human(q, f"{q.number}-human", reason, options)
            if q.base == "Q7":
                item.update({"判断役の回答": answer, "見せた候補": q.shown.get("候補"),
                             "候補の線": q.checks.get("線の対", ())})
            human.append(item)
        for i, finding in enumerate(result.findings, 1):
            if finding["確かめ"] == "未":
                human.append(
                    _human(
                        q,
                        f"{q.number}-human-{i}",
                        "指摘をプログラムで照合できない",
                        [finding["指摘"]],
                        input_type="I6",
                    )
                )
        previous = q.previous if q.qid == "Q11" and not result.problem else None
        record = _record(q, result, answer, human, previous=previous)
        if used != q and not result.problem:
            record.update({"出どころ": "AI:Q11", "差し替え": reread_record["差し替え"]})
        if answer is None:
            record["出どころ"] = (
                "線" if result.state == "仮" and q.base in {"Q5", "Q7", "Q9"} else "不明"
            )
        routes = list(result.onward)
        if result.state == "確定" or (result.state == "仮" and q.base not in {"Q4", "Q14", "Q16"}):
            routes.append(AFTER[q.qid]["続き"])
        outcome = Outcome(
            record,
            ai_question,
            human,
            result.candidates,
            routes,
            result.findings,
            reread_record,
            reread_question,
            _shelves(q, result, initial_answer),
            _review_start(result.findings),
            q.base,
        )
        if book is not None and q.base != "Q12":
            if q.number in book and result.state == "確定":
                record["差し替え"] = {
                    "前の値": book[q.number]["値"],
                    "時刻": datetime.now(timezone.utc).isoformat(),
                }
                self._save_and_recalculate(record, book, recalculate)
            elif q.number not in book:
                book[q.number] = record
        return outcome

    @staticmethod
    def _reread_agrees(q, answer, result):
        return bool(
            answer and q.previous and not result.problem and _same_value(q.previous, answer)
        )

    @staticmethod
    def _save_and_recalculate(record, book, recalculate):
        number = record["番号"]
        ordered = _direct_dependents(number, book)
        changed = {**book, number: record}
        for dependent in ordered:
            calculated = recalculate(dependent, changed)
            if calculated["番号"] != dependent:
                raise ValueError("流し直した記録の番号が別の値です")
            changed[dependent] = calculated
        book.update(changed)

    @staticmethod
    def _valid_human_value(qid, value):
        keys = {"Q2": "役目", "Q7": "答え", "Q8": "種類", "Q9": "端", "Q14": "種類", "Q15": "意味"}
        if qid == "Q16":
            return isinstance(value, str) and (
                value == "基礎"
                or (value.endswith("階") and s2_levels.floor_identifier(value) is not None)
            )
        if qid == "Q3":
            from .s2_grid import parse_name

            return bool(parse_name(value))
        if qid == "Q4":
            return value == "工区は 1 つ（全体）" or (
                isinstance(value, list) and fits({"境": value, "根拠": ""}, answer_schema(qid))
            )
        if qid == "Q5":
            return (
                isinstance(value, dict)
                and set(value) == {"幅", "せい"}
                and all(type(dimension) is int and dimension > 0 for dimension in value.values())
            )
        if qid in {"Q6", "Q13"}:
            key = "既定" if qid == "Q6" else "決まり"
            return fits({key: value}, answer_schema(qid)) and not (
                qid == "Q13" and any(row["種類"] == "不明" for row in value)
            )
        if qid == "Q10":
            return isinstance(value, dict) and type(value.get("せい")) is int and value["せい"] > 0
        if qid in keys:
            if qid in {"Q14", "Q15"}:
                if not isinstance(value, dict):
                    return False
                value = value.get(keys[qid])
            return value in ai_roles.spec(qid)["choices"] and value != "不明"
        return False

    def confirm(
        self, outcome: Outcome, value: Any, who: str, book: MutableMapping, recalculate: Callable
    ):
        """人の入力で候補を確定し、依存する値を上流から流し直す。"""
        open_questions = [q for q in outcome.human_questions if q["状態"] == "開いている"]
        if not who.strip() or value is None or value == "" or len(open_questions) != 1:
            raise ValueError("確認者・答え・対象が一つの人への問いが必要です")
        previous = outcome.record
        qid = outcome.base or outcome.ai_question["型"]
        if qid == "Q12":
            raise ValueError("指摘の確認は、原因になった記録の値を直す手で扱います")
        if qid == "Q7" and value not in open_questions[0]["候補"]:
            raise ValueError("示した線の対から選んでください")
        if not self._valid_human_value(qid, value):
            raise ValueError("確認した入力の値が問いの型に合いません")
        fixed = {
            **previous,
            "値": value,
            "状態": "確定",
            "出どころ": "人",
            "確かめ": "通った",
            "理由": f"{who} が原図と照らして確認した",
            "問いの番号": open_questions[0]["番号"],
            "差し替え": {"前の値": previous["値"], "時刻": datetime.now(timezone.utc).isoformat()},
        }
        self._save_and_recalculate(fixed, book, recalculate)
        open_questions[0].update({"状態": "閉じた", "答え": value, "確認者": who})
        for item in outcome.candidates:
            if (
                item["意味"] == value
                or (isinstance(value, list) and item["意味"] in value)
                or (
                    item["種類"] in {"建具", "線の意味"}
                    and isinstance(value, dict)
                    and item["意味"] in (value.get("種類"), value.get("意味"))
                )
            ):
                item.update({"状態": "確定", "確認者": who})
        return fixed
