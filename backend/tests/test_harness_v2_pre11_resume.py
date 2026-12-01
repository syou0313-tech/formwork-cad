"""通常の一段から、入力の流し直し・途中保存・並行送信を確かめる。"""

import asyncio
import hashlib
import json
import runpy
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from src.services import anthropic_service
from src.services.harness_v2 import pipeline, s0_intake, s1_page_roles, s2_grid
from src.services.harness_v2.pipeline_ai import PipelineAI, stage_question
from test_harness_v2_pre11_ports import (
    fake_http, intake_snapshot, issue, port, request_text, run_pages_through_pipeline,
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
    pytest.param(True, id="dependency-work", marks=issue(12)),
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


@issue(13)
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


@issue(13)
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


class InterruptedStage(BaseException):
    """受付の結果を公表する直前に実行が止まった場合を作る。"""


@pytest.fixture
def intake_command(tmp_path, monkeypatch, fake_http):
    step = runpy.run_path(str(
        Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/run_all.py"
    ))["_step"]
    pdf, intake, out = intake_snapshot(tmp_path, [1])
    service = anthropic_service.AnthropicService
    monkeypatch.setattr(
        anthropic_service, "AnthropicService",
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
    pytest.param(True, id="attempt-survives", marks=issue(14)),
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


@issue(14)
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
            observed.returned.append(order)
            if "階の候補を返してください" in user:
                return floor_responder(payload)
            name = "Y2" if "Y1" in user else "X2"
            return stream_reply(wire_json({"名前": name, "根拠": "丸の中"}))
        finally:
            observed.in_flight -= 1

    fake_http.handler = respond
    return observed


@issue(15)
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


@issue(15)
def test_grid_stage_starts_two_independent_readers(fake_http, send, overlap, monkeypatch):
    monkeypatch.setenv("MAX_READERS", "2")
    # 通り芯の丸が二つ読めない合成図。両方を個々の隣の通り芯で検算する。
    drawing = plan(x_names=("X1", "?", "X3"), y_names=("Y1", "?", "Y3"), decided=True)
    with PipelineAI(send, lambda _: Image.new("RGB", (420, 420)), {1: (420, 420)}) as ai:
        grid = s2_grid.read_grids(drawing, "p1", reader=ai.for_stage("S2"))
    assert {"X2", "Y2"} <= {row["名前"] for row in grid["grids"]}
    assert len(fake_http.requests) == 2
    assert overlap.peak == 2 and overlap.returned == [2, 1]


@issue(15)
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
