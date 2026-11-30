"""図ごとの読みの値を値の契約にして壁の部材の値に結ぶ（services/reading/figure_values.py・板 T-M0 の (2)・2026-11-30）

固定する仕様:
- 図ごとの読みの候補（縮尺が確定・細かさが足りる・線で裏付けた）は「導出」、確かめに回した推奨の値は「既定」（仮・理由つき）
- 推奨の値の無い物・開口は値を作らない（黙って値を作らない）
- 位置は頁の点の枠を頁の割合に直して出どころに残す（頁の大きさが無い古い記録は位置を欠けにする）
- 線の部材は、進む向きと直交する通りの名前で結ぶ（X 方向の壁は grid_y）。違う通り・壁でない部材には結ばない
- 階まで合う導出の値が部材の値と違う時だけ「食い違い」。部材の値と数量は変えない
"""
import pytest

from src.services.reading.figure_values import figure_values, grid_key, link
from src.services.value_sources import Records, member_sources

DRAWING = "22222222-2222-4222-8222-222222222222"
FLOOR = "33333333-3333-4333-8333-333333333333"


def entry(candidates=(), questions=(), floor_id=FLOOR, page_size=(1000.0, 500.0)):
    found = {"drawing_id": DRAWING, "floor_id": floor_id, "page": 7, "candidates": list(candidates),
             "questions": list(questions)}
    if page_size:
        found["page_size"] = list(page_size)
    return found


def shape(grid="Y2", **values):
    return {"grid": grid, "shape_id": "s1", "kind": "upstand", "figure_title": "A-A 断面図", "figure_kind": "section",
            "evidence": {"page": 7, "page_bbox": [100.0, 50.0, 200.0, 150.0]}, **values}


def wall(**over):
    """X 方向の壁（Y2 通りに立つ）: 長さ 6.0・厚さ 0.2・高さ 0.6"""
    member = {"id": "w1", "type": "WAL", "name": "W20", "floor_id": FLOOR, "width": 6.0, "depth": 0.2, "height": 0.6,
              "source_drawing_id": DRAWING, "source_page": 3, "source_bbox": None, "properties": {},
              "ai": {"derived": {}, "input_evidence": {"placement": {"direction": "X", "grid_y": "Y2",
                                                                     "from_grid": "X1", "to_grid": "X2"}}}}
    member.update(over)
    return member


def test_candidate_becomes_derived_value_with_location():
    index = figure_values({"section_readings": [entry([shape(state="derived", thickness_mm=200, height_mm=600)])]})
    rows = index["Y2"]
    assert {row["field"] for row in rows} == {"thickness", "height"}
    height = next(row["contract"] for row in rows if row["field"] == "height")
    assert height.state == "derived" and height.value == 0.6
    assert height.source.drawing_id == DRAWING and height.source.page == 7
    box = height.source.box
    assert (box.space, box.left, box.top, box.right, box.bottom) == ("page_ratio", 0.1, 0.1, 0.2, 0.3)
    assert height.gaps == []


def test_question_with_suggestion_is_provisional_and_without_value_is_skipped():
    index = figure_values({"section_readings": [entry(questions=[
        shape(reason="drawn_too_coarse", suggested_thickness_mm=210, suggested_height_mm=590),
        shape(grid="Y3", reason="scale_unknown", suggested_thickness_mm=None, suggested_height_mm=None),
        {**shape(grid="Y4", reason="kind_unknown", suggested_length_mm=900), "kind": "opening"},
    ])]})
    assert set(index) == {"Y2"}
    states = {row["contract"].state for row in index["Y2"]}
    assert states == {"default"}
    assert all("細かさ" in row["contract"].default_name for row in index["Y2"])


def test_old_entry_without_page_size_keeps_page_but_not_box():
    index = figure_values({"section_readings": [entry([shape(state="derived", height_mm=600)], page_size=None)]})
    contract = index["Y2"][0]["contract"]
    assert contract.source.page == 7 and contract.source.box is None
    assert contract.gaps == []          # 導出の根拠は derived_from（位置の欠けは出どころの missing に残る）
    assert "box" in contract.source.missing


def test_grid_names_compare_after_normalising():
    assert grid_key("Ｙ２") == grid_key("y2") == "Y2"
    assert grid_key("") is None and grid_key(None) is None


def test_link_matches_line_grid_and_flags_only_floor_matched_derived_disagreement():
    index = figure_values({"section_readings": [entry([shape(state="derived", thickness_mm=250, height_mm=600)])]})
    depth = link(wall(), "depth", 0.2, index)
    assert depth["disagrees"] is True
    assert depth["values"][0]["agrees"] is False and depth["values"][0]["floor_matched"] is True
    assert depth["values"][0]["field"] == "depth"
    height = link(wall(), "height", 0.6, index)
    assert height["disagrees"] is False and height["values"][0]["agrees"] is True
    assert link(wall(), "width", 6.0, index) is None            # 断面図は長さを読まない
    # 階の分からない断面図の頁は候補として並べるだけ（食い違いにしない）
    other = figure_values({"section_readings": [entry([shape(state="derived", thickness_mm=250)], floor_id=None)]})
    assert link(wall(), "depth", 0.2, other)["disagrees"] is False


def test_link_skips_other_grid_other_type_and_unknown_direction():
    index = figure_values({"section_readings": [entry([shape(state="derived", thickness_mm=200)])]})
    assert link(wall(ai={"input_evidence": {"placement": {"direction": "X", "grid_y": "Y3"}}}), "depth", 0.2, index) is None
    assert link(wall(type="FGB"), "depth", 0.2, index) is None
    assert link(wall(ai={"input_evidence": {"placement": {"grid_y": "Y2"}}}), "depth", 0.2, index) is None
    # Y 方向の壁は grid_x の通りで結び、厚さは width
    y_wall = wall(width=0.2, depth=6.0, ai={"input_evidence": {"placement": {"direction": "Y", "grid_x": "Y2"}}})
    assert link(y_wall, "width", 0.2, index)["values"][0]["agrees"] is True


