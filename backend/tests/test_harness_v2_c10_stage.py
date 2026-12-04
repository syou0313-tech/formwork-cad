from datetime import datetime, timedelta, timezone

import pytest

from src.services.harness_v2 import gates, s0_intake, s10_stage


def record(number, stage="S4", *, state="仮", question=None, refs=(), page="P1", value=None):
    row = s0_intake.make_record(
        number,
        number,
        {"寸法_mm": None} if value is None else value,
        state,
        "文字",
        ("D19",),
        "寸法を確認する",
        page=page,
        depends=refs,
        question=question,
        check="通った" if state == "確定" else "未",
    )
    return s0_intake.complete_record({**row, "段": stage})[0]


def inquiry(number, target, *, form="I1", page="P1", stage="S4", **extra):
    return {
        "番号": number,
        "段": stage,
        "対象": target,
        "頁": page,
        "入力の型": form,
        "理由": "寸法を確認する",
        "状態": "開いている",
        "答え": None,
        "候補": [100, 200],
        "推奨": 100,
        **extra,
    }


def run(rows=(), questions=(), *, reviewer=lambda _: {"ありえない": []}, **kwargs):
    return s10_stage.run_stage(
        {},
        {},
        {"records": rows, "questions": questions},
        {},
        {},
        {},
        {},
        {},
        reviewer=reviewer,
        **kwargs,
    )


def test_groups_items_with_shared_answer_and_keeps_each_crop():
    rows = [
        record("a", question="q1"),
        record("b", question="q2"),
        record("c", page="P2", question="q3"),
    ]
    questions = [
        inquiry("q1", "a", まとめる範囲="共通寸法", 見せる図=[{"頁": "P1", "bbox_紙pt": [1, 2, 3, 4]}]),
        inquiry("q2", "b", まとめる範囲="共通寸法", 見せる図=[{"頁": "P1", "bbox_紙pt": [2, 3, 4, 5]}]),
        inquiry("q3", "c", page="P2"),
    ]
    result = run(rows, questions)
    assert result["測定"]["束ねる前の人への問い"] == 3
    assert result["測定"]["人への問い"] == 2
    bundle = next(q for q in result["questions"] if "項目" in q)
    items = bundle["項目"]
    assert [q["番号"] for q in items] == ["q1", "q2"]
    assert [q["見せる図"][0]["bbox_紙pt"] for q in items] == [[1, 2, 3, 4], [2, 3, 4, 5]]
    assert items[0]["推奨"] == 100
    assert result["答えの入口"]["I1"]["問いの番号"] == [bundle["番号"], "q3"]


def test_reads_stage_bundles_and_orders_by_dependencies_through_decided_records():
    rows = [
        record("a", "S2", question="q1"),
        record("b", state="確定", refs=["a"]),
        {**record("c", "S5", question="group", refs=["b"]), "項目の問いの番号": "q2"},
    ]
    grouped = {**inquiry("group", "束ねた表", stage="S5"), "項目": [inquiry("q2", "c", stage="S5", 答えで決まる=True)]}
    result = run(rows, [grouped, inquiry("q1", "a", stage="S2")])
    assert [(q["番号"], q["後ろの問いの件数"]) for q in result["questions"]] == [
        ("q1", 1),
        ("q2", 0),
    ]
    assert result["手ごとの記録"]["10-1"][0]["値"]["後ろの問いの候補"] == ["q2"]


def test_missing_input_contract_downgrades_and_counts_the_reason():
    original = record("a", state="確定", question="q1")
    original.pop("根拠の位置")
    result = run([original], [inquiry("q1", "a", form=None, page=None)])
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["値の記録"][0]["状態"] == "不明"
    assert result["測定"]["不足した欄"]["S4 根拠の位置.頁"] == 1
    assert result["測定"]["不足した欄"]["S4 入力の型"] == 1
    assert result["手ごとの記録"]["10-1"][0]["状態"] == "不明"


