"""通常の一段から、入力の流し直し・途中保存・並行送信を確かめる。"""

import asyncio
import hashlib
import json
import multiprocessing
import os
import runpy
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from src.services import anthropic_service
from src.services.harness_v2 import pipeline, s0_intake, s1_page_roles, s2_grid
from src.services.harness_v2.pipeline_ai import PipelineAI, stage_question
from src.services.harness_v2 import provider
from test_harness_v2_pre11_ports import (
    fake_http, intake_snapshot, port, request_text, run_pages_through_pipeline,
    send, stream_reply, wire_json,
)
from test_harness_v2_s0 import _pdf, _plan_page, _scan_page
from test_harness_v2_s1 import block, members
from test_harness_v2_s2 import plan


def unrelated_floor_pages():
    return {
        1: block(name="中層床伏図", number="A-10") + members(),
        2: block(name="下層床伏図", number="B-40") + members(),
    }


def floor_responder(payload):
    user = request_text(payload)
    if "階の候補を返してください" in user:
        by_phrase = {"中層": "3階", "下層": "B1階", "上層": "4階"}
        material = user.partition("見せる文字・線の情報\n")[2].lstrip()
        shown, _ = json.JSONDecoder().raw_decode(material)
        phrase = shown["図名"].removesuffix("床伏図")
        return stream_reply(wire_json({"言い回し": phrase, "階": by_phrase[phrase], "根拠": "図名の文字"}))
    return stream_reply('{"ありえない": []}')


def floor_question(saved, page):
    return next(q for q in saved["questions"] if q["種類"] == "階" and q["頁"] == page)


@pytest.mark.parametrize("measure_work", [
    pytest.param(True, id="dependency-work"),
    pytest.param(False, id="same-answer-no-send"),
])
def test_floor_answer_updates_only_its_normal_input_branch(
    tmp_path, monkeypatch, fake_http, send, measure_work,
):
    pages = unrelated_floor_pages()
    pages[2] = block(name="5階伏図", number="B-40") + members()
    inputs = run_pages_through_pipeline(tmp_path, monkeypatch, pages)

    async def respond(payload):
        return floor_responder(payload)

    fake_http.handler = respond
    pipeline.run_stage("S1", *inputs, transport=send)
    result_file = inputs[-1] / "S1.json"
    original = pipeline.read_json(result_file)
    selected = floor_question(original, 1)
    independent = next(row for row in original["records"] if row["番号"].endswith("-p2-floor"))
    counts = Counter()
    supporting_columns = s1_page_roles.supporting_columns

    def measure_supporting_columns(floor, top):
        counts[floor] += 1
        return supporting_columns(floor, top)

    monkeypatch.setattr(s1_page_roles, "supporting_columns", measure_supporting_columns)
    assert "3階" in selected["候補"] and independent["値"]["床の階"] == ["5階"]
    answer = {selected["番号"]: {"選んだ": "どれでもない（階を打ち込む）", "文字": "2階"}}
    pipeline.run_stage("S1", *inputs, transport=send, answers=answer)
    updated = pipeline.read_json(result_file)
    assert floor_question(updated, 1)["状態"] == "閉じた"
    assert next(row for row in updated["records"] if row["番号"] == independent["番号"]) == independent
    assert updated["pages"][0]["支える柱"][0].startswith("1階の柱")
    assert updated["pages"][1] == original["pages"][1]
    if measure_work:
        assert (counts["2階"], counts["5階"]) == (1, 0)
    else:
        before = len(fake_http.requests)
        pipeline.run_stage("S1", *inputs, transport=send, answers=answer)
        assert len(fake_http.requests) - before == 0
        repeated = pipeline.read_json(result_file)
        assert floor_question(repeated, 1)["状態"] == "閉じた"


