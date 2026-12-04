"""支えの候補を実際に送る画像・文字と、除外後に残る記録を確かめる。"""

from io import BytesIO

import pytest
from PIL import Image
from reportlab.pdfgen.canvas import Canvas
from test_harness_v2_s5 import foundation_plan, mark

from src.services.harness_v2 import ai_roles, pipeline, s5_stage
from src.services.harness_v2.pipeline_ai import PipelineAI, stage_question
from src.services.harness_v2.question_payload import answer_schema, make_image, shape_problem


def request(box, crop):
    return {
        "型": "Q8", "番号": "候補", "頁": 1, "対象_紙pt": box, "切り出し_紙pt": crop,
        "周辺の文字": ["C1", "柱"], "赤い枠の大きさ_mm": [500, 600],
        "寸法が合うリストの部材": [], "リストにある断面の寸法_mm": {},
    }


def sample_pdf():
    data = BytesIO()
    canvas = Canvas(data, pagesize=(250, 220))
    canvas.rect(5, 220 - 40, 10, 15, fill=1)
    canvas.showPage()
    canvas.save()
    return data.getvalue()


def test_q8_renders_only_requested_pdf_region_with_red_frame(monkeypatch):
    monkeypatch.setattr(ai_roles, "render_pdf_page", lambda *_: pytest.fail("頁全体を描いた"))
    q = stage_question("S5", request([5, 25, 15, 40], [0, 0, 70, 70]))
    sizes = {1: (250, 220)}
    image = Image.open(BytesIO(make_image(q, pipeline.page_renderer(sample_pdf(), sizes), sizes)))
    assert 900 <= max(image.size) <= 1100
    scale = image.width / 70
    assert image.getpixel((round(10 * scale), round(32 * scale))) == (0, 0, 0)
    red = [x for x in range(image.width) if image.getpixel((x, round(32 * scale))) == (255, 0, 0)]
    assert len(red) == 6
    assert red[2] - red[0] == red[5] - red[3] == 2
    assert 4 <= round(5 * scale) - red[0] <= 6
    assert 4 <= red[-1] - round(15 * scale) <= 6


@pytest.mark.parametrize("box", [[0, 25, 15, 40], None])
def test_missing_or_clipped_mark_is_recorded_without_sending(box):
    calls = []

    async def send(*args, **kwargs):
        calls.append(args)
        return {"success": True, "種類": "不明", "近くの文字": "", "根拠": "不明"}

    sizes = {1: (250, 220)}
    with PipelineAI(send, pipeline.page_renderer(sample_pdf(), sizes), sizes) as ai:
        reply = ai.for_stage("S5")(request(box, [0, 0, 70, 70]))
        assert "失敗" in reply and reply["送信回数"] == 0
        assert ai.receipts["候補"]["試行"][0]["呼ばなかった"]
    assert calls == []


@pytest.mark.parametrize(("kind", "word", "valid"), [
    ("不明", "", True), ("支えではない", "", True), ("型枠に関係しない", "", True),
    ("柱", "C1", True), ("柱", "", False), ("柱", "C", False), ("柱", "C1 柱", False),
])
def test_nearby_word_is_exact_for_both_receivers(kind, word, valid):
    q = stage_question("S5", request([5, 25, 15, 40], [0, 0, 70, 70]))
    answer = {"種類": kind, "近くの文字": word, "根拠": "図を照合"}
    assert (shape_problem(q, answer, answer_schema("Q8")) is None) == valid
    assert (ai_roles.shape_problem("Q8", answer, q.shown) is None) == valid


def test_rejection_stays_in_records_but_cannot_support_a_beam():
    args = foundation_plan()
    args[-1][1].words[0] = mark("文字甲", 20, 50)
    answer = {"種類": "支えではない", "近くの文字": "", "根拠": "梁の帯の一部"}
    result = s5_stage.run_stage(*args, judge=lambda _: answer)
    excluded, = [r for r in result["records"] if r.get("AI の答え") == answer]
    assert excluded["出どころ"] == "AI:Q8" and excluded["AI の問い"]["状態"] == "閉じた"
    assert "支えではない" in excluded["理由"] and answer["根拠"] in excluded["理由"]
    assert excluded not in result["支え"]
    assert result["gate"][s5_stage.EXIT] == [0, 1]
    assert result["gate"]["Q8 の呼び出し回数"] == 1
    assert all(excluded["番号"] not in r["値"]["両端の支え"].values() for r in result["梁"])


