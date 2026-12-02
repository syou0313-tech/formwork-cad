"""前段の実際の引渡し形と原図から高さの入口を確かめる。"""

import json
from pathlib import Path

import pytest
from PIL import Image

from src.services.harness_v2 import gates, pipeline, s0_intake, s7_gate
from src.services.harness_v2.pipeline_ai import PipelineAI
from test_harness_v2_c7_stage import TOP, beam, levels, section
from test_harness_v2_s4 import line, mark


def test_normal_pipeline_links_two_beams_to_the_original_section(monkeypatch, tmp_path):
    section_bounds = [0, 0, 200, 120]
    first = [(10, 30), (70, 30), (70, 50), (10, 50)]
    second = [(110, 30), (170, 30), (170, 50), (110, 50)]
    raw = s0_intake.PageRaw(
        2, (200, 120),
        words=[mark("G1", 40, 40), mark("G2", 140, 40),
               mark("2FL-50", 44, 25), mark("2FL-650", 44, 45)],
        segments=[line(*a, *b) for polygon in (first, second) for a, b in zip(polygon, polygon[1:] + polygon[:1])],
    )
    for y in (30, 50):
        raw.segments.extend([line(42, y - 4, 46, y - 4), line(42, y - 4, 44, y), line(46, y - 4, 44, y)])
    source = [{"page": 2, "figures": [{"number": "section", "bbox_pt": section_bounds}]}]
    base = {**levels(), "頁の図": source}
    roles = {"records": [], "pages": [{"page": 2, "図番": "SYN-2", "役目": "断面図", "図": [{
        "number": "section-role", "s0": "section", "役目": "断面図", "役目の状態": "確定", "読む": True,
        "階": ["2階"], "階の状態": "確定", "棟": "A",
    }]}]}
    one = beam("one", 外周_mm=first, 図="plan")
    two = beam("two", 符号="G2", 断面の記録="sec-2", 外周_mm=second, 図="plan")
    other_section = section(number="sec-2")
    other_section["値"]["符号"] = "G2"
    before = {
        "S0": {"records": []}, "S1": roles, "S2": base, "S3": {"records": [], "断面": [section(), other_section]},
        "S4": {"records": [], "符号": []}, "S5": {"records": [], "支え": [], "梁": []},
        "S6": {"records": [one, two], "梁": [one, two], "床": []},
    }
    for entry in before.values():
        entry["gate"] = gates.outcome({}, {})
    monkeypatch.setattr(pipeline, "_raw_pages", lambda *_: {2: raw})
    calls = []

    async def reply(payload, _number, _image, _system, _user, **_kwargs):
        answer = ({"天端": "2FL-50", "下端": "2FL-650", "せい": 600, "根拠": "断面にある"}
                  if payload.qid == "Q10" else {"ありえない": []})
        if payload.qid == "Q10":
            calls.append(payload)
        return {"success": True, "raw_response": json.dumps(answer, ensure_ascii=False), **answer}

    with PipelineAI(reply, lambda _: Image.new("RGB", (200, 120)), {2: (200, 120)}) as ai:
        result = pipeline._execute("S7", {"source_sha256": "a" * 64}, b"", Path("synthetic.pdf"), None,
                                   before, ai, {}, None, tmp_path)
    assert "S7" in pipeline.STAGES
    assert [r["値"][TOP] for r in result["梁の高さ"]] == [3150, 3150]
    assert result["gate"][s7_gate.DEPTH] == [2, 2]
    assert len(calls) == 1
    assert [r["値"]["天端の床からの高さ_mm"] for r in result["梁の高さ"]] == [-50, -50]
    assert all(r["値"]["床の高さ_1階基準_mm"] == 3200 for r in result["梁の高さ"])
    assert all(any(n.startswith("S7-source-") for n in r["頼った値"]) for r in result["梁の高さ"])
    assert any(r["対象"] == "断面図で梁を示す資料" for r in result["records"])