def test_answer_changes_only_dependencies_and_closes_only_verified_questions():
    rows = [
        record("a", "S2", question="q1"),
        record("b", question="q2", refs=["a"]),
        record("unrelated", question="q3", page="P2"),
    ]
    questions = [
        inquiry("q1", "a", stage="S2"),
        inquiry("q2", "b"),
        inquiry("q3", "unrelated", page="P2"),
    ]

    def replay(plan, question, answer, data):
        assert plan["値"]["最初の段"] == "S2"
        assert plan["値"]["流し直す順"] == ["b"]
        assert question["番号"] == "q1" and answer["値"] == 230
        assert data["a"]["状態"] == "仮"
        return {
            "records": [
                {**data[n], "状態": "確定", "確かめ": "通った", "値": {"寸法_mm": 230}}
                for n in ("a", "b")
            ],
            "questions": [],
        }

    result = run(rows, questions, answers={"q1": {"値": 230, "単位": "mm"}}, replay=replay)
    assert result["答えで閉じた問い"] == ["q1", "q2"]
    assert [q["番号"] for q in result["questions"]] == ["q3"]
    assert result["人の答え"]["q1"]["値"] == 230
    values = {row["番号"]: row for row in result["値の記録"]}
    assert values["a"]["出どころ"] == "人"
    assert values["a"]["差し替え"]["前の値"] == {"寸法_mm": None}
    assert values["unrelated"] == rows[-1]
    assert result["測定"]["答えの前後の問い"] == [3, 1]


def test_answer_that_creates_the_same_question_is_referred_to_management():
    row = record("a", question="q1")
    result = run(
        [row],
        [inquiry("q1", "a")],
        answers={"q1": {"値": 12, "単位": "mm"}},
        replay=lambda *_: {"records": [], "questions": [inquiry("q2", "a", 対象の記録=["a"])]},
    )
    assert result["答えで閉じた問い"] == []
    assert len(result["questions"]) == 1
    assert result["questions"][0]["宛て"] == "管理"
    assert result["questions"][0]["入力の型"] == "I6"
    assert result["questions"][0]["戻った問い"] == ["q1", "q2"]


@pytest.mark.parametrize("has_target", [True, False])
def test_unconnected_answer_or_absent_target_stays_open(has_target):
    rows = [record("a", question="q1")] if has_target else []
    result = run(rows, [inquiry("q1", "a")], answers={"q1": {"値": 200, "単位": "mm"}})
    assert result["答えで閉じた問い"] == []
    assert result["人の答え"] == {}
    assert result["手ごとの記録"]["10-2"][0]["状態"] == "不明"
    assert result["gate"]["門"] == gates.PROVISIONAL
    question = result["questions"][0]
    if has_target:
        assert question["番号"] == "q1"
    else:
        assert question["番号"] == "Q-S10-plan-q1"
        assert question["元の問いの番号"] == ["q1"]


def test_waiting_notices_do_not_repeat_and_hold_only_the_foundation_figure():
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    rows = [record("a", "S2", question="q1"), record("b", "S5", refs=["a"]), record("c", "S5")]
    questions = [inquiry("q1", "a", stage="S2", 手="2-4", 図=["fig1"])]
    result = run(
        rows,
        questions,
        now=now,
        opened_at={"q1": now - timedelta(hours=6)},
        remind_after=timedelta(hours=1),
        escalate_after=timedelta(hours=6),
        notify=lambda _: True,
    )
    assert result["手ごとの記録"]["10-3"][0]["値"]["判定"] == "管理に上げる"
    assert result["知らせ"][0]["宛て"] == "管理"
    assert result["図の保留"] == [{"問いの番号": "q1", "図": ["fig1"], "頼った値": ["a", "b"]}]
    resumed = run(
        rows,
        questions,
        now=now,
        opened_at={"q1": now - timedelta(hours=6)},
        remind_after=timedelta(hours=1),
        escalate_after=timedelta(hours=6),
        sent_notices=result["知らせの履歴"],
    )
    assert resumed["知らせ"] == []
    assert resumed["図の保留"] == result["図の保留"]


