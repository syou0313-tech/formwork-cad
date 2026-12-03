"""参照の割合、審査の受け口、門の集計を外部呼び出しなしで試す。"""
from src.services.harness_v2 import ai_roles, s0_intake, s8_gate, s8_matching, s8_shelves


def shelf(number, route):
    row = s0_intake.shelf_record(number, "拾った値", 100, "S0 0-11", "7-2",
                                 "順番待ち", "試験の入力", "P1", None, [])
    row["仮置き"]["行き先"] = route
    return row


def test_reference_ratio_counts_only_relevant_shelf_rows_and_stops_above_limit():
    rows = [shelf("r", "参考として残した（理由あり）"),
            shelf("z", "関係しない（配筋の印）"),
            *[shelf(f"u{i}", "後回し（原図を確認）") for i in range(4)]]
    classified = s8_shelves.classify_shelves(rows)
    result = s8_gate.measure_references(classified["records"])
    assert result["値"]["参考の件数"] == 1
    assert result["値"]["対象件数"] == 5
    assert result["値"]["上限超過"] is False
    assert result["頼った値"] == [r["番号"] for r in classified["records"]]
    assert s8_gate.measure_references(classified["records"], reference_max_ratio=.19)["値"]["上限超過"]
    assert s8_gate.measure_references(classified["records"][1:2])["値"]["割合"] is None


def test_review_request_uses_versioned_prompt_and_carries_gate_and_reference_rows():
    classified = s8_shelves.classify_shelves([shelf("r", "参考として残した（理由あり）")])
    reference = s8_gate.measure_references(classified["records"])
    metrics = {"門": "進める"}
    request = s8_gate.review_request([], metrics, [], reference=reference)
    assert request["問い"] == ai_roles.spec("Q12")["prompt"]
    assert request["型"] == "Q12"
    assert request["門の数"] == metrics
    assert request["表"][0]["番号"] == classified["records"][0]["番号"]
    assert request["表"][0]["値"]["参考の理由"] == "理由あり"
    assert request["指示文の版"]


def review_point(row_id="S8-shelf-r"):
    return {"行": row_id, "数字": "100", "合わない相手": "7-2 / m", "理由": "使用先がある"}


def test_reference_answer_keeps_reasons_ranks_effect_and_records_missing_or_bad_answer():
    rows = [shelf("r", "参考として残した（理由あり）"), shelf("a", "参考として残した（理由あり）")]
    classified = s8_shelves.classify_shelves(rows)
    reference = s8_gate.measure_references(classified["records"])
    request = s8_gate.review_request([], {}, [], reference=reference)
    point = review_point()
    answer = {"ありえない": [point]}
    result = s8_gate.accept_review(
        request, answer, verify=lambda point: {"記録": "fact-1", "戻す手": "7-2", "部材の番号": "m"},
    )
    assert result["records"][0]["値"]["結果"] == "参考から戻す"
    assert "fact-1" in result["records"][0]["頼った値"]
    assert result["summary"]["AI の答え"] == answer
    assert result["summary"]["値"]["参考の一覧"][0]["番号"] == point["行"]
    assert result["summary"]["値"]["参考の一覧"][0]["値"]["参考の理由"] == "理由あり"
    for invalid in [None, {}, {"ありえない": [{}]}]:
        result = s8_gate.accept_review(request, invalid)
        assert result["summary"]["状態"] == "不明"
        assert result["summary"]["値"]["表紙の注記"] == "参考の見直しをしていない"
        assert len(result["summary"]["値"]["参考の一覧"]) == 2


def test_review_questions_for_unverified_report_and_no_unverified_stop():
    request = s8_gate.review_request([{"番号": "row"}], {}, [])
    point = review_point("row")
    result = s8_gate.accept_review(request, {"ありえない": [point]})
    assert result["records"][0]["状態"] == "不明"
    assert result["questions"][0]["入力の型"] == "I6"
    assert result["records"][0]["問いの番号"] == result["questions"][0]["番号"]


def empty_checks():
    return {step: () for step in s8_gate.CHECKED_STEPS}


