"""段が実際に開く問い・受領票を同じ合成の通信で照合する。"""

from types import SimpleNamespace

import pytest

from src.services.harness_v2 import s1_page_roles, s3_stage, s5_stage, s6_stage
from test_harness_v2_pre11_ports import fake_http, port, send, stream_reply, wire_json
from test_harness_v2_s1 import SIZE, _pages
from test_harness_v2_s3 import run as read_table
from test_harness_v2_s4 import mark
from test_harness_v2_s5 import foundation_plan


def test_cell_disagreement_reaches_stage_question(fake_http, send):
    read = read_table([["符号", "B×D"], ["G1", ""]])
    answers = [{"幅": width, "せい": 500, "見えた文字": f"{width}×500", "根拠": reason}
               for width, reason in [(300, "初回の升目"), (400, "再読の升目")]]
    fake_http.replies.extend(stream_reply(wire_json(answer)) for answer in answers)
    with port(send) as ai:
        s3_stage.answer_cells(read, {}, [{"番号": "plan", "符号": "G1", "幅_mm": 400}], ai.for_stage("S3"))
    assert len(fake_http.requests) == 2
    [human] = [q for q in read["questions"] if q["手"] == "3-5" and q["状態"] == "開いている"]
    assert human["候補"][:2] == answers
    proof = next(r for r in read["records"] if r.get("AI の試行"))
    assert proof["状態"] != "確定" and proof["問いの番号"] == human["番号"]


def test_beam_end_disagreement_maps_both_faces_to_stage_question(fake_http, send):
    replies = [{"端": "2", "根拠": "初回の端面"}, {"端": "1", "根拠": "再読の端面"}]
    fake_http.replies.extend(stream_reply(wire_json(answer)) for answer in replies)
    job = {"頁番号": 1, "紙面に戻す": lambda p: (p[0] / 20, p[1] / 20),
           "raw": SimpleNamespace(size=(120, 120), words=[])}
    rails = [[(0, 0), (1000, 0)], [(0, 100), (1000, 100)]]
    faces = [{"番号": name, "面_mm": [(x, 0), (x, 100)]}
             for name, x in (("start-a", 0), ("start-b", 50), ("end", 1000))]
    with port(send) as ai:
        chosen, [human], trace = s6_stage._choose_ends(
            "beam", job, {}, rails, [faces[:2], faces[2:]], 100, 1000, [],
            ai.for_stage("S6"), [0, 0, 52, 10], {},
        )
    assert chosen[0] is None and len(trace) == 2
    assert [(entry["支えの記録"], entry["答え"]["根拠"]) for entry in human["AI の候補"]] == [
        ("start-b", "初回の端面"), ("start-a", "再読の端面"),
    ]


def test_support_stage_validation_is_written_to_shared_receipt(fake_http, send):
    args = foundation_plan()
    args[-1][1].words = [mark("文字甲", 20, 50), mark("F1", 100, 50)]
    answer = {"種類": "独立基礎", "近くの文字": "文字甲", "根拠": "外周"}
    fake_http.replies.append(stream_reply(wire_json(answer)))
    with port(send) as ai:
        s5_stage.run_stage(*args, judge=ai.for_stage("S5"))
        [receipt] = ai.receipts.values()
    assert receipt["段の検算"]["採否"] == "通った"


@pytest.mark.parametrize("stage", ["S1", "S5", "S6"])
def test_stage_reviews_require_a_numeric_claim(stage, fake_http, send):
    point = {"行": "row", "数字": "不明", "理由": "数値が読めない", "合わない相手": "幅"}
    fake_http.replies.append(stream_reply(wire_json({"ありえない": [point]})))
    with port(send) as ai:
        reviewer = ai.for_stage(stage)
        if stage == "S1":
            result = s1_page_roles.run_pages("sample", "abcdef123456", _pages(),
                                              {p: SIZE for p in _pages()}, reviewer=reviewer)
            issues = result["review_ai"]
        elif stage == "S5":
            review, _, _ = s5_stage._review(reviewer, [], {}, [], {})
            issues = review["値"]
        else:
            review, _ = s6_stage._review(reviewer, [], {}, [], {})
            issues = review["値"]["指摘"]
        [receipt] = ai.receipts.values()
    assert receipt["AI の問い"]["答え"]["ありえない"] == [point]
    assert receipt["指摘"] == issues == []


@pytest.mark.parametrize(("measured", "verdict"), [(150, "通った"), (110, "通らない")])
def test_shape_review_shares_length_comparison_with_receipt(measured, verdict, fake_http, send):
    point = {"行": "beam", "数字": "100", "理由": "長さを確認", "合わない相手": "寸法の文字"}
    fake_http.replies.append(stream_reply(wire_json({"ありえない": [point]})))
    source = s6_stage.make_record("beam", "6-1", "梁の形", {"寸法の文字_mm": 100, "長さ_mm": measured},
                                  "確定", "線", "合成した梁", {})
    with port(send) as ai:
        questions = []
        review, _ = s6_stage._review(ai.for_stage("S6"), [source], {}, questions, {})
        [finding] = ai.receipts["Q12-S6"]["指摘"]
    assert finding["確かめ"] == review["値"]["指摘"][0]["確かめ"] == verdict
    assert {finding["検算"]["計算値"], finding["検算"]["照合値"]} == {100, measured}
    assert not questions


def test_late_support_failure_reopens_the_shared_verdict(fake_http, send):
    from src.services.harness_v2 import s0_intake

    args = foundation_plan()
    args[-1][1].words[0] = mark("文字甲", 20, 50)
    other = s0_intake.shelf_record(
        "shelf", "支え", {"図": "plan", "通り": {"X": "X2", "Y": "Y1"}, "種類": "杭"},
        "S0 0-3", "5-1", "比較", "別図", "p2", [1, 2, 3, 4], [],
    )
    fake_http.replies.append(stream_reply(wire_json({"種類": "独立基礎", "近くの文字": "文字甲", "根拠": "外周"})))
    with port(send) as ai:
        result = s5_stage.run_stage(*args, judge=ai.for_stage("S5"), shelves=[other])
        [receipt] = ai.receipts.values()
    assert result["支え"][0]["AI の問い"]["状態"] == "人の確認待ち"
    assert receipt["段の検算"]["採否"] == "通らない"
