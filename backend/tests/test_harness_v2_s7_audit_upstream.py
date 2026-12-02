"""前段監査の柱の方向別の根拠と、建具寸法の再照合を確かめる。"""

import hashlib

import pytest

from src.services.harness_v2 import gates, pipeline, s5_stage, s6_stage
from test_harness_v2_pre6b_joinery import ledger_parts, measured_wall
from test_harness_v2_s4 import fixture, line, mark
from test_harness_v2_s5 import outline


def test_04_column_answer_cannot_carry_a_witness_for_only_one_axis():
    truth, roles, base, lists, raw = fixture()
    base["図の土台"]["渡す図"]["plan"].update({
        "縮尺_mm_per_紙pt": 10,
        "通り芯_mm": {"X": {"X1": 350, "X2": 900}, "Y": {"Y1": 350, "Y2": 900}},
    })
    raw[1].segments = outline(40, 40, 60, 60) + [line(35, 30, 50, 30)]
    raw[1].words = [mark("C1", 50, 50), mark("200", 42.5, 29)]
    lists["断面"] = [{
        "番号": "column-section", "状態": "確定", "値": {
            "符号": "C1", "部材の種類": "柱", "階": "基礎", "断面": {"幅_mm": 200, "せい_mm": 200},
        },
    }]
    args = truth, roles, base, lists, {"符号": [], "スパン": []}, raw
    original, = s5_stage.run_stage(*args)["支え"]
    number = original["問いの番号"]
    witnesses = original["値"]["片寄りの根拠"]
    assert witnesses["X"] and not witnesses["Y"]
    answer = {"片寄り_mm": {"X": 150, "Y": 150}, "単位": "mm", "照合した寸法": witnesses}
    revised = s5_stage.run_stage(*args, answers={number: answer})
    measured, = revised["支え"]
    assert measured["状態"] != "確定"
    assert measured["値"]["片寄りの軸別の状態"]["Y"] == "仮"
    assert any(q["番号"] == number and q["状態"] == "開いている" for q in revised["questions"])


def test_06_saved_pipeline_passes_grounded_window_defaults_to_shape_stage(monkeypatch, tmp_path):
    source = tmp_path / "synthetic.pdf"
    source.write_bytes(b"synthetic")
    sha = hashlib.sha256(b"synthetic").hexdigest()
    out = tmp_path / "records"
    out.mkdir()
    truth = {"source_sha256": sha, "pages": []}
    monkeypatch.setattr(pipeline.s0, "load_truth", lambda _: truth)
    monkeypatch.setattr(pipeline, "_raw_pages", lambda *_: {})
    monkeypatch.setattr(pipeline, "PipelineAI", lambda *a, **kw: _AI())
    monkeypatch.setattr(pipeline, "stage_receipts", lambda *_: {})
    healthy = {**gates.outcome({}, {}), "決まった": 0, "全部": 0, "割合": 0}
    for stage in pipeline.STAGES[:pipeline.STAGES.index("S6")]:
        pipeline.save_json(out / f"{stage}.json", {
            "records": [], "questions": [], "gate": healthy, "原本の指紋": sha, "意味の辞書": [],
        })

    seen = []

    def shape(*_args, **kwargs):
        seen.append(kwargs["evidence"])
        return {"records": [], "questions": [], "gate": healthy}

    monkeypatch.setattr(pipeline.s6, "run_stage", shape)
    settings = {"窓の仮の高さの既定": {"高さ_mm": 900, "根拠": "合成の設定記録"}}
    pipeline.run_stage("S6", source, tmp_path / "intake", out, shape_settings=settings)
    assert seen[0]["窓の仮の高さの既定"] == settings["窓の仮の高さの既定"]
    assert pipeline.read_json(out / "S6.json")["形の設定"] == settings
    pipeline.run_stage("S6", source, tmp_path / "intake", out)
    assert seen[1] == seen[0]


class _AI:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def for_stage(self, *_args, **_kwargs):
        return None


