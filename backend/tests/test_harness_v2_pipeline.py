import asyncio
import hashlib
import json
import threading

import pytest
from PIL import Image

from src.services.harness_v2.pipeline_ai import (
    MockAnswers,
    PipelineAI,
    RecordedAnswers,
    stage_question,
)
from src.services.harness_v2.question_payload import QUESTION_IDS, Crop, Question, answer_schema


def bridge(transport=None, receipts=()):
    def render(page):
        return Image.new("RGB", (100, 100))

    render.region = lambda page, box, pixels: Image.new("RGB", (pixels, pixels))
    return PipelineAI(
        transport or MockAnswers(),
        render,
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
                "符号": "C1", "符号の文字の向き": "横", "リストの幅_mm": None,
                "対象_紙pt": [20, 20, 24, 22], "切り出し_紙pt": [0, 0, 110, 110],
                "選択肢": ["A", "B", "どれでもない", "不明"],
                "候補": {"A": {"色": "赤"}, "B": {"色": "青"}},
                "重ねる線": [
                    {"答え": "A", "色": "赤", "線_紙pt": [[(3, 3), (9, 3)], [(3, 6), (9, 6)]]},
                    {"答え": "B", "色": "青", "線_紙pt": [[(12, 12), (18, 12)], [(12, 16), (18, 16)]]},
                ],
            },
        ),
        ("S4", "Q12", {"表": [], "門の数": {}}),
        ("S5", "Q8", {"頁": 1, "周辺の文字": ["C1"], "切り出し_紙pt": [0, 0, 70, 70],
                      "対象_紙pt": [1, 1, 10, 10], "赤い枠の大きさ_mm": [90, 90],
                      "寸法が合うリストの部材": [], "リストにある断面の寸法_mm": {}}),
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


@pytest.mark.parametrize(
    ("stage", "qid", "field", "request_data"),
    [
        ("S0", "Q12", "ありえない", {"表": [], "門の数": {}}),
        ("S3", "Q6", "既定", {"資料": {"頁": "p1", "原文": "注記", "範囲_紙pt": [1, 1, 10, 10]}}),
    ],
)
def test_legacy_empty_list_is_received_and_replayed_without_a_human_question(
    stage, qid, field, request_data
):
    old_answer = {field: [], "状態": "不明"}
    raw_response = json.dumps(old_answer, ensure_ascii=False)
    request = {"番号": qid, "型": qid, **request_data}
    old_prompt_hash = None

    async def transport(q, attempt, image, system, user, **kwargs):
        nonlocal old_prompt_hash
        assert set(kwargs["response_schema"]["properties"]) == {field}
        suffix = f'\n判読できない場合は「{field}」を空の一覧にし、「状態」を「不明」にします。'
        old_prompt_hash = hashlib.sha256((system + "\0" + user + suffix).encode()).hexdigest()
        return {"success": True, "raw_response": raw_response, **old_answer}

    with bridge(transport) as ai:
        reply = ai.for_stage(stage)(request)
        saved = ai.receipts[qid]
        assert reply[field] == [] and "失敗" not in reply
        assert saved["AI の問い"]["答え"] == {field: []}
        assert saved["人への問い"] == []
        assert saved["試行"][0]["原文"] == raw_response
        assert len(saved["試行"]) == 1

    saved["試行"][0]["表示文の指紋"] = old_prompt_hash
    with bridge(RecordedAnswers([saved])) as ai:
        assert ai.for_stage(stage)(request) == reply
        assert ai.receipts[qid]["人への問い"] == []


def test_shared_review_records_unverifiable_findings_as_provisional():
    q = Question("Q12", "審査", "受付", "全体", shown={"段の名前": "受付"})
    finding = {"行": "図1", "数字": "100", "合わない相手": "縮尺", "理由": "比較先がない"}

    async def transport(*args, **kwargs):
        return {"success": True, "ありえない": [finding]}

    with bridge(transport) as ai:
        outcome = ai.submit(q).result(timeout=3)
    assert not outcome.review_from
    assert outcome.record["状態"] == "仮" and outcome.record["確かめ"] == "未"
    [question] = outcome.human_questions
    assert question["入力の型"] == "I6" and question["状態"] == "開いている"
    assert question["指摘"] == finding and not question["止める範囲"]


def test_all_answer_schemas_avoid_optional_single_value_fields():
    def check(shape):
        for name, child in shape.get("properties", {}).items():
            if len(child.get("enum", ())) == 1:
                assert name in shape["required"]
            check(child)
        for child in shape.get("anyOf", ()):
            check(child)
        if "items" in shape:
            check(shape["items"])

    for qid in QUESTION_IDS - {"Q11"}:
        check(answer_schema(qid))
    for qid, field in (("Q6", "既定"), ("Q12", "ありえない")):
        schema = answer_schema(qid)
        assert set(schema["properties"]) == set(schema["required"]) == {field}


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