@pytest.mark.parametrize(
    "elapsed, expected", [(0, "待つ"), (1, "積算者に知らせる"), (None, "不明")]
)
def test_waiting_time_uses_supplied_settings_and_counts_unknown(elapsed, expected):
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    opened = {"q1": now - timedelta(hours=elapsed)} if elapsed is not None else {}
    result = run(
        [record("a", question="q1")],
        [inquiry("q1", "a")],
        now=now,
        opened_at=opened,
        remind_after=timedelta(hours=1),
        escalate_after=timedelta(hours=4),
    )
    assert result["手ごとの記録"]["10-3"][0]["値"]["判定"] == expected
    assert result["測定"]["決まらない理由"].get(
        "問いを出した時刻か現在の時刻を確認できない", 0
    ) == (elapsed is None)


def test_review_retries_shape_and_sends_unverified_indication_to_person():
    calls = []

    def judge(request):
        calls.append(request)
        if len(calls) == 1:
            return {}
        return {
            "ありえない": [
                {"行": "a", "数字": "100", "合わない相手": "基準", "理由": "確かめる"},
                {"行": "a", "数字": "不明", "合わない相手": "基準", "理由": "数が無い"},
            ]
        }

    result = run([record("a", state="確定")], reviewer=judge)
    assert result["測定"]["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": 2}
    assert [request["試行"] for request in calls] == [1, 2]
    assert result["審査"]["AI の試行"][0] == {}
    assert result["審査"]["審査の依頼"]["指示文の版"]
    assert result["審査"]["値"]["数字が無い指摘の数"] == 1
    assert len(result["審査"]["AI の答え"]["ありえない"]) == 2
    assert len(result["questions"]) == 2
    assert {q["入力の型"] for q in result["questions"]} == {"I6"}
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["帳票の段別測定"][-1]["測定"] == result["gate"]


def test_review_stops_only_with_checked_upstream_evidence_and_routes_to_first_stage():
    root = record("grid", "S2", state="確定")
    check = {
        **record(
            "lengths",
            "S9",
            state="確定",
            refs=["grid"],
            value={
                "検査": "寸法の和",
                "読んだ長さの和_mm": 100,
                "通り芯間_mm": 200,
                "許す差_mm": 20,
                "上流がずれる": True,
            },
        ),
        "手": "9-1",
    }

    def judge(request):
        assert request["検算"][0]["照合値"] == 200
        return {
            "ありえない": [
                {"行": "lengths", "数字": "100", "合わない相手": "通り芯間", "理由": "寸法が違う"}
            ]
        }

    result = s10_stage.run_stage(
        {"records": [root]}, {}, {}, {}, {}, {}, {}, {"records": [check]}, reviewer=judge
    )
    assert result["gate"]["門"] == gates.STOP
    assert result["戻す手"][0]["段"] == "S2"
    assert result["gate"]["原因の記録"]
    assert result["審査"]["AI の答え"]["ありえない"][0]["数字"] == "100"


def test_without_review_keeps_unconfirmed_gate_and_does_not_report_a_call():
    result = run([record("a", state="確定")], reviewer=None)
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["測定"]["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": 0}
    assert len(result["questions"]) == 1
    assert result["審査"]["状態"] == "不明"


def test_exit_thresholds_allow_a_provisional_report_to_continue():
    confirmed = [record(f"confirmed-{i}", state="確定", value={"幅_mm": i + 1}) for i in range(19)]
    result = run([*confirmed, record("provisional")], min_ratio=0.95, max_open=1)
    assert result["gate"]["決まった"] == 19
    assert result["gate"]["門"] == gates.GO
    handoff = result["帳票の付録"]["人への質問"]
    assert handoff["仮・不明・手拾いの記録"] == ["provisional"]
    assert handoff["確定帳票にできる"] is False