def test_pipeline_accepts_scan_page_replacement_and_tracks_both_file_hashes(
    tmp_path, fake_http, send, monkeypatch,
):
    original = tmp_path / "original.pdf"
    replacement = tmp_path / "replacement.pdf"
    original.write_bytes(_pdf(lambda pdf, page, size: (_plan_page if page == 1 else _scan_page)(pdf, page, size), pages=2))
    replacement.write_bytes(_pdf(_plan_page))
    out = tmp_path / "out"
    out.mkdir()

    async def review(payload):
        return stream_reply('{"ありえない": []}')

    fake_http.handler = review
    pipeline.run_stage("S0", original, None, out, transport=send)
    before = pipeline.read_json(out / "S0.json")
    question = next(q for q in before["questions"] if q["種類"] == "画像だけの頁")
    assert question["状態"] == "開いている" and question["差し替える物"]["頁"] == 2
    reception = s0_intake.receive
    received_hashes = set()

    def track_reception(files, *args, **kwargs):
        result = reception(files, *args, **kwargs)
        received_hashes.update(file["sha256"] for file in result["files"])
        return result

    monkeypatch.setattr(s0_intake, "receive", track_reception)
    pipeline.run_stage(
        "S0", original, None, out, transport=send,
        answers={question["番号"]: {"差し替え": str(replacement)}},
    )
    after = pipeline.read_json(out / "S0.json")
    closed = next(q for q in after["questions"] if q["番号"] == question["番号"])
    assert closed["状態"] == "閉じた"
    assert after["gate"]["差し替え待ち"] == 0
    previous_hash = hashlib.sha256(original.read_bytes()).hexdigest()
    replacement_hash = hashlib.sha256(replacement.read_bytes()).hexdigest()
    assert {previous_hash, replacement_hash} <= received_hashes
    records = [r for r in after["records"] if r.get("問いの番号") == question["番号"]]
    assert any(previous_hash in wire_json(r) and replacement_hash in wire_json(r) for r in records)
    truth = s0_intake.load_truth(out / after["受付の写し"])
    assert next(p for p in truth["pages"] if p["page"] == 2)["unread"]["状態"] == "差し替えた"


def test_pipeline_reenters_intake_for_an_unreadable_file_replacement(tmp_path, fake_http, send):
    original = tmp_path / "broken.pdf"
    replacement = tmp_path / "replacement.pdf"
    original.write_bytes(b"%PDF-1.4 broken")
    replacement.write_bytes(_pdf(_plan_page))
    out = tmp_path / "out"
    out.mkdir()

    async def review(payload):
        return stream_reply('{"ありえない": []}')

    fake_http.handler = review
    pipeline.run_stage("S0", original, None, out, transport=send)
    saved = pipeline.read_json(out / "S0.json")
    question = next(q for q in saved["questions"] if q["種類"] == "壊れたファイル")
    assert question["状態"] == "開いている" and question["差し替える物"]["頁"] is None
    pipeline.run_stage(
        "S0", original, None, out, transport=send,
        answers={question["番号"]: {"差し替え": str(replacement)}},
    )
    saved = pipeline.read_json(out / "S0.json")
    closed = next(q for q in saved["questions"] if q["番号"] == question["番号"])
    assert closed["状態"] == "閉じた"
    truth = s0_intake.load_truth(out / saved["受付の写し"])
    assert truth["source_sha256"] == hashlib.sha256(replacement.read_bytes()).hexdigest()


def test_s10_file_answer_reenters_intake_and_carries_the_result_into_later_stages(tmp_path):
    original = tmp_path / "broken.pdf"
    replacement = tmp_path / "replacement.pdf"
    original.write_bytes(b"%PDF-1.4 broken")
    replacement.write_bytes(_pdf(_plan_page))
    out = tmp_path / "out"
    out.mkdir()
    pipeline.run_stage("S0", original, None, out)
    pipeline.run_stage("S10", original, None, out)
    before = pipeline.read_json(out / "S10.json")
    question = next(q for q in before["questions"] if q.get("入力の型") == "I5")
    number = question["番号"]

    pipeline.run_stage("S10", original, None, out, answers={number: {"差し替え": str(original)}})
    rejected = pipeline.read_json(out / "S10.json")
    assert any(q["番号"] == number for q in rejected["questions"])
    assert not (out / "S1.json").exists()

    called = []
    delegate = pipeline.MockAnswers("normal")

    async def supplied(question, *args, **kwargs):
        called.append(question.stage)
        return await delegate(question, *args, **kwargs)

    pipeline.run_stage("S10", original, None, out, transport=supplied, answers={number: {
        "差し替え": str(replacement), "答えた人": "検証者",
    }})
    assert "S1" in called
    assert pipeline.read_json(out / "S1.json")["答える相手"] == "指定の提供元"
    after = pipeline.read_json(out / "S10.json")
    intake = pipeline.read_json(out / "S0.json")
    assert number in after["答えで閉じた問い"]
    assert all(q["番号"] != number for q in after["questions"])
    assert after["答えの記録"][number]["答えた人"] == "検証者"
    assert pipeline.read_json(out / "S1.json")["上流の版"] == pipeline.stage_versions({"S0": intake})
    assert any(r["値"].get("差し替えの指紋") == hashlib.sha256(replacement.read_bytes()).hexdigest()
               for r in intake["records"] if isinstance(r["値"], dict))
    pipeline.run_stage("S10", original, None, out)
    reopened = pipeline.read_json(out / "S10.json")
    assert reopened["答えの記録"][number] == after["答えの記録"][number]