@pytest.mark.parametrize("corrected_width, expected", [("1,200", False), ("1,000", True)])
def test_07_corrected_joinery_dimensions_are_compared_to_the_original_plan(corrected_width, expected):
    table, marks = ledger_parts()
    marks[0]["伏図の幅_mm"] = 1000
    marks[0]["頼った値"] = ["plan-width"]
    walls = [measured_wall()]
    _, questions, _, _ = s6_stage._door_ledger(table, marks, walls, [], None, {})
    number = questions[0]["番号"]
    answer = {
        "選んだ": "窓", "幅": corrected_width, "高さ": "800", "個数": "1個",
        "根拠": {"頁": 2, "bbox_紙pt": [0, 0, 50, 20], "記録": "table-row"},
    }
    rows, questions, _, checks = s6_stage._door_ledger(table, marks, walls, [], None, {number: answer})
    row, = rows
    assert (row["状態"] == "確定") is expected
    assert checks == [True]
    assert (questions[0]["状態"] == "閉じた") is expected
    if not expected:
        assert row["値"]["内法の食い違い"][0]["欄"] == "幅_mm"
        assert "plan-width" in row["頼った値"]


def _floor_repair_case():
    from shapely.geometry import Polygon
    from test_harness_v2_pre6a_shapes import edges, floor_sections, ring, shape_job

    job = shape_job()
    a, b = edges(ring(100, 100, 1100, 1100)), edges(ring(1100, 100, 2100, 1100))
    segments = [*a, *b[:3]]
    job["線"] = [(i, line(*p, *q)) for i, (p, q) in enumerate(segments)]
    marks = [{"符号": "SL1", "位置_mm": [500, 500]}, {"符号": "SL2", "位置_mm": [1500, 500]}]
    return (job, Polygon(ring(100, 100, 2100, 1100)), [*a, *b[1:3]], marks, [], [], floor_sections(), []), b


def test_05_floor_area_answer_remeasures_the_named_gap_against_the_outer_area():
    args, edges = _floor_repair_case()
    rows, _ = s6_stage._floor_rows(*args, {})
    check = next(row for row in rows if row["対象"] == "床の面積の検算")
    fixed, questions = s6_stage._floor_rows(*args, {
        check["問いの番号"]: {"原線": [4], "辺_紙pt": [list(p) for p in edges[0]]},
    })
    revised = next(row for row in fixed if row["番号"] == check["番号"])
    assert revised["状態"] == "確定"
    assert revised["差し替え"]["前の値"]["区画の面積_mm2"] == 1_000_000
    assert revised["値"]["区画の面積_mm2"] == 2_000_000
    assert any(q["番号"] == check["問いの番号"] and q["状態"] == "閉じた" for q in questions)


def test_12_gap_keeps_its_own_paper_position_and_raw_stroke():
    args, _ = _floor_repair_case()
    rows, questions = s6_stage._floor_rows(*args, {})
    waiting = next(row for row in rows if row["対象"] == "床の輪郭待ち")
    q = next(q for q in questions if q["番号"] == waiting["問いの番号"])
    for edge in waiting["値"]["不足辺"]:
        assert edge["原線"] and edge["辺_紙pt"] == edge["辺_mm"]
        assert edge["bbox_紙pt"] != args[0]["図の範囲_紙pt"]
    assert q["不足辺"] == waiting["値"]["不足辺"]


def test_08_opening_answer_cannot_invent_a_position_inside_the_wall():
    from test_harness_v2_pre6b_wall import JOB, PAPER, opening_mark

    door = s6_stage.make_record("joinery", "6-8a", "建具の台帳", {
        "記号": "AW1", "種類": "窓", "幅_mm": 1000, "高さ_mm": 600,
    }, "確定", "リスト", "試験", JOB)
    mark = opening_mark(壁の端からの距離_mm=None)
    bogus = {"壁": "wall", "壁の端からの距離_mm": 100, "床からの開口下端_mm": 500,
             "位置の根拠": {"図": JOB["図"], "bbox_紙pt": PAPER, "記録": "unrelated"}}
    row, = s6_stage._wall_openings([door], [mark], [measured_wall()], opening_limit_mm2=500_000,
                                   answers={"Q-S6-wall-opening-1": bogus})[0]
    assert row["値"]["控除する面積_mm2"] is None
    assert row["状態"] == "仮"

    mark["開口輪郭の根拠"] = {**bogus["位置の根拠"], "記録": "original",
                            "輪郭_mm": [[100, 500], [1100, 500], [1100, 1100], [100, 1100]]}
    answer = {**bogus, "位置の根拠": {**bogus["位置の根拠"], "記録": "original"}}
    row, = s6_stage._wall_openings([door], [mark], [measured_wall()], opening_limit_mm2=500_000,
                                   answers={"Q-S6-wall-opening-1": answer})[0]
    assert row["値"]["控除する面積_mm2"] == 1_200_000
    assert "original" in row["頼った値"]