def test_gate_does_not_confuse_accounting_open_questions_and_upstream_errors():
    checks = empty_checks()
    line = s0_intake.make_record(
        "l1", "線の対", {"図": "fig", "線の対": [1, 2]}, "確定", "線", ["D16"],
        "試験の入力", page="P1",
    )
    lines = s8_matching.check_line_destinations([line], [])
    checks["8-2"] = lines["records"]
    result = s8_gate.exit_gate(checks, questions=lines["questions"])
    assert result["値"]["門"] == "仮で進める"
    assert result["値"]["黙って落ちる物"]["比較"] == "1/1"
    assert result["値"]["決まった割合"]["比較"] == "0/1"
    assert result["値"]["人に聞く"] == 1
    assert "管理の問い" in result["値"] and result["値"]["管理の問い"] is None
    assert {"8-1", "8-2", "8-2b", "8-2c", "8-2d", "8-3", "8-4", "8-5"} <= set(result["値"]["手ごとの数"])
    upstream = {**line, "値": {"結果": "数で確かめた食い違い", "上流がずれる": True},
                "確かめ": "通った"}
    blocked = s8_gate.exit_gate(checks, questions=lines["questions"], verified_upstream=[upstream])
    assert blocked["値"]["門"] == "進めない"
    assert blocked["値"]["管理の問い"]["入力の型"] == "I6"
    assert upstream["番号"] in blocked["頼った値"]


def test_gate_stops_above_reference_limit_and_allows_the_limit():
    checks = empty_checks()
    classified = s8_shelves.classify_shelves([
        shelf("r", "参考として残した（理由あり）"), shelf("h", "後回し（原図を確認）"),
    ])
    checks["8-2b"] = classified["records"]
    reference = s8_gate.measure_references(classified["records"])
    assert reference["値"]["比較"] == "1/2"
    assert reference["値"]["保留の件数"] == 1
    # 前の版で保存した行き先別の件数と上限だけでも同じ判定を再現できる。
    reference["値"].pop("仕分け済みの参考件数", None)
    reference["値"].pop("仕分け済みの参考が上限超過", None)
    result = s8_gate.exit_gate(checks, reference=reference)["値"]
    assert result["門"] == "進めない"
    assert ("棚の参考が上限を超えた", 1) in result["上流がずれる原因"]
    assert result["管理の問い"]["番号"] == "Q-S8-gate"
    allowed = s8_gate.measure_references(classified["records"], reference_max_ratio=0.5)
    request = s8_gate.review_request([], {}, [], reference=allowed)
    review = s8_gate.accept_review(request, None)
    result = s8_gate.exit_gate(checks, reference=allowed, review=review)
    assert result["値"]["門"] == "仮で進める"
    assert result["値"]["審査の結果"] == review["summary"]["番号"]


def test_gate_cross_checks_inventory_even_if_a_hand_returned_no_rows():
    checks = empty_checks()
    line = s0_intake.make_record(
        "l1", "線の対", {"図": "fig", "線の対": [1, 2]}, "確定", "線", ["D16"],
        "試験の入力", page="P1",
    )
    missing = s8_gate.exit_gate(checks, expected={"8-2": [line]})
    assert missing["値"]["門"] == "進めない"
    assert missing["値"]["黙って落ちる物"]["比較"] == "0/1"
    assert missing["値"]["手ごとの数"]["8-2"]["漏れの記録"] == ["l1"]
    assert "l1" in missing["頼った値"]

    complete = s8_matching.check_line_destinations([line], [])
    checks["8-2"] = complete["records"]
    gate = s8_gate.exit_gate(checks, expected={"8-2": [line]}, questions=complete["questions"], max_open=1)
    assert gate["値"]["黙って落ちる物"]["比較"] == "1/1"
    assert gate["値"]["開いた件数"] == 1
    assert not any("上限超過" in why for why, _ in gate["値"]["後で詰める"])


def test_verified_references_are_ordered_by_measured_effect():
    shelves = s8_shelves.classify_shelves(
        [shelf(name, "参考として残した（理由あり）") for name in ("smaller", "larger", "other")]
    )
    reference = s8_gate.measure_references(shelves["records"])
    request = s8_gate.review_request([], {}, [], reference=reference)
    points = [review_point(f"S8-shelf-{name}") for name in ("smaller", "larger")]
    result = s8_gate.accept_review(
        request, {"ありえない": points},
        verify=lambda p: {"記録": p["行"] + "-calc", "戻す手": "7-2",
                          "影響面積_m2": 2 if p["行"].endswith("larger") else 1},
    )
    ordered = result["summary"]["値"]["参考の一覧"]
    assert [r["番号"] for r in ordered] == ["S8-shelf-larger", "S8-shelf-smaller", "S8-shelf-other"]


def test_gate_counts_reference_and_unverified_review_without_counting_summary_as_another_issue():
    checks = empty_checks()
    reference = s8_gate.measure_references([])
    request = s8_gate.review_request([{"番号": "row"}], {}, [], reference=reference)
    review = s8_gate.accept_review(request, {"ありえない": [review_point("row")]})

    result = s8_gate.exit_gate(checks, expected=checks, reference=reference, review=review, max_open=1)["値"]

    assert result["手ごとの数"]["8-2d"]["確定"] == 1
    assert result["手ごとの数"]["8-5"]["未確定"] == 2
    assert result["決まった割合"]["比較"] == "1/3"
    assert result["門"] == "仮で進める"
    assert result["開いた件数"] == 1