def test_s10_file_answer_can_mark_an_unreadable_file_as_hand_pick(tmp_path):
    original = tmp_path / "broken.pdf"
    original.write_bytes(b"%PDF-1.4 broken")
    out = tmp_path / "out"
    out.mkdir()
    pipeline.run_stage("S0", original, None, out)
    pipeline.run_stage("S10", original, None, out)
    result = pipeline.read_json(out / "S10.json")
    question = next(q for q in result["questions"] if q.get("入力の型") == "I5")

    pipeline.run_stage("S10", original, None, out, answers={question["番号"]: {
        "選んだ": "手拾いにする", "答えた人": "検証者",
    }})
    intake = pipeline.read_json(out / "S0.json")
    manual, = [r for r in intake["records"] if r["状態"] == "手拾い"]
    assert manual["手拾いの証明"]["手"] == question["手"]
    result = pipeline.read_json(out / "S10.json")
    assert question["番号"] in result["答えで閉じた問い"]
    assert result["答えの記録"][question["番号"]]["答えた人"] == "検証者"
    assert not (out / "S1.json").exists()


class InterruptedStage(BaseException):
    """受付の結果を公表する直前に実行が止まった場合を作る。"""


@pytest.fixture
def intake_command(tmp_path, monkeypatch, fake_http):
    step = runpy.run_path(str(
        Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/run_all.py"
    ))["_step"]
    pdf, intake, out = intake_snapshot(tmp_path, [1])
    service = provider.HarnessAnthropicService
    monkeypatch.setattr(
        provider, "HarnessAnthropicService",
        lambda: service(api_key="local-test", model_flash=pipeline.MODEL),
    )
    # 通しのコマンドが設定を変えるため、試験終了時に元へ戻す。
    from src.config import settings
    for name in ("ANTHROPIC_MODEL_FLASH", "ANTHROPIC_MAX_OUTPUT_TOKENS"):
        monkeypatch.setattr(settings, name, getattr(settings, name))
    args = SimpleNamespace(
        stage="S0", live=True, answers=None, replay=None, mock="normal",
        output_tokens=pipeline.OUTPUT_TOKENS, model=pipeline.MODEL, cap_usd=Decimal("20"),
        pdf=pdf, intake=intake, out=out,
    )
    return step, args


def test_budget_rejects_send_before_provider_http(intake_command, fake_http):
    step, args = intake_command
    args.cap_usd = Decimal("0.0000001")
    step(args)
    assert len(fake_http.requests) == 0
    budget = pipeline.read_json(args.out / "費用台帳.json")
    assert Decimal(budget["実額の米ドル"]) == Decimal(budget["予約中の米ドル"]) == 0


def interrupt_before_publish(monkeypatch, step, args):
    execute = pipeline._execute

    def interrupted(*args, **kwargs):
        execute(*args, **kwargs)
        raise InterruptedStage

    with monkeypatch.context() as scope:
        scope.setattr(pipeline, "_execute", interrupted)
        with pytest.raises(InterruptedStage):
            step(args)
    assert not (args.out / "S0.json").exists()


@pytest.mark.parametrize("check_attempt", [
    pytest.param(False, id="reservation-survives"),
    pytest.param(True, id="attempt-survives"),
])
def test_interrupted_stream_restores_the_reservation_and_attempt(
    intake_command, fake_http, monkeypatch, check_attempt,
):
    step, args = intake_command
    raw = '{"ありえない":['
    before_send = []
    budget_file = args.out / "費用台帳.json"

    async def partial(payload):
        before_send.append(Decimal(pipeline.read_json(budget_file)["予約中の米ドル"]))
        return stream_reply(raw, complete=False)

    fake_http.handler = partial
    interrupt_before_publish(monkeypatch, step, args)
    [reserved] = before_send
    assert reserved > 0 and len(fake_http.requests) == 1
    args.cap_usd = reserved * Decimal("1.5")
    step(args)
    assert len(fake_http.requests) == 1
    resumed = pipeline.read_json(budget_file)
    assert Decimal(resumed["実額不明分の予約額"]) == reserved
    assert Decimal(resumed["実額の米ドル"]) == Decimal(resumed["予約中の米ドル"]) == 0
    if check_attempt:
        saved = pipeline.read_json(args.out / "S0.json")
        number = f"Q12-S0-{saved['原本の指紋'][:12]}"
        attempts = [row for r in saved["質問の記録"] for row in r["試行"] if not row.get("呼ばなかった")]
        assert [(row["番号"], row["試行"], row["成功"], row["原文"]) for row in attempts] == [
            (number, 1, False, raw),
        ]