def test_08_opening_answer_cannot_transfer_wall_local_outline_to_another_wall():
    from test_harness_v2_pre6b_wall import JOB, PAPER, opening_mark

    door = s6_stage.make_record("joinery", "6-8a", "建具の台帳", {
        "記号": "AW1", "種類": "窓", "幅_mm": 1000, "高さ_mm": 600,
    }, "確定", "リスト", "試験", JOB)
    mark = opening_mark(壁の端からの距離_mm=None)
    evidence = {"図": JOB["図"], "bbox_紙pt": PAPER, "記録": "original"}
    mark["開口輪郭の根拠"] = {**evidence, "輪郭_mm": [[100, 500], [1100, 500], [1100, 1100], [100, 1100]]}
    answer = {"壁": "other", "壁の端からの距離_mm": 100, "床からの開口下端_mm": 500,
              "位置の根拠": evidence}
    wall = measured_wall()
    other = {**wall, "番号": "other"}
    row, = s6_stage._wall_openings([door], [mark], [wall, other], opening_limit_mm2=500_000,
                                   answers={"Q-S6-wall-opening-1": answer})[0]
    assert row["状態"] == "仮"
    assert row["値"]["控除する面積_mm2"] is None


def test_09_stair_contact_uses_the_named_long_sides():
    from test_harness_v2_pre6b_details import plan_job

    job = plan_job(words=[mark("階段 ST1", 1400, 500)], segments=[
        line(0, 0, 2800, 0), line(0, 1000, 2800, 1000),
        *(line(280 * step, 0, 280 * step, 1000) for step in range(1, 11)),
    ])
    wall = s6_stage.make_record("wall", "6-7", "壁", {"外周_mm": [(0, -100), (2800, -100), (2800, 0), (0, 0)]},
                                "確定", "線", "試験", job)
    item, = s6_stage._misc_observations(job, [wall], None, {}, {"高さ": {"試験棟": {"階高": {"1FL→2FL": 1800}}}})
    assert set(item["側面の接続"].values()) == {"wall", "小口"}
    row, = s6_stage._misc_rows(job, [item], None, {}, tolerance=20)[0]
    assert row["値"]["面積_mm2"]["ささら"] is not None


def test_10_small_part_type_answer_reenters_the_detail_match():
    from test_harness_v2_pre6b_details import small_part_inputs

    args = small_part_inputs(with_detail=True, label="E1")
    initial = s6_stage.run_stage(*args)
    row, = [row for row in initial["records"] if row["手"] == "6-9a"]
    final = s6_stage.run_stage(*args, answers={row["問いの番号"]: {"選んだ": "庇"}})
    corrected, = [r for r in final["records"] if r["手"] == "6-9a"]
    assert corrected["値"]["種類"] == "庇"
    assert corrected["値"]["面積_mm2"] == {"側面": 300_000}
    assert "S0-aaaaaaaaaaaa-p2-raw" in corrected["頼った値"]
    assert any(q["状態"] == "閉じた" and q["番号"] == row["問いの番号"] for q in final["questions"])


def test_11_ground_face_preserves_lost_formwork_and_the_measured_boundary():
    from shapely.geometry import Polygon
    from test_harness_v2_pre6b_details import base_shape, plan_job, ring

    job = plan_job(floor="基礎", words=[mark("隣地境界線", 1400, 320)], segments=[line(600, 320, 2400, 320)])
    rim = Polygon(ring(900, 400, 3000, 1700))
    observations = s6_stage._misc_observations(job, [base_shape()], rim, {}, {})
    item = next(v for v in observations if v.get("隣地境界の根拠"))
    assert item["隣地境界の根拠"]["距離_mm"] >= 0
    q, = s6_stage._misc_rows(job, [item], None, {}, tolerance=20)[1]
    row, = s6_stage._misc_rows(job, [item], None, {q["番号"]: {"選んだ": "捨て型枠"}}, tolerance=20)[0]
    assert row["値"]["型枠の扱い"] == "捨て型枠"
    assert row["辺ごとの接する物"][0]["型枠の扱い"] == "捨て型枠"


