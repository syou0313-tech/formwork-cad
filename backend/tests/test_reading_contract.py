"""Synthetic common-schema and provenance regressions; no external AI."""
from copy import deepcopy
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.services.ai_vision_service import AIVisionService, _input_evidence_schema
from src.services.anthropic_service import normalize_schema, validate_response
from src.services.extraction_validation_service import ExtractionValidationService
from src.services.import_pipeline_service import _safe_diagnostic_value, _UNSAFE_DIAGNOSTIC_VALUE
from src.services.reading_contract import member_reading_schema, reading_observation


def snapshot(member, **changes):
    return reading_observation(member, **{
        "drawing_id": "synthetic-drawing", "page": 2, "content_sha256": "a" * 64,
        "source_format": "pdf", "extraction_mode": "single", **changes})


def test_schema_is_fresh_and_complete():
    first = member_reading_schema(_input_evidence_schema())
    second = member_reading_schema(_input_evidence_schema())
    first["properties"]["width"]["nullable"] = False
    assert second["properties"]["width"]["nullable"] is True
    assert second["properties"]["length_m"]["nullable"] is True
    assert second["properties"]["relative_x"]["nullable"] is True
    assert second["properties"]["properties"]["properties"]["on_ground"]["nullable"] is True


@pytest.mark.asyncio
async def test_actual_single_and_tile_calls_share_member_schema_without_guess_instruction():
    service = AIVisionService(api_key=None)
    service.gemini.analyze_with_prompt = AsyncMock(return_value={"success": True, "members": []})
    await service.extract_anchor_layout(b"synthetic", uuid4())
    single = service.gemini.analyze_with_prompt.await_args.kwargs
    await service.extract_anchor_tile(b"synthetic", {}, {}, uuid4())
    tiled = service.gemini.analyze_with_prompt.await_args.kwargs
    single_item = deepcopy(single["response_schema"]["properties"]["members"])
    tile_item = tiled["response_schema"]["properties"]["members"]
    # Tile merge needs a located crop; unknown tile bbox remains a safe rejection.
    assert tile_item["items"]["properties"]["bbox_2d"]["nullable"] is False
    single_item["items"]["properties"]["bbox_2d"]["nullable"] = False
    assert single_item == tile_item
    assert "距離で推定し" not in single["system_prompt"]
    assert "length_m" in tiled["system_prompt"]
    assert "on_ground" in tiled["system_prompt"]


@pytest.mark.parametrize("source_format,mode", [("pdf", "single"), ("pdf", "tiled"), ("jww", "single"), ("jww", "tiled")])
def test_unknown_stays_unknown_and_evidence_is_detached(source_format, mode):
    member = {"type": "FND", "name": "F2", "width": 0.8, "depth": 1.6,
              "height": None, "relative_x": None, "relative_y": 0.0,
              "length_m": 6.2, "properties": {"on_ground": False},
              "bbox_2d": [0.1, 0.2, 0.3, 0.4],
              "input_evidence": {"source_text": "800 x 1600", "unresolved_fields": ["height", "axis"]}}
    before = deepcopy(member)
    result = snapshot(member, source_format=source_format, extraction_mode=mode)
    assert member == before
    assert result["fields"]["relative_x"]["value"] is None
    assert result["fields"]["relative_x"]["status"] == "unknown"
    assert result["fields"]["relative_y"]["value"] == 0.0
    assert result["fields"]["length_m"]["value"] == 6.2
    assert result["fields"]["properties.on_ground"]["value"] is False
    assert result["fields"]["width"]["axis"] is None
    assert result["confirmation"] == "unconfirmed"
    member["width"] = 6.0
    member["input_evidence"]["source_text"] = "changed by schedule"
    assert result["fields"]["width"]["value"] == 0.8
    assert result["evidence"]["input_evidence"]["source_text"] == "800 x 1600"


@pytest.mark.parametrize("value", [None, False, True])
def test_boolean_null_and_false_are_distinct(value):
    member = {"type": "SLB", "name": "S1", "bbox_2d": None, "properties": {"on_ground": value}}
    assert validate_response(member, normalize_schema(member_reading_schema(_input_evidence_schema())))
    assert ExtractionValidationService.validate_numeric_input({"members": [member]}) is None
    assert snapshot(member)["fields"]["properties.on_ground"]["value"] is value
    assert _safe_diagnostic_value("properties.on_ground", value) is value


