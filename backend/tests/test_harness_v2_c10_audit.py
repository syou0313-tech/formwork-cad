"""監査 T-V2-C10-A の退行を防ぐ。"""

from datetime import datetime, timedelta, timezone

from src.services.harness_v2 import gates, s10_stage

from test_harness_v2_c10_stage import inquiry, record, run


NOW = datetime(2026, 12, 2, tzinfo=timezone.utc)
ANSWER = {"値": 130, "単位": "mm", "答えた人": "検証者"}
SCOPE = {"まとめる範囲": "共通の寸法"}


def verified(book, number, value):
    return {**book[number], "値": value, "状態": "確定", "確かめ": "通った"}


def test_one_answer_closes_a_shared_bundle_but_different_recommendation_stays_separate():
    rows = [record(name, question=name) for name in ("a", "b", "c")]
    questions = [inquiry("a", "共通寸法", **SCOPE), inquiry("b", "共通寸法", **SCOPE),
                 inquiry("c", "共通寸法", 推奨=200, **SCOPE)]
    first = run(rows, questions)
    bundle = next(q for q in first["questions"] if "項目" in q)
    assert bundle["推奨"] == 100
    assert first["答えの入口"]["I1"]["件数"] == 2

    def replay(plan, _, answer, book):
        return {"records": [verified(book, n, answer["値"]) for n in plan["値"]["差し替える記録"]]}

    result = run(rows, questions, answers={bundle["番号"]: ANSWER}, replay=replay, now=NOW)
    assert result["答えで閉じた問い"] == ["a", "b"]
    assert [q["番号"] for q in result["questions"]] == ["c"]
    different_places = run(rows[:2], [inquiry(n, "寸法", page="P1") for n in ("a", "b")])
    assert different_places["答えの入口"]["I1"]["件数"] == 2


def test_evidence_and_other_unanswered_input_are_rechecks_not_predicted_closures():
    rows = [record("a", "S2", question="a"), record("b", question="b"),
            record("sum", refs=["a", "b"], question="sum")]
    questions = [inquiry("a", "a", stage="S2"), inquiry("b", "b"),
                 inquiry("sum", "sum", 答えで決まる=True),
                 inquiry("evidence", "根拠のみ", 頼った値=["a"])]
    first = next(q for q in run(rows, questions)["questions"] if q["番号"] == "a")
    assert first["後ろの問いの件数"] == 0
    assert first["後ろの問いの候補"] == ["evidence", "sum"]
    # 途中の導出行を介しても別の未回答入力が残る。
    bridge = record("bridge", refs=["a", "b"])
    via_bridge = [*rows[:2], bridge, {**rows[-1], "頼った値": ["bridge"]}]
    first = next(q for q in run(via_bridge, questions)["questions"] if q["番号"] == "a")
    assert first["後ろの問いの件数"] == 0
    assert "sum" in first["後ろの問いの候補"]


def test_input_validation_and_receipt_survive_a_second_run():
    rows = [record("a", question="a")]
    questions = [inquiry("a", "a", 受ける形={"単位": "mm"})]
    calls = []

    def replay(_, __, answer, book):
        calls.append(answer)
        return {"records": [verified(book, "a", answer["値"])]}

    rejected = run(rows, questions, answers={"a": {**ANSWER, "単位": "kg"}}, replay=replay, now=NOW)
    assert not rejected["人の答え"]
    assert not calls
    result = run(rows, questions, answers={"a": ANSWER}, replay=replay, now=NOW)
    receipt = result["答えの記録"]["a"]
    assert receipt["答えた人"] == "検証者"
    assert receipt["時刻"] == NOW.isoformat()
    assert receipt["元の候補"] == [100, 200]
    resumed = run(rows, questions, previous_result=result)
    assert resumed["questions"] == []
    assert resumed["値の記録"] == result["値の記録"]
    assert len(calls) == 1
    renewed = run([record("a", question="a", value=200)], questions, previous_result=result)
    assert [q["番号"] for q in renewed["questions"]] == ["a"]


def test_management_answer_on_next_run_routes_to_original_step_and_requires_reason():
    rows = [{**record("a", question="a"), "手": "4-1"}]
    questions = [inquiry("a", "a")]
    first = run(rows, questions, answers={"a": ANSWER}, now=NOW, replay=lambda *_: {
        "questions": [inquiry("new", "a", 対象の記録=["a"])]
    })
    (admin,) = first["questions"]
    number = admin["番号"]
    invalid = run(rows, questions, previous_result=first, answers={number: {"選んだ": "直す"}})
    assert invalid["questions"][0]["番号"] == number
    assert invalid["questions"][0]["受けなかった答え"]
    invoked = []

    def repair(route, answer):
        invoked.append((route["段"], route["手"], answer["理由"]))
        return {"records": [{**rows[0], "状態": "確定", "確かめ": "通った"}]}

    fixed = run(rows, questions, previous_result=first,
                answers={number: {"選んだ": "直す", "理由": "寸法の読み方を直す"}}, repair=repair)
    assert invoked == [("S4", "4-1", "寸法の読み方を直す")]
    assert number in fixed["答えで閉じた問い"]
    assert all(q["番号"] != number for q in fixed["questions"])
    resumed = run(rows, questions, previous_result=fixed)
    assert resumed["questions"] == []
    assert resumed["値の記録"][0]["状態"] == "確定"


