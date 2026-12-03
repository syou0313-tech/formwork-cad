import pytest

from src.services.harness_v2 import gates, s2_foundation as s2
from src.services.harness_v2 import s8_handoff
from tests.test_harness_v2_s2 import plan


def test_missing_foundation_waits_on_one_figure_and_exposes_only_resolved_values():
    marks = [{"採る値_mm": 800, "actual_mm": 700, "検算の手": "9-1"}]
    ready = {"number": "ready", "state": "確定", "mm_per_pt": 1, "check": {"result": "印", "marks": marks}}
    held = {"number": "held", "state": "確定", "mm_per_pt": 1, "check": {"result": "戻す"}}
    grids = {"groups": {"X": {"連続": True}, "Y": {"連続": True}}}
    good_place = {"結果": "重ねた", "建物の座標": {"軸": {"X": {}, "Y": {}}}}
    figures = [dict(figure=ready, page="p1", grids=grids),
               dict(figure=held, page="p2", grids=grids)]
    roles = {n: {"読む": True, "役目": "床伏図・梁伏図",
                 "階の対応": [{"床の階": "2階", "支える柱": "1階"}]} for n in ("ready", "held")}
    zone = {"状態": "確定", "工区": ["全体"]}
    placements = {"ready": good_place, "held": good_place}
    ranges = {n: {"結果": "範囲内"} for n in placements}
    result = s2.hold_figures(figures, roles, placements, ranges, zone, [])
    assert set(result["渡す図"]) == {"ready"}
    assert result["渡す図"]["ready"]["印を付けた寸法線"] == marks
    assert result["図"]["held"]["状態"] == "不明"
    assert result["questions"][0]["入力の型"] == "I1"


def test_gate_counts_real_open_questions_and_marks():
    scale = {"f": {"結果": "人に聞く", "問い": "Q-x"}}
    findings = {"figures": {"out": {"結果": "範囲外", "印": "範囲外（読まない・計算しない）"}}, "records": []}
    gate = s2.exit_gate([True, False], None, findings, scale, [{"番号": "Q-x"}], [])
    assert gate["門"] == gates.PROVISIONAL
    assert gate["測定"]["通り芯の名前の並びが連続"] == [1, 2]
    assert gate["測定"]["範囲外の図に印"] == [1, 1]
    assert gate["測定"]["縮尺の後回しの図が 0"] == [1, 1]
    assert gate["後で詰める"]
    invalid = s2.exit_gate([True], None, findings, scale, [], [])
    assert invalid["門"] == gates.STOP
    assert invalid["管理の問い"]["入力の型"] == "I6"


def test_review_only_stops_on_independently_checked_finding():
    point = {"行": "plan", "数字": "10", "合わない相手": "通り芯間の和", "理由": "10 と 20"}
    facts = [{"行": "plan", "数字": "10", "何": "通り芯間の和",
              "理由": "通り芯間の和と建物の長さが違う"}]
    checked = s2.review_foundation(lambda request: {"ありえない": [point]}, {}, [], facts)
    assert checked["上流がずれる原因"] == {"通り芯間の和": 1}
    unchecked = s2.review_foundation(lambda request: {"ありえない": [point]}, {}, [], [])
    assert unchecked["questions"][0]["入力の型"] == "I6"
    assert not unchecked["上流がずれる原因"]


def test_incomplete_hand_pick_proof_stops_gate():
    records = [{"番号": "hand", "状態": "手拾い", "手拾いの証明": {"場所": "p1"}}]
    gate = s2.exit_gate([], None, {"figures": {}, "records": []}, {}, [], records)
    assert gate["門"] == gates.STOP
    assert gate["手拾い"] == 1


def test_next_stage_converts_paper_point_using_scale_and_axis_mapping():
    placement = {"縮尺_mm_per_紙pt": 20,
                 "建物の座標": {"軸": {"X": {"図の向き": "x", "向き": 1, "ずらし_mm": -100},
                                      "Y": {"図の向き": "y", "向き": -1, "ずらし_mm": 500}}}}
    assert s2.building_point(placement, 10, 15) == {"X_mm": 100, "Y_mm": 200}
    assert s2.building_point(None, 10, 15) is None


