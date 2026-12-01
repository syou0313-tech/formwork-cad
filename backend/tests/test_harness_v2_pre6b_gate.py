"""記録・接続・出口の審査についての監査指摘 25〜28。"""

import pytest

from src.services.harness_v2 import gates, s5_stage, s6_stage as stage
from test_harness_v2_pre6b_wall import JOB, measured_wall, opening_mark, measure_openings
from test_harness_v2_s4 import fixture, line, mark
from test_harness_v2_s6 import edges, ring


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘25: 閉じない外周の実寸と採用元の原線番号が残らない")
def test_25_keeps_open_outline_bounds_and_original_line_identity():
    truth, roles, base, lists, raw = fixture()
    base["図の土台"]["渡す図"]["plan"]["縮尺_mm_per_紙pt"] = 10
    raw[1].words = []
    raw[1].segments = [line(*a, *b) for a, b in edges(ring(10, 20, 50, 60))[:-1]]
    result = stage.run_stage(truth, roles, base, lists, {}, {}, raw, evidence={
        "図": {"plan": {"外形線_mm": edges(ring(100, 200, 500, 600))[:-1]}},
    })
    (outline,) = [row for row in result["records"] if row["手"] == "6-0"]
    position = outline["根拠の位置"]
    assert position["bbox_mm"] == [100, 200, 500, 600]
    assert position["紙の上の位置"]["bbox_pt"] == [0, 0, 119, 109]
    assert outline["値"]["面積_mm2"] is None and outline["状態"] != "確定"
    assert len(outline["値"]["閉じない辺_mm"]) == 3
    sources = outline["値"].get("原線の根拠", [])
    assert {source["原線"] for source in sources} == {0, 1, 2}
    assert {source["頁"] for source in sources} == {"S-TEST"}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘25: 原線から採った床外周の辺に出所がない")
def test_25_keeps_each_used_line_and_excludes_unrelated_ink_from_a_closed_outline():
    truth, roles, base, lists, raw = fixture()
    base["図の土台"]["渡す図"]["plan"]["縮尺_mm_per_紙pt"] = 10
    lists["断面"].append({"番号": "slab-section", "状態": "確定", "値": {
        "符号": "S1", "部材の種類": "スラブ", "断面": {"厚さ_mm": 150},
    }})
    raw[1].words = [mark("S1", 30, 40)]
    raw[1].segments = [
        *(line(*a, *b) for a, b in edges(ring(10, 20, 50, 60))),
        line(80, 70, 95, 70),
    ]
    result = stage.run_stage(truth, roles, base, lists, {}, {}, raw)
    (outline,) = [row for row in result["records"] if row["手"] == "6-0"]
    assert outline["根拠の位置"]["bbox_mm"] == [100, 200, 500, 600]
    sources = outline["値"].get("原線の根拠", [])
    assert {source["原線"] for source in sources} == {0, 1, 2, 3}
    assert {source["頁"] for source in sources} == {"S-TEST"}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘25: 壁の見付がある開口に建物座標の実寸箱を残さない")
def test_25_keeps_elevation_coordinates_separate_from_the_building_and_paper_boxes():
    wall = measured_wall()
    wall["値"]["外周_mm"] = ring(2000, 3000, 5000, 3200)
    wall["値"]["線の端_mm"] = [[(2000, 3000), (5000, 3000)], [(2000, 3200), (5000, 3200)]]
    observed = opening_mark(位置_mm=(2600, 3100), 壁の端からの距離_mm=100, 床からの開口下端_mm=500)
    (opening,), _ = measure_openings([wall], [observed])
    position = opening["根拠の位置"]
    assert position["bbox_mm"] == [2100, 3000, 3100, 3200]
    assert position["紙の上の位置"]["bbox_pt"] == observed["bbox_紙pt"]
    corners = {tuple(point) for edge in opening["辺ごとの接する物"] for point in edge["辺"]}
    assert corners == {(100, 500), (1100, 500), (1100, 1100), (100, 1100)}


