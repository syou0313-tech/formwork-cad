"""図・階をまたぐ再計算と、同じ図の独立した判断の受け渡し。"""

import json
from collections import Counter
from copy import deepcopy
from threading import Barrier

from src.services.harness_v2 import s4_stage, s5_stage, s6_stage
from src.services.harness_v2.stage_parts import StageParts
from test_harness_v2_pre9_symbol_handoff import _overlapping_pairs, _unknown_judge
from test_harness_v2_s4 import fixture, mark
from test_harness_v2_s5 import foundation_plan


def test_independent_support_requests_in_one_plan_overlap_and_keep_their_answers():
    args = foundation_plan()
    args[-1][1].words = [mark("甲", 20, 50), mark("乙", 100, 50)]
    pair = Barrier(2)

    def judge(request):
        word, = request["周辺の文字"]
        pair.wait(timeout=2)
        return {"種類": "独立基礎", "近くの文字": word, "根拠": "輪郭と断面"}

    result = s5_stage.run_stage(*args, judge=judge, workers=2)
    assert [r["AI の答え"]["近くの文字"] for r in result["支え"]] == ["甲", "乙"]
    assert [r["AI の問い"]["状態"] for r in result["支え"]] == ["閉じた", "閉じた"]


def test_independent_symbol_requests_in_one_plan_overlap():
    args = _overlapping_pairs(with_section=True)
    args[-1][1].words.append(mark("G1", x=1510, y=500))
    pair = Barrier(2)
    received = []

    def judge(request):
        received.append(request["番号"])
        pair.wait(timeout=2)
        return _unknown_judge(request)

    result = s4_stage.run_stage(*args, judge=judge, workers=2)
    assert len(set(received)) == len(result["符号"]) == 2


def _two_wall_plans():
    truth, roles, base, lists, pages = fixture()
    second = deepcopy(truth["pages"][0])
    second["page"] = 2
    second["figures"][0]["number"] = "other"
    truth["pages"].append(second)
    role = deepcopy(roles["pages"][0])
    role.update({"page": 2, "図番": "S2"})
    role["図"][0].update({"s0": "other", "number": "p2-role", "階": ["2階"], "支える柱": ["1階の柱"]})
    roles["pages"].append(role)
    ready = base["図の土台"]["渡す図"]
    ready["other"] = {**ready["plan"], "階の対応": [{"床の階": "2階", "支える柱": "1階"}]}
    base["図の土台"]["図"]["other"] = {"状態": "確定"}
    pages[2] = deepcopy(pages[1])
    pages[2].page = 2
    walls, sections = [], []
    for i, (plan, floor) in enumerate((("plan", "1階"), ("other", "2階")), 1):
        sections.append({"番号": f"section{i}", "状態": "確定", "値": {
            "符号": "W1", "部材の種類": "壁", "階": floor, "断面": {"厚さ_mm": 10}}})
        walls.append(s4_stage.record(f"wall{i}", "伏図の符号と位置", {
            "符号": "W1", "種類": "壁", "図": plan, "床の階": floor, "線の端_mm": [
                [[0, 45], [100, 45]], [[0, 55], [100, 55]]]},
            "確定", "線", "線の対を照合", f"p{i}", box=[0, 45, 100, 55]))
    lists["断面"] = sections
    return truth, roles, base, lists, {"符号": walls}, {}, pages


def test_corrected_floor_section_remeasures_only_its_wall(monkeypatch):
    args = _two_wall_plans()
    walls, sections = args[4]["符号"], args[3]["断面"]
    jobs = s4_stage._plans(args[0], args[1], args[2], args[-1], {})[0]
    plan_refs = {n for group in jobs for job in group["図別"] for n in job["頼った値"]}
    records = [*walls, *sections, *({"番号": n, "値": n} for n in sorted(plan_refs))]
    calls = Counter()
    wall = s6_stage._wall

    def count(source, *args, **kwargs):
        calls[source["番号"]] += 1
        return wall(source, *args, **kwargs)

    monkeypatch.setattr(s6_stage, "_wall", count)
    first = StageParts(records, "drawing", "S6", "mock", {}, {})
    initial = s6_stage.run_stage(*args, parts=first)
    assert calls == {"wall1": 1, "wall2": 1}
    sections[0]["値"]["断面"]["厚さ_mm"] = 15
    calls.clear()
    second = StageParts(records, "drawing", "S6", "mock", first.output, {})
    replay = s6_stage.run_stage(*args, parts=second)
    assert calls == {"wall1": 1}
    assert [row["値"]["厚さ_mm"] for row in replay["壁"]] == [15, 10]
    assert json.dumps(replay["壁"][1], sort_keys=True) == json.dumps(initial["壁"][1], sort_keys=True)
