"""段の同期の受け口と、番号つきの非同期の質問票をつなぐ。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from concurrent.futures import Future
from contextvars import ContextVar
from dataclasses import asdict, replace
from threading import Event, Lock, Thread

from PIL import Image

from . import ai_roles, q7_view, q8_view, s1_page_roles, s2_grid
from .question_flow import Outcome, QuestionFlow, QuestionLedger, _human, _same_value
from .question_payload import LIST_ANSWERS, Crop, Question, answer_schema, is_unknown, wider
from .question_receipt import STEPS, Receipt
from .reading_diagnosis import NO_RECORDED_ANSWER

STAGE_NAMES = dict(
    zip(
        ("S0", "S1", "S2", "S3", "S4", "S5", "S6"),
        ("受付", "頁の役目", "土台", "リスト", "符号", "支え", "部材の形"),
    )
)
REVIEW_STEPS = dict(zip(STAGE_NAMES, ("0-門", "1-7", "2-門", "3-9", "4-門", "5-門", "6-門")))
NATIVE_TYPES = {
    "S0": {"Q5", "Q12"},
    "S1": {"Q2", "Q12", "Q16"},
    "S2": {"Q3", "Q4", "Q12", "Q13", "Q15"},
    "S3": {"Q5", "Q6", "Q12"},
    "S4": {"Q7", "Q12"},
    "S5": {"Q8", "Q12"},
    "S6": {"Q5", "Q9", "Q12", "Q13", "Q14"},
}


def _page(value):
    match = re.fullmatch(r"p?(\d+)", str(value))
    return int(match[1]) if match else None


def _box(points, padding=0):
    return (
        min(p[0] for p in points) - padding,
        min(p[1] for p in points) - padding,
        max(p[0] for p in points) + padding,
        max(p[1] for p in points) + padding,
    )


def _review_numbers(value):
    if type(value) in (int, float, bool):
        return value
    if isinstance(value, dict):
        return {
            k: shown for k, v in value.items() if (shown := _review_numbers(v)) is not None
        } or None
    if (
        isinstance(value, (list, tuple))
        and value
        and all(type(v) in (int, float, bool) for v in value)
    ):
        return value
    return None


def review_material(request, previous, stage):
    """審査には結果の表と検算を渡す。原文・座標・依存の全履歴は段に保持する。"""
    table = []
    for row in request.get("表") or ():
        if row.get("段") not in (None, stage):
            continue
        entry = {
            k: row[k]
            for k in ("行", "番号", "page", "状態", "役目", "役目の状態", "階", "種類")
            if k in row
        }
        for key, value in row.items():
            if key in {"根拠の位置", "頼った値", "根拠", "AI の答え"}:
                continue
            if (shown := _review_numbers(value)) is not None:
                entry[key] = shown
        if entry:
            table.append(entry)
    facts = [
        {k: row[k] for k in ("行", "数字", "何", "合わない相手", "理由", "計算値", "照合値", "許容差", "原因の段", "段", "確かめ済み") if k in row}
        for row in request.get("検算") or ()
    ]
    return {
        **request,
        "表": table,
        "検算": facts,
        "前段の結果": previous,
        "門の数": _review_numbers(request.get("門の数")) or {},
    }


def stage_question(stage, request):
    """既存の段が渡す資料だけを型へ写す。足りない切り出しは作らない。"""
    qid = request["型"]
    base = request.get("元の型") if qid == "Q11" else qid
    if base not in NATIVE_TYPES[stage]:
        raise ValueError(f"{stage} に {base} の受け口がありません")
    source = request.get("資料") or {}
    figure = request.get("見せる図") or {}
    page = _page(
        request.get("頁")
        or request.get("頁番号")
        or figure.get("頁")
        or figure.get("頁番号")
        or source.get("頁")
    )
    drawing = (
        request.get("図")
        or source.get("図")
        or source.get("番号")
        or (f"p{page}" if page is not None else "段の表")
    )
    box = (
        request.get("切り出し_pt")
        or request.get("切り出し_紙pt")
        or figure.get("bbox_pt")
        or figure.get("bbox_紙pt")
        or source.get("範囲_紙pt")
    )
    shown, literal, checks = {}, {}, {}
    marks = ()
    if base == "Q2":
        shown = {"図名": request.get("図名"), "表題欄の文字": request.get("照らす文字")}
        if isinstance(request.get("照らす文字"), dict):
            checks = {"literal_title": request["照らす文字"]}
        box = request.get("表題欄の範囲")
    elif base == "Q3":
        left, right = request.get("両隣", (None, None))
        shown = {"左": left, "右": right, "丸の文字": request.get("文字データ")}
    elif base == "Q4":
        shown = {"原文": request.get("文字"), "通り芯": request.get("選択肢", [])}
    elif base == "Q5" and stage == "S0":
        box = request["見せる物"]["切り出し_pt"]
        shown = {"頁": page}
        checks = {"書き写し": request["問い"]}
    elif base == "Q5" and stage == "S6":
        shown = {"符号": request["符号"], "列の見出し": request["列の見出し"]}
        checks = {"書き写し": request["問い"]}
    elif base == "Q5":
        text = request.get("文字データ") or ""
        shown = {
            "符号": "・".join(request["符号"]),
            "列の見出し": request["列の見出し"],
            "升目の文字": text,
        }
        if text.isdecimal():
            literal = {"見えた文字": text}
    elif base == "Q7":
        overlays = request.get("重ねる線", ())
        shown = {key: request.get(key) for key in q7_view.FIELDS}
        checks = {"線の対": overlays, "対象_紙pt": request.get("対象_紙pt"),
                  "選択肢": request.get("選択肢", []), "線を共有する候補": request.get("線を共有する候補", [])}
        marks = tuple(_box([p for line in row["線_紙pt"] for p in line], 1) for row in overlays)
    elif base == "Q8":
        shown = {key: request[key] for key in q8_view.SHOWN_FIELDS if key in request}
        if mark := request.get("対象_紙pt"):
            marks = (tuple(mark),)
        if wide := request.get("読み直しの範囲_紙pt"):
            checks["読み直しの範囲_紙pt"] = wide
    elif base == "Q9":
        shown = {
            "符号": request.get("符号", "無符号"),
            "向き": request.get("向き", "端"),
            "端面の比較": request["端の候補"],
            "寸法文字_mm": request.get("寸法文字_mm"),
        }
        checks = {"選択肢": [*(row["番号"] for row in request["端の候補"]), "不明"]}
        marks = tuple(_box(row["線_紙pt"], 1) for row in request["端の候補"])
    elif base == "Q14":
        shown = dict(source)
        literal = {key: source[key] for key in ("幅", "高さ", "記号の頭の字") if key in source}
    elif base == "Q12":
        shown = {
            "段の名前": STAGE_NAMES[stage],
            "表": request.get("表", []),
            "門の数": request.get("門の数", {}),
            "検算": request.get("検算", []),
            "前段の結果": request.get("前段の結果", {}),
        }
        checks = {"review_facts": shown["検算"]}
    elif base == "Q16":
        shown = {
            "図名": request.get("図名"),
            "前後の図と高さの根拠": request.get("前後の図と高さの根拠"),
        }
    else:
        shown = {
            k: source[k]
            for k in ("原文", "文字", "2本線", "種類", "凡例", "周辺の文字")
            if k in source
        }
        if base == "Q15" and box:
            lines = source.get("線の端点_紙pt")
            overlays = request.get("重ねる線") or (
                [{"色": "赤", "線_紙pt": lines}] if lines else []
            )
            checks = {"overlays": overlays, "符号の証拠": source.get("符号の証拠", {}),
                      "線の模様": source.get("模様_紙pt"), "食い違い": source.get("理由")}
            shown.update({"符号表との照合": {name: hit["有無"]
                                            for name, hit in source.get("符号の証拠", {}).items()}})
            marks = (_box((box[:2], box[2:]), 1),)
            box = _box((box[:2], box[2:]), 4)
    crops = ()
    if page is not None and base not in {"Q12", "Q16"}:
        if base == "Q2":
            crops = (Crop(page, None),) + ((Crop(page, tuple(box)),) if box else ())
        elif box or base == "Q4":
            crops = (Crop(page, tuple(box) if box else None, marks),)
    if qid == "Q11" and base == "Q13" and (reference := source.get("別の標準図")):
        reference_page = _page(reference.get("頁"))
        if reference_page is not None and reference.get("範囲_紙pt"):
            crops = (Crop(reference_page, tuple(reference["範囲_紙pt"])),)
            shown["別の標準図"] = reference
    if base == "Q14":
        wall = request.get("壁の切り出し") or {}
        wall_page = _page(wall.get("頁") or wall.get("頁番号"))
        wall_box = wall.get("bbox_紙pt") or wall.get("bbox_pt") or wall.get("範囲_紙pt")
        if wall_page is not None and wall_box:
            crops += (Crop(wall_page, tuple(wall_box)),)
    step = REVIEW_STEPS[stage] if base == "Q12" else STEPS[base][1]
    if base == "Q5" and stage == "S0":
        step = "0-3"
    if base == "Q5" and stage == "S6":
        step = "6-8a"
    if base == "Q13" and stage == "S6":
        step = "6-6"
    if base == "Q13" and source.get("標準図"):
        step = "2-11c"
    reread_shown = None
    if base == "Q16":
        independent = request.get("読み直しの文字資料")
        if independent and independent != shown:
            reread_shown = independent
    return Question(
        qid,
        request["番号"],
        request.get("対象") or ai_roles.spec(base)["name"],
        drawing,
        crops,
        crops if qid == "Q11" else (),
        shown,
        checks,
        reread_shown=reread_shown,
        literal=literal,
        depends=tuple(request.get("頼った値") or source.get("頼った値") or ()),
        origin=base if qid == "Q11" else None,
        stage=stage,
        step=step,
    )


class _ReviewReply(dict):
    def __init__(self, answer, findings, calls):
        super().__init__(answer, 送信回数=calls)
        self.findings = findings


class _NativeFlow(QuestionFlow):
    """段が持つ検算を段に任せる。共通の口では形と原文を確かめる。"""

    @staticmethod
    def _reread_agrees(q, answer, result):
        if q.qid == "Q11" and q.base not in {"Q12", "Q16"}:
            return bool(answer and q.previous and not result.problem)
        return QuestionFlow._reread_agrees(q, answer, result)

    def _check(self, q, answer, why):
        if answer is None or is_unknown(q.base, answer):
            return super()._check(q, answer, why)
        if q.base in {"Q7", "Q12", "Q16"}:
            return super()._check(q, answer, why)
        return Receipt(value=answer, state="仮", comparison="未")


class _CapturedTransport:
    def __init__(self, transport, ledger, source):
        self.send = transport
        self.ledger = ledger
        self.source = source
        self.attempts = {}

    async def call(self, question, attempt, image, system, user, **kwargs):
        reference = self.attempts.setdefault(question.number, [])
        size = None
        if image:
            from io import BytesIO

            with Image.open(BytesIO(image)) as part:
                size = part.size
        row = {
            "番号": question.number,
            "型": question.qid,
            "試行": attempt,
            "文字バイト": len(system.encode()) + len(user.encode()),
            "画像の画素": size,
            "資料の指紋": hashlib.sha256(image or b"").hexdigest(),
            "表示文の指紋": hashlib.sha256((system + "\0" + user).encode()).hexdigest(),
            "原文": None,
        }
        reference.append(row)
        ledger = self.ledger
        flags = {k: row[k] for k in ("番号", "型", "試行", "資料の指紋", "表示文の指紋")}
        key = hashlib.sha256(json.dumps([self.source, flags, kwargs], sort_keys=True).encode()).hexdigest()
        previous = ledger.saved_wires.get(key) if ledger and ledger.checkpoint else None
        received = next((send for send in reversed((previous or {}).get("提供元の試行", ()))
                         if "確定した応答" in send), None)
        # 旧い台帳には、予約できなかった問いも受信済みとして入っている。
        prior_result = (previous or {}).get("応答")
        cost_rejection = isinstance(prior_result, dict) and prior_result.get("error_code") == "E_AI_COST_LIMIT"
        if previous and (previous.get("状態") == "受信を保存" or received) and not cost_rejection:
            row.update(previous)
            result = row.get("応答") or received["確定した応答"]
            ledger.last_usage = row.get("決済") or (
                {key: received.get(key) for key in ("使用量", "米ドル", "モデル")} if received else None
            )
            row.update({"応答": result, "原文": result.get("raw_response") if isinstance(result, dict) else None})
        else:
            if ledger and ledger.checkpoint:
                row.update({"状態": "送信準備", "提供元の試行": list((previous or {}).get("提供元の試行", ())),
                            "原本の指紋": self.source, "指示文": _signature(question),
                            "問いの資料": asdict(question)})
                ledger.saved_wires[key] = row
                ledger.persist(key, row)
                token = ledger.wire.set((key, row))
            try:
                if isinstance(self.send, RecordedAnswers):
                    result, mismatch = self.send.lookup(question, attempt, image, system, user)
                    if mismatch:
                        row["再生不一致"] = mismatch
                else:
                    result = await self.send(question, attempt, image, system, user, **kwargs)
            finally:
                if ledger and ledger.checkpoint:
                    ledger.wire.reset(token)
            row["応答"] = result
            if isinstance(result, dict):
                row["原文"] = result.get("raw_response")
            if row["原文"] is None:
                row["原文"] = json.dumps(result, ensure_ascii=False)
                row["原文の種類"] = "受け口の応答を保存"
            if ledger and ledger.checkpoint:
                unsent = isinstance(result, dict) and result.get("error_code") == "E_AI_COST_LIMIT"
                row.update({"状態": "費用上限で未送信" if unsent else "受信を保存", "決済": ledger.last_usage})
                ledger.persist(key, row)
        if isinstance(result, dict) and result.get("success"):
            if question.base == "Q2":
                title = question.checks.get("literal_title")
                if (
                    title
                    and not is_unknown("Q2", result)
                    and not s1_page_roles.literal_match(result.get("図名の文字"), title)
                ):
                    return {"success": False, "error_code": "E_AI_PARSE"}
        return result


class _Wire:
    def __init__(self, capture, render, sizes):
        self.capture = capture
        self.render = render
        self.sizes = sizes
        self.current = None

    async def analyze_with_prompt(self, image, *args, **kwargs):
        q, attempt = self.current
        layers = q.checks.get("overlays")
        if layers:
            crop = (q.reread_crops if q.qid == "Q11" else q.crops)[0]
            # 既存の符号用の描画で、矩形の代わりに原線を色で示す。
            image = ai_roles.q7_image(
                self.render(crop.page), self.sizes[crop.page], crop.box_pt, layers
            )
        return await self.capture.call(q, attempt, image, *args, **kwargs)


class _TracingLedger(QuestionLedger):
    def __init__(self, *args, checkpoint=None, journal=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.checkpoint = checkpoint
        self.journal = journal
        self.saved_wires = {}
        self.wire = ContextVar("wire", default=None)

    @staticmethod
    def cost_limit_reason(reason):
        return reason == "E_AI_COST_LIMIT" or str(reason).startswith(
            ("この要求の費用を予約すると上限 ", "費用が上限 ")
        )

    def retry_unsent(self, receipt):
        return self.can_send() and any(
            row.get("呼ばなかった") and self.cost_limit_reason(row.get("理由"))
            for row in receipt.get("試行", ())
        )

    def may_attempt(self):
        # 保存済みの応答は費用上限の後も使える。新規送信は reserve でもう一度判定する。
        return self.can_send() or bool(self.saved_wires)

    def persist(self, key=None, wire=None):
        if self.checkpoint:
            state = {**self.summary(), "続けての失敗": self.failures_in_row}
            if self.journal:
                self.journal.write(state, key, wire)
            self.checkpoint(state)

    def restore(self, state):
        from decimal import Decimal

        self.spent = Decimal(state["実額の米ドル"])
        self.uncertain = Decimal(state["実額不明分の予約額"]) + Decimal(state["予約中の米ドル"])
        self.failures_in_row = state["続けての失敗"]
        self.stopped = state["止めた理由"]
        if self.cap > Decimal(state["上限の米ドル"]) and self.cost_limit_reason(self.stopped):
            # 新しい上限で予約をやり直す。連続失敗など別の停止理由は引き継ぐ。
            self.stopped = None
        self.saved_wires = state.get("途中の試行", {})
        interrupted = {}
        for key, wire in self.saved_wires.items():
            for send in wire["提供元の試行"]:
                if send["状態"] in {"送信前", "受信中"}:
                    send["状態"] = "実額不明"
                    send["米ドル"] = None
                    send["使用量"] = None
                    interrupted[key] = wire
        # 予約残を実額不明へ移す更新は一度だけ行い、途中で再中断しても二重計上しない。
        if interrupted:
            for key, wire in interrupted.items():
                self.persist(key, wire)
        else:
            self.persist()

    async def reserve(self, model, bound):
        attempt = await super().reserve(model, bound)
        current = self.wire.get()
        if current:
            key, wire = current
            sends = wire["提供元の試行"]
            send = {"番号": len(sends) + 1, "状態": "送信前", "予約額": str(bound), "原文": None}
            sends.append(send)
            attempt.trace = send
        try:
            self.persist(*(current or (None, None)))
        except BaseException:
            self.reserved -= bound
            self._wake_reservations()
            raise
        return attempt

    def attempt_closed(self, attempt, state):
        if trace := getattr(attempt, "trace", None):
            trace.update({"状態": state, **(self.last_usage or {})})
            self.persist(*self.wire.get())

    async def _ask_once(self, service, qid, page, image, system, user, use_pro, tags, literal=None):
        service.current = (literal, tags["試行"])
        result = await super()._ask_once(
            service, qid, page, image, system, user, use_pro, tags, literal
        )
        self.persist()
        return result

def _signature(q):
    spec = ai_roles.spec(q.base)
    role_file = {
        "読む役": "role_read.md",
        "判断する役": "role_judge.md",
        "審査役": "role_review.md",
    }[spec["role"]]
    names = [f"{q.base}.json", role_file, "common.md", "knowledge.md"]
    if q.base == "Q5" and q.checks.get("書き写し"):
        names.append("Q5-transcription.md")
    if q.base == "Q10" and q.step == "7-4":
        names.append("Q10-floor.md")
    if q.qid == "Q11":
        names.append("Q11.json")
    digest = hashlib.sha256()
    for name in names:
        digest.update((ai_roles.PROMPTS / name).read_bytes())
    if q.base == "Q12" and (instruction := q.shown.get("参考の見直しの指示")):
        digest.update(instruction.encode())
    if q.base in LIST_ANSWERS:
        # 旧形式を「不明」として処理した結果は、同じ指示文ファイルでも再利用しない。
        digest.update(json.dumps(answer_schema(q.base), sort_keys=True).encode())
    return {"型": q.qid, "元の型": q.origin, "ファイル": names, "版": digest.hexdigest()}


def _outcome(row):
    return Outcome(
        row["記録"],
        row["AI の問い"],
        row["人への問い"],
        row["候補"],
        row["行き先"],
        row["指摘"],
        row["読み直しの記録"],
        row["読み直しの問い"],
        row["棚"],
        row["戻る段"],
        row["元の型"],
    )


class PipelineAI:
    """1 段分の接続。役ごとの上限と問いごとの記録を持つ。"""

    def __init__(self, transport, render, sizes, *, receipts=(), ledger=None, prepare=None, source=None):
        self.render, self.sizes, self.ledger = render, sizes, ledger
        self.capture = _CapturedTransport(transport, ledger, source)
        self.prepare = prepare
        self.receipts = {r["記録"]["番号"]: r for r in receipts}
        self.pending = {}
        self.lock = Lock()
        self.loop = None
        self.limits = {role: int(os.environ.get(name, default)) for role, name, default in (
            ("読む役", "MAX_READERS", 4), ("判断する役", "MAX_JUDGES", 4), ("審査役", "MAX_REVIEWERS", 1)
        )}
        if any(limit < 1 for limit in self.limits.values()):
            raise ValueError("同時に送る数の上限は正の整数で指定してください")
        self.slots = {role: asyncio.Semaphore(limit) for role, limit in self.limits.items()}

    @staticmethod
    def spend_ledger(cap, *, checkpoint=None, journal=None):
        return _TracingLedger(cap, checkpoint=checkpoint, journal=journal)

    def __enter__(self):
        ready = Event()

        def worker():
            with asyncio.Runner() as runner:
                self.loop = runner.get_loop()
                ready.set()
                self.loop.run_forever()

        self.thread = Thread(target=worker)
        self.thread.start()
        ready.wait()
        return self

    def __exit__(self, *exc):
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join()
        self.loop = None

    def submit(self, question, *, native=False):
        signature = _signature(question)
        reference = json.loads(json.dumps(asdict(question), ensure_ascii=False, sort_keys=True))
        with self.lock:
            if question.number in self.pending:
                previous, version, pending = self.pending[question.number]
                if previous != reference or version != signature:
                    raise ValueError("同じ問い番号に異なる資料が指定されました")
                return pending
            row = self.receipts.get(question.number)
            if row and row.get("資料") == reference and row.get("指示文") == signature:
                future = Future()
                future.set_result(_outcome(row))
            else:
                future = asyncio.run_coroutine_threadsafe(
                    self._ask(question, reference, signature, native),
                    self.loop,
                )
            self.pending[question.number] = reference, signature, future
            return future

    async def _ask(self, question, reference, signature, native):
        ledger = self.ledger or _TracingLedger()
        flow_type = _NativeFlow if native else QuestionFlow
        flow = flow_type(
            _Wire(self.capture, self.render, self.sizes),
            ledger,
            self.render,
            self.sizes,
            use_pro=False,
        )
        async with self.slots[ai_roles.spec(question.base)["role"]]:
            outcome = await flow.ask(question)
        attempts = []
        for trace in (outcome.ai_question, outcome.reread_question):
            if not trace:
                continue
            for row in trace.get("試行", ()):
                sent = self.capture.attempts.get(row["番号"], [])
                wire = next((x for x in sent if x["試行"] == row.get("試行")), {})
                attempts.append({**wire, **row})
        self.receipts[question.number] = {
            "指示文": signature,
            "資料": reference,
            "試行": attempts,
            "記録": outcome.record,
            "AI の問い": outcome.ai_question,
            "人への問い": outcome.human_questions,
            "候補": outcome.candidates,
            "行き先": outcome.onward,
            "指摘": outcome.findings,
            "読み直しの記録": outcome.reread_record,
            "読み直しの問い": outcome.reread_question,
            "棚": outcome.shelves,
            "戻る段": outcome.review_from,
            "元の型": outcome.base,
            "採用した段の記録": [],
        }
        return outcome

    def for_stage(self, stage, *, previous_reviews=None):
        def ask(request):
            if request["型"] == "Q12":
                request = review_material(request, previous_reviews or {}, stage)
            q = stage_question(stage, self.prepare(request) if self.prepare else request)
            if q.qid == "Q11":
                initial = next(
                    (
                        self.receipts[key]
                        for key in (
                            f"{q.base}-{q.number[4:]}",
                            q.number[4:],
                        )
                        if key in self.receipts
                    ),
                    None,
                )
                if not initial:
                    return _failed_reply(q, "元の問いが見つからない")
                previous = initial["AI の問い"]["答え"]
                if previous is None or is_unknown(q.base, previous):
                    return _failed_reply(q, "不明の答えは人に回す")
                original = tuple(
                    Crop(
                        c["page"],
                        tuple(c["box_pt"]) if c["box_pt"] else None,
                        tuple(tuple(m) for m in c["marks"]),
                    )
                    for c in initial["資料"]["crops"]
                )
                changed = q.reread_crops
                if original == changed:
                    changed = tuple(wider(c) for c in original)
                q = replace(q, crops=original, reread_crops=changed, previous=previous)
            outcome = self.submit(q, native=True).result()
            answer = outcome.ai_question["答え"]
            if answer is None or (q.base == "Q16" and not outcome.record["値"]):
                reply = _failed_reply(q, outcome.record["理由"])
                if q.base in ("Q7", "Q8", "Q12"):
                    reply["送信回数"] = sum(
                        not row.get("呼ばなかった") for row in self.receipts[q.number]["試行"]
                    )
                return reply
            if q.base == "Q4" and isinstance(answer["境"], str):
                return (
                    {"境": [], "根拠": answer["根拠"]}
                    if answer["境"] == "書かれていない"
                    else {
                        "呼べない": True,
                        "根拠": answer["根拠"],
                    }
                )
            if q.base == "Q12":
                return _ReviewReply(
                    answer, outcome.findings,
                    sum(not row.get("呼ばなかった") for row in self.receipts[q.number]["試行"]),
                )
            return answer

        def prefetch(request):
            prepared = self.prepare(request) if self.prepare else request
            return self.submit(stage_question(stage, prepared), native=True)

        def verify(request, answer, verdict, reason=None):
            row = self.receipts.get(request["番号"])
            if row is None:
                return verdict
            previous = row["資料"].get("previous")
            disagrees = verdict == "通った" and request["型"] == "Q11" and (
                previous is None or not _same_value(previous, answer)
            )
            if request["型"] == "Q7" and row["記録"]["状態"] == "不明":
                verdict = "未"
                reason = row["記録"]["理由"]
            result = "通らない" if disagrees else verdict
            row["段の検算"] = {"結果": verdict, "採否": result, "答え": answer,
                            "読み直す前の答え": previous,
                            "理由": "元の答えと読み直しの決定欄が食い違う" if disagrees else reason}
            row["記録"]["確かめ"] = result
            if request["型"] == "Q11" and result != "通った":
                q = self.pending[request["番号"]][2].result()
                human = q.human_questions
                if not human:
                    source = stage_question(stage, request)
                    human.append(_human(
                        source, f"{source.number}-human", row["段の検算"]["理由"] or "読み直しの検算を人が確認する",
                        [candidate for candidate in (previous, answer) if candidate is not None],
                    ))
                row["記録"].update({"状態": "不明", "値": None, "問いの番号": human[0]["番号"]})
            return result

        def evidence(number):
            row = self.receipts.get(number, {})
            return [{key: attempt.get(key) for key in ("型", "番号", "答え", "理由")} for attempt in row.get("試行", ())]

        ask.checks_shape = ask.checks_floor_shape = True
        ask.prefetch, ask.evidence, ask.verify = prefetch, evidence, verify
        ask.parallel_readers = self.limits["読む役"]
        return ask

    def confirm(self, number, value, who, book, recalculate):
        row = next(
            (
                r
                for r in self.receipts.values()
                if any(q["番号"] == number and q["状態"] == "開いている" for q in r["人への問い"])
            ),
            None,
        )
        if row is None:
            raise KeyError(number)
        outcome = _outcome(row)
        flow = QuestionFlow(None, self.ledger or _TracingLedger(), self.render, self.sizes)
        row["記録"] = flow.confirm(outcome, value, who, book, recalculate)


def _failed_reply(q, reason):
    if q.base == "Q12":
        return {"ありえない": [], "失敗": reason}
    if q.base == "Q4":
        return {"呼べない": True, "根拠": reason}
    if q.base == "Q2":
        return {"役目": "不明", "図名の文字": "", "根拠": reason}
    return {"失敗": reason}


class MockAnswers:
    """図面から発生した問いを、外部通信なしの代役で流す。"""

    def __init__(self, mode="normal"):
        if mode not in ("normal", "malformed", "unknown"):
            raise ValueError("代役は normal、malformed、unknown のいずれかを指定してください")
        self.mode = mode

    async def __call__(self, q, attempt, image, system, user, **kwargs):
        if self.mode == "malformed" and attempt == 1:
            return {"success": True, "raw_response": "{}"}
        if self.mode == "unknown" and q.base in LIST_ANSWERS:
            return {"success": False, "error_code": "代役が答えられない"}
        text = q.shown
        reason = "検証用の代役"
        names = s2_grid.neighbour_candidates(text.get("左"), text.get("右"), None)
        choices = ai_roles.spec(q.base)["choices"]
        note = {
            "種類": "不明" if self.mode == "unknown" else "関係しない",
            "中身": {"対象": "", "値": "", "単位": None},
            "範囲": "",
            "原文": text.get("原文") or "",
            "読み方の候補": [],
        }
        responses = {
            "Q2": {"役目": "不明", "図名の文字": "", "根拠": reason},
            "Q3": {
                "名前": names[0] if len(names) == 1 and self.mode != "unknown" else "不明",
                "根拠": reason,
            },
            "Q4": {"境": "不明", "根拠": reason},
            "Q5": {"幅": None, "せい": None, "見えた文字": "", "根拠": reason},
            "Q6": {"既定": []},
            "Q7": {"梁である候補": [], "根拠": reason, "答え": "不明"},
            "Q8": {
                "種類": "不明",
                "近くの文字": "",
                "根拠": reason,
            },
            "Q9": {"端": "不明", "根拠": reason},
            "Q10": {"天端": None, "下端": None, "せい": None, "根拠": reason},
            "Q12": {"ありえない": []},
            "Q13": {"決まり": [note]},
            "Q14": {
                "種類": "不明",
                "床まで届く": None,
                "幅": text.get("幅", ""),
                "高さ": text.get("高さ", ""),
                "記号の頭の字": text.get("記号の頭の字", ""),
                "根拠": reason,
                "読み方の候補": [],
            },
            "Q15": {
                "意味": choices[0] if q.base == "Q15" and self.mode == "normal" else "不明",
                "2本線": bool(text.get("2本線")),
                "近くの符号": None,
                "根拠": reason,
            },
            "Q16": {"階": "不明", "言い回し": "", "根拠": reason},
        }
        answer = responses[q.base]
        return {"success": True, "raw_response": json.dumps(answer, ensure_ascii=False), **answer}


class RecordedAnswers:
    def __init__(self, receipts):
        self.answers = {}
        if not isinstance(receipts, (list, tuple)) or any("記録" not in row for row in receipts):
            raise ValueError("問い番号の記録を持つ ai_calls.json を指定してください")
        for row in receipts:
            for attempt in row["試行"]:
                if "応答" in attempt:
                    key = attempt["番号"], attempt["型"], attempt["試行"]
                    self.answers[key] = attempt

    async def __call__(self, question, attempt, image, system, user, **kwargs):
        return self.lookup(question, attempt, image, system, user)[0]

    def lookup(self, question, attempt, image, system, user):
        """再生の拒否理由は応答の外に残す。従来の停止条件と応答形式を変えない。"""
        saved = self.answers.get((question.number, question.qid, attempt))
        # 照合値が無い旧い記録は、一致も不一致も確認できない。外部への再送はせず停止する。
        if saved and any(not isinstance(saved.get(key), str) or not saved[key]
                         for key in ("資料の指紋", "表示文の指紋")):
            return {"success": False, "error_code": NO_RECORDED_ANSWER}, "記録不足"
        if saved and saved["資料の指紋"] == hashlib.sha256(image or b"").hexdigest():
            prompt = system + "\0" + user
            fingerprints = {hashlib.sha256(prompt.encode()).hexdigest()}
            if field := LIST_ANSWERS.get(question.base):
                legacy = (
                    prompt + f"\n判読できない場合は「{field}」を空の一覧にし、"
                    "「状態」を「不明」にします。"
                )
                fingerprints.add(hashlib.sha256(legacy.encode()).hexdigest())
            if saved["表示文の指紋"] in fingerprints:
                # 再生を拒否した試行も凍結される。今回の照合が通った場合だけ前回の理由を残す。
                response = saved["応答"]
                if (isinstance(response, dict) and response.get("success") is False
                        and response.get("error_code") == NO_RECORDED_ANSWER):
                    cause = saved.get("再生不一致")
                    if cause in ("画像", "指示文", "記録なし", "記録不足"):
                        return response, cause
                return response, None
            mismatch = "指示文"
        else:
            mismatch = "画像" if saved else "記録なし"
        return {"success": False, "error_code": NO_RECORDED_ANSWER}, mismatch
