"""Synthetic tile output contract tests. No external AI or database required."""
from copy import deepcopy

import pytest

from src.services.image_tiling_service import ImageTilingService
from src.services.tiled_extraction_service import TiledExtractionService
from test_tiled_extraction_service import _context, _member, _tile_results_for_overlap


def pair(field, left_value, right_value):
    left = _member(grid_x="X2", grid_y="Y1",
                   bbox=[0.825, 0.25, 0.925, 0.35])
    right = _member(grid_x="X2", grid_y="Y1",
                    bbox=[0.075, 0.25, 0.175, 0.35])
    for member, value in ((left, left_value), (right, right_value)):
        if field == "properties.on_ground":
            member["properties"] = {"on_ground": value}
        else:
            member[field] = value
    return _tile_results_for_overlap(left, right)


@pytest.mark.parametrize("field,left,right", [
    ("length_m", 2.0, 3.0),
    ("length_m", None, 3.0),
    ("length_m", 2.0, None),
    ("properties.on_ground", True, False),
    ("properties.on_ground", None, False),
    ("properties.on_ground", False, None),
    ("properties.on_ground", None, True),
    ("properties.on_ground", True, None),
])
def test_conflicts_retain_both_choices_and_do_not_depend_on_input_order(field, left, right):
    inputs = pair(field, left, right)
    original = deepcopy(inputs)
    result = TiledExtractionService.merge_tile_results(_context(), inputs)
    reverse = TiledExtractionService.merge_tile_results(_context(), list(reversed(inputs)))
    assert result.success
    assert len(result.members) == 1
    assert result.as_normalized_dict() == reverse.as_normalized_dict()
    assert inputs == original
    conflicts = result.findings[0]["detail"]["conflicts"]
    conflict = next(c for c in conflicts if c["field"] == field)
    assert [c["value"] for c in conflict["choices"]] == [left, right]
    assert conflict["chosen_value"] == right  # right tile owns the overlap centre
    assert conflict["chosen_tile_id"] == 1
    assert field in result.members[0]["_reading_conflict_fields"]
    assert conflict in result.members[0]["_reading_conflicts"]
    assert f"tile.{field}" in result.members[0]["input_evidence"]["unresolved_fields"]


@pytest.mark.parametrize("field,value", [
    ("length_m", None), ("length_m", 3.0),
    ("properties.on_ground", None), ("properties.on_ground", False),
    ("properties.on_ground", True),
])
def test_agreement_preserves_null_and_false_without_false_warning(field, value):
    result = TiledExtractionService.merge_tile_results(_context(), pair(field, value, value))
    assert result.success
    assert result.findings == []
    actual = result.members[0]
    assert (actual["properties"]["on_ground"] if field.startswith("properties.") else actual[field]) == value


@pytest.mark.parametrize("value", [0, 1, "false", "true", "", [], {}, 0.0])
def test_malformed_on_ground_rejected_even_in_losing_observation(value):
    result = TiledExtractionService.merge_tile_results(
        _context(), pair("properties.on_ground", value, True))
    assert not result.success
    assert result.members == []
    assert result.findings[0]["detail"]["reason"] == "invalid_tile_member_numeric"


@pytest.mark.parametrize("field", ["length_m", "properties.on_ground"])
def test_omitted_value_kept_as_unknown_choice_when_other_tile_has_value(field):
    inputs = pair(field, None, 2.0 if field == "length_m" else False)
    member = inputs[0][1]["members"][0]
    if field.startswith("properties."):
        member.pop("properties")
    else:
        member.pop(field)
    result = TiledExtractionService.merge_tile_results(_context(), inputs)
    conflict = next(c for c in result.findings[0]["detail"]["conflicts"] if c["field"] == field)
    assert conflict["choices"][0]["value"] is None


def test_single_tile_preserves_length_and_ground_and_does_not_mutate_input():
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]
    member = _member("SLB", "S1", length_m=7.25,
                     relative_x=1.0, relative_y=1.0,
                     properties={"on_ground": False, "count": None})
    original = deepcopy(member)
    result = TiledExtractionService.merge_tile_results(
        _context(), [(tile, {"success": True, "members": [member]})])
    assert result.success
    assert result.members[0]["length_m"] == 7.25
    assert result.members[0]["properties"] == {"on_ground": False, "count": None}
    assert member == original
