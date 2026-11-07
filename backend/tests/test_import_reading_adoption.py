"""AI の読取を部材へ渡す処理（import_reading_adoption）。DB を使わない。"""
from src.services.import_reading_adoption import (
    adopt_basis_candidate,
    apply_span_from_length,
    center_from_adopted_top,
    placement_offsets,
    relative_from_grid,
    split_variable_members,
)


def beam(**extra):
    base = {"type": "FGB", "name": "FB3", "width": 0.3, "depth": 0.65, "height": 0.65, "direction": "X",
            "input_evidence": {"dimension_candidates": [], "level": {"datum": "floor"}, "placement": {},
                               "unresolved_fields": []}}
    base.update(extra)
    return base


def test_length_is_used_and_beam_depth_never_becomes_length():
    member = beam(length_m=4.25)
    apply_span_from_length(member)
    assert (member["width"], member["depth"], member["height"]) == (4.25, 0.3, 0.65)

    south_north = beam(direction="Y", length_m=1.81)
    apply_span_from_length(south_north)
    assert (south_north["width"], south_north["depth"]) == (0.3, 1.81)


def test_unread_length_leaves_the_member_short_of_input():
    member = beam()
    apply_span_from_length(member)
    assert member["depth"] == 0.0 and member["width"] == 0.3
    assert "length" in member["input_evidence"]["unresolved_fields"]
    assert member["confidence"] <= 0.5


def test_wall_without_length_keeps_the_old_contract():
    wall = {"type": "WAL", "width": 0.15, "depth": 2.8, "direction": "Y", "input_evidence": {}}
    apply_span_from_length(wall)
    assert (wall["width"], wall["depth"]) == (0.15, 2.8)


def candidates(*rows):
    return {"dimension_candidates": list(rows), "level": {"datum": "floor"}, "placement": {}, "unresolved_fields": []}


def test_shop_project_adopts_shop_and_falls_back_to_design_for_unwritten_items():
    member = beam(input_evidence=candidates(
        {"basis": "design", "width": 0.6, "depth": 2.4, "height": 2.4, "top_m": -0.15},
        {"basis": "shop", "width": None, "depth": 2.55, "height": 2.55, "top_m": 0.0},
    ))
    adopt_basis_candidate(member, "shop")
    assert (member["width"], member["height"], member["_adopted_top"]) == (0.6, 2.55, 0.0)


def test_design_project_does_not_borrow_shop_values():
    member = beam(width=None, input_evidence=candidates({"basis": "shop", "width": 0.615, "height": 2.55, "top_m": 0.0}))
    adopt_basis_candidate(member, "design")
    assert member["width"] is None and "_adopted_top" not in member


def test_center_only_when_the_level_is_relative_to_the_floor():
    member = {"_adopted_top": 0.05}
    assert center_from_adopted_top(member, {"level": {"datum": "floor"}}, 2.6) == 0.05 - 1.3
    assert center_from_adopted_top(member, {"level": {"datum": "unknown"}}, 2.6) is None
    assert center_from_adopted_top(member, {"level": {"datum": "floor"}}, 0.0) is None


def test_position_comes_from_the_grid_and_offset_is_kept():
    grid = {"Y1": 0.0, "Y2": 7.4, "X4": 0.0, "X1": 19.7}
    member = {"type": "COL", "relative_x": 99.0, "relative_y": 99.0, "input_evidence": {"placement": {
        "grid_x": "Y1", "grid_y": "X1", "offset_x_m": -0.125, "offset_y_m": -0.41}}}
    relative_from_grid(member, 7.4, 0.0, grid.get, grid.get)
    assert (member["relative_x"], member["relative_y"]) == (-7.4, 19.7)
    assert placement_offsets(member) == (-0.125, -0.41)


