import io

import pytest
from PIL import Image
from test_harness_v2_s4 import span

from src.services.harness_v2 import pipeline_ai, question_payload
from src.services.harness_v2 import s4_stage as stage

MARK = {
    "番号": "m",
    "符号": "G1",
    "種類": "梁",
    "頁番号": 1,
    "位置_mm": [100, 0],
    "bbox_紙pt": [98, 95, 102, 105],
    "文字の向き_deg": 0,
    "紙面の文字の向き": "h",
}
COLORS = [(230, 0, 0), (0, 90, 255), (0, 150, 0), (235, 130, 0), (150, 0, 200), (0, 160, 170)]


def test_join_both_rails_with_one_mm_tolerance_and_700_mm_gap():
    parts = [
        span("a", 0, 300, 0, 350),
        span("b", 1000, 1350, 1, 351),
        span("c", 2051, 2400, 0, 350),
        span("d", 1000, 1500, 0, 352),
    ]
    joined = stage.join_pairs(parts)
    assert sorted(p["範囲"] for p in joined) == [(0, 1350), (1000, 1500), (2051, 2400)]
    assert joined[0]["つないだ対"] == ["a", "b"]
    assert parts[0]["範囲"] == (0, 300)


def test_ratio_boundaries_radius_and_maximum_six_keep_reasons():
    widths = [99, 100, 130, 150, 230, 250, 280, 300, 301, 275]
    spans = [span(str(i), 0, 2200, i * 35, i * 35 + w) for i, w in enumerate(widths)]
    trace = {}
    choices, _ = stage.match_symbol(MARK, spans, [200], trace=trace)
    assert [s["番号"] for s in choices] == ["1", "2", "3", "4", "5", "6"]
    assert all(trace[str(i)]["理由"] for i in (0, 7, 8, 9))
    assert stage.match_symbol(MARK, [spans[7]], [200])[0] == [spans[7]]
    assert stage.match_symbol(MARK, [span("far", 710, 1800, 0, 100)], [200])[0] == []


def test_only_full_length_width_match_keeps_the_direct_route():
    short = span("short", 0, 200, 20, 220)
    long = span("long", 0, 1500, 280, 490)
    other = span("other", 0, 1500, 100, 390)
    choices, route = stage.match_symbol(MARK, [short, long, other], [200])
    assert choices == [long] and route == "リストの幅"


def test_no_survivor_never_calls_judge():
    choices, _ = stage.match_symbol(MARK, [span("wrong", 0, 2000, 0, 350)], [200])
    assert choices == []
    assert stage.ask_q7(
        lambda _: pytest.fail("0組を送信した"), MARK, choices, [200], 20, tuple
    ) == (None, [])


def request_for(count):
    pairs = [span(str(i), -1000, 2000, 53 + i * 7, 56 + i * 7) for i in range(count)]
    requests = []

    def judge(r):
        requests.append(r)
        return {"梁である候補": [], "根拠": "判別できない", "答え": "不明"}

    stage.ask_q7(judge, MARK, pairs, [], 20, tuple, bounds=[0, 0, 200, 200])
    return requests[0]


@pytest.mark.parametrize("count", range(1, 7))
def test_wire_image_contains_each_letter_colour_and_symbol_frame(count):
    request = request_for(count)
    q = pipeline_ai.stage_question("S4", request)

    def render(page):
        pytest.fail("頁全体を描画した")

    def region(page, box, pixels):
        assert tuple(box) == (45, 45, 155, 155) and pixels == 1100
        return Image.new("RGB", (pixels, pixels), "white")

    render.region = region
    image = Image.open(io.BytesIO(question_payload.make_image(q, render, {1: (200, 200)})))
    colours = {c for _, c in image.getcolors(image.width * image.height)}
    assert set(COLORS[:count]) | {(255, 0, 200)} <= colours
    for i, color in enumerate(COLORS[:count]):
        # 両方の線の両端に印があり、線の中央は白いまま。
        for y in ((53 + i * 7 - 45) * 10, (56 + i * 7 - 45) * 10):
            assert color in [image.getpixel((x, y)) for x in range(40, 420)]
            assert color in [image.getpixel((x, y)) for x in range(680, 1061)]
            assert image.getpixel((550, y)) == (255, 255, 255)
    assert q.shown["リストの幅_mm"] is None and q.shown["符号の文字の向き"] == "横"
    assert list(q.shown["候補"]) == list("ABCDEF"[:count])
    assert q.shown["候補"]["A"]["長さは幅の何倍"] == 1000.0
    schema = question_payload.answer_schema("Q7", q.checks["選択肢"])["properties"]
    assert list(schema) == ["梁である候補", "根拠", "答え"]
    assert schema["答え"]["enum"] == list("ABCDEF"[:count]) + ["どれでもない", "不明"]
    assert schema["梁である候補"]["items"]["enum"] == list("ABCDEF"[:count])