def test_floor_step_question_marks_both_ends_in_the_same_question_type():
    from io import BytesIO

    from src.services.harness_v2.question_payload import Crop, Question, make_image, prompts

    q = Question("Q10", "step", "床の段差", "SYN-2", shown={"符号": "床"},
                 crops=(Crop(2, (0, 0, 100, 80), ((10, 15, 30, 20), (50, 25, 85, 30))),),
                 step="7-4", stage="S7")
    for attempt in (q, q.for_reread({})):
        _, prompt = prompts(attempt)
        assert all(word in prompt for word in ("赤", "青", "コンクリート天端", "仕上げ"))
        picture = make_image(attempt, lambda _: Image.new("RGB", (100, 80), "white"), {2: (100, 80)})
        with Image.open(BytesIO(picture)) as view:
            assert view.getpixel((10, 15)) == (255, 0, 0)
            assert view.getpixel((50, 25)) == (0, 0, 255)


def test_overlapping_edges_on_opposite_beam_faces_are_counted_once():
    from src.services.harness_v2 import s7_observations, s7_stage
    from test_harness_v2_c7_stage import floor

    first = floor("a", 図="plan")
    second = floor("b", 図="plan")
    first["辺ごとの接する物"] = [{"辺": [(0, 0), (800, 0)], "接する物": "beam"}]
    second["辺ごとの接する物"] = [{"辺": [(200, 100), (1100, 100)], "接する物": "beam"}]
    body = beam(図="plan", 線の端_mm=[[(0, 0), (1200, 0)], [(0, 100), (1200, 100)]])
    explicit = s7_observations._beam_edges([first, second], {"beam": body})
    (paired,) = explicit
    assert paired["値"]["辺"] == [[200, 50], [800, 50]]
    results = s7_stage._floor_edges([first, second], explicit)
    assert len(results) == 3  # the shared segment and two portions without a known neighbour
    assert sum(len(r["値"]["両側の区画"]) == 2 for r in results) == 1
    assert sorted(r["値"]["辺"] for r in results if len(r["値"]["両側の区画"]) == 1) == [
        [[0, 0], [200, 0]], [[800, 100], [1100, 100]],
    ]


def test_floor_annotation_is_bound_to_one_zone_and_converted_using_the_structural_datum():
    from src.services.harness_v2 import s7_observations, s7_stage
    from test_harness_v2_c7_stage import floor

    a = floor("a", 図="plan", 外周_mm=[(100, 100), (500, 100), (500, 500), (100, 500)])
    b = floor("b", 図="plan", 外周_mm=[(500, 100), (900, 100), (900, 500), (500, 500)])
    raw = s0_intake.PageRaw(1, (100, 100), words=[
        mark("仕上げ高さ:2FL+40", 20, 22),
        mark("仕上げ厚さ:40mm", 20, 34),
        mark("床コンクリート天端:2FL-50", 75, 21),
    ])
    base = {**levels(), "頁の図": [{"page": 1, "figures": [{"number": "plan", "bbox_pt": [0, 0, 100, 100]}]}],
            "図の土台": {"渡す図": {"plan": {"縮尺_mm_per_紙pt": 10, "建物の座標": {
                "軸": {key: {"図の向き": key.lower(), "向き": 1, "ずらし_mm": 0} for key in "XY"}}}}}}
    roles = {"pages": [{"page": 1, "図番": "SYN-1", "図": [{
        "number": "plan-role", "s0": "plan", "役目": "床伏図・梁伏図", "役目の状態": "確定",
        "読む": True, "階": ["2階"], "階の状態": "確定", "棟": "A",
    }]}]}
    shapes, evidence = s7_observations.connect({"source_sha256": "a" * 64}, base, roles,
                                             {"床": [a, b]}, {1: raw})
    result = s7_stage.run_stage(base, {}, {}, shapes, prior_records=evidence)
    assert [row["値"][TOP] for row in result["床の高さ"]] == [3200, 3150]
    assert [row["値"]["天端の床からの高さ_mm"] for row in result["床の高さ"]] == [0, -50]
    assert all(r["値"]["床の高さ_1階基準_mm"] == 3200 for r in result["床の高さ"])
    assert len(evidence) == 3
    assert evidence[0]["根拠の位置"]["bbox_mm"] == [100, 100, 500, 500]