@pytest.mark.parametrize(("width", "matches"), [(220, True), (221, False)])
def test_question_shows_list_dimensions_and_only_matching_pairs(width, matches):
    args = foundation_plan()
    raw = args[-1][1]
    raw.size = (250, 220)
    raw.words = [mark("文字甲", 20, 50), mark("遠く", 55, 50), mark("F1", 100, 50)]
    for code in ("C1", "C2"):
        args[3]["断面"].append({"番号": code, "状態": "確定", "値": {
            "符号": code, "部材の種類": "柱", "断面": {"幅_mm": width, "奥行_mm": 240},
        }})
    # 合う柱は重複をまとめる。不一致のケースでは杭の寸法も候補から離す。
    args[3]["断面"] = [r for r in args[3]["断面"] if r["番号"] != "section"]
    if not matches:
        args[3]["断面"][0]["値"]["断面"] = {"幅_mm": 400, "奥行_mm": 410}
    requests = []

    def judge(req):
        requests.append(req)
        return {"種類": "設備の基礎", "近くの文字": "文字甲", "根拠": "周辺を照合"}

    s5_stage.run_stage(*args, judge=judge)
    initial, retry = [r for r in requests if r["番号"].endswith("support-1")]
    assert initial["切り出し_紙pt"] == [0, 15, 70, 85]
    assert retry["切り出し_紙pt"] == [0, 0, 112, 112]
    for req in (initial, retry):
        q = stage_question("S5", req)
        assert q.crops[0].marks == ((10, 39, 30, 61),)
        assert q.shown["周辺の文字"] == ["文字甲"] and q.shown["赤い枠の大きさ_mm"] == [200, 220]
        assert q.shown["リストにある断面の寸法_mm"]["柱"] == [[width, 240]]
        hit = {"種類": "柱", "寸法_mm": [width, 240]}
        assert q.shown["寸法が合うリストの部材"].count(hit) == int(matches)
        if not matches:
            assert q.shown["寸法が合うリストの部材"] == []

def test_long_candidate_sets_the_window_size_and_reread_keeps_the_frame_inside():
    from src.services.harness_v2 import q8_view

    mark_box = (194, 50, 234, 60)
    sizes = {1: (250, 220)}
    render = pipeline.page_renderer(sample_pdf(), sizes)
    box = q8_view.square(mark_box, sizes[1])
    wide = q8_view.square(mark_box, sizes[1], reread=True)
    initial = stage_question("S5", {**request(mark_box, box), "読み直しの範囲_紙pt": wide})
    retry = initial.for_reread({"種類": "柱", "近くの文字": "C1", "根拠": "線"})
    assert list(initial.crops[0].box_pt) == [130, 0, 250, 120]
    assert list(retry.reread_crops[0].box_pt) == [58, 0, 250, 192]
    for q in (initial, retry):
        image = Image.open(BytesIO(make_image(q, render, sizes)))
        assert image.size == (1000, 1000)
        assert (255, 0, 0) in image.getdata()


@pytest.mark.parametrize("side", [899, 1101])
def test_out_of_range_resolution_is_rejected_before_transport(side):
    def render(page):
        pytest.fail("頁全体を描いた")

    render.region = lambda page, box, pixels: Image.new("RGB", (side, side))
    with PipelineAI(None, render, {1: (250, 220)}) as ai:
        reply = ai.for_stage("S5")(request([5, 25, 15, 40], [0, 0, 70, 70]))
        assert "画素数" in reply["失敗"] and reply["送信回数"] == 0


def test_exclusion_is_a_recorded_answer_and_never_an_adopted_support():
    args = foundation_plan()
    args[-1][1].words[0] = mark("文字甲", 20, 50)
    sizes = {1: (250, 220)}

    async def answer(*args, **kwargs):
        return {"success": True, "種類": "支えではない", "近くの文字": "", "根拠": "梁の一部"}

    with PipelineAI(answer, pipeline.page_renderer(sample_pdf(), sizes), sizes) as ai:
        result = s5_stage.run_stage(*args, judge=ai.for_stage("S5"))
        receipts = pipeline.stage_receipts(ai, result)
        stats = pipeline._measure("S5", result["gate"], receipts, result["questions"],
                                  pipeline.MODEL, pipeline.OUTPUT_TOKENS)
    q8 = stats["内訳"]["Q8"]
    assert q8["段の記録に入った答え"] == 1 and q8["段が照合して採用"] == 0


def test_tight_crop_cannot_be_sent_even_with_enough_pixels():
    q = stage_question("S5", request([5, 25, 15, 40], [1, 21, 25, 45]))
    sizes = {1: (250, 220)}
    with pytest.raises(ValueError, match="範囲"):
        make_image(q, pipeline.page_renderer(sample_pdf(), sizes), sizes)


def test_nearby_label_conflict_preserves_full_schedule_and_explains_the_hold():
    args = foundation_plan()
    args[-1][1].size = (250, 220)
    # 左の F2 は寸法が違う。P1 は寸法が合うが、左の札とは対応しない。
    args[-1][1].words[0] = mark("F2", 20, 50)
    args[3]["断面"].append({"番号": "large-footing", "状態": "確定", "値": {
        "符号": "F2", "断面": {"幅_mm": 400, "せい_mm": 420},
    }})
    requests = []

    def answer(request):
        requests.append(request)
        return {"種類": "杭", "近くの文字": "F2", "根拠": "杭の寸法と一致"}

    result = s5_stage.run_stage(*args, judge=answer)
    assert {"種類": "杭", "寸法_mm": [200, 220]} in requests[0]["寸法が合うリストの部材"]
    left, _ = result["支え"]
    assert left["値"]["種類"] is None and left["AI の問い"]["状態"] == "人の確認待ち"
    assert "札" in left["AI の試行"][-1]["検算"]