@pytest.mark.parametrize("review_failed", [False, True])
def test_intake_stores_review_and_keeps_just_the_answered_question_closed(
    tmp_path, monkeypatch, review_failed
):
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
        if review_failed:
            return {"success": False, "error_code": "審査の資料が足りない"}
        return {
            "success": True,
            "ありえない": [
                {"行": f"行{i}", "数字": str(i), "合わない相手": "寸法", "理由": "根拠を確かめる"}
                for i in (1, 2)
            ],
        }

    args = "S0", pdf, original / receipt["path"], out
    first = pipeline.run_stage(*args, transport=transport)
    expected_open = 1 if review_failed else 2
    assert first["人への問い"] == expected_open
    assert first["内訳"]["Q12"]["段の記録に入った答え"] == int(not review_failed)
    before = pipeline.read_json(out / "S0.json")
    assert first["門"] == "仮で進める"
    assert all(q["入力の型"] == "I6" and q["状態"] == "開いている" for q in before["questions"])
    monkeypatch.setattr(s0_intake, "default_word_reader", lambda *args: {1: []})
    assert pipeline.run_stage("S1", *args[1:])["段"] == "S1"
    selected = before["questions"][0]["番号"]
    submitted = {selected: {"選んだ": "このままでよい", "理由": "原図を確認した"}}
    pipeline.run_stage(*args, transport=transport, answers=submitted)
    third = pipeline.run_stage(*args, transport=transport)
    assert third["人への問い"] == expected_open - 1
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


def test_s6_uses_common_review_port():
    with bridge() as ai:
        answer = ai.for_stage("S6")({"型": "Q12", "番号": "Q12-S6", "表": []})
    assert answer["ありえない"] == []
    assert answer["送信回数"] == 1
    assert ai.receipts["Q12-S6"]["記録"]["手"] == "6-門"


def test_q13_standard_dimensions_and_labels_are_kept_without_asking():
    from src.services.harness_v2.s2_notes import read_notes

    with bridge() as ai:
        result = read_notes(
            [],
            [
                {
                    "番号": "数字",
                    "頁": "p1",
                    "原文": "150",
                    "寸法の文字_mm": 150,
                    "範囲_紙pt": [1, 1, 9, 9],
                    "棚": "標準図の棚",
                },
                {
                    "番号": "文",
                    "頁": "p1",
                    "原文": "壁は打ち放しとする。",
                    "範囲_紙pt": [1, 20, 70, 28],
                    "棚": "標準図の棚",
                },
            ],
            judge=ai.for_stage("S2"),
        )
    assert set(ai.receipts) == {"Q13-文"}
    assert {r["対象"] for r in result["records"]} == {"数字", "文"}
    assert result["records"][0]["値"]["行き先"] == "8-2b"


def test_q13_can_return_separate_sentences_from_one_paragraph():
    from src.services.harness_v2.s2_notes import _note_check

    source = {"原文": "壁は打ち放しとする。 床は対象外とする。"}
    answer = {
        "決まり": [
            {"原文": part, "種類": "関係しない", "中身": {"単位": None, "値": ""}}
            for part in ("壁は打ち放しとする。", "床は対象外とする。")
        ]
    }
    assert _note_check(source, answer) is None


def test_review_carries_numeric_results_and_checks_without_raw_records():
    from src.services.harness_v2.pipeline_ai import review_material

    previous = {"S5": {"結果": [{"行": "梁1", "値": {"長さ_mm": 1000}}], "検算": []}}
    request = {
        "型": "Q12",
        "表": [
            {
                "行": "壁1",
                "値": {
                    "厚さ_mm": 180,
                    "文字": ["原図の文字"],
                    "形": [[0, 0], [0, 1]],
                },
            }
        ],
        "検算": [{"行": "壁1", "数字": "180", "何": "厚さ"}],
    }
    result = review_material(request, previous, "S6")
    assert result["前段の結果"] == previous
    assert result["表"] == [{"行": "壁1", "値": {"厚さ_mm": 180}}]
    assert result["検算"] == request["検算"]