def test_column_height_contains_the_lower_structural_floor_and_relative_ends():
    from src.services.harness_v2 import s7_heights

    lower = levels()["records"][0]
    upper = levels()["records"][1]
    bearing = beam("column", 種類="柱", 階識別子="1FL", 床の階="1階")
    result, question = s7_heights.column_height(bearing, lower, upper, section())
    assert question is None
    assert result["値"]["階識別子"] == "1FL"
    assert result["値"]["天端の床からの高さ_mm"] == 2600
    assert result["値"]["下端の床からの高さ_mm"] == 0
    assert result["値"]["床の高さ_1階基準_mm"] == 0


def test_saved_beam_label_is_compared_with_the_independent_section_value():
    from src.services.harness_v2 import s7_stage
    from test_harness_v2_c7_stage import row, run

    existing = beam("beam", 高さ記号の記録="mark", 図="plan")
    existing["頼った値"] = ["plan-label"]
    original = s0_intake.shelf_record(
        "bracket", "部材の高さの手がかり",
        {"記号の原文": "G1(-50)", "括弧の文字": ["-50"], "図": "plan", "階識別子": "2FL"},
        "S4 4-1", "7-1", "先読み", "原図の括弧", "p1", [1, 2, 3, 4], ["plan-label"],
    )
    result = run(beams=[existing], records=[row("mark", page="p2", 天端="2FL-75", 下端="2FL-675")],
                 shape={"棚": [original]})
    (saved,) = result["棚"]
    assert saved["仮置き"]["後の読み"]["照合"] == "食い違い"
    assert saved["仮置き"]["最初の読み"]["括弧の文字"] == ["-50"]
    (output,) = result["梁の高さ"]
    assert output["状態"] == "仮"
    assert "bracket" in output["頼った値"]
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_section_floor_axis_pairs_the_two_zones_and_keeps_explicit_step_text():
    from src.services.harness_v2 import s7_observations
    from test_harness_v2_c7_stage import floor, row

    shapes = [[(10, 20), (70, 20), (70, 30), (10, 30)], [(80, 25), (150, 25), (150, 35), (80, 35)]]
    raw = s0_intake.PageRaw(2, (170, 80), words=[mark("SL1", 25, 25), mark("SL2", 95, 30),
                                                mark("段差50mm", 75, 16)],
                            segments=[line(*a, *b) for ring in shapes for a, b in zip(ring, ring[1:] + ring[:1])])
    floors = [floor("a", 符号="SL1", 図="plan"), floor("b", 符号="SL2", 図="plan")]
    edge = row("shared", 棟="A", 階識別子="2FL", 図="plan", 両側の区画=["a", "b"],
               辺=[[0, 0], [800, 0]], 接する物="小口")
    records, linked = s7_observations._step_details(
        raw, [0, 0, 170, 80], raw.words, {"棟": "A", "階の対応": [{"床の階": "2階"}], "記録番号": "section-role"},
        "SYN-2", "section", "raw", {r["番号"]: r for r in floors}, [edge])
    (record,) = records
    assert linked[edge["番号"]] == record["番号"]
    assert record["値"]["段差_mm"] == 50
    assert record["値"]["両側の対象_紙pt"] == {"a": [10, 20, 70, 30], "b": [80, 25, 150, 35]}
    assert {"raw", "section-role", "shared", "a", "b"} <= set(record["頼った値"])
    assert record["値"]["段差の記号あり"]
    raw.words[-1] = mark("段差", 75, 16)
    records, _ = s7_observations._step_details(
        raw, [0, 0, 170, 80], raw.words, {"棟": "A", "階の対応": [{"床の階": "2階"}], "記録番号": "section-role"},
        "SYN-2", "section", "raw", {r["番号"]: r for r in floors}, [edge])
    assert records[0]["値"]["段差の記号あり"] and "段差_mm" not in records[0]["値"]
    raw.words[-1] = mark("段差50mm", 75, 65)
    records, _ = s7_observations._step_details(
        raw, [0, 0, 170, 80], raw.words, {"棟": "A", "階の対応": [{"床の階": "2階"}], "記録番号": "section-role"},
        "SYN-2", "section", "raw", {r["番号"]: r for r in floors}, [edge])
    assert not records[0]["値"]["段差の記号あり"]


