import asyncio
import threading

from PIL import Image

from src.services.harness_v2.pipeline_ai import (
    MockAnswers,
    PipelineAI,
    RecordedAnswers,
    stage_question,
)
from src.services.harness_v2.question_payload import Crop, Question


def bridge(transport=None, receipts=()):
    return PipelineAI(
        transport or MockAnswers(),
        lambda _: Image.new("RGB", (100, 100)),
        {1: (100, 100)},
        receipts=receipts,
    )


def test_stage_receivers_use_their_actual_request_shapes():
    requests = [
        ("S0", "Q12", {"表": [], "門の数": {}}),
        ("S1", "Q2", {"頁": 1, "図名": "図", "照らす文字": ["図"], "表題欄の範囲": [1, 1, 10, 10]}),
        ("S1", "Q16", {"頁": 1, "図名": "下階伏図", "前後の図と高さの根拠": []}),
        (
            "S2",
            "Q3",
            {"頁": "p1", "図": "図1", "両隣": ["A1", "A3"], "切り出し_pt": [1, 1, 10, 10]},
        ),
        ("S2", "Q4", {"頁": "p1", "文字": "工区", "選択肢": ["A2"]}),
        ("S2", "Q13", {"資料": {"頁": "p1", "原文": "注記", "範囲_紙pt": [1, 1, 10, 10]}}),
        ("S2", "Q15", {"資料": {"頁": "p1", "種類": "実線", "範囲_紙pt": [1, 1, 10, 10]}}),
        (
            "S3",
            "Q5",
            {
                "符号": ["C1"],
                "列の見出し": "断面",
                "見せる図": {"頁": "p1", "bbox_pt": [1, 1, 10, 10]},
            },
        ),
        ("S3", "Q6", {"資料": {"頁": "p1", "原文": "注記", "範囲_紙pt": [1, 1, 10, 10]}}),
        (
            "S4",
            "Q7",
            {
                "番号": "Q7-C1",
                "頁": 1,
                "問い": '文字 "C1"',
                "切り出し_紙pt": [1, 1, 30, 30],
                "重ねる線": [
                    {"色": "赤", "線_紙pt": [[(3, 3), (9, 3)], [(3, 6), (9, 6)]]},
                    {"色": "青", "線_紙pt": [[(12, 12), (18, 12)], [(12, 16), (18, 16)]]},
                ],
            },
        ),
        ("S4", "Q12", {"表": [], "門の数": {}}),
        ("S5", "Q8", {"頁": 1, "周辺の文字": ["C1"], "切り出し_紙pt": [1, 1, 10, 10]}),
        ("S5", "Q12", {"表": [], "門の数": {}}),
    ]
    with bridge() as ai:
        for stage, qid, request in requests:
            number = request.get("番号", f"{stage}-{qid}")
            native = ai.for_stage(stage)
            native({"番号": number, "型": qid, **request})
            saved = ai.receipts[number]
            assert saved["記録"]["段"] == stage
            assert saved["指示文"]["型"] == qid
            assert len(saved["試行"]) == 1
            assert "原文" in saved["試行"][0]
            assert stage_question(stage, {"番号": number, "型": qid, **request}).step


def test_stage_retries_and_provider_order_are_correlated_by_question_number():
    counts = {}
    release = threading.Event()

    async def answer(question, attempt, image, system, user, **kwargs):
        counts[question.number] = counts.get(question.number, 0) + 1
        if question.number == "遅い":
            if attempt == 1:
                return {"success": True, "raw_response": "{}"}
            while not release.is_set():
                await asyncio.sleep(0.001)
            return {"success": True, "名前": "A2", "根拠": "読めた"}
        release.set()
        return {"success": True, "名前": "B2", "根拠": "読めた"}

    def request(number, axis):
        return {
            "型": "Q3",
            "番号": number,
            "頁": 1,
            "切り出し_pt": [1, 1, 10, 10],
            "両隣": [f"{axis}1", f"{axis}3"],
        }

    with bridge(answer) as ai:
        slow = ai.submit(stage_question("S2", request("遅い", "A")), native=True)
        quick = ai.submit(stage_question("S2", request("早い", "B")), native=True)
        assert quick.result(timeout=3).ai_question["答え"]["名前"] == "B2"
        assert slow.result(timeout=3).ai_question["答え"]["名前"] == "A2"
        ai.for_stage("S2")({**request("遅い", "A"), "試行": 2})
        assert counts == {"遅い": 2, "早い": 1}
        assert ai.receipts["遅い"]["試行"][0]["原文"] == "{}"


def test_pending_answer_survives_restart_and_only_recalculates_dependents():
    def question(number):
        return Question(
            "Q3", number, number, "図1", (Crop(1, (1, 1, 10, 10)),), shown={"左": "A1", "右": "A3"}
        )

    with bridge(MockAnswers("unknown")) as ai:
        ai.submit(question("問1")).result(timeout=3)
        ai.submit(question("問2")).result(timeout=3)
        saved = list(ai.receipts.values())

    with bridge(receipts=saved) as ai:
        values = {number: row["記録"] for number, row in ai.receipts.items()}
        values["計算"] = {"番号": "計算", "頼った値": ["問1"], "値": None}
        original = values["問2"].copy()
        changed = []

        def recalculate(number, book):
            changed.append(number)
            return {**book[number], "値": book["問1"]["値"]}

        ai.confirm("問1-human", "A2", "確認した人", values, recalculate)
        assert changed == ["計算"]
        assert values["計算"]["値"] == "A2"
        assert values["問2"] == original
        assert ai.receipts["問1"]["人への問い"][0]["状態"] == "閉じた"
        assert ai.receipts["問2"]["人への問い"][0]["状態"] == "開いている"


