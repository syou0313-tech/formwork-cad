from src.services.harness_v2 import s0_intake, s7_gate as gate


def record(number, value, *, state="確定", stage="S7", page="図-1"):
    return {**s0_intake.make_record(number, number, value, state, "文字", ["D16"], "合成した根拠",
                                    page=page, depends=("根拠-1",)), "段": stage}


def member(number="高さ-1", depth=580, state="確定"):
    return record(number, {"天端_1階基準_mm": 3200, "下端_1階基準_mm": 2620,
                           "せい_mm": 580, "リストのせい_mm": depth}, state=state)


def edge(number="辺-1", *, double=False, state="確定"):
    return record(number, {"扱い": "梁の側面", "梁の側面の高さ_mm": [160, 220],
                           "立ち上がりの面積_mm2": 600 if double else None}, state=state)


def test_gate_measures_each_requirement_and_needs_distinct_records():
    result = gate.exit_gate([member(), member()], [edge()])
    assert result["値"][gate.DEPTH] == [1, 1]
    assert result["値"][gate.EDGE] == [1, 1]
    assert result["値"]["門"] == "進める"
    assert result["頼った値"] == ["高さ-1", "辺-1"]
    assert result["番号"] == "S7-gate"


def test_missing_items_keep_their_denominator_and_pending_root_cause():
    result = gate.exit_gate([member(), member("高さ-2", None, "不明")], [edge()])
    assert result["値"][gate.DEPTH] == [1, 2]
    assert result["値"]["門"] == "仮で進める"
    assert result["値"]["後で詰める"]
    assert result["値"]["管理の問い"] is None
    assert gate.exit_gate([], [])["値"]["門"] == "仮で進める"


def test_confirmed_mismatch_stops_even_when_the_coverage_threshold_is_met():
    result = gate.exit_gate([member(depth=680)], [edge()], min_ratio=0)
    assert result["値"][gate.DEPTH] == [0, 1]
    assert result["値"]["門"] == "進めない"
    assert result["値"]["原因の記録"] == ["高さ-1"]
    assert result["値"]["管理の問い"]["入力の型"] == "I6"


def test_double_count_is_a_stop_even_if_provisional():
    result = gate.exit_gate([member()], [edge(double=True, state="仮")])
    assert result["値"][gate.EDGE] == [0, 1]
    assert result["値"]["門"] == "進めない"


def test_maximum_open_uses_the_number_of_distinct_open_questions():
    question = {"番号": "Q-1", "状態": "開いている"}
    result = gate.exit_gate([member()], [edge()], questions=[question, question], max_open=1)
    assert result["値"]["開いた問い"] == 1 and result["値"]["門"] == "進める"
    assert gate.exit_gate([member()], [edge()], questions=[question], max_open=0)["値"]["門"] == "仮で進める"


def test_review_contains_all_finished_categories_and_only_numeric_results():
    beam = record("梁-1", {"長さ_mm": 1200, "内法の長さ_mm": 1100, "符号": "説明用文字",
                            "両端の接続": ["柱-1", None]}, stage="S6")
    floor = record("床-1", {"外形から柱・梁を除いた面積_mm2": 800, "区画の面積_mm2": 900}, stage="S6")
    request = gate.review_request({"梁": [beam], "床": [floor], "柱": [member(depth=680)]},
                                  gate=gate.exit_gate([member(depth=680)], [edge()]))
    assert request.qid == "Q12" and not request.crops
    assert {row["行"] for row in request.shown["表"]} == {"梁-1", "床-1", "高さ-1"}
    assert "説明用文字" not in str(request.shown)
    assert request.shown["門の数"][gate.DEPTH] == [0, 1]
    facts = request.checks["review_facts"]
    assert {fact["行"] for fact in facts} == {"梁-1", "床-1", "高さ-1"}
    assert sum(fact["行"] == "梁-1" for fact in facts) == 2