@pytest.mark.parametrize("reported", ["9,000", "9000", "9000.0"])
def test_13_q12_remeasures_a_bad_confirmed_floor_sum(reported):
    def record(number, target, value, refs=()):
        return s6_stage.make_record(number, "6-5", target, value, "確定", "検算", "試験", {}, refs=refs)

    zone = record("zone", "床の範囲", {"外周_mm": [[0, 0], [100, 0], [100, 100], [0, 100]]})
    check = record("sum", "床の面積の検算", {"区画の面積_mm2": 9_000.0}, ["zone"])
    review, _ = s6_stage._review(lambda _: {"ありえない": [
        {"行": "sum", "数字": reported, "合わない相手": "床の区画の面積", "理由": "和が違う"},
    ]}, [zone, check], {}, [], {})
    issue, = review["値"]["指摘"]
    assert issue["上流がずれる"]
    assert issue["測り直した値"] == 10_000


def test_03_pipeline_passes_previous_shape_version_and_records_replayed_dependents(monkeypatch, tmp_path):
    truth, roles, base, lists, raw = fixture()
    monkeypatch.setattr(pipeline, "_raw_pages", lambda *_: raw)
    before = {stage: {"records": [], "questions": [], "gate": gates.outcome({}, {})}
              for stage in pipeline.STAGES[:pipeline.STAGES.index("S6")]}
    before["S1"].update(roles)
    before["S2"].update(base)
    before["S3"].update({**lists, "意味の辞書": []})
    previous = {"records": [{"番号": "source", "値": {"幅_mm": 700}, "状態": "仮"},
                            {"番号": "contact", "値": {"面積_mm2": 0}, "状態": "仮", "頼った値": ["source"]}]}
    calls = []

    def recalculate(*args, **kwargs):
        calls.append(kwargs["previous_records"])
        revised = [{"番号": "source", "値": {"幅_mm": 950}, "状態": "確定", "頼った値": []},
                   {"番号": "contact", "値": {"面積_mm2": 950}, "状態": "確定", "頼った値": ["source"]}]
        return {"records": revised, "questions": [], "gate": gates.outcome({}, {}),
                "流し直し": s6_stage._shape_replay(revised, [], kwargs["previous_records"], [])}

    monkeypatch.setattr(pipeline.s6, "run_stage", recalculate)
    result = pipeline._execute("S6", truth, b"", tmp_path / "synthetic.pdf", None, before, _AI(), {}, None,
                               tmp_path, previous_result=previous)
    assert calls == [previous["records"]]
    assert result["流し直し"][0]["更新した記録"] == ["contact", "source"]
    assert result["流し直し"][0]["根拠の記録"] == "source"


def test_09_stair_accessories_use_the_labeled_floor_and_wall_of_the_same_stair():
    from test_harness_v2_pre6b_details import plan_job

    job = plan_job(words=[mark("踊り場 ST1", 2950, 500), mark("手すり壁 ST1", 1200, 1050)])
    footprint = [(0, 0), (2800, 0), (2800, 1000), (0, 1000)]

    def shape(number, target, ring):
        return s6_stage.make_record(number, "6-5", target, {"外周_mm": ring}, "確定", "線", "試験", job)

    landing = shape("landing", "床の範囲", [(2800, 0), (3100, 0), (3100, 1000), (2800, 1000)])
    wall = shape("rail", "壁の形", [(0, 1000), (2800, 1000), (2800, 1100), (0, 1100)])
    result = s6_stage._stair_accessories(job, "ST1", footprint, [landing, wall])
    assert {r["部材"] for r in result} == {"landing", "rail"}
    assert {r["種類"] for r in result} == {"踊り場", "手すり壁"}


