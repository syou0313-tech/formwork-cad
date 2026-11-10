"""Field-level source evidence survives tile mapping, ranking and conflicts."""
from copy import deepcopy

import pytest

from src.services.tiled_extraction_service import TiledExtractionService
from test_tiled_extraction_service import _context, _member, _tile_results_for_overlap


def reading(**updates):
    result = {
        "field": "width", "numeric_value": .8, "boolean_value": None,
        "unit": "m", "axis": "X", "basis": "design",
        "source_text": "800", "bbox_2d": [.825, .25, .925, .35],
        "source_scope": "current_view", "reference_text": None,
    }
    result.update(updates)
    return result


def inputs(left_readings, right_readings, left_width=.8, right_width=.8):
    left = _member(grid_x="X2", grid_y="Y1", width=left_width,
                   bbox=[.825, .25, .925, .35],
                   input_evidence={"field_readings": left_readings})
    right = _member(grid_x="X2", grid_y="Y1", width=right_width,
                    bbox=[.075, .25, .175, .35],
                    input_evidence={"field_readings": right_readings})
    return _tile_results_for_overlap(left, right)


def merge(records):
    result = TiledExtractionService.merge_tile_results(_context(), records)
    assert result.success
    assert len(result.members) == 1
    return result


def test_current_view_boxes_mapped_and_duplicates_combine_server_provenance():
    records = inputs([reading(tile_sources=[{"tile_id": 999}],
                              bbox_coordinate_space="forged")],
                     [reading(bbox_2d=[.075, .25, .175, .35])])
    original = deepcopy(records)
    result = merge(records)
    values = result.members[0]["input_evidence"]["field_readings"]
    assert len(values) == 1
    assert values[0]["bbox_2d"] == pytest.approx([330/700, 100/700, 370/700, 140/700])
    assert values[0]["bbox_coordinate_space"] == "page"
    assert [source["tile_id"] for source in values[0]["tile_sources"]] == [0, 1]
    assert [source["item_index"] for source in values[0]["tile_sources"]] == [0, 0]
    assert values[0]["tile_sources"][0]["local_bbox_2d"] == [.825, .25, .925, .35]
    assert records == original
    assert result.as_normalized_dict() == merge(list(reversed(records))).as_normalized_dict()


@pytest.mark.parametrize("scope,space", [
    ("referenced_view", "unresolved_reference"), ("unknown", "unknown"), (None, "unknown"),
])
def test_other_view_box_not_mapped_or_claimed_as_local(scope, space):
    value = reading(source_scope=scope, reference_text="S-02 section A",
                    bbox_2d=[.1, .2, .3, .4])
    result = merge(inputs([], [value]))
    actual = result.members[0]["input_evidence"]["field_readings"][0]
    assert actual["bbox_2d"] == [.1, .2, .3, .4]
    assert actual["bbox_coordinate_space"] == space
    assert actual["tile_sources"][0]["local_bbox_2d"] is None
    assert actual["tile_sources"][0]["reported_bbox_2d"] == [.1, .2, .3, .4]


@pytest.mark.parametrize("bbox", [
    None, [], [0, 0, 1], [-.1, 0, .5, .5], [0, 0, 2, 1],
    [.5, .5, .4, .4], [0, 0, 0, 1], [False, 0, 1, 1],
    "0,0,1,1", {}, 2,
])
def test_invalid_losing_bbox_kept_and_unresolved_not_silently_dropped(bbox):
    result = merge(inputs([reading(bbox_2d=bbox)], []))
    evidence = result.members[0]["input_evidence"]
    value = evidence["field_readings"][0]
    assert value["bbox_2d"] == bbox
    assert value["bbox_coordinate_space"] == "invalid_tile"
    assert "field_readings.bbox" in evidence["unresolved_fields"]


@pytest.mark.parametrize("update", [
    {"source_text": "W=800"}, {"axis": "Y"}, {"numeric_value": 1.6},
    {"unit": "mm"}, {"basis": "shop"}, {"reference_text": "S-03"},
    {"bbox_2d": [.2, .25, .3, .35]},
])
def test_distinct_content_not_collapsed_even_when_member_winner_is_same(update):
    right = reading(bbox_2d=[.075, .25, .175, .35])
    right.update(update)
    result = merge(inputs([reading()], [right]))
    values = result.members[0]["input_evidence"]["field_readings"]
    assert len(values) == 2
    assert {value["tile_sources"][0]["tile_id"] for value in values} == {0, 1}


def test_same_tile_duplicate_content_keeps_both_reading_indices():
    result = merge(inputs([], [reading(), reading()]))
    values = result.members[0]["input_evidence"]["field_readings"]
    assert len(values) == 1
    assert [source["field_reading_index"] for source in values[0]["tile_sources"]] == [0, 1]


def test_field_readings_survive_quantity_conflict_normalization():
    result = merge(inputs([reading()], [reading(bbox_2d=[.075, .25, .175, .35],
                                                numeric_value=1.6, axis="Y")],
                          left_width=.8, right_width=1.6))
    evidence = result.members[0]["input_evidence"]
    assert len(evidence["field_readings"]) == 2
    assert "tile.width" in evidence["unresolved_fields"]
    assert result.members[0]["_reading_conflict_fields"] == ["width"]


@pytest.mark.parametrize("bad", ["malformed", None, 4])
def test_malformed_reading_preserved_with_marker(bad):
    result = merge(inputs([bad], []))
    evidence = result.members[0]["input_evidence"]
    assert bad in evidence["field_readings"]
    assert "field_readings.malformed" in evidence["unresolved_fields"]


def test_malformed_array_preserved_and_losing_marker_survives():
    records = inputs("not-an-array", [])
    result = merge(records)
    evidence = result.members[0]["input_evidence"]
    assert "not-an-array" in evidence["field_readings"]
    assert "field_readings.malformed" in evidence["unresolved_fields"]


@pytest.mark.parametrize("left,right", [(None, None), (None, []), ([], None), ([], [])])
def test_nullable_or_empty_readings_are_missing_not_malformed(left, right):
    result = merge(inputs(left, right))
    evidence = result.members[0]["input_evidence"]
    assert evidence["field_readings"] == []
    assert "field_readings.malformed" not in evidence["unresolved_fields"]
    assert "field_readings.bbox" not in evidence["unresolved_fields"]


@pytest.mark.parametrize("left_missing", [True, False])
def test_nullable_side_does_not_discard_other_tiles_evidence(left_missing):
    left = None if left_missing else [reading()]
    right = [reading(bbox_2d=[.075, .25, .175, .35])] if left_missing else None
    result = merge(inputs(left, right))
    evidence = result.members[0]["input_evidence"]
    assert len(evidence["field_readings"]) == 1
    assert evidence["field_readings"][0]["numeric_value"] == .8
    assert "field_readings.malformed" not in evidence["unresolved_fields"]