def test_recorded_answers_are_replayed_by_number_and_attempt():
    q = Question("Q12", "審査", "受付", "全体", shown={"段の名前": "受付"})
    with bridge(MockAnswers("malformed")) as ai:
        ai.submit(q).result(timeout=3)
        saved = list(ai.receipts.values())
    with bridge(RecordedAnswers(saved)) as ai:
        outcome = ai.submit(q).result(timeout=3)
        assert outcome.record["状態"] == "確定"
        assert len(ai.receipts["審査"]["試行"]) == 2
        assert ai.receipts["審査"]["試行"][1]["答え"]["ありえない"] == []


def test_grid_receives_one_shape_retry_and_applies_the_checked_name():
    from src.services.harness_v2 import s2_grid

    async def transport(q, attempt, image, system, user, **kwargs):
        if attempt == 1:
            return {"success": True, "raw_response": "{broken"}
        return {"success": True, "名前": "A2", "根拠": "丸の中"}

    with bridge(transport) as ai:
        result = s2_grid.ask_q3(
            ai.for_stage("S2"),
            {
                "型": "Q3",
                "番号": "Q3-丸",
                "頁": "p1",
                "図": "図1",
                "両隣": ["A1", "A3"],
                "切り出し_pt": [2, 2, 9, 9],
            },
            "A1",
            "A3",
        )
        assert result["名前"] == "A2"
        assert result["結果"] == "通った"
        assert len(result["試行"]) == 1
        assert [row["成功"] for row in ai.receipts["Q3-丸"]["試行"]] == [False, True]


def test_intake_stores_review_and_keeps_just_the_answered_question_closed(tmp_path):
    import hashlib
    import json

    from src.services.harness_v2 import pipeline, s0_intake

    contents = b"test input for the saved-intake route"
    sha = hashlib.sha256(contents).hexdigest()
    original = tmp_path / "intake"
    original.mkdir()
    pdf = original / "drawing.pdf"
    pdf.write_bytes(contents)
    receipt = s0_intake.save_truth(
        {"source_sha256": sha, "pages": [{"page": 1, "size_pt": [100, 100], "figures": []}]},
        original,
    )
    (original / "questions.json").write_text("[]")
    record = s0_intake.make_record(
        f"S0-{sha[:12]}-gate",
        "受付の門",
        {},
        "仮",
        "線",
        ["D55"],
        "試験",
    )
    (original / "records.jsonl").write_text(json.dumps(record) + "\n")
    out = tmp_path / "out"
    out.mkdir()
    invoked = []

    async def transport(q, attempt, image, system, user, **kwargs):
        invoked.append(q.number)
        return {
            "success": True,
            "ありえない": [
                {"行": f"行{i}", "数字": str(i), "合わない相手": "寸法", "理由": "根拠を確かめる"}
                for i in (1, 2)
            ],
        }

    args = "S0", pdf, original / receipt["path"], out
    first = pipeline.run_stage(*args, transport=transport)
    assert first["人への問い"] == 2
    assert first["内訳"]["Q12"]["段の記録に入った答え"] == 1
    before = pipeline.read_json(out / "S0.json")
    selected = before["questions"][0]["番号"]
    submitted = {selected: {"選んだ": "このままでよい", "理由": "原図を確認した"}}
    pipeline.run_stage(*args, transport=transport, answers=submitted)
    third = pipeline.run_stage(*args, transport=transport)
    assert third["人への問い"] == 1
    after = pipeline.read_json(out / "S0.json")
    assert [q["番号"] for q in after["questions"] if q["状態"] == "閉じた"] == [selected]
    assert invoked == [f"Q12-S0-{sha[:12]}"]


def test_grid_reread_has_a_distinct_crop_and_keeps_a_disagreement_open():
    from src.services.harness_v2 import s2_grid

    sent = []

    async def transport(q, attempt, image, system, user, **kwargs):
        sent.append((q.qid, user))
        return {"success": True, "名前": "A5" if q.qid == "Q3" else "A2", "根拠": "丸の中"}

    with bridge(transport) as ai:
        result = s2_grid.ask_q3(
            ai.for_stage("S2"),
            {
                "型": "Q3",
                "番号": "Q3-丸",
                "頁": "p1",
                "図": "図1",
                "両隣": ["A1", "A3"],
                "切り出し_pt": [10, 10, 20, 20],
            },
            "A1",
            "A3",
        )
        assert result["結果"] == "通らない"
        assert [qid for qid, _ in sent] == ["Q3", "Q11"]
        assert "A5" not in sent[1][1]
        first, second = (ai.receipts[f"{qid}-丸"] for qid in ("Q3", "Q11"))
        assert first["試行"][0]["資料の指紋"] != second["試行"][0]["資料の指紋"]
        assert second["人への問い"][0]["状態"] == "開いている"