def test_notice_due_date_belongs_to_each_item_and_needs_delivery_acknowledgment():
    rows = [record("a", question="a"), record("b", question="b")]
    questions = [inquiry(n, "共通寸法", **SCOPE) for n in ("a", "b")]
    options = dict(now=NOW, opened_at={"a": NOW - timedelta(hours=8), "b": NOW},
                   time_settings={"REMIND_AFTER": timedelta(hours=1), "ESCALATE_AFTER": timedelta(hours=4)})
    first = run(rows, questions, **options)
    assert [notice["問いの番号"] for notice in first["知らせ"]] == ["a"]
    assert first["知らせの履歴"] == []
    sent = run(rows, questions, **options, notify=lambda _: True)
    assert sent["知らせの履歴"] == [("a", "管理に上げる")]
    assert run(rows, questions, **options, sent_notices=sent["知らせの履歴"])["知らせ"] == []


def test_foundation_hold_excludes_same_figure_and_dependents_from_quantity_handoff():
    rows = [record("scale", "S2", question="q", value={"図": "f1"}),
            record("beam", state="確定", value={"図": "f1"}),
            record("span", state="確定", refs=["beam"]),
            record("independent", state="確定", value={"図": "f2"})]
    result = run(rows, [inquiry("q", "縮尺", stage="S2", 手="2-12", 図="f1")])
    assert set(result["図の保留"][0]["頼った値"]) == {"scale", "beam", "span"}
    assert result["数量への記録の番号"] == ["independent"]
    assert result["gate"]["確定した件数"]["件数"] == 1


def test_conflicts_and_malformed_dependencies_preserve_original_rows():
    first = record("x")
    second = {**first, "値": 150}
    malformed = {**record("y"), "頼った値": [7]}
    anonymous = {"値": "残す"}
    result = run([first, first.copy(), second, malformed, anonymous])
    problems = result["値の記録の問題"]
    assert [p["元の記録"] for p in problems] == [[first, second], [malformed], [anonymous]]
    assert [r["状態"] for r in result["値の記録"]] == ["不明", "不明"]


def test_common_ledger_and_stage_view_of_the_same_record_do_not_conflict():
    height = record("height", "S7", state="確定")
    view = {k: v for k, v in height.items() if k not in ("仮置き", "手拾いの証明")}
    height.update({"仮置き": None, "手拾いの証明": None})
    result = s10_stage.run_stage({}, {}, {}, {}, {}, {"records": [height], "梁の高さ": [view]}, {}, {},
                                 reviewer=lambda _: {"ありえない": []})
    assert result["値の記録の問題"] == []
    assert result["gate"]["確定した件数"]["件数"] == 1


def test_verified_replacement_is_used_and_keeps_prior_value():
    original = record("a", value=100)
    replacement = {**original, "値": 130, "状態": "確定", "確かめ": "通った",
                   "差し替え": {"前の値": 100, "時刻": NOW.isoformat()}}
    result = s10_stage.run_stage({}, {}, {"records": [original]}, {}, {}, {}, {},
                                 {"差し替えた記録": [replacement]}, reviewer=lambda _: {"ありえない": []})
    assert result["値の記録"] == [replacement]
    assert result["値の記録の問題"] == []


def test_exit_counts_unquestioned_provisional_rows_and_retains_prior_stop():
    rows = [record("a", state="確定", question="q"), record("b")]
    result = run(rows, [inquiry("q", "a")])
    assert result["gate"]["全部"] == 2
    assert result["gate"]["仮"] == 1

    gate = {"門": gates.STOP, "上流がずれる原因": [["縮尺", 1]], "原因の記録": ["scale"]}
    saved = record("S2-gate", "S2", value=gate, refs=["scale"])
    stopped = s10_stage.run_stage({"gate": gate, "records": [saved, record("scale", "S2")]},
                                   {}, {}, {}, {}, {}, {}, {}, reviewer=lambda _: {"ありえない": []})
    assert stopped["gate"]["門"] == gates.STOP
    assert stopped["gate"]["管理の問い"]["頼った値"]
    assert "S2" in stopped["gate"]["管理の問い"]["止める範囲"]