def test_joinery_q5_can_read_a_known_but_unreadable_cell():
    from src.services.harness_v2 import ai_roles, s0_intake, s6_details

    raw = s0_intake.PageRaw(1, (100, 100))
    seen = []

    async def answer(q, attempt, image, system, user, **kwargs):
        seen.append(q.shown)
        assert ai_roles._read("Q5-transcription.md") in user
        assert ai_roles.spec("Q5")["prompt"].splitlines()[-1] not in user
        return {"success": True, "幅": None, "せい": None, "見えた文字": "1200", "根拠": "升目"}

    with bridge(answer) as ai:
        text, receipt = s6_details.read_joinery_cell(
            raw, "AW1", "幅", (1, 1, 12, 12), ai.for_stage("S6")
        )
    assert text == "1200"
    assert seen == [{"符号": "AW1", "列の見出し": "幅"}]
    assert receipt["型"] == "Q5"


def test_q14_uses_both_original_crops():
    request = {
        "型": "Q14",
        "番号": "Q14-建具",
        "見せる図": {"頁": 1, "bbox_紙pt": [1, 1, 30, 30]},
        "壁の切り出し": {"頁": 2, "bbox_紙pt": [30, 30, 40, 50]},
        "資料": {"幅": "1200", "高さ": "2100", "記号の頭の字": "AW"},
    }
    q = stage_question("S6", request)
    assert [crop.page for crop in q.crops] == [1, 2]
    assert q.literal == request["資料"]


def test_intake_replacement_keeps_added_pdf_addressable_as_its_own_original(tmp_path):
    from io import BytesIO

    from pypdf import PdfWriter

    from src.services.harness_v2 import pipeline
    from src.services.harness_v2 import s0_intake as s0

    def pdf(width):
        writer = PdfWriter()
        writer.add_blank_page(width, 100)
        stream = BytesIO()
        writer.write(stream)
        return stream.getvalue()

    original = tmp_path / "original.pdf"
    added = tmp_path / "replacement.pdf"
    original.write_bytes(pdf(100))
    added.write_bytes(pdf(110))
    sha = s0.ledger_entry(original.name, original.read_bytes())["sha256"]
    question = s0.question(
        "replace",
        "画像だけの頁",
        "p1",
        "差し替えますか",
        "画像のみ",
        where={"ファイル": original.name, "sha256": sha, "頁": 1, "部分": "頁全体"},
    )
    inputs, answers, _ = pipeline.replace_intake_inputs(
        [("A", original)],
        {"items": [{"questions": [question], "records": [], "result": None}]},
        {"A": {"replace": {"差し替え": str(added)}}},
    )
    assert [path for _, path in inputs] == [original, added]
    assert inputs[1][0].startswith("A-replacement-")
    assert (
        answers[0]["差し替えの sha256"] == s0.ledger_entry(added.name, added.read_bytes())["sha256"]
    )
    assert question["状態"] == "閉じた"


def test_confirmed_note_reaches_only_the_matching_list_paragraph():
    from src.services.harness_v2 import s2_foundation, s3_stage

    confirmed = {
        "種類": "注記",
        "言い回し": "関係しない注記",
        "状態": "確定",
        "根拠の記録": "土台の記録",
        "意味": [{"種類": "関係しない", "原文": "関係しない注記"}],
    }
    dictionary = s2_foundation.list_note_meanings({"確定した辞書": [confirmed]})
    sources = [
        {"番号": f"注記-{i}", "原文": text, "頁": "p1", "注記の範囲": True}
        for i, text in enumerate(("関係しない注記", "別の注記"))
    ]
    with bridge() as ai:
        output = s3_stage.read_defaults(sources, [], judge=ai.for_stage("S3"), meanings=dictionary)
    assert len(ai.receipts) == 1
    by_number = {r["番号"]: r for r in output["records"]}
    assert "土台の記録" in by_number["S3-注記-0-default"]["頼った値"]
    assert by_number["S3-注記-0-default"]["値"]["対象外"] is True


def test_human_rerun_keeps_unaffected_change_history_timestamp():
    from src.services.harness_v2.pipeline import _keep_answer_history

    original = {
        "番号": "別の断面",
        "値": {"幅": 300},
        "状態": "確定",
        "出どころ": "検算",
        "差し替え": {"前の値": {"幅": 250}, "前の状態": "仮", "時刻": "2026-12-01T00:00:00Z"},
    }
    regenerated = {**original, "差し替え": {**original["差し替え"], "時刻": "2026-12-01T01:00:00Z"}}
    corrected = {
        **original,
        "値": {"幅": 350},
        "差し替え": {**original["差し替え"], "時刻": "2026-12-01T01:00:00Z"},
    }
    old = {"records": [original]}
    result = {"records": [regenerated]}
    _keep_answer_history(result, old, {}, {"別の問い": {"選んだ": "対象外"}})
    assert regenerated == original
    _keep_answer_history({"records": [corrected]}, old, {}, {})
    assert corrected["差し替え"]["時刻"] == "2026-12-01T01:00:00Z"