def test_outside_candidate_prevents_sending_even_when_other_marks_visible():
    request = request_for(2)
    request["重ねる線"][1]["線_紙pt"] = [[(0, 500), (200, 500)], [(0, 501), (200, 501)]]
    q = pipeline_ai.stage_question("S4", request)

    def render(page):
        pytest.fail()

    render.region = lambda page, box, size: Image.new("RGB", (size, size))
    with pytest.raises(ValueError):
        question_payload.make_image(q, render, {1: (200, 200)})


def test_shared_choice_goes_to_human_with_original_reply():
    a, b = span("a", 0, 2000, 0, 350), span("b", 0, 1800, 350, 760)
    reply = {"梁である候補": ["A", "B"], "根拠": "三本の線が重なる", "答え": "B"}
    selected, attempts = stage.ask_q7(lambda _: reply, MARK, [a, b], [], 20, tuple)
    assert selected is None and len(attempts) == 1 and attempts[0]["答え"] == reply


@pytest.mark.parametrize("choice", ["A", "どれでもない", "不明"])
def test_shared_or_unresolved_reply_is_unconfirmed_in_native_receipt(choice):
    from test_harness_v2_pre11_ports import port

    reply = {"梁である候補": ["A"] if choice == "A" else [], "根拠": "原図と照らす", "答え": choice}

    async def answer(*args, **kwargs):
        return {"success": True, **reply}

    a, b = span("a", 0, 100, 62, 74), span("b", 0, 100, 74, 90)
    with port(answer) as ai:
        result, _ = stage.ask_q7(
            ai.for_stage("S4"), MARK, [a, b], [], 20, tuple, bounds=[0, 0, 120, 120]
        )
        receipt = ai.receipts["Q7-m"]
        assert result is None and receipt["記録"]["状態"] == "不明"
        assert receipt["段の検算"]["採否"] == receipt["記録"]["確かめ"] == "未"
        assert receipt["記録"]["AI の答え"] == reply
        assert receipt["人への問い"][0]["状態"] == "開いている"
        with pytest.raises(ValueError):
            ai.confirm(receipt["人への問い"][0]["番号"], "F", "確認者", {}, lambda *args: None)


def test_person_can_confirm_shown_shared_pair_outside_twenty_mm():
    from test_harness_v2_pre9_symbol_handoff import _overlapping_pairs

    args = _overlapping_pairs(with_section=True)
    args[3]["断面"][0]["値"]["断面"]["幅_mm"] = 240
    reply = {"梁である候補": ["A", "B"], "根拠": "札に近い方がA", "答え": "A"}
    initial = stage.run_stage(*args, judge=lambda _: reply)
    (sign,) = initial["符号"]
    assert sign["状態"] == "仮" and not sign["値"].get("線の対")
    (q,) = [q for q in initial["questions"] if q["番号"] == sign["問いの番号"]]
    assert q["判断役の回答"] == reply and "共有" in q["理由"]
    picked = q["判断役に見せた候補"][0]["対"]
    updated = stage.run_stage(*args, judge=lambda _: reply, answers={q["番号"]: {"選んだ": picked}})
    (sign,) = updated["符号"]
    assert sign["出どころ"] == "人" and sign["状態"] == "確定"