def test_review_can_check_individual_dimension_against_linked_record_and_request_repair():
    source = {**record("section", "S3", state="確定", value={"幅_mm": 200}), "手": "3-3"}
    beam = record("beam", "S5", state="確定", refs=["section"], value={"幅_mm": 230})
    invoked = []

    def judge(request):
        assert any(r["番号"] == "beam" and r["数字"]["幅_mm"] == 230 for r in request["表"])
        return {"ありえない": [{"行": "beam", "数字": "230", "合わない相手": "section:幅_mm", "理由": "幅の差"}]}

    result = run([source, beam], reviewer=judge, repair=lambda route, _: invoked.append(route))
    assert result["手ごとの記録"]["10-門"][0]["値"]["結果"] == "食い違う"
    assert invoked[0]["段"] == "S3"
    assert invoked[0]["手"] == "3-3"


def test_review_remeasures_a_corrected_upstream_value_before_releasing_the_gate():
    source = {**record("section", "S3", state="確定", value={"幅_mm": 200}), "手": "3-3"}
    beam = {**record("beam", "S5", state="確定", refs=["section"],
                     value={"幅_mm": 230, "上流がずれる": True}), "手": "5-2"}

    def judge(_):
        return {"ありえない": [{"行": "beam", "数字": "230", "合わない相手": "section:幅_mm", "理由": "幅の差"}]}

    def repair(route, _):
        assert (route["段"], route["手"], route["頼った値"]) == ("S5", "5-2", ["beam"])
        return {"records": [{**beam, "値": {"幅_mm": 200}}]}

    assert run([source, beam], reviewer=judge)["gate"]["門"] == gates.STOP
    output = run([source, beam], reviewer=judge, repair=repair)
    assert output["gate"]["門"] == gates.GO
    current = next(r for r in output["値の記録"] if r["番号"] == "beam")
    assert current["値"]["幅_mm"] == 200
    assert current["差し替え"]["前の値"]["幅_mm"] == 230
    finding = next(r for r in output["records"] if r["番号"] == "S10-review-1")
    assert finding["値"]["再検算"]["計算値"] == finding["値"]["再検算"]["照合値"] == 200
    assert finding["値"]["検算"]["計算値"] == 230


def test_provisional_report_handoff_has_measurement_reference_and_cover_notice():
    result = run([record("a")])
    handoff = result["帳票の付録"]["人への質問"]
    assert handoff["門の記録"] == "S10-gate"
    assert handoff["仮・不明・手拾いの記録"] == ["a"]
    assert handoff["表紙"] == "仮 1 件・確定していない"
    assert handoff["確定帳票にできる"] is False
    assert result["帳票の段別測定"][-1]["測定"] == result["gate"]


def test_replayed_answers_keep_new_downstream_questions_on_next_run():
    rows = [record("a", "S2", question="a"), record("b", refs=["a"])]
    questions = [inquiry("a", "a", stage="S2")]
    new_question = inquiry("later", "b", 対象の記録=["b"])
    answered = run(rows, questions, answers={"a": ANSWER}, now=NOW, replay=lambda _, __, ans, book: {
        "records": [verified(book, "a", ans["値"])], "questions": [new_question],
    })
    assert [q["番号"] for q in answered["questions"]] == ["later"]
    resumed = run(rows, questions, previous_result=answered)
    assert [q["番号"] for q in resumed["questions"]] == ["later"]
    assert resumed["手ごとの記録"]["10-2"]
    saved_numbers = {row["番号"] for row in resumed["records"]}
    assert any(n.endswith("-before-answer") for n in saved_numbers)


def test_escalation_keeps_foundation_hold_after_management_approves_deferring_it():
    rows = [record("scale", "S2", question="q", value={"図": "f"}),
            record("beam", state="確定", value={"図": "f"})]
    questions = [inquiry("q", "縮尺", stage="S2", 手="2-12", 図="f")]
    repeated = inquiry("again", "縮尺", stage="S2", 手="2-12", 図="f", 対象の記録=["scale"])
    first = run(rows, questions, answers={"q": ANSWER},
                replay=lambda *_: {"questions": [repeated]})
    assert first["図の保留"][0]["図"] == ["f"]
    admin = first["questions"][0]["番号"]
    deferred = run(rows, questions, previous_result=first,
                   answers={admin: {"選んだ": "このままでよい", "理由": "資料の確認待ち"}})
    assert deferred["数量への記録の番号"] == []
    assert deferred["帳票の付録"]["人への質問"]["保留した図"] == ["f"]


def test_dependent_answers_remain_closed_in_the_same_application_order():
    rows = [record("a", "S2", question="a"), record("b", refs=["a"], question="b")]
    questions = [inquiry("a", "a", stage="S2"), inquiry("b", "b")]

    def replay(plan, question, answer, book):
        return {"records": [verified(book, n, answer["値"]) for n in plan["値"]["差し替える記録"]]}

    first = run(rows, questions, answers={"a": ANSWER, "b": {**ANSWER, "値": 200}}, replay=replay, now=NOW)
    assert first["答えで閉じた問い"] == ["a", "b"]
    resumed = run(rows, questions, previous_result=first)
    assert resumed["答えで閉じた問い"] == ["a", "b"]
    assert resumed["値の記録"] == first["値の記録"]