def test_center_of_a_free_ended_beam_and_a_slab_stays_where_the_reading_put_it():
    grid = {"Y2": 7.4, "X4": 0.0}
    free_end = beam(direction="X", relative_x=0.725, relative_y=9.0, input_evidence={"placement": {
        "grid_x": "Y2", "grid_y": "X4"}})
    relative_from_grid(free_end, 7.4, 0.0, grid.get, grid.get)
    assert free_end["relative_x"] == 0.725  # 長さ方向は動かさない
    assert free_end["relative_y"] == 0.0    # 直交方向は通り芯で決まる
    slab = {"type": "SLB", "relative_x": -3.7, "relative_y": 16.3, "input_evidence": {"placement": {
        "grid_x": "Y2", "grid_y": "X4"}}}
    relative_from_grid(slab, 7.4, 0.0, grid.get, grid.get)
    assert (slab["relative_x"], slab["relative_y"]) == (-3.7, 16.3)


def variable_beam(segments):
    return beam(name="FG11", height=None, depth=None, from_grid="Y1", to_grid="Y2", bbox_2d=[0.5, 0.1, 0.8, 0.12],
                input_evidence={
                    "dimension_candidates": [{"basis": "shop", "width": 0.615, "height": None, "depth": None}],
                    "level": {"reference": "top", "value_m": None, "datum": "floor"}, "placement": {},
                    "variable_height": {"source_text": "2650～2600", "segments": segments},
                    "unresolved_fields": ["height", "variable_height"]})


GRID = {"Y1": 0.0, "Y2": 7.4}


def position(label, direction):
    return GRID.get(label)


def test_variable_beam_is_split_with_exact_trapezoid_heights():
    pieces = split_variable_members([variable_beam([
        {"start_m": 0, "end_m": 5.0, "start_height_m": 2.6, "end_height_m": 2.65, "start_top_m": 0.05, "end_top_m": 0.10},
        {"start_m": 5.0, "end_m": 7.4, "start_height_m": 2.63, "end_height_m": 2.61, "start_top_m": 0.08, "end_top_m": 0.06},
    ])], position)
    assert [p["length_m"] for p in pieces] == [5.0, 2.4]
    assert [p["height"] for p in pieces] == [2.625, 2.62]
    assert [p["_center_x"] for p in pieces] == [2.5, 6.2]
    assert [round(p["_adopted_top"], 3) for p in pieces] == [0.075, 0.07]
    assert all(p["input_evidence"]["variable_height"] is None for p in pieces)
    assert all(p["from_grid"] is None for p in pieces)
    # 側面積は台形と同じ: (2.6+2.65)/2×5.0 + (2.63+2.61)/2×2.4
    assert round(sum(p["height"] * p["length_m"] for p in pieces), 6) == round(13.125 + 6.288, 6)


def test_split_pieces_do_not_stack_when_the_anchor_grid_is_unknown():
    whole = variable_beam([
        {"start_m": 0, "end_m": 5.0, "start_height_m": 2.6, "end_height_m": 2.65},
        {"start_m": 5.0, "end_m": 7.4, "start_height_m": 2.63, "end_height_m": 2.61},
    ])
    whole["relative_x"] = -3.7
    pieces = split_variable_members([whole], position)
    assert [p["relative_x"] for p in pieces] == [-4.9, -1.2]


def test_a_candidate_with_a_fixed_height_keeps_it_when_the_beam_is_split():
    whole = variable_beam([{"start_m": 0, "end_m": 7.4, "start_height_m": 2.6, "end_height_m": 2.65}])
    whole["input_evidence"]["dimension_candidates"].append(
        {"basis": "design", "width": 0.6, "height": 2.4, "depth": 2.4, "top_m": -0.15})
    piece = split_variable_members([whole], position)[0]
    adopt_basis_candidate(piece, "design")
    assert piece["height"] == 2.4 and piece["_adopted_top"] == -0.15
    shop = split_variable_members([whole], position)[0]
    adopt_basis_candidate(shop, "shop")
    assert shop["height"] == 2.625


def test_segments_that_do_not_cover_the_span_are_not_split():
    member = variable_beam([{"start_m": 0, "end_m": 5.0, "start_height_m": 2.6, "end_height_m": 2.65}])
    assert split_variable_members([member], position) == [member]
    gap = variable_beam([{"start_m": 0, "end_m": 3.0, "start_height_m": 2.6, "end_height_m": 2.65},
                         {"start_m": 4.0, "end_m": 7.4, "start_height_m": 2.6, "end_height_m": 2.6}])
    assert split_variable_members([gap], position) == [gap]