def test_answer_in_one_item_keeps_other_item_open_and_rejects_unrelated_changes():
    rows = [record("a", question="q1"), record("b", question="q2")]
    questions = [inquiry("q1", "a"), inquiry("q2", "b")]
    answers = {"q1": {"値": 230, "単位": "mm"}}

    def revised(data, *names):
        return {"records": [{**data[n], "状態": "確定", "確かめ": "通った"} for n in names]}

    result = run(
        rows, questions, answers=answers, replay=lambda _p, _q, _a, data: revised(data, "a", "b")
    )
    assert result["答えで閉じた問い"] == []
    assert result["手ごとの記録"]["10-2"][0]["理由"] == "答えに頼っていない値の変更が返った"
    assert result["値の記録"] == rows
    result = run(
        rows, questions, answers=answers, replay=lambda _p, _q, _a, data: revised(data, "a")
    )
    assert result["答えで閉じた問い"] == ["q1"]
    assert [q["番号"] for q in result["questions"]] == ["q2"]
    by_number = {r["番号"]: r for r in result["records"]}
    refs = result["手ごとの記録"]["10-2"][0]["頼った値"]
    assert any(ref in by_number and ref.endswith("-before-answer") for ref in refs)


def test_numeric_review_checks_precision_and_keeps_the_original_quantity():
    check = record(
        "dimensions",
        "S9",
        state="確定",
        refs=["root"],
        value={
            "検査": "寸法の和",
            "読んだ長さの和_mm": 110,
            "通り芯間_mm": 100,
            "許す差_mm": 10,
        },
    )
    result = s10_stage.run_stage(
        {"records": [record("root", "S2", state="確定")]},
        {},
        {},
        {},
        {},
        {},
        {},
        {"records": [check]},
        reviewer=lambda _: {
            "ありえない": [
                {
                    "行": "dimensions",
                    "数字": "110",
                    "合わない相手": "通り芯間",
                    "理由": "差を照合する",
                }
            ]
        },
    )
    assert result["gate"]["門"] == gates.GO
    assert not result["questions"]
    assert result["手ごとの記録"]["10-門"][0]["値"]["結果"] == "合う"
    assert result["値の記録"][-1] == check


def test_common_review_port_saves_the_transport_receipt_without_an_image():
    from src.services.harness_v2 import pipeline
    from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI

    with PipelineAI(MockAnswers("malformed"), None, {}) as ai:
        result = run(
            [record("a", state="確定")],
            reviewer=s10_stage.question_port(ai, previous_reviews={"S9": {"門の数": {"仮": 1}}}),
        )
        receipt = pipeline.stage_receipts(ai, result)["Q12-S10"]
    assert [t["試行"] for t in receipt["試行"]] == [1, 2]
    assert receipt["資料"]["crops"] == []
    assert receipt["資料"]["shown"]["前段の結果"] == {"S9": {"門の数": {"仮": 1}}}
    assert receipt["AI の問い"]["答え"] == {"ありえない": []}
    assert receipt["試行"][0]["原文"] == "{}"
    assert "S10-review" in {r["番号"] for r in receipt["採用した段の記録"]}
    assert result["測定"]["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": 2}


def test_prior_numeric_fact_with_no_upstream_proof_keeps_local_issue_provisional():
    row = record("root", state="確定", value={"寸法_mm": 900})
    drawing = record("drawing", state="確定", value={"寸法_mm": 1000})
    point = {"行": "root", "数字": "900", "合わない相手": "drawing", "理由": "照合する"}
    fact = {**point, "計算値": 900, "照合値": 1000, "許容差": 10, "頼った値": ["drawing"], "欄": "寸法_mm"}
    result = run(
        [row, drawing],
        previous_reviews={"S4": {"検算": [fact]}},
        reviewer=lambda _: {"ありえない": [point]},
    )
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["値の記録"] == [row, drawing]
    assert result["手ごとの記録"]["10-門"][0]["値"]["結果"] == "食い違う"
    assert result["戻す手"][0]["段"] == "S4"


def test_unknown_page_keeps_each_answer_separate_even_in_an_earlier_bundle():
    def unknown(number):
        return inquiry(number, number, page=None)

    group = {**unknown("earlier-group"), "項目": [unknown("a"), unknown("b")]}
    result = run([], [group, unknown("independent")])
    assert result["測定"]["束ねる前の人への問い"] == 3
    assert result["測定"]["人への問い"] == 3
    assert [q["番号"] for q in result["questions"]] == ["a", "b", "independent"]
    assert all(q["頁"] is None for q in result["questions"])
    assert result["questions"][0]["元の束の番号"] == "earlier-group"