def test_an_answer_does_not_close_an_independent_question_about_the_same_record():
    rows = [record("a", question="q1")]
    questions = [inquiry("q1", "幅"), inquiry("q2", "高さ", 対象の記録=["a"])]
    result = run(rows, questions, answers={"q1": ANSWER},
                 replay=lambda _, __, ans, book: {"records": [verified(book, "a", ans["値"])]})
    assert result["答えで閉じた問い"] == ["q1"]
    assert [q["番号"] for q in result["questions"]] == ["q2"]


def test_fresh_downstream_question_does_not_inherit_answered_bundle_items():
    rows = [record("a", question="a"), record("b", question="b"), record("next", refs=["a", "b"])]
    questions = [inquiry(n, "共通寸法", **SCOPE) for n in ("a", "b")]
    bundle = run(rows, questions)["questions"][0]["番号"]
    result = run(rows, questions, answers={bundle: ANSWER}, replay=lambda _, __, ans, book: {
        "records": [verified(book, n, ans["値"]) for n in ("a", "b")],
        "questions": [inquiry("next", "別の寸法", 対象の記録=["next"])],
    })
    assert [q["番号"] for q in s10_stage._items(result["questions"])] == ["next"]


def test_saved_issue_time_and_delivered_notice_are_reused_on_the_next_measurement():
    rows = [record("a", question="a")]
    questions = [inquiry("a", "長さ")]
    settings = {"REMIND_AFTER": timedelta(hours=1), "ESCALATE_AFTER": timedelta(hours=4)}
    first = run(rows, questions, now=NOW, opened_at={"a": NOW}, time_settings=settings)
    assert first["問いの発行時刻"] == {"a": NOW.isoformat()}
    second = run(rows, questions, previous_result=first, time_settings=settings,
                 now=NOW + timedelta(hours=1), notify=lambda _: True)
    assert [notice["問いの番号"] for notice in second["知らせ"]] == ["a"]
    third = run(rows, questions, previous_result=second, time_settings=settings, now=NOW + timedelta(hours=2))
    assert third["知らせ"] == []
    assert third["知らせの履歴"] == [("a", "積算者に知らせる")]


def test_manual_pick_keeps_proof_and_exposes_an_incomplete_one():
    from src.services.harness_v2 import s0_intake

    proof = {key: f"合成の根拠 {key}" for key in s0_intake.HAND_PICK_PROOF}
    complete = {**record("manual", state="手拾い"), "手拾いの証明": proof}
    incomplete = {**record("incomplete", state="手拾い"), "手拾いの証明": {"手": "6-9"}}
    dependent = record("dependent", state="確定", refs=["incomplete"])
    result = run([complete, incomplete, dependent], [])
    assert result["gate"]["手拾い"] == 2
    assert next(r for r in result["値の記録"] if r["番号"] == "manual")["手拾いの証明"] == proof
    assert any(q["入力の型"] == "I7" and q["対象の記録"] == ["incomplete"] for q in result["questions"])
    assert result["数量への記録の番号"] == ["manual"]
    assert result["帳票の付録"]["人への質問"]["保留した記録"] == ["dependent", "incomplete"]


def test_shelf_is_carried_without_counting_a_provisional_read_as_quantity():
    shelf = {**record("shelf"), "仮置き": {"行き先": "未定", "使う段の手": "11-1", "最初の読み": {"幅_mm": 100}}}
    result = s10_stage.run_stage({"棚": [shelf]}, {}, {}, {}, {}, {}, {}, {}, reviewer=lambda _: {"ありえない": []})
    assert result["棚"] == [shelf]
    assert "shelf" not in result["数量への記録の番号"]


def test_stop_with_no_cause_record_stays_a_question_and_does_not_block():
    result = s10_stage.run_stage({"gate": {"門": gates.STOP, "上流がずれる原因": [["縮尺", 1]]}},
                                 {}, {}, {}, {}, {}, {}, {}, reviewer=lambda _: {"ありえない": []})
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert any(q["入力の型"] == "I6" for q in result["questions"])


def test_question_recovers_its_input_form_and_native_paper_location():
    row = record("length", "S2", question="q")
    row["根拠の位置"]["紙の上の位置"] = {"bbox_pt": [10, 20, 30, 40]}
    question = {"番号": "q", "段": "S2", "手": "2-4", "状態": "開いている", "対象": "寸法"}
    result = s10_stage.run_stage({"records": [row], "questions": [question]}, {}, {}, {}, {}, {}, {}, {},
                                 reviewer=lambda _: {"ありえない": []})
    visible, = result["questions"]
    assert visible["入力の型"] == "I1"
    assert visible["見せる図"][0]["bbox_紙pt"] == [10, 20, 30, 40]


