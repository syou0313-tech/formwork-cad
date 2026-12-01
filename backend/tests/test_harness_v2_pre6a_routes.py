"""監査 1〜4。人の回答と前段の記録を受ける経路を合成図で確かめる。"""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.services.harness_v2 import gates, pipeline, s0_intake, s2_notes, s4_stage, s5_stage, s6_stage
from test_harness_v2_s4 import fixture
from test_harness_v2_s5 import foundation_plan
from test_harness_v2_s6 import ring



@pytest.mark.parametrize("competing, standard", [
    pytest.param(False, False, id="plan_note_one_face"),
    pytest.param(True, False, id="plan_note_two_faces"),
    pytest.param(False, True, id="standard_detail_one_face"),
    pytest.param(True, True, id="standard_detail_two_faces"),
])
def test_01_note_target_and_applied_face_are_traced_to_the_original(competing, standard):
    original = "ハンチの標準は1000 mmとする。" if standard else "梁端の面の差は1000 mmとする。"
    note_box = [6, 16, 12, 19]
    raw_words = [(original, note_box), ("1000", [17, 18, 23, 20]),
                 ("B1", [13, 42, 17, 44]), ("B2", [13, 55, 17, 57])]
    strokes = [(10, 20, 30, 20), (10, 21, 10, 40), (30, 21, 30, 40),
               (10, 40, 30, 40), (10, 48, 30, 48), (10, 40, 10, 48), (30, 40, 30, 48),
               (7, 19, 7, 36), (7, 36, 18, 40)]
    if competing:
        strokes += [(7, 36, 18, 53), (10, 53, 30, 53), (10, 61, 30, 61),
                    (10, 53, 10, 61), (30, 53, 30, 61)]
    raw = s0_intake.PageRaw(
        page=1, size=(100, 100), words=[{"text": text, "bbox": box, "dir": "h", "size": 2}
                                         for text, box in raw_words],
        segments=[(*stroke, 0.06, False, "#000") for stroke in strokes],
    )
    for x in (10, 30):
        pts = [(x - 0.2, 20), (x, 19.8), (x + 0.2, 20), (x, 20.2)]
        raw.curves.extend((a, a, b, b, 0.06, False, "#000") for a, b in zip(pts, pts[1:] + pts[:1]))
    figure = {"number": "plan", "state": "確定", "mm_per_pt": 50, "data": s0_intake.to_actual(raw, None, 50),
              "数量に使う": not standard}
    collected = s2_notes.collect_notes(
        [{"page": 1, "figures": [figure]}], {"plan": {"役目": "床伏図・梁伏図"}}, [],
    )

    def judge(_):
        return {"決まり": [{
            "種類": "高さの既定", "中身": {"対象": "梁", "値": "1000", "単位": "mm"},
            "範囲": "梁端の面", "原文": original, "読み方の候補": ["B1の面", "B2の面"],
        }]}

    result = s2_notes.read_notes(collected["annotations"], collected["standards"], judge)
    (record,) = [r for r in result["records"] if r["値"]["原文"] == original]
    assert record["根拠の位置"]["紙の上の位置"]["bbox_pt"] == note_box
    if standard:
        assert all(row["設計寸法_mm"] == 1000 for row in result["S3"])
        bound = [row for row in result["S3"] if row["部材の符号"]]
        assert len(bound) == (0 if competing else 1)
        if competing:
            assert any(row["行き先"] == "8-2b" for row in result["標準図"])
            return
        target_faces = bound[0].get("適用の候補", [])
    else:
        assert len(result["候補"]) == (0 if competing else 1)
        assert len(result["questions"]) == 1
        carrier = result["questions"][0] if competing else record["値"]
        target_faces = carrier.get("適用の候補", [])
    assert [(face["部材の符号"], face["符号の範囲_紙pt"], face["面の線_紙pt"]) for face in target_faces] == (
        [("B1", [13, 42, 17, 44], [[10, 40], [30, 40]]), ("B2", [13, 55, 17, 57], [[10, 53], [30, 53]])]
        if competing else [("B1", [13, 42, 17, 44], [[10, 40], [30, 40]])]
    )
    assert record["状態"] == ("不明" if competing else "仮")


