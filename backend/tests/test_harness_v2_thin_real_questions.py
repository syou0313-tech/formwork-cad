"""図面と外部 API を使わず、15 種類の受け渡しを確かめる。"""

import asyncio
import io
import json
from dataclasses import replace
from decimal import Decimal

import pytest
from PIL import Image

from src.services.ai_spend import CostLimitReached
from src.services.harness_v2.pipeline_ai import stage_question
from src.services.harness_v2.question_flow import Crop, Question, QuestionFlow, QuestionLedger

HIDDEN = "確かめ用の値は送らない"
REASONS = {"根拠": "左上の文字"}
CASES = {
    "Q2": (
        {"役目": "床伏図・梁伏図", "図名の文字": "床伏図", **REASONS},
        "仮",
        {"図名の文字": "床伏図"},
    ),
    "Q3": ({"名前": "X2", **REASONS}, "確定", {}),
    "Q4": ({"境": [{"通り芯": "X2", "両側": ["A", "B"]}], **REASONS}, "仮", {}),
    "Q5": (
        {"幅": 450, "せい": 500, "見えた文字": "450×500", **REASONS},
        "確定",
        {"見えた文字": "450×500"},
    ),
    "Q6": (
        {
            "既定": [
                {
                    "部材": "小梁",
                    "範囲": "同階",
                    "符号": "B1",
                    "断面": None,
                    "原文": "同階の小梁はB1",
                }
            ]
        },
        "仮",
        {},
    ),
    "Q7": ({"梁である候補": ["A"], **REASONS, "答え": "A"}, "確定", {}),
    "Q8": ({"種類": "柱", "近くの文字": "C1", **REASONS}, "確定", {"近くの文字": "C1"}),
    "Q9": ({"端": "1", **REASONS}, "確定", {}),
    "Q10": (
        {"天端": "2FL", "下端": "2FL-500", "せい": None, **REASONS},
        "確定",
        {"天端": "2FL", "下端": "2FL-500"},
    ),
    "Q11": ({"名前": "X2", **REASONS}, "確定", {}),
    "Q12": ({"ありえない": []}, "確定", {}),
    "Q13": (
        {
            "決まり": [
                {
                    "種類": "高さの既定",
                    "中身": {"対象": "梁", "値": "500", "単位": "mm"},
                    "範囲": "同階",
                    "原文": "同階の梁は500mm",
                    "読み方の候補": [],
                }
            ]
        },
        "仮",
        {},
    ),
    "Q14": (
        {
            "種類": "窓",
            "床まで届く": False,
            "幅": "900",
            "高さ": "1,000",
            "記号の頭の字": "W",
            "読み方の候補": [],
            **REASONS,
        },
        "仮",
        {"幅": "900", "高さ": "1,000", "記号の頭の字": "W"},
    ),
    "Q15": (
        {
            "意味": "下に隠れた部材（下がり梁・地中梁など）",
            "2本線": True,
            "近くの符号": "B1",
            **REASONS,
        },
        "仮",
        {"近くの符号": "B1"},
    ),
    "Q16": ({"言い回し": "二層", "階": "2階", **REASONS}, "仮", {}),
}

UNKNOWN = {
    "Q2": {"役目": "不明", "図名の文字": "", **REASONS},
    "Q3": {"名前": "不明", **REASONS},
    "Q4": {"境": "不明", **REASONS},
    "Q5": {"幅": None, "せい": None, "見えた文字": "", **REASONS},
    "Q6": {"既定": [], "状態": "不明"},
    "Q7": {"梁である候補": [], **REASONS, "答え": "不明"},
    "Q8": {"種類": "不明", "近くの文字": "", **REASONS},
    "Q9": {"端": "不明", **REASONS},
    "Q10": {"天端": None, "下端": None, "せい": None, **REASONS},
    "Q11": {"名前": "不明", **REASONS},
    "Q12": {"ありえない": [], "状態": "不明"},
    "Q13": {
        "決まり": [
            {
                "種類": "不明",
                "中身": {"対象": "", "値": "", "単位": None},
                "範囲": "",
                "原文": "同階の梁は500mm",
                "読み方の候補": ["上端", "下端"],
            }
        ]
    },
    "Q14": {
        "種類": "不明",
        "床まで届く": None,
        "幅": "900",
        "高さ": "1,000",
        "記号の頭の字": "W",
        "読み方の候補": [],
        **REASONS,
    },
    "Q15": {"意味": "不明", "2本線": False, "近くの符号": None, **REASONS},
    "Q16": {"言い回し": "", "階": "不明", **REASONS},
}