def test_native_check_answer_updates_the_original_contact_in_the_normal_entry(tmp_path):
    from src.services.harness_v2 import pipeline
    from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI
    from test_harness_v2_c9_stage import EDGE, inputs

    upstream = inputs(edges=({**EDGE, "接する物": "不明"},))
    original = {"source_sha256": "synthetic", "pages": []}
    before = {name: {"records": [], "questions": [], **part} for name, part in zip(pipeline.STAGES, [{}, {}, *upstream])}
    with PipelineAI(MockAnswers(), None, {}) as ai:
        checks = pipeline._execute("S9", original, b"", None, None, before, ai, {}, None, tmp_path)
    before["S9"] = checks
    question = next(q for q in checks["questions"] if q.get("辺の元記録") == "floor")
    with PipelineAI(MockAnswers(), None, {}) as ai:
        corrected = pipeline._execute("S10", original, b"", None, None, before, ai,
                                      {question["番号"]: {"選んだ": "小口"}}, None, tmp_path)
    updated = next(r for r in corrected["値の記録"] if r["番号"] == "floor")
    assert updated["辺ごとの接する物"][0]["接する物"] == "小口"
    assert question["番号"] in corrected["答えで閉じた問い"]
    assert {item["指示文"]["型"] for item in ai.receipts.values()} == {"Q12"}


def test_grid_spacing_rejects_a_non_millimetre_answer_before_native_adaptation():
    import pytest
    from src.services.harness_v2 import s10_inputs

    question = {"入力の型": "I1", "手": "2-4"}
    with pytest.raises(ValueError, match="単位"):
        s10_inputs.validate_answer(question, {"値": 1000, "単位": "m"})
    s10_inputs.validate_answer(question, {"寸法_mm": 1000, "単位": "mm"})


def test_verified_previous_zone_comparison_keeps_its_upstream_effect():
    from test_harness_v2_c8_stage import row, run as matching

    zone = row("S2-zone", "2-7", "案件の工区", {
        "状態": "確定", "境": [{"通り芯": "X1", "軸": "X", "位置_mm": 500, "両側": ["左", "右"]}],
        "工区": ["左", "右"], "拾う工区": ["左", "右"], "境の部材": "左",
    })
    member = row("pillar", "5-2", "支え", {"種類": "柱", "位置_mm": [500, 200]})
    assignments = [row(f"assignment-{side}", "2-8", "工区の割当",
                       {"部材の番号": "pillar", "工区": side, "結果": "拾う", "境の上": True})
                   for side in ("左", "右")]
    requested = []
    prior = matching(base={"records": [zone, *assignments]}, supports={"支え": [member]},
                     reviewer=lambda request: (requested.append(request) or {"ありえない": []}))
    facts = [f for f in requested[0]["検算"] if f["何"] == "境の部材を拾う回数"]
    fact, = facts
    point = {**{k: fact[k] for k in ("行", "数字", "合わない相手")}, "理由": "二重"}
    result = run([zone, member, *assignments, *prior["手ごとの記録"]["8-4"]],
                 reviewer=lambda _: {"ありえない": [point]}, previous_reviews={"S8": {"検算": facts}})
    checked, = [r["値"] for r in result["records"] if r.get("AI の答え") == point]
    assert (checked["検算"]["計算値"], checked["検算"]["照合値"]) == (2, 1)
    assert checked["上流がずれる"] is True
    assert result["gate"]["門"] == gates.STOP


def test_review_answer_does_not_follow_a_different_finding_at_the_same_position():
    rows = [record("a", state="確定"), record("b", state="確定")]
    def finding(number):
        return lambda _: {"ありえない": [
            {"行": number, "数字": "10", "合わない相手": "別の記録", "理由": "確認待ち"}
        ]}
    initial = run(rows, reviewer=finding("a"), input_version={"S4": "1"})
    question, = initial["questions"]
    acceptance = {question["番号"]: {"選んだ": "このままでよい", "理由": "確認した"}}
    resumed = run(rows, reviewer=finding("a"), input_version={"S4": "1"}, answers=acceptance)
    assert not resumed["questions"]
    changed = run(rows, reviewer=finding("b"), input_version={"S4": "2"}, answers=acceptance)
    new_question, = changed["questions"]
    assert new_question["番号"] != question["番号"]
    assert new_question["指摘"]["行"] == "b"


def test_manual_proof_question_records_quantity_and_only_accepts_a_matching_formula():
    source = {**record("manual", state="手拾い"), "手": "4-2"}
    answer = {
        "数量": 6, "単位": "㎡", "根拠": {"図番": "D1", "計算式": "2*3"},
        "手拾いの証明": {"場所": {"図番": "D1", "切り出し": {"画像の参照": "crop-1"}, "通り": "X1"},
                     "手": "4-2", "試した道": [{"道": "通常", "理由": "寸法がない"},
                                             {"道": "代替", "理由": "別図がない"},
                                             {"道": "最後", "理由": "手拾いで入力"}]},
    }
    number = "Q-S10-proof-manual"
    rejected = run([source], answers={number: {**answer, "数量": 7}})
    assert number not in rejected["答えで閉じた問い"]
    result = run([source], answers={number: answer})
    assert number in result["答えで閉じた問い"]
    row = next(r for r in result["値の記録"] if r["番号"] == "manual")
    assert row["値"]["手拾い"]["数量"] == 6
    assert set(row["手拾いの証明"]) == {"場所", "手", "試した道", "問いと答え"}