def run_with_column(*, width=20, **kwargs):
    truth, roles, base, lists, raw = fixture()
    column = s5_stage.record(
        "column", "交点の支え", {"種類": "柱", "図": "plan", "床の階": "1階", "階識別子": "1FL",
        "外周_mm": ring(10, 10, 30, 30), "幅_mm": width, "断面の記録": ["section"]},
        "確定", "線", "合成の柱と断面", {"頁": "P1"}, refs=["section"], box=[10, 10, 30, 30],
    )
    return stage.run_stage(truth, roles, base, lists, {}, {"支え": [column]}, raw, evidence={
        "辺の確認": {"column": "周囲に他の部材なし"},
    }, **kwargs)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘26: 側面の四辺だけで柱の面接続を 1／1 と数える")
def test_26_counts_a_column_missing_both_horizontal_faces_as_zero_of_one():
    result = run_with_column()
    (column,) = result["支え"]
    assert len([e for e in column["辺ごとの接する物"] if e["面"].startswith("側面")]) == 4
    assert result["gate"][stage.CONTACT] == [0, 1]
    assert dict(result["gate"]["後で詰める"])["面の辺の接続が未確定"] == 1


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘27: 仮の行の検算成功を確定割合の分子に足す")
def test_27_counts_confirmed_rows_once_independently_of_the_three_checks():
    records = [
        stage.make_record("one", "6-1", "梁の形", {"長さの照合": True},
                          "仮", "線", "梁端を確認待ち", JOB),
        stage.make_record("two", "6-8a", "建具の台帳", {"記号": "AW1"},
                          "確定", "リスト", "合成表で個数を照合済み", JOB),
    ]
    measurements = {stage.LENGTH: [True], stage.CONTACT: [True], stage.JOINERY: [True]}
    gate = stage.exit_gate(measurements, records, [], {}, min_ratio=0.75)
    assert [gate[key] for key in stage.METRICS] == [[1, 1], [1, 1], [1, 1]]
    assert gate["決まった割合"] == 0.5
    assert gate["門"] == gates.PROVISIONAL
    assert gate["後で詰める"]


def column_width_review(request):
    rows = [row for row in request["表"] if row["行"] == "column-S6-shape"]
    if rows and rows[0]["値"]["幅_mm"] == 70:
        return {"ありえない": [{"行": "column-S6-shape", "数字": "70", "合わない相手": "柱の輪郭の幅",
                            "理由": "確定幅は70 mm、輪郭から測った幅は20 mm"}]}
    return {"ありえない": []}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘28: 独立に確かめられる柱幅の誤りを門と人の再測定につなげない")
def test_28_stops_for_verified_wrong_width_and_reopens_after_i6_and_remeasurement():
    upstream = [{"番号": "section", "段": "S3", "頼った値": []}]
    first = run_with_column(width=70, reviewer=column_width_review, prior_records=upstream)
    (review,) = [row for row in first["records"] if row["番号"] == "S6-review"]
    (issue,) = review["値"]["指摘"]
    assert issue["確かめ"] == "通った"
    gate = first["gate"]
    assert gate["門"] == gates.STOP
    assert "column-S6-shape" in gate.get("原因の記録", [])
    assert sum(n for _, n in gate["上流がずれる原因"]) == 1
    manager = gate["管理の問い"]
    assert manager["入力の型"] == "I6" and manager["宛て"] == "管理"
    answer = {manager["番号"]: {"選んだ": "直す", "理由": "断面を原図で照合して幅を直す"}}

    calls = []

    def remeasure(first_stage, sources):
        calls.append((first_stage, list(sources)))
        return {"門": gates.PROVISIONAL}

    corrected = run_with_column(width=20, reviewer=column_width_review, prior_records=upstream,
                                previous_gate=gate, answers=answer, remeasure=remeasure)
    assert len(calls) == 1 and calls[0][0] == "S3"
    assert "column-S6-shape" in calls[0][1]
    (resolved,) = [q for q in corrected["questions"] if q["番号"] == manager["番号"]]
    assert resolved["状態"] == "閉じた"
    assert corrected["gate"]["門"] != gates.STOP