def test_management_remeasures_only_once_when_conflicting_sources_are_unchanged(monkeypatch, tmp_path):
    from test_harness_v2_c7_stage import floor, row

    healthy = gates.outcome({}, {})
    a, b = floor("a", top=3200), floor("b", top=3150)
    common = {"棟": "A", "階識別子": "2FL", "辺": [[0, 0], [1000, 0]], "両側の区画": ["a", "b"]}
    left = row("left", 接する物="小口", **common)
    right = row("right", 接する物="梁", **common)
    before = {stage: {"records": [], "questions": [], "gate": healthy}
              for stage in pipeline.STAGES[:pipeline.STAGES.index("S7")]}
    before["S2"].update(levels())
    before["S6"].update({"床": [a, b], "床の辺": [left, right]})
    monkeypatch.setattr(pipeline, "_raw_pages", lambda *_: {})
    requests = []

    async def reply(q, _attempt, _image, _system, _user, **_kwargs):
        requests.append(q.number)
        return {"success": True, "raw_response": '{"ありえない": []}'}

    def run(ai, answers, previous):
        return pipeline._execute("S7", {"source_sha256": "a" * 64}, b"", Path("synthetic.pdf"), None,
                                 before, ai, answers, previous, tmp_path)

    with PipelineAI(reply, None, {}) as ai:
        first = run(ai, {}, None)
        assert first["gate"]["門"] == gates.STOP
        result = run(ai, {"Q-S7-gate": {"選んだ": "直す", "理由": "対応する二つの原線を照合"}}, first["gate"])
    assert result["gate"]["門"] == gates.STOP
    assert result["gate"]["管理の問い"]["状態"] == "直す待ち"
    assert len(requests) <= 3
    assert len({item["番号"] for item in result["records"]}) == len(result["records"])


def test_only_the_answered_floor_and_its_edges_are_recalculated(monkeypatch):
    from src.services.harness_v2 import s7_stage
    from src.services.harness_v2.stage_parts import StageParts
    from test_harness_v2_c7_stage import floor

    first = floor("finish", top=3240)
    first["値"]["高さの種類"] = "仕上げ"
    second = floor("independent", top=3200)
    shapes = {"床": [first, second], "records": [first, second]}
    seen = []
    old = s7_stage._Stage.floor_height

    def track(self, zone, *args):
        seen.append(zone["番号"])
        return old(self, zone, *args)

    monkeypatch.setattr(s7_stage._Stage, "floor_height", track)
    before = StageParts(shapes["records"], "fixture", "S7", "mock", {}, {})
    read = s7_stage.run_stage(levels(), {}, {}, shapes, parts=before)
    assert seen == ["finish", "independent"]
    question = next(q for group in read["questions"] for q in group.get("項目", (group,)) if q["対象"] == "finish")
    answers = {question["番号"]: {"対象": "finish", "単位": "mm", "仕上げの厚さ_mm": 40}}
    seen.clear()
    rerun = StageParts(shapes["records"], "fixture", "S7", "mock", before.output, answers)
    final = s7_stage.run_stage(levels(), {}, {}, shapes, parts=rerun, answers=answers)
    assert seen == ["finish"]
    assert final["床の高さ"][0]["値"][TOP] == 3200
    assert final["床の高さ"][1] == read["床の高さ"][1]