def test_nonshared_choice_records_reason_and_uses_support_span_not_display_length():
    from test_harness_v2_pre16_symbols import _plan
    from test_harness_v2_s4 import line, mark

    args = _plan(
        [line(0, y, 3000, y) for y in (350, 550)], width=240, words=[mark("G1", x=500, y=450)]
    )
    args[2]["図の土台"]["渡す図"]["plan"]["通り芯_mm"]["X"]["X2"] = 1500
    args[2]["図の土台"]["渡す図"]["plan"]["通り芯_mm"]["X"]["X3"] = 3000
    support = {
        "番号": "柱",
        "状態": "確定",
        "値": {"図": "plan", "床の階": "1階", "bbox_mm": [1450, 300, 1550, 600]},
    }
    reply = {"梁である候補": ["A"], "根拠": "符号と平行な二本線", "答え": "A"}
    result = stage.run_stage(*args, judge=lambda _: reply, supports=[support])
    (sign,) = result["符号"]
    assert sign["出どころ"] == "AI:Q7" and sign["AI の答え"] == reply
    (shown,) = sign["値"]["判断役に見せた候補"]
    assert shown["長さ_mm"] == 3000 and shown["つないだ切れ端の数"] == 2
    assert sign["値"]["内法の長さ_mm"] == 1450


def test_joined_fragments_without_supports_remember_pair_without_confirming_fragment_length():
    from test_harness_v2_pre16_symbols import _plan
    from test_harness_v2_s4 import line, mark

    args = _plan(
        [line(x, y, x + 300, y) for x in (0, 800) for y in (350, 550)],
        width=240,
        words=[mark("G1", x=500, y=450)],
    )
    reply = {"梁である候補": ["A"], "根拠": "同じ線の上に続く", "答え": "A"}
    result = stage.run_stage(*args, judge=lambda _: reply)
    (sign,) = result["符号"]
    assert sign["状態"] == "仮" and sign["問いの番号"]
    assert sign["AI の答え"] == reply and sign["出どころ"] == "AI:Q7"
    assert "内法の長さ_mm" not in sign["値"]
    (shown,) = sign["値"]["判断役に見せた候補"]
    assert shown["長さ_mm"] == 1100
    from src.services.harness_v2 import s5_stage

    (span,) = [row for row in result["records"] if row["対象"] == "梁のスパン"]
    assert span["状態"] == "仮" and span["値"]["符号の札"] == sign["番号"]
    assert span["問いの番号"] == sign["問いの番号"]
    assert span["値"]["内法の長さ_mm"] is None
    assert "線の端_mm" not in span["値"] and s5_stage._verified_rails(span) is None
    assert len(span["値"]["同定した線の対"]["元の対の記録"]) == 2
    supports = s5_stage.run_stage(*args[:4], result, args[4])
    (beam,) = supports["梁"]
    assert beam["状態"] == "仮" and beam["値"]["内法の長さ_mm"] is None
    assert sign["問いの番号"] in beam["値"]["先に確かめる問い"]


def test_perpendicular_width_match_does_not_displace_parallel_candidate():
    from test_harness_v2_pre16_symbols import _pen, _plan
    from test_harness_v2_s4 import line

    args = _plan(
        [
            line(1300, 0, 1300, 2000),
            line(1500, 0, 1500, 2000),
            _pen(0, 300, 3000, 300, weight=0.3),
            _pen(0, 550, 3000, 550, weight=0.3),
        ]
    )
    sent = []

    def judge(r):
        sent.append(r)
        return {"梁である候補": [], "根拠": "要確認", "答え": "不明"}

    result = stage.run_stage(*args, judge=judge)
    assert result["符号"][0]["状態"] == "仮"
    assert len(sent) == 1 and list(sent[0]["候補"]) == ["A"]
    assert sent[0]["候補"]["A"]["向き"] == "横"


def test_person_can_locate_beam_outside_original_radius_without_an_ai_call():
    from test_harness_v2_pre16_symbols import _plan
    from test_harness_v2_s4 import line, mark

    args = _plan([line(0, y, 3000, y) for y in (300, 550)], words=[mark("G1", x=1500, y=1500)])

    def no_judge(request):
        pytest.fail("0 組で照会した")

    result = stage.run_stage(*args, judge=no_judge)
    (sign,) = result["符号"]
    q = next(q for q in result["questions"] if q["番号"] == sign["問いの番号"])
    assert q["入力の型"] == "I2" and q["状態"] == "開いている"
    for point, accepted in [([1500, 1700], False), ([1500, 400], True)]:
        updated = stage.run_stage(*args, judge=no_judge, answers={q["番号"]: {"点_紙pt": point}})
        (sign,) = updated["符号"]
        assert (sign["状態"] == "確定") is accepted
        if accepted:
            assert sign["出どころ"] == "人" and sign["値"]["線の対"] == [0, 1]