def test_floor_repair_saves_the_same_areas_with_a_cutout():
    from shapely.geometry import box

    args, edges = _floor_repair_case()
    cutouts = [box(1300, 300, 1500, 500)]
    rows, _ = s6_stage._floor_rows(*args, {}, cutouts=cutouts)
    check = next(row for row in rows if row["対象"] == "床の面積の検算")
    fixed, _ = s6_stage._floor_rows(*args, {
        check["問いの番号"]: {"原線": [4], "辺_紙pt": [list(p) for p in edges[0]]},
    }, cutouts=cutouts)
    revision = next(row for row in fixed if row["番号"] == check["番号"])
    assert revision["状態"] == "確定"
    assert revision["値"]["区画の面積_mm2"] == 1_960_000
    assert revision["値"]["外形から柱・梁を除いた面積_mm2"] == 1_960_000
    assert revision["差し替え"]["前の値"]["区画の面積_mm2"] == 1_000_000


def test_joinery_answer_height_must_match_cell_or_independent_section():
    table, marks = ledger_parts()
    marks[0]["伏図の幅_mm"] = 1000
    _, questions, _, _ = s6_stage._door_ledger(table, marks, [measured_wall()], [], None, {})
    number = questions[0]["番号"]
    answer = {"選んだ": "窓", "幅": "1000", "高さ": "900", "個数": "1個",
              "根拠": {"頁": 2, "bbox_紙pt": [0, 0, 50, 20], "記録": "table-row"}}
    rows, questions, _, _ = s6_stage._door_ledger(table, marks, [measured_wall()], [], None, {number: answer})
    assert rows[0]["状態"] == "仮"
    assert questions[0]["状態"] == "開いている"
    assert questions[0]["高さの原文"] == table[0]["高さの原文"]


def test_shape_replay_skips_independent_floor_measurement(monkeypatch):
    from copy import deepcopy
    from src.services.harness_v2.stage_parts import StageParts

    args, edges = _floor_repair_case()
    original, outer, strokes, marks, *_ = args
    other = {**deepcopy(original), "番号": "other", "図": "second"}
    jobs = [original, other]
    inputs = {job["図"]: (make_outline(job), outer) for job in jobs}
    monkeypatch.setattr(s6_stage.symbols, "_plans", lambda *_: (
        [{"図別": jobs}], s6_stage.Counter(), s6_stage.Counter(), [],
    ))
    monkeypatch.setattr(s6_stage, "_dimension_evidence", lambda *_: ([], []))
    monkeypatch.setattr(s6_stage, "_drawn_slab_edges", lambda *_: (strokes, marks))
    monkeypatch.setattr(s6_stage, "_outline", lambda job, *_, **kw: (
        inputs[job["図"]][0], None, inputs[job["図"]][1],
    ))
    called = []
    original_measurement = s6_stage._floor_rows
    def measure(job, *args, **kwargs):
        called.append(job["番号"])
        return original_measurement(job, *args, **kwargs)
    monkeypatch.setattr(s6_stage, "_floor_rows", measure)
    source = [{"番号": n} for n in original["頼った値"]]
    stages = ({"source_sha256": "a" * 64, "pages": []}, {"pages": []}, {}, {}, {}, {}, {})
    before = StageParts(source, "synthetic", "S6", "mock", {}, {})
    prior = s6_stage.run_stage(*stages, parts=before)
    assert called == [original["番号"], other["番号"]]
    check = next(r for r in prior["床"] if r["番号"] == f"{original['番号']}-S6-floor-area")
    answer = {check["問いの番号"]: {"原線": [4], "辺_紙pt": [list(p) for p in edges[0]]}}
    called.clear()
    after = StageParts(source, "synthetic", "S6", "mock", before.output, answer)
    revised = s6_stage.run_stage(*stages, parts=after, answers=answer)
    assert called == [original["番号"]]
    fixed = next(r for r in revised["床"] if r["番号"] == check["番号"])
    assert fixed["値"]["区画の面積_mm2"] == 2_000_000
    assert fixed["差し替え"]["前の値"]["区画の面積_mm2"] == 1_000_000


def make_outline(job):
    row = s6_stage.make_record(f"{job['番号']}-outer", "6-0", "建物の外形", {}, "確定", "線",
                               "試験の原線", job, refs=job["頼った値"])
    return row
