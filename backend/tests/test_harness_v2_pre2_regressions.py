"""断面の原文と、符号の段で人が答える範囲を守る試験。"""


from src.services.harness_v2 import s3_lists, s4_stage
from test_harness_v2_s3 import run as read_list
from test_harness_v2_s4 import fixture as plan_fixture, line


def test_written_grouped_dimensions_do_not_require_ai():
    result = read_list([["符号", "B×D"], ["G1", "650×1,250"]])
    assert not [q for q in result["questions"] if q.get("型") == "Q5"]
    section, = result["sections"]
    assert section["状態"] == "確定"
    assert section["値"]["断面"] == {"幅": 650, "せい": 1250}
    assert any(row["値"] == "650×1,250" for row in result["records"])


def test_rebar_heading_never_creates_a_dimension_question():
    result = read_list([
        ["符号", "端部", "端部", "中央"],
        ["", "B×D", "仕口部フープ", "B×D"],
        ["G1", "420×630", "2-D16@100", "420×630"],
    ])
    assert not [q for q in result["questions"] if q.get("型") == "Q5"]
    section, = result["sections"]
    assert section["値"]["断面"] == {"幅": 420, "せい": 630}


def test_readback_of_grouped_dimensions_obeys_plan_tolerance():
    question = s3_lists.q5_question("Q5-cell", "G1", "B×D", 1, [0, 0, 20, 20])
    answer = {"幅": 1050, "せい": 650, "見えた文字": "1,050×650", "根拠": "升目"}
    try:
        matched = s3_lists.accept_q5(question, answer, plan_mm={"幅": 1070, "せい": 650})
    except ValueError as error:
        raise AssertionError("寸法と升目の原文を照合できない") from error
    assert matched["record"]["状態"] == "確定"
    assert matched["record"]["AI の答え"] == answer
    different = s3_lists.accept_q5(question, answer, plan_mm={"幅": 1071, "せい": 650})
    assert different["review"]["入力の型"] == "I6"


def test_repeated_symbol_reuses_the_open_list_question():
    truth, roles, base, lists, raw = plan_fixture()
    raw[1].words.append({"text": "G1", "dir": "h", "bbox": [72, 49, 78, 51]})
    section, = lists["断面"]
    section.update({"状態": "不明", "問いの番号": "Q-S3-section"})
    section["値"]["断面"] = None
    lists["questions"] = [{"番号": "Q-S3-section", "状態": "開いている"}]

    result = s4_stage.run_stage(truth, roles, base, lists, raw)

    assert len(result["符号"]) == 2
    assert all(row["状態"] == "仮" for row in result["符号"])
    assert {row["問いの番号"] for row in result["符号"]} == {"Q-S3-section"}
    assert all(section["番号"] in row["頼った値"] for row in result["符号"])
    assert not [q for q in result["questions"] if q["手"] == "4-1"]


def test_one_review_keeps_independent_shared_face_locations_separate():
    truth, roles, base, lists, raw = plan_fixture()
    raw[1].words.clear()
    raw[1].segments[:] = [line(0, y, 100, y) for y in (20, 30, 40, 60, 70, 80)]
    result = s4_stage.run_stage(truth, roles, base, lists, raw, pair_max_width=15)

    spans = result["スパン"]
    assert len(spans) == 4 and all(row["状態"] == "仮" for row in spans)
    question_ids = [row["問いの番号"] for row in spans]
    assert None not in question_ids and len(set(question_ids)) == 1
    review = next(q for q in result["questions"] if q["番号"] == question_ids[0])
    groups = [set(place["項目の番号"]) for place in review["比較箇所"]]
    assert len(groups) == 2 and all(len(group) == 2 for group in groups)
    assert not groups[0] & groups[1]
    assert groups[0] | groups[1] == {row["項目の問いの番号"] for row in spans}


def test_deferred_line_pair_keeps_originals_and_can_be_reviewed_by_number():
    truth, roles, base, lists, raw = plan_fixture()
    raw[1].segments.extend([line(0, 5, 100, 5), line(0, 98, 100, 98)])
    result = s4_stage.run_stage(truth, roles, base, lists, raw)
    assert len(result["スパン"]) == 1
    held = [r for r in result["records"] if r["対象"] == "線の対の照合保留"]
    assert len(held) == 5 and all(row["状態"] == "不明" for row in held)
    record = next(row for row in held if row["値"]["線の対"] == [2, 3])
    bundle = next(q for q in result["questions"] if q["番号"] == record["問いの番号"])
    item = next(q for q in bundle["項目"] if q["番号"] == record["項目の問いの番号"])

    fixed = s4_stage.run_stage(truth, roles, base, lists, raw,
                               answers={item["番号"]: {"選んだ": "部材の線ではない"}})
    excluded = next(row for row in fixed["スパン"] if row["番号"] == record["番号"])
    assert excluded["値"]["対象外"] is True
    assert sum(row["対象"] == "線の対の照合保留" for row in fixed["records"]) == 4


def test_review_of_a_shared_line_can_close_just_the_selected_candidates():
    truth, roles, base, lists, raw = plan_fixture()
    raw[1].words.clear()
    raw[1].segments[:] = [line(0, y, 100, y) for y in (40, 50, 60)]
    first = s4_stage.run_stage(truth, roles, base, lists, raw, pair_max_width=15)
    pair_a, pair_b = first["スパン"]
    assert pair_a["問いの番号"] == pair_b["問いの番号"]
    answers = {pair_a["項目の問いの番号"]: {"選んだ": "G1"},
               pair_b["項目の問いの番号"]: {"選んだ": "部材の線ではない"}}
    latest = s4_stage.run_stage(truth, roles, base, lists, raw, pair_max_width=15, answers=answers)
    kept, excluded = latest["スパン"]
    assert kept["状態"] == "確定" and kept["値"]["符号"] == "G1"
    assert excluded["状態"] == "確定" and excluded["値"]["対象外"] is True


def test_stage_persists_accepted_items_from_a_partly_open_bundle():
    from src.services.harness_v2 import pipeline

    questions = [{"番号": "group", "状態": "開いている", "項目": [
        {"番号": "one", "状態": "閉じた"}, {"番号": "two", "状態": "開いている"},
    ]}]
    submitted = {number: {"選んだ": number} for number in ("one", "two", "group", "unrelated")}
    assert pipeline._saved_human_answers(questions, submitted) == {"one": submitted["one"]}


def test_a_pair_ruled_out_by_a_person_is_not_used_to_locate_a_mark():
    truth, roles, base, lists, raw = plan_fixture()
    raw[1].words.clear()
    raw[1].segments[:] = [line(0, y, 100, y) for y in (40, 50, 60)]
    first = s4_stage.run_stage(truth, roles, base, lists, raw, pair_max_width=15)
    choice = first["スパン"][0]["項目の問いの番号"]
    raw[1].words.append({"text": "G1", "dir": "h", "bbox": [20, 43, 24, 47]})
    result = s4_stage.run_stage(truth, roles, base, lists, raw, pair_max_width=15,
                               answers={choice: {"選んだ": "部材の線ではない"}})
    mark, = result["符号"]
    assert mark["値"].get("線の対") == [1, 2]