def test_all_six_letters_are_outside_the_two_visible_ends(monkeypatch):
    from PIL import ImageDraw

    request = request_for(6)
    q = pipeline_ai.stage_question("S4", request)
    letters = {}
    draw_text = ImageDraw.ImageDraw.text

    def capture(draw, xy, text, *args, **kwargs):
        if kwargs.get("stroke_fill") == "white":
            letters.setdefault(text, []).append(xy)
        return draw_text(draw, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", capture)

    def render(page):
        pytest.fail("頁全体を展開した")

    render.region = lambda page, box, size: Image.new("RGB", (size, size))
    question_payload.make_image(q, render, {1: (200, 200)})
    assert list(letters) == list("ABCDEF")
    for left, right in letters.values():
        assert left[0] < 40 and right[0] > 1060


def test_six_short_overlapping_pairs_each_keep_ink_on_shared_rails():
    from itertools import combinations

    from src.services.harness_v2 import q7_view

    rails = [65, 68, 71, 74]
    layers = [
        {"色": colour, "線_紙pt": [[(x, y0), (x, y1)] for x in (left, right)]}
        for (left, right), colour, (y0, y1) in zip(
            combinations(rails, 2),
            q7_view.COLOURS,
            [(90, 104), (93, 102), (93, 102), (93, 102), (90, 104), (93, 102)],
        )
    ]

    def render(page):
        pytest.fail("頁全体を展開した")

    render.region = lambda page, box, size: Image.new("RGB", (size, size), "white")
    image = q7_view.marked_image(render, 1, (45, 45, 155, 155), (98, 95, 102, 105), layers)
    for layer, colour in zip(layers, COLORS):
        for (x, y0), (_, y1) in layer["線_紙pt"]:
            px = (x - 45) * 10
            pixels = [image.getpixel((px, y)) for y in range((y0 - 45) * 10, (y1 - 45) * 10)]
            assert colour in pixels[: len(pixels) // 2] and colour in pixels[len(pixels) // 2 :]


def test_two_labels_on_same_joined_pair_handoff_once_and_keep_both_questions():
    from test_harness_v2_pre16_symbols import _plan
    from test_harness_v2_s4 import line, mark

    from src.services.harness_v2 import s5_stage

    args = _plan(
        [line(x, y, x + 300, y) for x in (0, 800) for y in (350, 550)],
        width=200,
        words=[mark("G1", x=400, y=450), mark("G1", x=600, y=450)],
    )
    result = stage.run_stage(*args, judge=lambda _: pytest.fail("幅で決まった対を照会した"))
    (span,) = [row for row in result["records"] if row["対象"] == "梁のスパン"]
    assert set(span["値"]["先に確かめる問い"]) == {r["問いの番号"] for r in result["符号"]}
    assert len(span["値"]["候補の札"]) == 2
    assert [r["番号"] for r in s5_stage._beam_sources(result)] == [span["番号"]]


def test_entering_section_does_not_turn_a_joined_display_length_into_a_beam_length():
    from test_harness_v2_pre16_symbols import _plan
    from test_harness_v2_s4 import line, mark

    dimension = mark("200×400", x=510, y=450)
    args = _plan(
        [line(x, y, x + 300, y) for x in (0, 800) for y in (350, 550)],
        words=[mark("G1", x=500, y=450), dimension],
    )
    args[3]["断面"] = []
    (sign,) = stage.run_stage(*args)["符号"]
    answer = {
        "選んだ": "どれでもない（入力する）",
        "文字": "G1",
        "断面": {
            "幅_mm": 200,
            "せい_mm": 400,
            "原文": dimension["text"],
            "位置_紙pt": dimension["bbox"],
        },
    }
    result = stage.run_stage(*args, answers={sign["問いの番号"]: answer})
    assert any(r["対象"] == "人が確かめた断面" for r in result["records"])
    (revised,) = result["符号"]
    assert revised["状態"] == "仮" and revised["値"].get("内法の長さ_mm") is None
    assert len(revised["値"]["同定した線の対"]["元の対の記録"]) == 2