@pytest.mark.parametrize("final_usage", [False, True])
def test_kill_while_receiving_recovers_the_fragment_and_cost(
    intake_command, fake_http, final_usage,
):
    from src.services.harness_v2.attempt_journal import AttemptJournal

    step, args = intake_command
    fragment = '{"ありえない":['

    class KilledStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            events = [
                {"type": "message_start", "message": {"usage": {"input_tokens": 100}}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": fragment}},
            ]
            if final_usage:
                events.append({"type": "message_delta", "delta": {"stop_reason": "end_turn"},
                               "usage": {"output_tokens": 20}})
            for event in events:
                yield ("data: " + json.dumps(event) + "\n\n").encode()
            os._exit(77)  # finally や例外処理が動く前に提供元を受信していたプロセスが消える。

    async def respond(payload):
        return httpx.Response(200, stream=KilledStream())

    fake_http.handler = respond
    process = multiprocessing.get_context("fork").Process(target=step, args=(args,))
    process.start()
    try:
        process.join(timeout=10)
        assert process.exitcode == 77
    finally:
        if process.is_alive():
            process.kill()
            process.join()

    journal = AttemptJournal(args.out / "途中の試行.sqlite3")
    for _ in range(2):
        ledger = PipelineAI.spend_ledger(args.cap_usd, checkpoint=lambda state: None, journal=journal)
        ledger.restore(journal.load())
        wire, = ledger.saved_wires.values()
        attempt, = wire["提供元の試行"]
        assert attempt["原文"] == fragment
        assert attempt["途中の使用量"]["input_tokens"] == 100
        assert "確定した応答" not in attempt
        stored, = journal.load()["途中の試行"].values()
        assert stored["提供元の試行"] == [attempt]
        if final_usage:
            assert ledger.spent == Decimal(attempt["米ドル"]) > 0
            assert ledger.uncertain == 0
            assert attempt["使用量"]["output_tokens"] == 20
        else:
            assert attempt["米ドル"] is None
            assert ledger.uncertain == Decimal(attempt["予約額"]) > 0
            assert ledger.spent == 0


@pytest.mark.parametrize("published", [False, True])
def test_resuming_after_a_larger_budget_sends_the_previously_unsent_question(
    intake_command, fake_http, monkeypatch, published,
):
    step, args = intake_command
    args.cap_usd = Decimal("0.0000001")
    if published:
        step(args)
    else:
        interrupt_before_publish(monkeypatch, step, args)
    assert not fake_http.requests

    args.cap_usd = Decimal("20")
    fake_http.replies.append(stream_reply('{"ありえない": []}'))
    step(args)
    assert len(fake_http.requests) == 1
    receipt, = pipeline.read_json(args.out / "S0.json")["質問の記録"]
    assert receipt["試行"][-1]["成功"]
    assert Decimal(pipeline.read_json(args.out / "費用台帳.json")["実額の米ドル"]) > 0


def test_finished_receipt_survives_a_stop_before_stage_publication(
    intake_command, fake_http, monkeypatch,
):
    step, args = intake_command
    raw = '{"ありえない": []}'
    fake_http.replies.extend(stream_reply(raw) for _ in range(2))
    interrupt_before_publish(monkeypatch, step, args)
    assert len(fake_http.requests) == 1
    budget_file = args.out / "費用台帳.json"
    paid = Decimal(pipeline.read_json(budget_file)["実額の米ドル"])
    assert paid > 0
    step(args)
    saved = pipeline.read_json(args.out / "S0.json")
    [receipt] = saved["質問の記録"]
    [attempt] = receipt["試行"]
    assert attempt["番号"] == f"Q12-S0-{saved['原本の指紋'][:12]}"
    assert attempt["試行"] == 1 and attempt["成功"] and attempt["原文"] == raw
    assert attempt["使用量"] == {"input_tokens": 100, "output_tokens": 20}
    assert len(fake_http.requests) == 1
    assert Decimal(pipeline.read_json(budget_file)["実額の米ドル"]) == paid


@pytest.fixture
def overlap(fake_http):
    observed = SimpleNamespace(in_flight=0, peak=0, returned=[])
    second_started = asyncio.Event()
    third_started = asyncio.Event()
    first_returned = asyncio.Event()

    async def respond(payload):
        order = len(fake_http.requests)
        user = request_text(payload)
        observed.in_flight += 1
        observed.peak = max(observed.peak, observed.in_flight)
        try:
            if order == 1:
                try:
                    await asyncio.wait_for(second_started.wait(), timeout=0.3)
                except TimeoutError:
                    # 直列の版でも、無限待ちせず結果を比較できる。
                    pass
            elif order == 2:
                try:
                    await asyncio.wait_for(third_started.wait(), timeout=0.15)
                except TimeoutError:
                    pass
                second_started.set()
            elif order == 3:
                third_started.set()
                # 2 番が空けた枠に 3 番が入っても、用意した返却順を維持する。
                await asyncio.wait_for(first_returned.wait(), timeout=2)
            observed.returned.append(order)
            if order == 1:
                first_returned.set()
            if "階の候補を返してください" in user:
                return floor_responder(payload)
            name = "Y2" if "Y1" in user else "X2"
            return stream_reply(wire_json({"名前": name, "根拠": "丸の中"}))
        finally:
            observed.in_flight -= 1

    fake_http.handler = respond
    return observed


def test_shared_budget_allows_two_in_flight_and_keeps_attempts_by_question(
    fake_http, overlap, monkeypatch,
):
    monkeypatch.setenv("MAX_READERS", "2")
    service = anthropic_service.AnthropicService(api_key="local-test", model_flash=pipeline.MODEL)
    ledger = PipelineAI.spend_ledger(Decimal("20"))
    service.spend = ledger

    async def send(question, attempt, image, system, user, **options):
        return await service.analyze_with_prompt(image, system, user, **options)

    with port(send, ledger=ledger) as ai:
        pending = {}
        for axis in ("X", "Y"):
            q = stage_question("S2", {
                "番号": axis, "型": "Q3", "頁": 1, "切り出し_pt": [10, 10, 20, 20],
                "両隣": [axis + "1", axis + "3"],
            })
            pending[axis] = ai.submit(q, native=True)
        for axis, future in pending.items():
            assert future.result(timeout=3).ai_question["答え"]["名前"] == axis + "2"
            assert [r["番号"] for r in ai.receipts[axis]["試行"]] == [axis]
    assert len(fake_http.requests) == 2 and ledger.reserved == 0
    assert overlap.peak == 2 and overlap.returned == [2, 1]


def test_grid_stage_starts_two_independent_readers(fake_http, send, overlap, monkeypatch):
    monkeypatch.setenv("MAX_READERS", "2")
    # 通り芯の丸が二つ読めない合成図。両方を個々の隣の通り芯で検算する。
    drawing = plan(x_names=("X1", "?", "X3"), y_names=("Y1", "?", "Y3"), decided=True)
    with PipelineAI(send, lambda _: Image.new("RGB", (420, 420)), {1: (420, 420)}) as ai:
        grid = s2_grid.read_grids(drawing, "p1", reader=ai.for_stage("S2"))
    assert {"X2", "Y2"} <= {row["名前"] for row in grid["grids"]}
    assert len(fake_http.requests) == 2
    assert overlap.peak == 2 and overlap.returned == [2, 1]


def test_page_stage_fills_but_does_not_exceed_two_judge_slots(
    fake_http, send, overlap, monkeypatch, tmp_path,
):
    monkeypatch.setenv("MAX_JUDGES", "2")
    pages = unrelated_floor_pages()
    pages[3] = block(name="上層床伏図", number="C-70") + members()
    inputs = run_pages_through_pipeline(tmp_path, monkeypatch, pages)
    handler = fake_http.handler

    async def judge_or_review(payload):
        if "階の候補を返してください" in request_text(payload):
            return await handler(payload)
        return stream_reply('{"ありえない": []}')

    fake_http.handler = judge_or_review
    pipeline.run_stage("S1", *inputs, transport=send)
    saved = pipeline.read_json(inputs[-1] / "S1.json")
    assert sum(r["指示文"]["型"] == "Q16" for r in saved["質問の記録"]) == 3
    assert len(overlap.returned) == 3
    assert overlap.peak == 2 and overlap.returned[:2] == [2, 1]


def test_completed_provider_response_survives_before_adapter_returns(intake_command, fake_http, monkeypatch):
    step, args = intake_command
    raw = '{"ありえない": []}'
    fake_http.replies.append(stream_reply(raw))

    async def interrupted_after_settlement(self, message):
        if message is None:
            raise InterruptedStage

    with monkeypatch.context() as scope:
        klass = provider.HarnessAnthropicService
        # fixture の提供元生成を残して、受信後の通知だけで異常終了を再現する。
        def service():
            instance = klass()
            instance._notify = interrupted_after_settlement.__get__(instance)
            return instance

        scope.setattr(provider, "HarnessAnthropicService", service)
        with pytest.raises(InterruptedStage):
            step(args)

    paid = Decimal(pipeline.read_json(args.out / "費用台帳.json")["実額の米ドル"])
    assert paid > 0
    args.cap_usd = paid / 2  # 新規送信は上限外でも保存済みの答えを使える。
    step(args)
    saved = pipeline.read_json(args.out / "S0.json")
    [receipt] = saved["質問の記録"]
    [attempt] = receipt["試行"]
    assert attempt["原文"] == raw and attempt["成功"]
    assert len(fake_http.requests) == 1


def test_waiting_for_reserved_budget_does_not_stop_a_call_that_fits_after_settlement():
    ledger = PipelineAI.spend_ledger(Decimal("1"))

    async def exercise():
        first = await ledger.reserve(pipeline.MODEL, Decimal("0.6"))
        waiting = asyncio.create_task(ledger.reserve(pipeline.MODEL, Decimal("0.6")))
        await asyncio.sleep(0)
        assert not waiting.done() and ledger.reserved == Decimal("0.6")
        await first.settle({"input_tokens": 100, "output_tokens": 20})
        second = await asyncio.wait_for(waiting, timeout=1)
        assert ledger.stopped is None and ledger.reserved == Decimal("0.6")
        await second.release()

    asyncio.run(exercise())
    asyncio.run(exercise())


def test_record_dependencies_reuse_only_independent_figure_results():
    from src.services.harness_v2.stage_parts import StageParts

    records = [
        {"番号": "図1-階", "値": "不明"},
        {"番号": "図2-階", "値": "5階"},
    ]

    def calculate(value):
        return lambda: ({"値": value}, ())

    baseline = StageParts(records, "source", "S2", "mock", {}, {})
    baseline.calculate("図1", ["図1-階"], ["図1"], calculate("読み取り待ち"))
    baseline.calculate("図2", ["図2-階"], ["図2"], calculate("5階"))
    rebuilt = StageParts(
        [{**records[0], "値": "2階"}, records[1]], "source", "S2", "mock", baseline.output, {},
    )

    def unrelated():
        pytest.fail("独立した図の計算を再び呼んだ")

    assert rebuilt.calculate("図1", ["図1-階"], ["図1"], calculate("2階")) == {"値": "2階"}
    assert rebuilt.calculate("図2", ["図2-階"], ["図2"], unrelated) == {"値": "5階"}
    # 旧版の依存台帳から記録が消えた場合は、以前の値を使わない。
    missing = StageParts([records[0]], "source", "S2", "mock", baseline.output, {})
    assert missing.calculate("図2", ["図2-階"], ["図2"], calculate("不明")) == {"値": "不明"}


def test_schedule_cells_send_independently_in_the_normal_stage(fake_http, send, monkeypatch):
    from src.services.harness_v2 import s3_stage
    from test_harness_v2_s3_stage import page

    monkeypatch.setenv("MAX_READERS", "2")

    async def check_stage():
        second_seen = asyncio.Event()
        high = 0
        outstanding = 0

        async def reply(payload):
            nonlocal high, outstanding
            outstanding += 1
            high = max(high, outstanding)
            try:
                if "G1" in request_text(payload):
                    try:
                        await asyncio.wait_for(second_seen.wait(), timeout=0.3)
                    except TimeoutError:
                        pass
                    answer = {"幅": 300, "せい": 500, "見えた文字": "300×500", "根拠": "表"}
                else:
                    second_seen.set()
                    answer = {"幅": 400, "せい": 600, "見えた文字": "400×600", "根拠": "表"}
                return stream_reply(wire_json(answer))
            finally:
                outstanding -= 1

        fake_http.handler = reply

        def stage():
            raw = page([["符号", "B×D"], ["G1", ""], ["G2", ""]])
            truth = {"source_sha256": "a" * 64, "pages": [{"page": 1}]}
            roles = {"pages": [{"page": 1, "役目": "柱・梁・基礎リスト", "役目の状態": "確定", "図名": "梁リスト"}]}
            with PipelineAI(send, lambda _: Image.new("RGB", (600, 600)), {1: raw.size}) as ai:
                return s3_stage.run_stage(truth, roles, {}, {1: raw}, reader=ai.for_stage("S3"))

        result = await asyncio.to_thread(stage)
        assert high == 2 and len(fake_http.requests) == 2
        assert sorted(row["値"]["断面"]["幅_mm"] for row in result["断面"]) == [300, 400]

    asyncio.run(check_stage())


def test_replacement_pages_are_read_by_the_following_stage(tmp_path):
    source = tmp_path / "source.pdf"
    replacement = tmp_path / "revision.pdf"
    source.write_bytes(_pdf(lambda pdf, n, size: (_plan_page if n == 1 else _scan_page)(pdf, n, size), pages=2))
    replacement.write_bytes(_pdf(_plan_page))
    out = tmp_path / "out"
    out.mkdir()
    pipeline.run_stage("S0", source, None, out)
    original = pipeline.read_json(out / "S0.json")
    q = next(q for q in original["questions"] if q["種類"] == "画像だけの頁")
    pipeline.run_stage("S0", source, None, out, answers={q["番号"]: {"差し替え": str(replacement)}})

    pipeline.run_stage("S1", source, None, out)
    updated = pipeline.read_json(out / "S0.json")
    inspection = pipeline.read_json(out / "S1.json")
    truth = s0_intake.load_truth(out / updated["受付の写し"])
    by_page = {page["page"]: page for page in inspection["pages"]}
    assert 2 not in by_page and by_page[3]["使う"] is True
    assert truth["pages"][2]["原図の頁"] == 1
    assert truth["pages"][2]["原図の指紋"] == hashlib.sha256(replacement.read_bytes()).hexdigest()


def test_floor_answer_reuses_independent_foundation_figure_through_pipeline(tmp_path, monkeypatch):
    source = tmp_path / "plan.pdf"
    source.write_bytes(_pdf(lambda pdf, _page, size: _plan_page(pdf, 1, size), pages=2))
    out = tmp_path / "out"
    out.mkdir()
    pipeline.run_stage("S0", source, None, out)
    pages = {
        1: block(name="中層床伏図", number="A-10") + members(),
        2: block(name="5階伏図", number="B-40") + members(),
    }
    with monkeypatch.context() as scope:
        scope.setattr(s0_intake, "default_word_reader", lambda *args: pages)
        pipeline.run_stage("S1", source, None, out)
    roles = pipeline.read_json(out / "S1.json")
    selected = floor_question(roles, 1)
    pipeline.run_stage("S2", source, None, out)

    calls = Counter()
    read = pipeline.s2._read_figure

    def measure(figure, page, *args):
        calls[page] += 1
        return read(figure, page, *args)

    monkeypatch.setattr(pipeline.s2, "_read_figure", measure)
    submitted = {selected["番号"]: {"選んだ": "どれでもない（階を打ち込む）", "文字": "2階"}}
    pipeline.run_stage("S1", source, None, out, answers=submitted)
    pipeline.run_stage("S2", source, None, out)
    assert calls["p1"] > 0 and calls["p2"] == 0


def test_symbol_scope_cache_preserves_the_original_line_sets(monkeypatch):
    from src.services.harness_v2 import s4_stage
    from src.services.harness_v2.stage_parts import StageParts
    from test_harness_v2_s4 import fixture

    original = s4_stage.run_stage(*fixture(), parts=StageParts([], "source", "S4", "mock", {}, {}))
    assert [r for r in original["records"] if r["対象"] == "梁のスパン"]

    book = StageParts([], "source", "S4", "mock", {}, {})
    s4_stage.run_stage(*fixture(), parts=book)
    refs = {number for part in book.output.values() for number in part["頼った値"]}
    records = [{"番号": number, "値": number} for number in sorted(refs)]
    measured = StageParts(records, "source", "S4", "mock", {}, {})
    s4_stage.run_stage(*fixture(), parts=measured)

    def unexpected(*args, **options):
        pytest.fail("同じ線と柱面を測り直した")

    monkeypatch.setattr(s4_stage, "_figure_lines", unexpected)
    reused = StageParts(records, "source", "S4", "mock", json.loads(wire_json(measured.output)), {})
    replayed = s4_stage.run_stage(*fixture(), parts=reused)
    assert json.loads(wire_json(replayed["records"])) == json.loads(wire_json(original["records"]))


def test_s1_same_answer_rebuilds_old_gate_dependencies(tmp_path, monkeypatch):
    inputs = run_pages_through_pipeline(tmp_path, monkeypatch, unrelated_floor_pages())
    path = inputs[-1] / "S1.json"
    pipeline.run_stage("S1", *inputs)
    floor = floor_question(pipeline.read_json(path), 1)["番号"]
    answer = {floor: {"選んだ": "どれでもない（階を打ち込む）", "文字": "2階"}}
    pipeline.run_stage("S1", *inputs, answers=answer)
    saved = pipeline.read_json(path)
    # 旧版の門は頁の役目・縮尺・審査だけを参照していた。
    saved["version"] = "harness-v2-s1-14"
    gate = next(r for r in saved["records"] if r["番号"].endswith("-gate") and r["段"] == "S1")
    gate["頼った値"] = [r for r in gate["頼った値"] if r.endswith(("-role", "-noscale", "-review-ai"))]
    pipeline.save_json(path, saved)

    pipeline.run_stage("S1", *inputs, answers=answer)
    updated = pipeline.read_json(path)
    assert updated["version"] == s1_page_roles.VERSION
    assert floor_question(updated, 1)["状態"] == "閉じた"
    refs = next(r["頼った値"] for r in updated["records"] if r["番号"] == gate["番号"])
    assert floor + "-answer" in refs


def test_s2_same_answer_relinks_a_saved_q3_receipt(tmp_path, monkeypatch):
    source = tmp_path / "plan.pdf"
    source.write_bytes(_pdf(_plan_page))
    out = tmp_path / "out"
    out.mkdir()
    pipeline.run_stage("S0", source, None, out)
    monkeypatch.setattr(s0_intake, "default_word_reader", lambda *args: {1: block(name="2階伏図") + members()})
    pipeline.run_stage("S1", source, None, out)
    roles = pipeline.read_json(out / "S1.json")
    number = "S0-test-p1-f1"
    drawing = plan(x_names=("X1", "", "X3"), number=number, decided=True)
    # S1 が渡す再検算済みの図で、一つの通り芯だけを照会させる。
    roles["図の再検算"] = {"1": {"page": 1, "figures": [drawing]}}
    roles["pages"][0]["図"] = [{"s0": number, "number": "S1-test-p1-f1", "読む": True,
                               "役目": "床伏図・梁伏図", "役目の状態": "確定", "階の状態": "確定",
                               "階": ["2階"], "支える柱": ["1階の柱"]}]
    pipeline.save_json(out / "S1.json", roles)
    path = out / "S2.json"
    answer = {"Q-S2-zone": {"選んだ": 0}}
    pipeline.run_stage("S2", source, None, out, answers=answer)
    saved = pipeline.read_json(path)
    receipt = next(r for r in saved["質問の記録"] if r["指示文"]["型"] == "Q3")
    expected = {r["番号"] for r in receipt["採用した段の記録"]}
    assert receipt["AI の問い"]["答え"]["名前"] == "X2" and expected
    receipt["採用した段の記録"] = []
    pipeline.save_json(path, saved)

    pipeline.run_stage("S2", source, None, out, answers=answer)
    updated = pipeline.read_json(path)
    current = next(r for r in updated["質問の記録"] if r["記録"]["番号"] == receipt["記録"]["番号"])
    assert next(q["状態"] for q in updated["questions"] if q["番号"] == "Q-S2-zone") == "閉じた"
    assert current["試行"] == receipt["試行"]
    assert current["AI の問い"]["答え"] == receipt["AI の問い"]["答え"]
    assert {r["番号"] for r in current["採用した段の記録"]} == expected
    assert expected <= {r["番号"] for r in updated["records"]}