def _normal_inputs(tmp_path, monkeypatch, stages):
    import hashlib
    from src.services.harness_v2 import pipeline

    pdf = tmp_path / "synthetic.pdf"
    pdf.write_bytes(b"synthetic")
    fingerprint = hashlib.sha256(pdf.read_bytes()).hexdigest()
    monkeypatch.setattr(pipeline.s0, "load_truth", lambda _: {"source_sha256": fingerprint, "pages": []})
    for name in pipeline.STAGES[:10]:
        pipeline.save_json(tmp_path / f"{name}.json", {
            "原本の指紋": fingerprint, "gate": {"門": gates.PROVISIONAL}, "records": [],
            "questions": [], **stages.get(name, {}),
        })
    return pdf, tmp_path / "intake", tmp_path


def test_pipeline_waiting_uses_configured_hours_and_keeps_one_notice_per_destination(tmp_path, monkeypatch):
    from src.services.harness_v2 import pipeline

    stages = {"S4": {"records": [record("a", question="q")], "questions": [inquiry("q", "a")]}}
    args = _normal_inputs(tmp_path, monkeypatch, stages)
    monkeypatch.setenv("FORMWORK_HARNESS_REMIND_HOURS", "1")
    monkeypatch.setenv("FORMWORK_HARNESS_ESCALATE_HOURS", "2")
    saved = tmp_path / "S10.json"
    for elapsed, expected in ((0, []), (1, ["積算者"]), (2, ["積算者", "管理"]), (3, ["積算者", "管理"])):
        pipeline.run_stage("S10", *args, question_settings={"now": NOW + timedelta(hours=elapsed)})
        result = pipeline.read_json(saved)
        assert [notice["宛て"] for notice in result["通知の受け箱"]] == expected
    assert len(result["知らせの履歴"]) == 2


def test_management_sends_typed_correction_to_origin_and_checks_the_original_problem(tmp_path, monkeypatch):
    from src.services.harness_v2 import pipeline

    root, other = record("root", question="q"), record("other", refs=["root"])
    question = inquiry("q", "幅", 手="4-2", 受ける形={"単位": "mm"})
    args = _normal_inputs(tmp_path, monkeypatch, {"S4": {"records": [root, other], "questions": [question]}})
    entered = []

    def execute(name, history, previous, submitted, **_):
        assert name == "S4"
        value = submitted["q"]["値"]
        entered.append(value)
        if value != 200:
            return {"records": [root, {**other, "値": value, "状態": "確定", "確かめ": "通った"}],
                    "questions": [inquiry("again", "幅", 対象の記録=["root"])]}
        return {"records": [verified({r["番号"]: r for r in (root, other)}, n, value)
                            for n in ("root", "other")], "questions": []}

    monkeypatch.setattr(pipeline, "_saved_stage_execution", execute)
    target = tmp_path / "S10.json"
    pipeline.run_stage("S10", *args, answers={"q": ANSWER})
    admin, = pipeline.read_json(target)["questions"]
    number = admin["番号"]
    for value in (145, 200):
        correction = {"値": value, "単位": "mm"}
        pipeline.run_stage("S10", *args, answers={number: {
            "選んだ": "直す", "理由": "図の寸法を訂正する", "答えた人": "管理者", "訂正した答え": correction,
        }})
        result = pipeline.read_json(target)
        assert (number in result["答えで閉じた問い"]) == (value == 200)
    assert entered == [130, 145, 200]
    changed = next(row for row in result["値の記録"] if row["番号"] == "root")
    assert changed["値"] == 200
    assert changed["差し替え"]["答えた人"] == "管理者"