def test_review_only_stops_on_proven_conflicts_and_groups_human_confirmation():
    row = member(depth=680)
    request = gate.review_request({"梁": [row, member("高さ-2")]})
    fact, = request.checks["review_facts"]
    confirmed = {"行": fact["行"], "数字": fact["数字"], "合わない相手": fact["何"], "理由": "数値差"}
    unknown = {"行": "高さ-2", "数字": "220", "合わない相手": "別の高さ", "理由": "確認が要る"}
    reply = {"ありえない": [confirmed, unknown, {**unknown, "数字": "221"}]}
    result = gate.accept_review(request, reply)
    assert result["記録"]["AI の答え"] == reply
    assert result["記録"]["値"]["指摘"][0]["確かめ"] == "通った"
    question, = result["questions"]
    assert question["入力の型"] == "I6"
    assert len(question["指摘"]) == 2
    result_gate = gate.exit_gate([member()], [edge()], reviews=[result["記録"]])
    assert result_gate["値"]["門"] == "進めない"


def test_unknown_review_row_is_sent_for_confirmation_with_the_table():
    request = gate.review_request({"梁": [member()]})
    reply = {"ありえない": [{"行": "未登録の行", "数字": "なし", "合わない相手": "原図", "理由": "感想"}]}
    result = gate.accept_review(request, reply)
    question, = result["questions"]
    assert question["送信した表"] == request.shown["表"]
    assert question["指摘"] == reply["ありえない"]
    assert result["記録"]["値"]["指摘"][0]["確かめ"] == "未"
    result_gate = gate.exit_gate([member()], [edge()], reviews=[result["記録"]],
                                 questions=result["questions"], max_open=0)
    assert result_gate["値"]["門"] == "仮で進める"


def test_bad_review_answer_has_a_single_shape_retry_then_asks_a_human():
    request = gate.review_request({"梁": [member()]})
    result = gate.accept_review(request, {})
    assert result["次"] is request
    final = gate.accept_review(request, {}, final=True)
    assert final["次"] is None and final["記録"]["状態"] == "不明"
    assert final["questions"][0]["入力の型"] == "I6"


def test_final_gate_and_gate_review_have_no_circular_dependency():
    heights, edges = [member()], [edge()]
    measurement = gate.exit_gate(heights, edges)
    request = gate.review_request({"梁": heights, "床": edges}, gate=measurement)
    review = gate.accept_review(request, {"ありえない": []})["記録"]
    final = gate.exit_gate(heights, edges, reviews=[review])
    assert final["番号"] not in review["頼った値"]
    assert review["番号"] in final["頼った値"]
    assert set(measurement["頼った値"]) <= set(review["頼った値"])


def test_expected_measurement_without_output_is_counted_and_stops():
    source = record("梁-1", {"符号": "梁-A"}, stage="S6")
    known = record("梁-2", {"符号": "梁-B"}, stage="S6")
    result = gate.exit_gate([member("梁-2-S7-ends")], [edge()],
                            expected={gate.DEPTH: [source, known]})
    assert result["値"][gate.DEPTH] == [1, 2]
    assert result["値"]["門"] == "進めない"
    assert result["値"]["原因の記録"] == ["梁-1"]
    assert "梁-1" in result["頼った値"]


def test_audit_20_gate_counts_unresolved_columns_independently_of_beam_depth():
    column = record("柱の高さ", {"階識別子": "2階"}, state="不明")
    result = gate.exit_gate([member()], [], records=[column], max_open=10)
    assert result["値"][gate.DEPTH] == [1, 1]
    assert result["値"]["決まった割合"] == 0.5
    assert result["値"]["門"] == "仮で進める"


def test_audit_21_nonnumeric_review_of_known_row_requests_source_confirmation():
    beam = member()
    beam["根拠の位置"]["紙の上の位置"] = {"bbox_pt": [1, 2, 3, 4]}
    request = gate.review_request({"梁": [beam], "床": []})
    result = gate.accept_review(request, {"ありえない": [
        {"行": "高さ-1", "数字": "なし", "合わない相手": "梁の支えの数", "理由": "支えの根拠が必要"},
    ]})
    question, = result["questions"]
    assert question["入力の型"] == "I6"
    assert "根拠-1" in question["頼った値"]
    assert question["行ごとの根拠の位置"] == {"高さ-1": beam["根拠の位置"]}
    assert result["記録"]["値"]["指摘"][0]["止める"] is False