def test_two_cuts_for_one_beam_do_not_overwrite_each_other():
    from src.services.harness_v2 import s7_observations
    from test_harness_v2_c7_stage import run

    left, right = [(10, 20), (70, 20), (70, 30), (10, 30)], [(80, 25), (150, 25), (150, 35), (80, 35)]
    raw = s0_intake.PageRaw(2, (170, 80), words=[mark("G1", 25, 25), mark("G1", 95, 30)],
                            segments=[line(*a, *b) for ring in (left, right) for a, b in zip(ring, ring[1:] + ring[:1])])
    member = beam()
    found = s7_observations._beam_sources(
        raw, [0, 0, 170, 80], raw.words, {"棟": "A", "階の対応": [{"床の階": "2階"}], "記録番号": "section-role"},
        "SYN-2", "section", "raw", {"G1": [member]},
    )
    assert len({r["番号"] for r in found}) == 2
    output = run(beams=[member], shape={"高さの断面": found}, reader=lambda _: pytest.fail("候補が一意でない"))
    assert output["梁の高さ"][0]["状態"] == "仮"
    assert output["gate"][s7_gate.DEPTH] == [0, 1]


def test_audit_19_unassigned_joinery_in_retained_division_inventory():
    from src.services.harness_v2 import s7_stage

    door = s0_intake.make_record("建具-未配属", "建具リストの照合",
                                {"棟": "A", "床の階": "2階"}, "仮", "文字", ["D16"], "配属未確認")
    result = s7_stage.run_stage(levels(), {}, {}, {"建具": [door], "records": [door]})
    division = next(row for row in result["区分の進み"]
                    if "建具-未配属" in row["頼った値"])
    assert division["状態"] == "仮"
    assert division["値"]["状態"] == "確認待ち"
    assert division["値"]["区分"] == "その他"


def test_audit_22_beam_height_mark_uses_apex_outside_the_beam_not_text_center():
    from src.services.harness_v2 import s7_observations

    polygon = [(10, 30), (70, 30), (70, 50), (10, 50)]
    word = {"text": "2FL-50", "bbox": [62, 22, 76, 28]}
    raw = s0_intake.PageRaw(
        2, (200, 120), words=[mark("G1", 40, 40), word],
        segments=[line(*a, *b) for a, b in zip(polygon, polygon[1:] + polygon[:1])] +
                 [line(70, 26, 74, 26), line(70, 26, 72, 30), line(74, 26, 72, 30)],
    )
    item, = s7_observations._beam_sources(
        raw, [0, 0, 200, 120], raw.words, {"階の対応": [{"床の階": "2階"}], "棟": "A",
                                       "記録番号": "section-role"},
        "SYN-2", "section", "source", {"G1": [beam("one", 外周_mm=polygon, 図="plan")]},
    )
    assert "天端" not in item["値"]
    assert item["値"]["高さ記号の候補"][0]["頂点_紙pt"] == [72.0, 30.0]


def test_audit_02_accepts_fresh_saved_cause_version_after_the_same_edge_check_passes(monkeypatch, tmp_path):
    from test_harness_v2_c7_stage import floor, row

    prior = {name: {"records": [], "questions": [], "gate": gates.outcome({}, {})}
             for name in ("S0", "S1", "S2", "S3", "S4", "S5", "S6")}
    prior["S2"].update(levels())
    slabs = [floor("a", top=3200), floor("b", top=3150)]
    common = {"棟": "A", "階識別子": "2FL", "辺": [[0, 0], [1000, 0]], "両側の区画": ["a", "b"]}
    left = {**row("left", 接する物="小口", **common), "段": "S6"}
    right = {**row("right", 接する物="梁", **common), "段": "S6"}
    prior["S6"].update({"床": slabs, "床の辺": [left, right], "records": [*slabs, left, right]})
    monkeypatch.setattr(pipeline, "_raw_pages", lambda *_: {})

    async def reply(_q, _attempt, _image, _system, _user, **_kwargs):
        return {"success": True, "raw_response": '{"ありえない": []}'}

    def run(ai, previous=None, answers=None):
        return pipeline._execute("S7", {"source_sha256": "a" * 64}, b"", Path("syn.pdf"), None, prior, ai,
                                 answers or {}, previous, tmp_path)

    with PipelineAI(reply, None, {}) as ai:
        failed = run(ai)
    assert failed["gate"]["原因の根拠の版"]["right"]["段"] == "S6"
    corrected = {**right, "値": {**right["値"], "接する物": "小口"}}
    revised = {**prior["S6"], "床の辺": [left, corrected], "records": [*slabs, left, corrected]}
    path = tmp_path / "S6.json"
    pipeline.save_json(path, revised)
    prior["S6"] = pipeline.read_json(path)
    with PipelineAI(reply, None, {}) as ai:
        result = run(ai, failed["gate"], {"Q-S7-gate": {"選んだ": "直す", "理由": "原因の接続を訂正",
                                                        "直した記録": ["right"]}})
    assert failed["gate"]["門"] == gates.STOP
    assert result["gate"]["門"] in (gates.GO, gates.PROVISIONAL)
    assert result["gate"][s7_gate.EDGE] == [1, 1]
    closed, = [q for q in result["questions"] if q["番号"] == "Q-S7-gate"]
    assert closed["状態"] == "閉じた"
    assert closed["再測定した段"]["S6"]["修正した記録"] == ["right"]