CHECKS = {
    "Q2": {"page_row": {"図番": "T-02"}, "neighbours": []},
    "Q3": {},
    "Q4": {},
    "Q5": {"plan_mm": {"幅": 451, "せい": 500}},
    "Q6": {"symbols": ["B1"]},
    "Q8": {"beam_ends_supported": True, "box_mm": [450, 500], "list_sizes_mm": {"柱": [450, 500]}},
    "Q9": {"lengths_mm": {"1": 3010}, "dimension_mm": 3000},
    "Q10": {"levels_mm": {"2FL": 3000, "2FL-500": 2500}, "list_depth_mm": 500},
    "Q13": {"units": {"500": ["mm"]}, "ranges": ["同階"]},
    "Q14": {"plan_count": 2, "schedule_count": 2},
    "Q15": {"symbols": [], "line_kind": "破線"},
    "Q16": {"confirmed_floor": None},
}
SHOWN = {
    "Q3": {"左": "X1", "右": "X3"},
    "Q4": {"通り芯": ["X2"]},
    "Q5": {"符号": "C1", "列の見出し": "断面"},
    "Q6": {"原文": "同階の小梁はB1"},
    "Q8": {
        "周辺の文字": ["C1"],
        "赤い枠の大きさ_mm": [450, 500],
        "寸法が合うリストの部材": [{"種類": "柱", "寸法_mm": [450, 500]}],
        "リストにある断面の寸法_mm": {"柱": [[450, 500]]},
    },
    "Q9": {"符号": "B1", "向き": "左"},
    "Q10": {"符号": "B1"},
    "Q12": {"段の名前": "土台", "表": [{"寸法": 450}], "検算": []},
    "Q13": {"原文": "同階の梁は500mm"},
    "Q16": {"図名": "二層伏図", "図番の並び": [], "高さの文字": []},
}


class Fake:
    def __init__(self, ledger, answers, *, bound="0"):
        self.ledger = ledger
        self.answers = iter(answers)
        self.requests = []
        self.bound = Decimal(bound)

    async def analyze_with_prompt(self, image, system, user, **options):
        try:
            cost = await self.ledger.reserve("claude-sonnet-5-5", self.bound)
        except CostLimitReached:
            return {"success": False, "error_code": "E_AI_COST_LIMIT"}
        self.requests.append((image, system, user, options["response_schema"]))
        await cost.settle({"input_tokens": 100, "output_tokens": 100})
        return {"success": True, **next(self.answers)}


def request(qid):
    if qid == "Q7":
        candidates = {
            "A": {"色": "赤", "向き": "横", "幅_mm": 450, "長さ_mm": 4500, "長さは幅の何倍": 10},
            "B": {"色": "青", "向き": "横", "幅_mm": 300, "長さ_mm": 4500, "長さは幅の何倍": 15},
        }
        q = stage_question("S4", {
            "型": "Q7", "番号": "t-1", "頁": 1, "頼った値": ["source"], "符号": "B1",
            "符号の文字の向き": "横", "リストの幅_mm": 450, "対象_紙pt": [50, 50, 60, 60],
            "切り出し_紙pt": [0, 0, 110, 110], "候補": candidates,
            "選択肢": ["A", "B", "どれでもない", "不明"], "線を共有する候補": [],
            "重ねる線": [
                {"答え": "A", "色": "赤", "線_紙pt": [[(10, 35), (100, 35)], [(10, 44), (100, 44)]]},
                {"答え": "B", "色": "青", "線_紙pt": [[(10, 70), (100, 70)], [(10, 76), (100, 76)]]},
            ],
        })
        return replace(q, checks={**q.checks, "private": HIDDEN})
    origin = "Q3" if qid == "Q11" else qid
    box = (20, 20, 50, 45)
    crops = (Crop(1, box),)
    if origin == "Q2":
        crops = (Crop(1, None), *crops)
    elif origin == "Q14":
        crops = (Crop(1, box), Crop(2, box))
    elif origin in {"Q12", "Q16"}:
        crops = ()
    elif origin == "Q8":
        crops = (Crop(1, (0, 0, 70, 70), marks=((25, 24, 36, 34),)),)
    elif origin in {"Q9", "Q10", "Q15"}:
        crops = (Crop(1, box, marks=((25, 24, 36, 30), (38, 30, 45, 40))),)
    reread = tuple(Crop(c.page, (10, 10, 70, 65), c.marks) if c.box_pt else c for c in crops)
    if origin == "Q8":
        reread = (Crop(1, (0, 0, 112, 112), crops[0].marks),)
    return Question(
        qid,
        "t-1",
        "対象",
        "T-01",
        crops=crops,
        reread_crops=reread,
        shown=SHOWN.get(origin, {}),
        checks={**CHECKS.get(origin, {}), "private": HIDDEN},
        literal=CASES[qid][2],
        origin="Q3" if qid == "Q11" else None,
        previous=CASES["Q3"][0] if qid == "Q11" else None,
        depends=("source",),
    )