def test_review_gate_only_releases_after_management_correction_is_remeasured(tmp_path, monkeypatch):
    from src.services.harness_v2 import pipeline

    section = {**record("section", "S3", state="確定", value={"幅_mm": 200}), "手": "3-3"}
    beam = {**record("beam", "S5", state="確定", refs=["section"],
                     value={"幅_mm": 230, "上流がずれる": True}), "手": "5-2"}
    original = inquiry("width", "梁幅", stage="S5", 手="5-2", 対象の記録=["beam"], 受ける形={"単位": "mm"})
    args = _normal_inputs(tmp_path, monkeypatch, {"S3": {"records": [section]},
                                                   "S5": {"records": [beam], "questions": [original]}})
    calls = []

    def execute(name, history, previous, submitted, **_):
        assert name == "S5"
        entered = submitted.get("width", {}).get("値")
        calls.append(entered)
        return {"records": [beam if entered is None else {**beam, "値": {"幅_mm": entered}}], "questions": []}

    monkeypatch.setattr(pipeline, "_saved_stage_execution", execute)
    monkeypatch.setattr(s10_stage, "question_port", lambda *_, **__: lambda _: {"ありえない": [
        {"行": "beam", "数字": "230", "合わない相手": "section:幅_mm", "理由": "幅の差"},
    ]})
    target = tmp_path / "S10.json"
    pipeline.run_stage("S10", *args)
    old = pipeline.read_json(target)
    assert old["gate"]["門"] == gates.STOP
    question = old["gate"]["管理の問い"]["番号"]
    for value in (215, 200):
        pipeline.run_stage("S10", *args, answers={question: {
            "選んだ": "直す", "理由": "梁の幅を再確認した", "答えた人": "管理者", "元の問いの番号": "width",
            "訂正した答え": {"値": value, "単位": "mm"},
        }})
        revised = pipeline.read_json(target)
        assert (revised["gate"]["門"] != gates.STOP) == (value == 200)
    assert calls == [None, 215, 200]
    checked = next(r["値"]["再検算"] for r in revised["records"] if r["番号"] == "S10-review-1")
    assert checked["計算値"] == checked["照合値"] == 200
    pipeline.run_stage("S10", *args)
    resumed = pipeline.read_json(target)
    assert resumed["gate"]["門"] != gates.STOP
    assert next(r for r in resumed["値の記録"] if r["番号"] == "beam")["値"]["幅_mm"] == 200


def test_foundation_answer_releases_its_drawing_and_preserves_independent_saved_rows(tmp_path, monkeypatch):
    from src.services.harness_v2 import pipeline

    question = inquiry("q", "縮尺", stage="S2", 手="2-12", 図=["first"])
    foundation = {**record("first-foundation", "S2", question="q", value={"下流へ": None}), "手": "2-12"}
    previous_area = record("old", "S6", refs=[foundation["番号"]], value={"図": "first"})
    unrelated = record("other", "S6", state="確定", value={"図": "second", "面積_mm2": 45})
    stages = {
        "S2": {"records": [foundation], "questions": [question],
               "図の土台": {"図": {"first": {}, "second": {}}, "渡す図": {"second": {"既存": True}}}},
        "S6": {"records": [previous_area, unrelated], "床": [previous_area, unrelated]},
    }
    args = _normal_inputs(tmp_path, monkeypatch, stages)
    added = record("new", "S6", state="確定", refs=[foundation["番号"]],
                   value={"図": "first", "面積_mm2": 120})

    def execute(name, history, previous, submitted, **_):
        if name == "S2":
            ready = {"縮尺_mm_per_紙pt": 130}
            assert submitted["q"]["値"] == 130
            return {**previous, "records": [verified({foundation["番号"]: foundation}, foundation["番号"], {"下流へ": ready})],
                    "questions": [], "図の土台": {"図": {"first": {"状態": "確定"}},
                                               "渡す図": {"first": ready, "second": {"既存": False}}}}
        active = history["S2"]["図の土台"]["渡す図"]
        assert active == {"first": {"縮尺_mm_per_紙pt": 130}, "second": {"既存": True}}
        if name == "S6":
            return {**previous, "records": [added, {**unrelated, "値": {"図": "second", "面積_mm2": 0}}],
                    "床": [added], "questions": []}
        return previous

    monkeypatch.setattr(pipeline, "_saved_stage_execution", execute)
    pipeline.run_stage("S10", *args, answers={"q": ANSWER})
    result = pipeline.read_json(tmp_path / "S10.json")
    assert result["答えで閉じた問い"] == ["q"]
    current = {row["番号"]: row for row in result["値の記録"]}
    assert "old" not in current and current["new"] == added
    assert current["other"] == unrelated
    assert result["追加の引き渡し"]["S6"]["床"] == ["new"]
    pipeline.run_stage("S10", *args)
    assert pipeline.read_json(tmp_path / "S10.json")["値の記録"] == result["値の記録"]


