"""断面の原文と、符号の段で人が答える範囲を守る試験。"""

import pytest

from src.services.harness_v2 import s3_lists, s4_stage
from test_harness_v2_s3 import run as read_list
from test_harness_v2_s4 import fixture as plan_fixture, line


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="3-2 が千位区切り付きの断面を 3-5 に回す")
def test_written_grouped_dimensions_do_not_require_ai():
    result = read_list([["符号", "B×D"], ["G1", "650×1,250"]])
    assert not [q for q in result["questions"] if q.get("型") == "Q5"]
    section, = result["sections"]
    assert section["状態"] == "確定"
    assert section["値"]["断面"] == {"幅": 650, "せい": 1250}
    assert any(row["値"] == "650×1,250" for row in result["records"])


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="3-2 が配筋の見出しを寸法欄に繰り上げる")
def test_rebar_heading_never_creates_a_dimension_question():
    result = read_list([
        ["符号", "端部", "端部", "中央"],
        ["", "B×D", "仕口部フープ", "B×D"],
        ["G1", "420×630", "2-D16@100", "420×630"],
    ])
    assert not [q for q in result["questions"] if q.get("型") == "Q5"]
    section, = result["sections"]
    assert section["値"]["断面"] == {"幅": 420, "せい": 630}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="3-5 も千位区切り付きの原文を数値に照合できない")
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


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="4-1 が同じ断面を待つ符号ごとに入力を求める")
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


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="4-4 が原線を共有する候補ごとに別の問いを出す")
def test_each_connected_shared_face_group_has_one_review():
    truth, roles, base, lists, raw = plan_fixture()
    raw[1].words.clear()
    raw[1].segments[:] = [line(0, y, 100, y) for y in (20, 30, 40, 60, 70, 80)]
    result = s4_stage.run_stage(truth, roles, base, lists, raw, pair_max_width=15)

    spans = result["スパン"]
    assert len(spans) == 4 and all(row["状態"] == "仮" for row in spans)
    question_ids = [row["問いの番号"] for row in spans]
    assert None not in question_ids and len(set(question_ids)) == 2
    assert all(question_ids.count(number) == 2 for number in set(question_ids))
    assert set(question_ids) <= {q["番号"] for q in result["questions"]}