@pytest.mark.parametrize("target_stage", ["S5", "S6"])
def test_02_management_repair_remeasures_the_cause_stage_through_the_normal_route(monkeypatch, tmp_path, target_stage):
    truth, roles, base, lists, symbols, raw = foundation_plan()
    scale = {"番号": "scale", "段": "S2", "頼った値": []}
    healthy = gates.outcome({}, {})
    foundation = {**base, "records": [scale], "gate": healthy}
    lists = {**lists, "records": [], "意味の辞書": [], "gate": healthy}
    symbols = {**symbols, "records": []}
    supports = s5_stage.run_stage(truth, roles, base, lists, symbols, raw)
    before = {
        "S0": {"records": [], "questions": [], "gate": healthy}, "S1": {**roles, "records": [], "gate": healthy},
        "S2": foundation, "S3": lists, "S4": symbols,
    }
    if target_stage == "S6":
        before["S5"] = supports
    previous = {**gates.outcome({"縮尺": 1}, {}), "原因の記録": ["scale"]}
    old_question = gates.management_question(f"Q-{target_stage}-gate", target_stage, "管理", previous)
    previous["管理の問い"] = old_question
    answer = {old_question["番号"]: {"選んだ": "直す", "理由": "原図と縮尺の記録を照合した"}}
    ai = SimpleNamespace(for_stage=lambda *args, **kwargs: None)
    calls = []

    def measure_foundation(*args, **kwargs):
        calls.append("S2")
        return {
            **foundation, "高さ": {"棟": {}}, "注記": {"S3": []}, "questions": [],
            "帳票の段別測定": [], "注記の原文": [], "頁の図": truth["pages"], "範囲": {},
            "部材の工区": [], "支えの凡例": [], "リストの注記の辞書": [],
            "凡例": {"符号待ち": []}, "縮尺": {}, "図の役目": {},
            "gate": {**gates.outcome({}, {}), "決まった": 1, "全部": 1, "割合": 1},
        }

    monkeypatch.setattr(pipeline, "_raw_pages", lambda *_: raw)
    monkeypatch.setattr(pipeline.s2, "run_foundation", measure_foundation)
    monkeypatch.setattr(pipeline.s3, "run_stage", lambda *args, **kwargs: {
        **lists, "questions": [], "既定の部材": [], "照合": [], "棚": [], "帳票の段別測定": [],
        "凡例の再照合": {}, "表の境界からの追跡": [],
    })
    monkeypatch.setattr(pipeline.s4, "run_stage", lambda *args, **kwargs: {
        **symbols, "questions": [], "gate": healthy,
    })
    result = pipeline._execute(target_stage, truth, b"", Path("synthetic.pdf"), None, before, ai, answer, previous, tmp_path)
    (question,) = [q for q in result["questions"] if q["番号"] == old_question["番号"]]
    assert question["流し直す最初の段"] == "S2"
    assert question["原因の記録"] == ["scale"]
    assert calls == ["S2"]
    assert question["再測定の門"] in (gates.GO, gates.PROVISIONAL)
    assert list(question["再測定した段"]) == list(pipeline.STAGES[2:pipeline.STAGES.index(target_stage)])
    assert question["状態"] == "閉じた"