def _audit_floor_sheet(numbers, words, *, role="断面図"):
    polygons = [[(10, 20), (70, 20), (70, 50), (10, 50)], [(90, 20), (150, 20), (150, 50), (90, 50)]]
    boxes = [0, 0, 180, 80]
    raw = s0_intake.PageRaw(numbers, (180, 80), words=[mark("SL1", 26, 37), mark("SL2", 105, 37), *words],
                            segments=[line(*a, *b) for ring in polygons for a, b in zip(ring, ring[1:] + ring[:1])])
    return ({"page": numbers, "figures": [{"number": f"f-{numbers}", "bbox_pt": boxes}]},
            {"page": numbers, "図": [{"number": f"role-{numbers}", "s0": f"f-{numbers}", "役目": role,
                                       "役目の状態": "確定", "読む": True, "階": ["2階"], "階の状態": "確定", "棟": "A"}]},
            raw)


def test_audit_14_uses_finish_thickness_from_the_scoped_section_only():
    from src.services.harness_v2 import s7_observations, s7_stage
    from test_harness_v2_c7_stage import floor, row

    drawing, selected, raw = _audit_floor_sheet(2, [mark("仕上げ厚さ:50mm", 45, 24)])
    base = {**levels(), "頁の図": [drawing]}
    a = floor("a", 符号="SL1", 図="plan")
    b = floor("b", 符号="SL2", 図="plan")
    readings = [row(f"finish-{n}", 棟="A", 階識別子="2FL", 区画=n, 高さ_1階基準_mm=3200, 高さの種類="仕上げ")
                for n in ("a", "b")]
    shapes, evidence = s7_observations.connect({"source_sha256": "a" * 64}, base, {"pages": [selected]},
                                              {"床": [a, b], "区画の高さ": readings}, {2: raw})
    out = s7_stage.run_stage(base, {}, {}, shapes, prior_records=evidence)
    assert [item["値"][TOP] for item in out["床の高さ"]] == [3150, None]
    assert any(item["値"].get("原文") == "仕上げ厚さ:50mm" for item in evidence)


def test_audit_15_counts_unresolved_segments_even_when_a_shared_edge_exists():
    from src.services.harness_v2 import s7_stage
    from test_harness_v2_c7_stage import floor, row

    a = floor("a", top=3200, 図="plan")
    b = floor("b", top=3150, 図="plan")
    a["辺ごとの接する物"] = [{"辺": [[0, 0], [800, 0]], "接する物": "beam"}]
    b["辺ごとの接する物"] = [{"辺": [[200, 100], [1100, 100]], "接する物": "beam"}]
    edge = row("like-beam", 棟="A", 階識別子="2FL", 図="plan", 両側の区画=["a", "b"], 接する物="小口",
               辺=[[200, 50], [800, 50]], 区画側の辺_mm={"a": [[200, 0], [800, 0]], "b": [[200, 100], [800, 100]]})
    out = s7_stage.run_stage(levels(), {}, {}, {"床": [a, b], "床の辺": [edge]})
    assert out["gate"]["接続が未確認の辺の区間"] == 2
    assert out["gate"]["辺を未確認の床区画"] == 2