def test_question_order_uses_wall_recheck_evidence_from_the_normal_entry(tmp_path, monkeypatch):
    from src.services.harness_v2 import pipeline, s6_stage
    from test_harness_v2_pre6a_shapes import shape_job

    root = record("top", "S2", question="q")
    wall = {**record("wall", state="確定", value={
        "図": "plan", "階識別子": "1FL", "符号": "W1", "独立壁": True,
        "線の端_mm": [[(20, 46), (80, 46)], [(20, 54), (80, 54)]],
    }), "手": "4-1"}
    section = record("wall-section", "S3", state="確定",
                     value={"符号": "W1", "部材の種類": "壁", "断面": {"厚さ_mm": 8}})
    partner = record("beam", "S5", state="確定")
    job = shape_job()
    height = {"下端_mm": 0, "上端_mm": None, "上に接する部材": "beam", "頼った値": ["top", "beam"]}
    result, questions = s6_stage._wall(wall, job, [], [section], [], height, {}, related=["beam"])
    independent, independent_questions = s6_stage._wall(
        {**wall, "番号": "other-wall"}, job, [], [section], [],
        {**height, "上に接する部材": None, "頼った値": ["top"]}, {},
    )
    args = _normal_inputs(tmp_path, monkeypatch, {
        "S2": {"records": [root], "questions": [inquiry("q", "天端", stage="S2")]},
        "S3": {"records": [section]}, "S4": {"records": [wall, {**wall, "番号": "other-wall"}]},
        "S5": {"records": [partner]},
        "S6": {"records": [result, independent], "questions": [*questions, *independent_questions]},
    })
    pipeline.run_stage("S10", *args)
    output = pipeline.read_json(tmp_path / "S10.json")
    early = next(q for q in output["questions"] if q["番号"] == "q")
    assert early["後ろの問いの件数"] == 1
    assert set(early["後ろの問いの候補"]) == {q["番号"] for q in [*questions, *independent_questions]}


def test_end_nonfoundation_answer_replaces_only_dependent_members_through_reports(tmp_path, monkeypatch):
    from src.services.harness_v2 import pipeline
    from test_harness_v2_c11_stage import member

    root = {**record("span", "S4", question="q", value={"図": "first"}), "手": "4-2"}
    question = inquiry("q", "寸法", stage="S4", 手="4-2", 図="first", 受ける形={"単位": "mm"})
    old = {**member("old", 図="first"), "頼った値": ["span"]}
    added = {**member("new", 図="first"), "頼った値": ["span"]}
    other = {**member("other", 図="second"), "頼った値": []}
    stages = {
        "S4": {"records": [root], "questions": [question]},
        "S6": {"records": [old, other], "支え": [old, other]},
        "S7": {"records": [record("ref", "S7", refs=["old"], value={"図": "first"})]},
    }
    args = _normal_inputs(tmp_path, monkeypatch, stages)
    args[2].joinpath("S10.json").unlink(missing_ok=True)

    def execute(name, history, previous, submitted, **_):
        if name == "S4":
            return {**previous, "records": [verified({"span": root}, "span", {"図": "first", "寸法_mm": 130})],
                    "questions": []}
        if name == "S6":
            return {**previous, "records": [added, {**other, "値": {"図": "second"}}], "支え": [added]}
        if name == "S7":
            assert {r["番号"] for r in history["S6"]["records"]} == {"new", "other"}
            return {**previous, "records": []}
        return previous

    monkeypatch.setattr(pipeline, "_saved_stage_execution", execute)
    pipeline.run_stage("S10", *args, answers={"q": ANSWER})
    saved = pipeline.read_json(tmp_path / "S10.json")
    assert saved["答えで閉じた問い"] == ["q"]
    assert set(saved["除いた記録"]) == {"old", "ref"}
    assert next(r for r in saved["値の記録"] if r["番号"] == "other")["値"] == other["値"]
    pipeline.run_stage("S11", *args)
    result = pipeline.read_json(tmp_path / "S11.json")
    assert {r["値"]["部材の記録"]: r["値"]["㎡"] for r in result["数量"]} == {"new": 6, "other": 6}


def test_end_notice_clock_delivers_to_each_recipient_and_keeps_receipt_separate(tmp_path, monkeypatch):
    from src.services.harness_v2 import pipeline, s10_notices

    rows = {"S4": {"records": [record("a", question="q")], "questions": [inquiry("q", "a")]}}
    args = _normal_inputs(tmp_path, monkeypatch, rows)
    monkeypatch.setenv("FORMWORK_HARNESS_REMIND_HOURS", "1")
    monkeypatch.setenv("FORMWORK_HARNESS_ESCALATE_HOURS", "2")
    pipeline.run_stage("S10", *args, question_settings={"now": NOW})
    original = (tmp_path / "S10.json").read_bytes()
    current = NOW

    def clock():
        return current

    def wait(duration):
        nonlocal current
        current += timedelta(seconds=duration)

    s10_notices.watch_answers(tmp_path, clock=clock, wait=wait)
    assert current == NOW + timedelta(hours=2)
    [reminder] = s10_notices.inbox(tmp_path, "積算者")
    [escalation] = s10_notices.inbox(tmp_path, "管理")
    assert s10_notices.acknowledge(tmp_path, "管理", reminder["番号"], now=current) is False
    assert s10_notices.acknowledge(tmp_path, "積算者", reminder["番号"], now=current) is True
    s10_notices.watch_answers(tmp_path, clock=clock, wait=wait)
    assert s10_notices.inbox(tmp_path, "積算者") == []
    assert s10_notices.inbox(tmp_path, "管理") == [escalation]
    assert (tmp_path / "S10.json").read_bytes() == original