def run(qid, answers, *, cap="5", bound="0"):
    ledger = QuestionLedger(Decimal(cap))
    fake = Fake(ledger, answers, bound=bound)

    def render(page):
        return Image.new("RGB", (200, 200), "white")

    render.region = lambda page, box, pixels: Image.new("RGB", (pixels, pixels), "white")
    sizes = {1: (200, 200) if qid in {"Q7", "Q8"} else (100, 100), 2: (100, 100)}
    flow = QuestionFlow(fake, ledger, render, sizes)
    result = asyncio.run(flow.ask(request(qid)))
    return result, fake, ledger


@pytest.mark.parametrize("qid", CASES)
@pytest.mark.parametrize("mode", ["valid", "retry", "broken", "unknown", "budget"])
def test_every_question(qid, mode):
    answer, state, _ = CASES[qid]
    answers = {
        "valid": [answer],
        "retry": [{}, answer],
        "broken": [{}, {}, answer],
        "unknown": [UNKNOWN[qid]],
        "budget": [],
    }[mode]
    result, fake, ledger = run(qid, answers, bound="6" if mode == "budget" else "0")
    assert (
        len(fake.requests) == {"valid": 1, "retry": 2, "broken": 2, "unknown": 1, "budget": 0}[mode]
    )
    assert result.ai_question["状態"] == "閉じた"
    if mode in {"valid", "retry"}:
        assert result.record["状態"] == state
        assert result.record["AI の答え"] == answer
        assert result.record["出どころ"] == f"AI:{qid}"
        assert result.record["頼った値"] == ["source"]
        image, system, user, schema = fake.requests[0]
        assert HIDDEN not in user
        assert "決まり:" in system and schema
        assert (image is None) == (qid in {"Q12", "Q16"})
        if image:
            assert Image.open(io.BytesIO(image)).format == "PNG"
        if qid == "Q7":
            with Image.open(io.BytesIO(image)) as frame:
                assert frame.size == (1100, 1100)
                colors = {color for _, color in frame.getcolors(frame.width * frame.height)}
                assert {(230, 0, 0), (0, 90, 255), (255, 0, 200)} <= colors
            assert schema["properties"]["梁である候補"]["items"]["enum"] == ["A", "B"]
        if qid == "Q8":
            with Image.open(io.BytesIO(image)) as frame:
                assert frame.size == (1000, 1000)
                assert (255, 0, 0) in frame.getdata()
            assert json.dumps(SHOWN["Q8"], ensure_ascii=False) in user
        if state == "仮":
            assert result.human_questions
    elif mode == "unknown" and qid in {"Q6", "Q12"}:
        field = "既定" if qid == "Q6" else "ありえない"
        assert result.record["状態"] == "確定"
        assert result.record["値"] == []
        assert result.record["AI の答え"] == {field: []}
        assert not result.human_questions
        assert json.loads(ledger.calls[0]["原文"]) == UNKNOWN[qid]
    else:
        assert result.human_questions
        assert result.record["状態"] != "確定"
    if mode == "retry":
        assert fake.requests[0] == fake.requests[1]
        assert ledger.calls[0]["壊れた答え"] == {}
    if mode == "budget":
        assert ledger.stopped and ledger.spent == 0


def test_unknown_opening_type_still_has_to_echo_the_document_dimensions():
    invalid = {**UNKNOWN["Q14"], "幅": ""}
    result, fake, ledger = run("Q14", [invalid, UNKNOWN["Q14"]])
    assert len(fake.requests) == 2
    assert ledger.calls[0]["壊れた答え"] == invalid
    assert result.record["AI の答え"] == UNKNOWN["Q14"]
    assert result.record["状態"] != "確定"
    assert result.human_questions


def test_reread_is_blind_and_disagreement_goes_to_a_person():
    bad = {"名前": "Y7", **REASONS}
    reread = {"名前": "X2", "根拠": "別の位置"}
    result, fake, ledger = run("Q3", [bad, reread])
    assert [call["型"] for call in ledger.calls] == ["Q3", "Q11"]
    assert fake.requests[0][0] != fake.requests[1][0]
    assert fake.requests[0][2] == fake.requests[1][2]
    assert "Y7" not in fake.requests[1][2]
    assert result.record["状態"] == "不明"
    assert result.record["AI の答え"] == bad
    assert result.reread_record["AI の答え"] == reread
    assert result.human_questions