def test_normal_entry_persists_native_answers_and_issued_questions(monkeypatch, tmp_path):
    import hashlib
    from src.services.harness_v2 import pipeline

    pdf = tmp_path / "synthetic.pdf"
    pdf.write_bytes(b"synthetic")
    fingerprint = hashlib.sha256(pdf.read_bytes()).hexdigest()
    monkeypatch.setattr(pipeline.s0, "load_truth", lambda _: {"source_sha256": fingerprint, "pages": []})
    q = {**inquiry("dimension-question", "spacing"), "段": "S2", "手": "2-4"}
    follow = {**inquiry("dependent-question", "dependent"), "段": "S5", "手": "5-4"}
    spacing = record("spacing", "S2", question=q["番号"], value={"寸法_mm": None})
    dependency = record("dependent", "S5", question=follow["番号"], refs=["spacing"], value={"内法_mm": None})
    unrelated = record("unrelated", "S5", value={"内法_mm": 111})
    bases = {"S2": ([spacing], [q]), "S5": ([dependency, unrelated], [follow])}
    for index in range(10):
        stage = f"S{index}"
        rows, questions = bases.get(stage, ([], []))
        pipeline.save_json(tmp_path / f"{stage}.json", {
            "原本の指紋": fingerprint, "gate": {"門": gates.PROVISIONAL},
            "records": rows, "questions": questions,
        })

    received = []
    def run_saved(stage, history, previous, answers, **_):
        received.append(stage)
        if stage == "S2":
            value = answers[q["番号"]]["寸法_mm"]
            assert value == 230
            revised = {**spacing, "値": {"寸法_mm": value}, "状態": "確定", "確かめ": "通った"}
            return {**previous, "records": [revised], "questions": [{**q, "状態": "閉じた"}]}
        assert stage == "S5"
        value = history["S2"]["records"][0]["値"]["寸法_mm"]
        revised = {**dependency, "値": {"内法_mm": value - 10}, "状態": "確定", "確かめ": "通った"}
        return {**previous, "records": [revised, {**unrelated, "値": {"内法_mm": 0}}],
                "questions": [{**follow, "状態": "閉じた"}]}

    monkeypatch.setattr(pipeline, "_saved_stage_execution", run_saved)
    measurement = pipeline.run_stage("S10", pdf, tmp_path / "intake", tmp_path)
    target = tmp_path / "S10.json"
    before = pipeline.read_json(target)
    assert measurement["人への質問の測定"]["人への問い"] == 2
    assert set(before["問いの発行時刻"]) == {q["番号"], follow["番号"]}
    submitted = {q["番号"]: {"値": 230, "単位": "mm"}}
    pipeline.run_stage("S10", pdf, tmp_path / "intake", tmp_path, answers=submitted)
    after = pipeline.read_json(target)
    assert received == ["S2", "S5"]
    assert set(after["答えで閉じた問い"]) == {q["番号"], follow["番号"]}
    values = {r["番号"]: r for r in after["値の記録"]}
    assert values["dependent"]["値"]["内法_mm"] == 220
    assert values["unrelated"]["値"]["内法_mm"] == 111
    assert {r["指示文"]["型"] for r in after["質問の記録"]} == {"Q12"}
    pipeline.run_stage("S10", pdf, tmp_path / "intake", tmp_path, answers=submitted)
    persisted = pipeline.read_json(target)
    assert persisted["人の答え"] == after["人の答え"]
    assert persisted["答えで閉じた問い"] == after["答えで閉じた問い"]
    assert received == ["S2", "S5"]