def test_stage_without_grounding_places_a_question_instead_of_adopting_a_role():
    figure = {"number": "f", "state": "不明", "deferred": {"組": "Q-scale"}}
    s1 = {"pages": [{"page": 1, "図": [{"number": "s1-f", "s0": "f", "読む": True, "役目": None}]}]}
    result = s2.run_foundation({"pages": [{"page": 1, "figures": [figure]}]}, s1)
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["gate"]["測定"]["縮尺の後回しの図が 0"] == [1, 1]
    assert result["図の土台"]["渡す図"] == {}
    assert any(q["番号"] == "Q-s1-f-foundation-role" for q in result["questions"])


@pytest.mark.parametrize(("picked", "expected"), [("東", "範囲内"), ("西", "範囲外")])
def test_selected_scope_saves_the_coordinates_used_by_the_stage(picked, expected):
    figure = plan(decided=True, number="S0-test-p1-f1")
    number = figure["number"]
    truth = {"pages": [{"page": 1, "figures": [figure]}]}
    roles = {"pages": [{"page": 1, "図": [{"number": "S1-test-p1-f1", "s0": number, "読む": True,
              "役目": "床伏図・梁伏図", "役目の状態": "確定", "階の状態": "確定", "階": ["2階"], "支える柱": ["1階の柱"]}]}]}
    answer = {"選んだ": s2.zones.NONE_OF_THESE, "境": [{"通り芯": s2.zones.NOT_ON_GRID, "軸": "X", "位置_mm": 6000,
               "両側": ["東", "西"]}], "拾う工区": [picked], "境の部材": "東"}
    actual = s2.s0.make_record(f"{number}-actual", "図の実寸化", {"線": len(figure["data"]["lines"])},
                               "確定", "線", ["D16"], "模擬図の実寸化", "p1")
    result = s2.run_foundation(truth, roles, zone_answer=answer, upstream_records=[actual])
    records = {row["番号"]: row for row in result["records"]}
    scope = records[f"{number}-zone"]
    placement = records[f"{number}-place"]

    assert scope["状態"] == "確定" and scope["値"]["結果"] == expected
    assert scope["頼った値"] == ["S2-zone", placement["番号"]]
    assert placement["状態"] == "確定"
    assert placement["値"]["描画の範囲_mm"]["X"] == [-1700, 5000]
    evidence = s8_handoff.evidence_index([scope], records)
    assert evidence["記録"][placement["番号"]]["状態"] == "確定"
    assert evidence["記録"][actual["番号"]]["状態"] == "確定"
    if expected == "範囲外":
        assert records[f"{number}-foundation"]["頼った値"] == [scope["番号"]]


def test_scale_shelf_comparison_remains_a_structured_record():
    from src.services.harness_v2 import s0_intake as s0

    f = {"number": "f", "state": "不明", "deferred": {"組": "Q-scale"}, "棚": "shelf"}
    shelf = s0.shelf_record("shelf", "縮尺", {"案": "1/20"}, "S0 0-5", "2-4b",
                            "比べる", "初回の読み", "p1", None, [])
    result = s2.run_foundation({"pages": [{"page": 1, "figures": [f]}]}, {"pages": []}, shelves=[shelf])
    read = next(r for r in result["records"] if r["番号"] == "f-shelf-2-4b")
    assert set(s0.RECORD_KEYS) <= set(read)
    assert read["頼った値"] == ["shelf", "f-scale-2-4b"]
    assert read["値"]["最初の読み"] == "1/20"
    assert read["問いの番号"] == "Q-scale"