@pytest.mark.parametrize("value", [0, 1, "false", "true", [], {}])
def test_invalid_boolean_is_rejected_not_coerced(value):
    member = {"type": "SLB", "name": "S1", "bbox_2d": None, "properties": {"on_ground": value}}
    assert not validate_response(member, normalize_schema(member_reading_schema(_input_evidence_schema())))
    assert ExtractionValidationService.validate_numeric_input({"members": [member]}).verdict == "REJECT"
    assert _safe_diagnostic_value("properties.on_ground", value) is _UNSAFE_DIAGNOSTIC_VALUE


def test_conflicts_and_all_alternatives_preserved_not_human_confirmed():
    alternatives = [{"source_text": "6000"}, {"source_text": "6200"}]
    member = {"name": "FG1", "type": "FGB", "length_m": 6.0, "is_confirmed": True,
              "_reading_conflict_fields": ["length_m"],
              "_reading_conflicts": [{"field": "length_m", "choices": [6.0, 6.2]}],
              "_input_evidence_alternatives": alternatives}
    result = snapshot(member)
    assert result["fields"]["length_m"]["status"] == "conflicting"
    assert result["evidence"]["_input_evidence_alternatives"] == alternatives
    assert result["confirmation"] == "unconfirmed"


@pytest.mark.parametrize("value", [float("nan"), float("inf"), True, "1.2"])
def test_contract_does_not_coerce_invalid_numeric_values(value):
    assert snapshot({"width": value})["fields"]["width"]["value"] is None


def test_rotated_f2_types_do_not_prove_world_axis():
    x = snapshot({"type": "FND", "name": "F2", "width": .8, "depth": 1.6, "direction": "X"})
    y = snapshot({"type": "FND", "name": "F2", "width": 1.6, "depth": .8, "direction": "Y"})
    assert x["fields"]["width"]["value"] != y["fields"]["width"]["value"]
    assert x["fields"]["width"]["axis"] is None
    assert y["fields"]["width"]["axis"] is None


@pytest.mark.parametrize("lengths", [(2.0, 3.0), (None, 3.0)])
def test_gate_keeps_different_length_candidates_and_blocks_confirmation(lengths):
    base = {"type": "FGB", "name": "FG1", "width": .4, "depth": .6, "height": .6,
            "relative_x": 0., "relative_y": 0., "pos_z": 0., "direction": "X"}
    members = [{**base, "length_m": value} for value in lengths]
    result = ExtractionValidationService.validate(
        {"members": members, "building_dimensions": {"width": 10., "depth": 10.}}, [0.,10.], [0.,10.])
    assert len(result.members_data) == 2
    assert {m["length_m"] for m in result.members_data} == set(lengths)
    assert all("member.duplicate_conflict" in m["input_evidence"]["unresolved_fields"] for m in result.members_data)


@pytest.mark.parametrize("endpoints", [("X1", "X2"), ("X2", "X3")])
def test_gate_keeps_different_endpoint_candidates(endpoints):
    base = {"type": "FGB", "name": "FG1", "width": .4, "depth": .6, "height": .6,
            "relative_x": 0., "relative_y": 0., "pos_z": 0., "direction": "X"}
    members = [{**base, "from_grid": "X1", "to_grid": "X3"},
               {**base, "from_grid": endpoints[0], "to_grid": endpoints[1]}]
    result = ExtractionValidationService.validate(
        {"members": members, "building_dimensions": {"width": 10., "depth": 10.}}, [0.,5.,10.], [0.,10.])
    assert len(result.members_data) == 2


def test_tiled_coordinates_are_derived_not_raw_ai():
    result = snapshot({"relative_x": 0., "relative_y": 2.}, extraction_mode="tiled")
    assert result["fields"]["relative_x"]["origin"] == "derived"
    assert result["source"]["coordinate_derivation"] == "canonical_grid_and_anchor_rebase"
    assert result["source"]["bbox_origin"] == "tile_union"
    assert snapshot({"relative_x": 0.})["fields"]["relative_x"]["origin"] == "ai"