def test_value_sources_lists_figure_values_without_changing_member_value():
    records = Records({"section_readings": [entry([shape(state="derived", thickness_mm=250, height_mm=600)])]})
    member = wall()
    sources = member_sources(member, records)
    assert sources["depth"]["value_m"] == 0.2                     # 部材の値は取込の道のまま
    assert sources["depth"]["figure_disagrees"] is True
    assert sources["height"]["figure_values"][0]["source"]["page"] == 7
    assert "figure_values" not in sources["width"]
    assert member["depth"] == 0.2
    # 図ごとの読みが無い案件は今までどおり（鍵を足さない）
    assert all("figure_values" not in item for item in member_sources(wall(), Records()).values())


# --- 選んだ値の種類（壁の厚さ）を部材の値へ渡し、食い違いを確かめに回す（T-M0 の (2) の残りと (3)・ER-DRW-44） ---
from src.services.member_evidence_review import conflict_spread_m, evidence_issues  # noqa: E402
from src.services.quantity_validation import value_conflict  # noqa: E402
from src.services.reading.figure_values import conflict_evidence, plan_fill  # noqa: E402
from src.services.value_contract import ContractValue  # noqa: E402


def wall_shape(grid="Y2", **values):
    return {**shape(grid, **values), "kind": "wall"}


def contract(state, value):
    extra = {"default_name": "既定の厚さ"} if state == "default" else {}
    return ContractValue.model_validate({"field": "depth", "unit": "m", "state": state, "value": value, **extra})


def test_fill_takes_floor_matched_derived_wall_thickness_into_a_missing_or_default_value():
    index = figure_values({"section_readings": [entry([wall_shape(state="derived", thickness_mm=200, height_mm=2800)])]})
    # 値が無い壁: 厚さを渡す（高さは渡さない）
    plan = plan_fill(wall(depth=None), index, {"depth": None})
    assert set(plan["fill"]) == {"depth"} and plan["conflicts"] == {}
    filled = plan["fill"]["depth"]
    assert (filled["state"], filled["value"], filled["field"]) == ("derived", 0.2, "depth")
    assert filled["source"]["page"] == 7 and filled["source"]["box"]["space"] == "page_ratio"
    # 既定（仮）の値の壁: 図の値で置き換え、前の値を候補に残す
    plan = plan_fill(wall(depth=0.15), index, {"depth": contract("default", 0.15)})
    assert plan["fill"]["depth"]["value"] == 0.2
    assert plan["fill"]["depth"]["candidates"][0]["value"] == 0.15
    # 人が直した値（契約の値と今の値が違う）は置き換えず、食い違いとして確かめに回す
    plan = plan_fill(wall(depth=0.18), index, {"depth": contract("default", 0.15)})
    assert plan["fill"] == {} and plan["conflicts"]["depth"][0]["value"] == 0.2


def test_fill_skips_other_floor_other_kind_split_values_and_locked_members():
    on_floor = [wall_shape(state="derived", thickness_mm=200)]
    assert plan_fill(wall(depth=None), figure_values({"section_readings": [entry(on_floor, floor_id=None)]}),
                     {"depth": None}) == {"fill": {}, "conflicts": {}}
    upstand = figure_values({"section_readings": [entry([shape(state="derived", thickness_mm=200)])]})
    assert plan_fill(wall(depth=None), upstand, {"depth": None}) == {"fill": {}, "conflicts": {}}
    provisional = figure_values({"section_readings": [entry(questions=[
        {**wall_shape(reason="drawn_too_coarse"), "suggested_thickness_mm": 200}])]})
    assert plan_fill(wall(depth=None), provisional, {"depth": None}) == {"fill": {}, "conflicts": {}}
    split = figure_values({"section_readings": [entry([wall_shape(state="derived", thickness_mm=200),
                                                       wall_shape(state="derived", thickness_mm=250)])]})
    assert plan_fill(wall(depth=None), split, {"depth": None}) == {"fill": {}, "conflicts": {}}
    index = figure_values({"section_readings": [entry(on_floor)]})
    assert plan_fill(wall(depth=None, locked=True), index, {"depth": None}) == {"fill": {}, "conflicts": {}}


def test_stated_value_that_differs_goes_to_the_value_only_hold_and_the_reading_check():
    index = figure_values({"section_readings": [entry([wall_shape(state="derived", thickness_mm=250)])]})
    plan = plan_fill(wall(depth=0.2), index, {"depth": contract("stated", 0.2)})
    assert plan["fill"] == {}
    evidence = conflict_evidence(plan["conflicts"])
    assert evidence["input_evidence"]["unresolved_fields"] == ["field_readings.depth.conflict"]
    member = {"type": "WAL", "width": 6.0, "depth": 0.2, "height": 2.8, "properties": {},
              "ai_extracted": {"figure_reading": evidence}}
    pending = [issue for issue in evidence_issues(member) if not issue["resolved"]]
    assert [issue["code"] for issue in pending] == ["field_readings.depth.conflict"]
    # 値だけの割れ: 候補の広がり 0.05m の箱に接する部材だけを待たせる（同じ階の全部を止めない）
    assert conflict_spread_m(member) == pytest.approx(0.05)
    assert value_conflict(member, pending) == (pytest.approx(0.05), False)
    # 図の値と合う壁は何もしない
    assert plan_fill(wall(depth=0.25), index, {"depth": contract("stated", 0.25)}) == {"fill": {}, "conflicts": {}}
    assert conflict_evidence({}) is None