def test_normal_entry_exposes_intake_question_even_when_no_later_stage_could_run(tmp_path):
    import hashlib
    from src.services.harness_v2 import pipeline

    source = tmp_path / "unreadable.pdf"
    source.write_bytes(b"synthetic unreadable")
    q = {"番号": "upload", "段": "S0", "手": "0-1", "状態": "開いている",
         "対象": "受付", "入力の型": "I5", "理由": "読める資料が必要"}
    failure = record("unreadable", "S0", question=q["番号"], value={"受け取った": False})
    outcome = {"門": gates.STOP, "上流がずれる原因": [["原本が読めない", 1]], "原因の記録": ["unreadable"]}
    gate = {**record("S0-gate", "S0", value=outcome, refs=["unreadable"]), "手": "0-門"}
    pipeline.save_json(tmp_path / "S0.json", {
        "原本の指紋": hashlib.sha256(source.read_bytes()).hexdigest(),
        "records": [failure, gate], "questions": [q], "gate": outcome,
    })
    pipeline.run_stage("S10", source, None, tmp_path)
    output = pipeline.read_json(tmp_path / "S10.json")
    assert output["gate"]["門"] == gates.STOP
    assert any(item["入力の型"] == "I5" for item in output["questions"])
    assert output["gate"]["管理の問い"]["頼った値"] == ["S10-upstream-S0"]


def test_normal_review_repair_recalculates_only_records_that_depend_on_the_origin(monkeypatch, tmp_path):
    from src.services.harness_v2 import pipeline

    section = {**record("section", "S3", state="確定", value={"幅_mm": 200}), "手": "3-3"}
    beam = {**record("beam", "S5", state="確定", refs=["section"],
                     value={"幅_mm": 230, "上流がずれる": True}), "手": "5-2"}
    dependent = record("height", "S7", state="確定", refs=["beam"], value={"幅_mm": 230})
    unrelated = record("other", "S7", state="確定", value={"幅_mm": 410})
    rows = {"S3": [section], "S5": [beam], "S7": [dependent, unrelated]}
    before = {stage: {"records": rows.get(stage, []), "questions": [], "gate": {"門": gates.GO}}
              for stage in pipeline.STAGES[:-1]}
    calls = []

    def replay(stage, history, saved, _answers, **_):
        calls.append(stage)
        if stage == "S5":
            return {"records": [{**beam, "値": {"幅_mm": 200}}]}
        assert stage == "S7"
        width = history["S5"]["records"][0]["値"]["幅_mm"]
        return {"records": [{**dependent, "値": {"幅_mm": width}}, {**unrelated, "値": {"幅_mm": 0}}]}

    monkeypatch.setattr(pipeline, "_saved_stage_execution", replay)
    monkeypatch.setattr(s10_stage, "question_port", lambda *_, **__: lambda _: {"ありえない": [
        {"行": "beam", "数字": "230", "合わない相手": "section:幅_mm", "理由": "幅の差"},
    ]})
    result = pipeline._execute("S10", {}, b"", None, None, before, None, {}, None, tmp_path)
    assert calls == ["S5", "S7"]
    assert result["gate"]["門"] == gates.GO
    values = {r["番号"]: r["値"] for r in result["値の記録"]}
    assert values["beam"]["幅_mm"] == values["height"]["幅_mm"] == 200
    assert values["other"]["幅_mm"] == 410


def test_saved_rows_are_normalized_before_reading_the_next_row(monkeypatch):
    from collections import Counter

    rows = [record("first"), record("second")]
    original = s0_intake.complete_record
    finished = []

    def normalize(row):
        finished.append(row["番号"])
        return original(row)

    def read():
        yield rows[0]
        assert finished == ["first"]
        yield rows[1]

    monkeypatch.setattr(s0_intake, "complete_record", normalize)
    book, _, problems = s10_stage._source_records({"S4": {"records": read()}}, (), Counter())
    assert list(book.values()) == rows
    assert not problems


def test_upstream_only_answers_do_not_build_a_second_question_list(monkeypatch):
    rows = [record("member", question="q-open")]
    questions = [inquiry("q-open", "member")]
    expected = run(rows, questions)
    calls = []
    order = s10_stage._ordered

    def counted(book, pending):
        calls.append(len(pending))
        return order(book, pending)

    monkeypatch.setattr(s10_stage, "_ordered", counted)
    actual = run(rows, questions, answers={"q-already-closed": {"値": 100}})
    assert actual == expected
    assert calls == [1]


def test_shelf_handoff_retains_records_when_source_is_read_once():
    shelf = {**record("source"), "仮置き": {"行き先": "保留"}}
    result = run(iter([shelf]))
    assert result["棚"] == [shelf]
