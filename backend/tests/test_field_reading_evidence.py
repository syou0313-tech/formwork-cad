"""Value-level reading evidence stays explicit, bounded and unapproved."""
from copy import deepcopy
import pytest
from src.services.field_reading_evidence import normalize_field_readings, member_field_readings, bind_field_sources
from src.services.extraction_validation_service import ExtractionValidationService
from src.services.reading_contract import reading_observation


def candidate(**changes):
    return {"field": "width", "numeric_value": 800, "boolean_value": None,
            "unit": "mm", "axis": "X", "basis": "design", "source_text": "800",
            "bbox_2d": [.1,.2,.3,.4], "source_scope": "current_view", "reference_text": None, **changes}


def member(*readings, **changes):
    return {"type": "FND", "name": "F2", "width": .8,
            "input_evidence": {"field_readings": list(readings)}, **changes}


def snapshot(m):
    return reading_observation(m, drawing_id="runtime-id", page=3, content_sha256="a"*64,
                               source_format="pdf", extraction_mode="single")


def test_numeric_unit_conversion_preserves_original_and_axis_candidate():
    raw = candidate(); saved = deepcopy(raw)
    readings, issues = normalize_field_readings([raw])
    assert not issues and raw == saved
    assert readings[0]["numeric_value"] == 800 and readings[0]["unit"] == "mm"
    assert readings[0]["canonical_value"] == .8 and readings[0]["canonical_unit"] == "m"
    result = snapshot(member(raw))
    field = result["fields"]["width"]
    assert field["axis"] == "X" and field["status"] == "candidate"
    assert field["candidates"][0]["source"]["page"] == 3
    assert result["confirmation"] == "unconfirmed"


@pytest.mark.parametrize("bad", ["800", True, float("nan"), float("inf"), -800, 10**1000])
def test_invalid_numeric_never_becomes_known(bad):
    values, issues = normalize_field_readings([candidate(numeric_value=bad)])
    assert values[0]["canonical_value"] is None
    assert issues


@pytest.mark.parametrize("bad", [0, 1, "false", [], {}])
def test_boolean_not_coerced(bad):
    values, issues = normalize_field_readings([candidate(field="properties.on_ground", numeric_value=None,
        boolean_value=bad, unit="boolean", axis="unknown")])
    assert values[0]["canonical_value"] is None and issues


@pytest.mark.parametrize("value", [False, True, None])
def test_boolean_distinguishes_unknown_and_false(value):
    values, issues = normalize_field_readings([candidate(field="properties.on_ground", numeric_value=None,
        boolean_value=value, unit="boolean", axis="unknown")])
    assert values[0]["canonical_value"] is value
    assert bool(issues) == (value is None)


@pytest.mark.parametrize("scope", ["referenced_view", "unknown", "forged_scope"])
def test_reference_never_acquires_current_drawing_identity(scope):
    reading = candidate(source_scope=scope, reference_text="S-12 section A")
    reading.update(drawing_id="forged", page=99, content_sha256="b"*64)
    value = snapshot(member(reading))["fields"]["width"]
    assert value["status"] == "unresolved"
    source = value["candidates"][0]["source"]
    assert source["drawing_id"] is None and source["page"] is None and source["content_sha256"] is None
    assert source["bbox_2d"] is None and source["reference_text"] == "S-12 section A"


def test_same_basis_conflict_and_different_basis_ambiguity_block_adoption():
    m = member(candidate(), candidate(numeric_value=1600))
    result = snapshot(m)
    assert result["fields"]["width"]["value"] == .8
    assert result["fields"]["width"]["status"] == "conflicting"
    issues = ExtractionValidationService.normalize_input_evidence(m)["unresolved_fields"]
    assert "field_readings.width.conflict" in issues
    m = member(candidate(), candidate(numeric_value=900, basis="shop"))
    assert "field_readings.width.ambiguous" in member_field_readings(m)[1]
    assert snapshot(m)["fields"]["width"]["status"] == "ambiguous"


def test_axis_disagreement_does_not_choose_world_axis():
    result = snapshot(member(candidate(), candidate(axis="local_width")))
    assert result["fields"]["width"]["axis"] is None
    assert result["fields"]["width"]["status"] == "conflicting"


def test_known_candidate_does_not_fill_unknown_declared_value():
    result = snapshot(member(candidate(), width=None))
    assert result["fields"]["width"]["value"] is None
    assert result["fields"]["width"]["status"] == "unknown"
    assert result["fields"]["width"]["candidates"][0]["canonical_value"] == .8


def test_declared_value_mismatch_is_pending():
    m = member(candidate(), width=1.6)
    assert "field_readings.width.declared_value_mismatch" in member_field_readings(m)[1]
    assert snapshot(m)["fields"]["width"]["status"] == "unresolved"


@pytest.mark.parametrize("bad", [[], [0,0,0,1], [False,0,1,1], [-.1,0,1,1], [0,0,1.1,1], "box"])
def test_bad_bbox_not_used_as_source_location(bad):
    values, issues = normalize_field_readings([candidate(bbox_2d=bad)])
    assert values[0]["bbox_2d"] is None and "field_readings.width.bbox" in issues


def test_invalid_tile_bbox_not_reinterpreted_as_page():
    values, issues = normalize_field_readings([candidate(bbox_coordinate_space="invalid_tile")])
    assert values[0]["bbox_2d"] is None and issues


@pytest.mark.parametrize("raw", ["not-list", [None], [{"field": []}], [{"field": "not-a-field"}]])
def test_malformed_input_has_visible_issue(raw):
    values, issues = normalize_field_readings(raw)
    assert not values and "field_readings.malformed" in issues


def test_truncation_is_visible_and_original_evidence_stays_available():
    m = member(*[candidate() for _ in range(129)])
    normalized = ExtractionValidationService.normalize_input_evidence(m)
    assert len(normalized["field_readings"]) == 128
    assert "field_readings.truncated" in normalized["unresolved_fields"]
    assert len(normalized["raw_input_evidence"]["field_readings"]) == 129


def test_repeated_normalization_preserves_reading_semantics():
    m = member(candidate())
    first = ExtractionValidationService.normalize_input_evidence(m)
    second = ExtractionValidationService.normalize_input_evidence({**m, "input_evidence": first})
    assert first["field_readings"] == second["field_readings"]
    assert first["unresolved_fields"] == second["unresolved_fields"]


def test_legacy_missing_value_evidence_not_fabricated():
    values, issues = normalize_field_readings(None)
    assert values == [] and issues == []
    result = snapshot({"type": "FND", "name": "F2", "width": .8})
    assert result["fields"]["width"]["candidates"] == []
    assert result["fields"]["width"]["axis"] is None