def test_gate_distinguishes_unconnected_ledgers_from_verified_zero():
    checks = empty_checks()
    reference = s8_gate.measure_references([])
    request = s8_gate.review_request([], {}, [], reference=reference)
    review = s8_gate.accept_review(request, {"ありえない": []})

    unconnected = s8_gate.exit_gate(checks, reference=reference, review=review)["値"]
    assert unconnected["門"] == "仮で進める"
    assert unconnected["手ごとの数"]["8-1"]["台帳"] == "未接続"
    assert unconnected["部材の突き合わせ"]["台帳"] == "未接続"

    empty = s8_gate.exit_gate(checks, expected=checks, members=[], reference=reference, review=review)["値"]
    assert empty["門"] == "進める"
    assert empty["手ごとの数"]["8-1"]["台帳"] == "確認済みの対象なし"
    assert empty["部材の突き合わせ"]["台帳"] == "確認済みの対象なし"

    partial = s8_gate.exit_gate(checks, expected=checks, members=[], reference=reference, review=review,
                                unconnected=("8-1 断面の台帳",))["値"]
    assert partial["門"] == "仮で進める"
    assert ("8-1 断面の台帳が未接続", 1) in partial["後で詰める"]


def test_gate_reports_member_shortfall_separately_from_its_underlying_question():
    checks = empty_checks()
    line = s0_intake.make_record("l1", "線の対", {"図": "fig", "線の対": [1, 2]},
                                "確定", "線", ["D16"], "試験の入力", page="P1")
    lines = s8_matching.check_line_destinations([line], [])
    checks["8-2"] = lines["records"]
    pending = s8_matching.record("member-1", "8-5", "部材の突き合わせ", {},
                                 "仮", "線の行き先を確認する", lines["records"])
    member = s8_matching.record("member-2", "8-5", "部材の突き合わせ", {}, "確定", "照合済み")
    reference = s8_gate.measure_references([])
    review = s8_gate.accept_review(s8_gate.review_request([], {}, []), {"ありえない": []})
    result = s8_gate.exit_gate(checks, expected={**empty_checks(), "8-2": [line]}, members=[pending, member],
                               questions=lines["questions"], reference=reference, review=review, max_open=1)

    assert result["値"]["部材の突き合わせ"]["比較"] == "1/2"
    assert result["値"]["決まった割合"]["比較"] == "2/3"
    assert result["値"]["開いた件数"] == 1
    assert "member-1" in result["頼った値"]

    member_only = s8_gate.exit_gate(empty_checks(), expected=empty_checks(), members=[pending],
                                    reference=reference, review=review)["値"]
    assert member_only["部材の突き合わせ"]["比較"] == "0/1"
    assert member_only["門"] == "仮で進める"
    assert member_only["開いた件数"] == 0


def test_gate_stops_when_a_confirmed_shelf_handoff_has_no_use_destination():
    checks = empty_checks()
    record, = s8_shelves.classify_shelves([shelf("r", "参考として残した（理由あり）")])["records"]
    record["値"].update({"行き先": "数量に使った", "参考の理由": None})
    checks["8-2b"] = [record]
    reference = s8_gate.measure_references([record])
    result = s8_gate.exit_gate(checks, reference=reference)["値"]
    assert result["門"] == "進めない"
    assert result["上流がずれる原因"] == [("棚の行き先の記録の形が正しくない", 1)]
    assert result["漏れの件数"] == 0


def test_shelf_loss_requires_a_separate_disposition_even_if_another_row_cites_it():
    origins = [shelf("held", "未定"), shelf("other", "未定")]
    classified = s8_shelves.classify_shelves(origins[:1])["records"]
    classified[0]["頼った値"].append("other")
    result = s8_gate.exit_gate({"8-2b": classified}, expected={"8-2b": origins})["値"]
    assert result["手ごとの数"]["8-2b"]["漏れの記録"] == ["other"]
    assert result["門"] == "進めない"


def test_malformed_shelf_values_fail_the_gate_with_record_numbers():
    reference, = s8_shelves.classify_shelves([shelf("r", "参考として残した（理由あり）")])["records"]
    broken = {**reference, "値": {}}
    wrong_reason = {**reference, "番号": "reason", "値": {**reference["値"], "参考の理由": 100}}
    rows = [broken, wrong_reason]
    measure = s8_gate.measure_references(rows)
    assert measure["値"]["形が合わない"] == [broken["番号"]]
    assert measure["値"]["理由が無い"] == ["reason"]
    assert measure["値"]["棚の総数"] == 2
    assert s8_gate.exit_gate({"8-2b": rows}, reference=measure)["値"]["門"] == "進めない"