@pytest.mark.parametrize("state", ["確定", "仮"])
def test_audit_15_only_a_verified_outer_boundary_resolves_the_exposed_segments(state):
    from src.services.harness_v2 import s7_observations, s7_stage
    from test_harness_v2_c7_stage import floor, row

    slab = floor("slab", top=3200, 図="plan")
    slab["辺ごとの接する物"] = [
        {"辺": [[0, 0], [800, 0]], "接する物": "小口"},
        {"辺": [[0, 300], [800, 300]], "接する物": "beam"},
    ]
    support = beam(図="plan", 面の線_mm=[[[0, 300], [800, 300]], [[0, 500], [800, 500]]],
                   柱の面の間の長さ_mm=800)
    outer = {**row("outer", state=state, 棟="A", 階識別子="2FL", 図="plan",
                   外周_mm=[[0, 0], [800, 0], [800, 500], [0, 500]]), "対象": "建物の外形"}
    base = levels()
    shapes, evidence = s7_observations.connect({"source_sha256": "a" * 64}, base, {"pages": []},
                                              {"梁": [support], "床": [slab], "records": [outer]}, {})
    out = s7_stage.run_stage(base, {"断面": [section()]}, {}, shapes, prior_records=evidence)
    edges = out["床の辺"]
    assert len(edges) == 2
    if state == "確定":
        exposed = next(item for item in edges if item["値"]["扱い"] == "床の外縁")
        side = next(item for item in edges if item["値"].get("片側だけに床がある"))
        assert side["値"]["梁の側面の高さ_mm"] == [100, None]
        assert all("outer" in item["頼った値"] for item in (exposed, side))
        assert out["gate"]["接続が未確認の辺の区間"] == 0
    else:
        assert out["gate"]["接続が未確認の辺の区間"] == 2


def test_audit_16_edge_explains_which_floor_height_to_remeasure():
    from src.services.harness_v2 import s7_stage
    from test_harness_v2_c7_stage import floor, row

    floors = [floor("a", top=3200), floor("b")]
    edge = row("edge", 棟="A", 階識別子="2FL", 両側の区画=["a", "b"], 接する物="小口",
               辺=[[0, 0], [800, 0]], 段差の記号あり=True)
    out = s7_stage.run_stage(levels(), {}, {}, {"床": floors, "床の辺": [edge]})
    q = next(q for parent in out["questions"] for q in parent.get("項目", [parent])
             if q["番号"] == out["床の辺"][0]["問いの番号"])
    zone = next(item for item in q["見直す区画"] if item["区画"] == "b")
    assert zone["問いの番号"] == out["床の高さ"][1]["問いの番号"]


def test_audit_17_multiple_section_candidates_remain_linked_to_the_same_edge():
    from src.services.harness_v2 import s7_observations
    from test_harness_v2_c7_stage import floor, row

    sheets = [_audit_floor_sheet(2, [mark("段差50mm", 80, 27)]),
              _audit_floor_sheet(3, [mark("段差60mm", 80, 27)])]
    base = {**levels(), "頁の図": [drawing for drawing, _, _ in sheets]}
    floors = [floor("a", 符号="SL1", 図="plan"), floor("b", 符号="SL2", 図="plan")]
    edge = row("edge", 棟="A", 階識別子="2FL", 図="plan", 両側の区画=["a", "b"],
               辺=[[0, 0], [800, 0]], 接する物="小口")
    shapes, evidence = s7_observations.connect({"source_sha256": "a" * 64}, base, {"pages": [s[1] for s in sheets]},
                                              {"床": floors, "床の辺": [edge]}, {s[2].page: s[2] for s in sheets})
    merged, = shapes["床の辺"]
    assert len(merged["値"]["高さ断面の候補"]) == 2
    assert set(merged["値"]["辺の食い違い"]["断面の段差_mm"]) == {50, 60}
    assert set(merged["値"]["高さ断面の候補"]) <= {r["番号"] for r in evidence}