def test_confirm_recomputes_only_transitive_dependents():
    ledger = QuestionLedger()
    flow = QuestionFlow(Fake(ledger, [CASES["Q16"][0]]), ledger, None, {})
    q = request("Q16")
    result = asyncio.run(flow.ask(q))
    got = []

    def recalculate(number, records):
        got.append(number)
        return {**records[number], "値": records[q.number]["値"]}

    book = {
        q.number: result.record,
        "dependent": {"番号": "dependent", "頼った値": [q.number]},
        "last": {"番号": "last", "頼った値": ["dependent", q.number]},
        "unrelated": {"番号": "unrelated", "頼った値": ["source"]},
    }
    fixed = flow.confirm(result, "2階", "確認者", book, recalculate)
    assert fixed["状態"] == "確定"
    assert fixed["差し替え"]["前の値"] == result.record["値"]
    assert got == ["dependent", "last"]
    assert result.human_questions[0]["状態"] == "閉じた"
    assert result.candidates[0]["状態"] == "確定"


def test_review_recalculates_the_named_fact_and_keeps_the_finding_scope():
    from dataclasses import replace

    a = {"行": "row", "数字": "20", "合わない相手": "せい", "理由": "差がある"}
    unsupported = {**a, "合わない相手": "別の決まり"}
    disproved = {**a, "行": "row2"}
    no_number = {**unsupported, "数字": "不明"}
    facts = [
        {
            "行": "row",
            "数字": "20",
            "何": "せい",
            "計算値": 20,
            "照合値": 25,
            "原因の段": "S3",
            "止める範囲": "row",
        },
        {"行": "row2", "数字": "20", "何": "せい", "計算値": 20, "照合値": 20},
    ]
    ledger = QuestionLedger()
    flow = QuestionFlow(
        Fake(ledger, [{"ありえない": [a, unsupported, disproved, no_number]}]), ledger, None, {}
    )
    q = replace(request("Q12"), checks={"review_facts": facts})
    result = asyncio.run(flow.ask(q))
    assert [item["確かめ"] for item in result.findings] == ["通った", "未", "通らない"]
    assert [item["指摘"] for item in result.findings] == [a, unsupported, disproved]
    assert result.record["AI の答え"]["ありえない"] == [a, unsupported, disproved, no_number]
    assert result.review_from == "S3"
    assert result.findings[0]["検算"]["止める範囲"] == "row"
    assert len(result.human_questions) == 1


def test_hidden_pair_has_a_shelf_record_and_the_double_line_is_checked():
    from dataclasses import replace

    def apply(answer):
        ledger = QuestionLedger()
        flow = QuestionFlow(
            Fake(ledger, [answer, answer]),
            ledger,
            lambda _: Image.new("RGB", (200, 200), "white"),
            {1: (100, 100)},
        )
        q = request("Q15")
        q = replace(q, checks={**q.checks, "dashed_pair": True})
        return asyncio.run(flow.ask(q))

    good = apply(CASES["Q15"][0])
    assert good.shelves[0]["仮置き"]["使う段の手"] == "8-2"
    assert good.shelves[0]["頼った値"] == ["t-1"]
    bad = apply({**CASES["Q15"][0], "2本線": False})
    assert bad.human_questions and bad.record["状態"] == "不明"
    assert bad.shelves


def test_unknown_usage_retains_maximum_reservation_before_the_next_call():
    async def call():
        ledger = QuestionLedger(Decimal("1"))
        attempt = await ledger.reserve("claude-sonnet-5-5", Decimal("0.6"))
        await attempt.unknown()
        with pytest.raises(CostLimitReached):
            await ledger.reserve("claude-sonnet-5-5", Decimal("0.5"))
        assert ledger.reserved == 0 and ledger.uncertain == Decimal("0.6")

    asyncio.run(call())


def test_confirm_rejects_an_invalid_section():
    result, _, ledger = run("Q5", [UNKNOWN["Q5"]])
    flow = QuestionFlow(None, ledger, None, {})
    before = {"t-1": result.record}
    with pytest.raises(ValueError):
        flow.confirm(result, "断面なし", "確認者", before, lambda _, __: {})
    assert result.human_questions[0]["状態"] == "開いている"
    assert before["t-1"]["状態"] == "仮"