@pytest.mark.parametrize("with_foundation", [False, True], ids=["category_wait", "foundation_wait"])
def test_03_normal_symbol_stage_keeps_observations_but_holds_placement(with_foundation):
    truth, roles, base, lists, raw = fixture()
    if with_foundation:
        f_truth, f_roles, f_base, _, _, f_raw = foundation_plan()
        page = deepcopy(f_truth["pages"][0])
        page["page"] = 2
        page["figures"][0]["number"] = "foundation"
        truth["pages"].append(page)
        page_roles = deepcopy(f_roles["pages"][0])
        page_roles["page"] = 2
        page_roles["図"][0].update({"s0": "foundation", "number": "p2-role"})
        roles["pages"].append(page_roles)
        for part in ("図", "渡す図"):
            base["図の土台"][part]["foundation"] = f_base["図の土台"][part]["plan"]
        raw[2] = f_raw[1]
        raw[2].page = 2

    result = s4_stage.run_stage(truth, roles, base, lists, raw, reviewer=lambda _: {"ありえない": []})
    (observed,) = [r for r in result["符号"] if r["値"].get("符号") == "G1"]
    assert observed["根拠の位置"]["紙の上の位置"]["bbox_pt"] == [22, 49, 28, 51]
    assert observed["状態"] == "仮"
    assert len([r for r in result["スパン"] if r["値"].get("床の階") == "1階"]) == 0
    observed_span = next(r for r in result["形の観測用スパン"] if r["値"].get("床の階") == "1階")
    assert observed_span["状態"] == "仮" and observed_span["値"]["区分の配置待ち"]
    assert any(r["番号"] == observed_span["番号"] and r["状態"] == "仮"
               for r in s5_stage._beam_sources(result))
    (floor,) = [r for r in result["records"]
                if r["対象"] == "階と区分の作業順" and r["値"]["床の階"] == "1階"]
    categories = floor["値"]["区分"]
    if with_foundation:
        assert categories == [] and floor["理由"] == "基礎の確認待ち"
    else:
        assert [r["区分"] for r in categories] == ["柱"]
        assert categories[0].get("待ち") or categories[0]["状態"] == "待ち"


def test_04_dependency_recalculation_updates_records_handoff_and_gate_together():
    truth, roles, base, lists, raw = fixture()
    lists["断面"].append({"番号": "wall-section", "状態": "確定", "値": {
        "符号": "W1", "部材の種類": "壁", "断面": {"厚さ_mm": 8},
    }})

    def input_record(number, target, value, box=None):
        return s5_stage.record(number, target, {"図": "plan", "床の階": "1階", **value},
                               "確定", "線", "合成の輪郭", {"頁": "PLAN"}, box=box)

    beam = input_record("beam", "梁のスパン", {
        "符号": "G1", "線の端_mm": [[(0, 45), (100, 45)], [(0, 55), (100, 55)]],
        "寸法の文字_mm": 80, "寸法の記録": "dim", "階識別子": "1FL",
    }, box=[0, 45, 100, 55])
    columns = [
        input_record(number, "交点の支え", {"種類": "柱", "外周_mm": ring(*bounds)})
        for number, bounds in (("left-a", (-5, 40, 10, 60)), ("left-b", (-5, 40, 15, 60)),
                               ("right", (90, 40, 105, 60)), ("other", (65, 75, 75, 85)))
    ]
    wall = input_record("wall", "伏図の符号と位置", {
        "種類": "壁", "階識別子": "基礎", "符号": "W1",
        "線の端_mm": [[(20, 46), (80, 46)], [(20, 54), (80, 54)]], "独立壁": True,
    }, box=[20, 46, 80, 54])
    evidence = {
        "辺の確認": {"other": "周囲に他の部材なし"},
        "壁の高さ": {"wall": {
            "下端_mm": 0, "上端_mm": 25, "上に接する部材": "beam-S6",
            "下に接する部材": "地盤", "上の接続面積_mm2": 480, "頼った値": ["beam-S6"],
        }},
    }
    calls = []

    def recalculate(row, records):
        calls.append(row["番号"])
        if row["番号"] == "wall-S6-wall":
            assert records["beam-S6"]["値"]["長さ_mm"] == 80
            return {**row, "辺ごとの接する物": []}
        return row

    result = s6_stage.run_stage(
        truth, roles, base, lists, {"符号": [wall]}, {"梁": [beam], "支え": columns}, raw,
        evidence=evidence, judge=lambda _: {"端": "1", "根拠": "左の外側の柱面"},
        recalculate=recalculate,
    )
    (adopted,) = result["梁"]
    assert adopted["出どころ"] == "AI:Q9" and adopted["値"]["長さ_mm"] == 80
    assert "wall-S6-wall" in calls and "other-S6-shape" not in calls
    saved = next(r for r in result["records"] if r["番号"] == "wall-S6-wall")
    assert saved["辺ごとの接する物"] == []
    assert result["壁"] == [saved]
    assert result["gate"][s6_stage.CONTACT] == [0, 6]
    assert result["gate"][s6_stage.LENGTH] == [1, 1]
    assert len(next(r for r in result["支え"] if r["番号"] == "other-S6-shape")["辺ごとの接する物"]) == 4