@pytest.mark.parametrize("lower, expected", [("2FL-50", 50), ("2FL-60", None)])
def test_audit_18_pipeline_checks_both_heights_against_the_section(monkeypatch, tmp_path, lower, expected):
    from test_harness_v2_c7_stage import floor, row

    drawing, selected, raw = _audit_floor_sheet(2, [mark("コンクリート天端:2FL", 42, 24),
        mark("コンクリート天端:2FL-50", 120, 26), mark("段差", 80, 27)])
    zones = [floor(n, 符号=code, 図="plan") for n, code in (("a", "SL1"), ("b", "SL2"))]
    edge = row("edge", 棟="A", 階識別子="2FL", 図="plan", 両側の区画=["a", "b"],
               辺=[[0, 0], [800, 0]], 接する物="小口")
    before = {name: {"records": [], "questions": [], "gate": gates.outcome({}, {})}
              for name in pipeline.STAGES[:pipeline.STAGES.index("S7")]}
    before["S1"]["pages"] = [selected]
    before["S2"].update({**levels(), "頁の図": [drawing]})
    before["S6"].update({"床": zones, "床の辺": [edge], "records": [*zones, edge]})
    monkeypatch.setattr(pipeline, "_raw_pages", lambda *_: {2: raw})

    async def reply(q, _attempt, _image, _system, _user, **_kwargs):
        answer = {"ありえない": []} if q.qid == "Q12" else {
            "天端": "2FL", "下端": lower, "せい": None, "根拠": "断面のコンクリート天端",
        }
        return {"success": True, "raw_response": json.dumps(answer, ensure_ascii=False), **answer}

    with PipelineAI(reply, lambda _: Image.new("RGB", (180, 80)), {2: (180, 80)}) as ai:
        result = pipeline._execute("S7", {"source_sha256": "a" * 64}, b"", Path("synthetic.pdf"), None,
                                   before, ai, {}, None, tmp_path)
    found, = [r for r in result["records"] if r["対象"] == "断面図にある床の段差の資料"]
    assert found["値"]["両側の高さの種類"] == "コンクリート天端"
    assert set(found["値"]["両側の高さの根拠"]) == {"a", "b"}
    measured, = result["床の辺"]
    assert measured["値"].get("段差_mm") == expected
    assert measured["状態"] != "確定"
    assert measured["AI の試行"][0]["型"] == "Q10"


@pytest.mark.parametrize("role,title", [("特記仕様", "床の特記"), ("詳細図", "床仕上げ表")])
def test_audit_14_finished_floor_table_and_note_need_matching_floor_and_slab_code(role, title):
    from src.services.harness_v2 import s7_observations
    from test_harness_v2_c7_stage import floor

    drawing, selected, raw = _audit_floor_sheet(2, [mark("SL1仕上げ厚さ:50mm", 45, 24)], role=role)
    selected["図名"] = title
    base = {**levels(), "頁の図": [drawing]}
    zones = [floor("a", 符号="SL1"), floor("wrong-floor", 階識別子="1FL", 符号="SL1"),
             floor("wrong-code", 符号="SL2")]
    shapes, _ = s7_observations.connect({"source_sha256": "a" * 64}, base, {"pages": [selected]},
                                       {"床": zones}, {2: raw})
    proof, = shapes["床の仕上げ"]
    assert proof["値"]["区画"] == "a"
    assert proof["値"]["仕上げの厚さ_mm"] == 50
    assert proof["値"]["原文"] == "SL1仕上げ厚さ:50mm"


def test_confirmed_wall_symbol_requires_its_shape_handoff():
    from src.services.harness_v2 import s7_stage
    from test_harness_v2_c9_stage import row

    wall = row("wall-mark", "S4", {"種類": "壁", "棟": "A", "床の階": "1階", "図": "plan"})
    result = s7_stage.run_stage({}, {}, {}, {}, symbol_result={"符号": [wall]})
    progress = next(r["値"] for r in result["records"]
                    if r["対象"] == "区分の進み" and r["値"]["区分"] == "壁")
    assert progress["段別"]["S6"]["状態"] == "確認待ち"
    assert progress["段別"]["S6"]["形の記録が不足した部材"] == ["wall-mark"]