def test_inclined_grid_crossing_and_member_audit_use_building_coordinates():
    line = {"名前": "A1", "端_mm": [[0, 0], [1000, 1000]], "角度": 45.0, "注意": True}
    assert s2.inclined_intersection(line, "X", 200) == {"X_mm": 200, "Y_mm": 200}
    assert s2.inclined_intersection(line, "Y", 700) == {"X_mm": 700, "Y_mm": 700}
    tagged = s2.inclined_member_notes([
        {"番号": "beam", "種類": "梁", "点": [[200, 200], [800, 800]]},
        {"番号": "other", "種類": "壁", "点": [[200, 500], [800, 800]]},
    ], [line])
    assert [r["値"]["部材"] for r in tagged] == ["beam"]
    assert tagged[0]["値"]["注意"] is True



def test_foundation_review_uses_the_standard_payload_and_numbered_shapes():
    requests = []

    def reviewer(request):
        requests.append(request)
        return {"ありえない": []}

    result = s2.review_foundation(reviewer, {"測定": [1, 3]}, [{"行": 1}], [{"行": 1}])
    assert requests[0]["表"] == [{"行": 1}]
    assert requests[0]["門の数"] == {"測定": [1, 3]}
    assert requests[0]["検算"] == [{"行": 1}]
    assert result["records"][0]["AI の試行"]


@pytest.mark.parametrize("reads_again", (False, True))
def test_q3_received_before_rescaling_keeps_its_trial_without_adopting_a_stale_name(monkeypatch, reads_again):
    from PIL import Image
    from src.services.harness_v2 import pipeline
    from src.services.harness_v2.pipeline_ai import PipelineAI

    number = "S0-test-p1-f1"
    initial = plan(x_names=("X1", "", "X3"), number=number, decided=reads_again)
    after = plan(x_names=("X1", "" if reads_again else "X2", "X3"), number=number, decided=True)
    updated_id = f"{number}-scale-2-4b"
    after["縮尺の記録"] = updated_id
    monkeypatch.setattr(s2.spacing, "redecide_page", lambda *args, **kwargs: {
        "figures": {number: {"結果": "決まった", "figure": after}}, "records": [], "questions": [],
    })
    roles = {"pages": [{"page": 1, "図": [{"s0": number, "number": "S1-test-p1-f1", "読む": True,
                "役目": "床伏図・梁伏図", "役目の状態": "確定", "階の状態": "確定",
                "階": ["2階"], "支える柱": ["1階の柱"]}]}]}
    calls = []

    async def transport(question, attempt, image, system, user, **options):
        calls.append(question.number)
        return {"success": True, "名前": "X2", "根拠": "合成の丸"}

    with PipelineAI(transport, lambda page: Image.new("RGB", (500, 500), "white"), {1: (500, 500)}) as ai:
        result = s2.run_foundation({"pages": [{"page": 1, "figures": [initial]}]}, roles, reader=ai.for_stage("S2"))
        receipts = pipeline.stage_receipts(ai, result)
    qid = f"Q3-{number}-grid-X-2"
    assert calls == [qid]
    linked = receipts[qid]["採用した段の記録"]
    assert linked
    records = {r["番号"]: r for r in result["records"]}
    assert len(records) == len(result["records"])
    trial, = [records[r["番号"]] for r in linked if records[r["番号"]]["対象"] == "通り芯の文字の照会"]
    assert trial["値"]["答え"]["名前"] == "X2" and trial["値"]["検算"] == "通った", trial["値"]
    assert trial["根拠の位置"]["紙の上の位置"]["bbox_pt"]
    current = records[f"{number}-grid-X-2"]
    if reads_again:
        assert current["出どころ"] == "AI:Q3" and current["問いの番号"] == qid
        assert trial["頼った値"] == [updated_id]
    else:
        assert current["出どころ"] == "線+文字" and current["問いの番号"] != qid
        assert trial["値"]["行き先"] == "参考として残した"
        assert updated_id not in trial["頼った値"]
        assert not any(r["状態"] == "確定" and r["出どころ"] == "AI:Q3" for r in linked)
