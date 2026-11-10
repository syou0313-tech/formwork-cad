"""Pure source-binding tests. Synthetic drawings/catalogs, never provider calls."""
from copy import deepcopy

import pytest

from src.services.import_harness_contract import HarnessContractError, canonical_digest, input_fingerprint
from src.services.import_stage_adapter import build_stage_artifact, validate_grounded_payload
from src.services.import_stage_prompts import SCHEMA_VERSION, PROMPT_VERSIONS

SOURCE = "a" * 64


def evidence(identity, page, quote, region=None):
    return {"id": identity, "source_sha256": SOURCE, "page": page, "region": region, "text_quote": quote}


def fact(value=None, refs=None, *, state="observed", alternatives=None):
    return {"state": state, "value": value, "evidence_ids": refs or [], "alternatives": alternatives or []}


def fixtures():
    schedule_e = evidence("schedule-source", 1, "schedule beam B1 width 800 mm depth 1200 mm")
    plan_e = evidence("plan-source", 2, "plan B1 x 1000 mm y 2000 mm z 0 mm length 5000 mm reference X1-X2")
    prepare = {"schema_version": SCHEMA_VERSION, "stage": "prepare", "source_sha256": SOURCE,
        "evidence": [schedule_e, plan_e], "unresolved": [], "pages": [
            {"id": "page1", "page": 1, "role": "schedule", "evidence_ids": [schedule_e["id"]]},
            {"id": "page2", "page": 2, "role": "plan", "evidence_ids": [plan_e["id"]]}]}
    sr, pr = [schedule_e["id"]], [plan_e["id"]]
    section = {"width_mm": fact(800, sr), "depth_mm": fact(1200, sr),
               "thickness_mm": fact(None, sr, state="not_applicable"),
               "diameter_mm": fact(None, sr, state="not_applicable")}
    schedule = {"schema_version": SCHEMA_VERSION, "stage": "schedule", "source_sha256": SOURCE,
        "evidence": [schedule_e], "unresolved": [], "member_types": [
            {"id": "type1", "type": "beam", "mark": "B1", "cross_section": section, "evidence_ids": sr}]}
    plan = {"schema_version": SCHEMA_VERSION, "stage": "plan", "source_sha256": SOURCE,
        "evidence": [plan_e], "unresolved": [], "instances": [{"id": "instance1", "mark": fact("B1", pr),
            "position": {"x_mm": fact(1000, pr), "y_mm": fact(2000, pr), "z_mm": fact(0, pr)},
            "length_mm": fact(5000, pr), "length_reference": fact("X1-X2", pr), "evidence_ids": pr}]}
    match = {"schema_version": SCHEMA_VERSION, "stage": "match", "source_sha256": SOURCE,
        "evidence": [schedule_e, plan_e], "unresolved": [], "candidates": [{"id": "candidate1", "type": "beam",
            "name": "B1", "member_type_id": "type1", "instance_id": "instance1", "status": "matched",
            "evidence_ids": [*sr, *pr]}]}
    outputs = dict(prepare=prepare, schedule=schedule, plan=plan, match=match)
    materials = {}
    for stage, output in outputs.items():
        observations = []
        if stage == "prepare":
            for row in output["pages"]:
                observations.append({"entity_id": row["id"], "field": "role", "fact": fact(row["role"], row["evidence_ids"])})
        elif stage == "schedule":
            for row in output["member_types"]:
                observations.extend({"entity_id": row["id"], "field": field, "fact": fact(row[field], row["evidence_ids"])} for field in ("type", "mark"))
                observations.extend({"entity_id": row["id"], "field": "cross_section." + field, "fact": deepcopy(value)} for field, value in row["cross_section"].items())
        elif stage == "plan":
            for row in output["instances"]:
                observations.extend({"entity_id": row["id"], "field": field, "fact": deepcopy(row[field])} for field in ("mark", "length_mm", "length_reference"))
                observations.extend({"entity_id": row["id"], "field": "position." + field, "fact": deepcopy(value)} for field, value in row["position"].items())
        materials[stage] = {"source_sha256": SOURCE, "evidence": deepcopy(output["evidence"] if stage != "match" else []), "observations": observations, "unresolved": []}
    return outputs, materials


def dependencies_for(stage, outputs):
    names = {"prepare": [], "schedule": ["prepare"], "plan": ["prepare"], "match": ["schedule", "plan"],
             "faces": ["match"], "calculate": ["faces"], "verify": ["calculate"]}[stage]
    return {name + ":main": {"digest": canonical_digest(outputs[name]), "payload": deepcopy(outputs[name])} for name in names}


def claim_for(stage, material, deps):
    return {"input": {"material": deepcopy(material), "dependencies": deepcopy(deps)}, "page": 1, "page_count": 2,
        "input_fingerprint": input_fingerprint(stage=stage, unit_id="main", source_sha256=SOURCE,
            prompt_version=PROMPT_VERSIONS[stage], schema_version=SCHEMA_VERSION, material_input=material,
            dependency_digests={key: value["digest"] for key, value in deps.items()})}


def check(stage, outputs, materials):
    return validate_grounded_payload(stage, outputs[stage], material_input=materials[stage],
        dependency_outputs=dependencies_for(stage, outputs), source_sha256=SOURCE, page_count=2)


@pytest.mark.parametrize("stage", ["prepare", "schedule", "plan", "match"])
def test_complete_synthetic_field_catalog_is_grounded_but_never_approved(stage):
    outputs, materials = fixtures()
    normalized, issues = check(stage, outputs, materials)
    assert normalized == outputs[stage] and issues == []
    assert "is_confirmed" not in str(normalized) and "requires_review" not in str(normalized)


@pytest.mark.parametrize("change", ["quote", "region", "id", "page", "source"])
def test_model_cannot_invent_or_edit_cited_source(change):
    outputs, materials = fixtures()
    row = outputs["prepare"]["evidence"][0]
    if change == "quote": row["text_quote"] = "invented schedule"
    elif change == "region": row["region"] = [0, 0, 0.5, 0.5]
    elif change == "id": row["id"] = "invented"
    elif change == "page": row["page"] = 2
    else: row["source_sha256"] = "b" * 64
    with pytest.raises(HarnessContractError): check("prepare", outputs, materials)


@pytest.mark.parametrize("field,value", [("width_mm", 80), ("width_mm", 1200), ("depth_mm", 800)])
def test_numbers_cannot_change_field_or_match_substrings(field, value):
    outputs, materials = fixtures()
    outputs["schedule"]["member_types"][0]["cross_section"][field]["value"] = value
    with pytest.raises(HarnessContractError, match="source_fact_mismatch"):
        check("schedule", outputs, materials)


def test_exact_json_types_not_python_numeric_equality():
    outputs, materials = fixtures()
    outputs["schedule"]["member_types"][0]["cross_section"]["width_mm"]["value"] = 800.0
    with pytest.raises(HarnessContractError, match="source_fact_mismatch"):
        check("schedule", outputs, materials)


def test_absent_catalog_preserves_numbers_as_unverified_proposals():
    outputs, materials = fixtures()
    materials["schedule"]["observations"] = []
    output, issues = check("schedule", outputs, materials)
    assert output["member_types"][0]["cross_section"]["width_mm"]["value"] == 800
    assert "unverified_source_fact" in issues
    assert "unverified_source_applicability" in issues


@pytest.mark.parametrize("quote", ["schedule beam B1 8000 mm 1200 mm", "schedule beam B1 800 1200", None])
def test_field_catalog_still_needs_full_literal_unit_or_review(quote):
    outputs, materials = fixtures()
    for row in (outputs["schedule"]["evidence"][0], materials["schedule"]["evidence"][0], outputs["prepare"]["evidence"][0]):
        row["text_quote"] = quote
        row["region"] = [0, 0, 1, 1]
    _, issues = check("schedule", outputs, materials)
    assert "unverified_source_interpretation" in issues


@pytest.mark.parametrize("quote", ["schedule beam B1 800mm 1200mm", "schedule beam B1 0.8 m 1.2 m"])
def test_explicit_mm_or_m_conversion_supported_only_with_field_catalog(quote):
    outputs, materials = fixtures()
    for row in (outputs["schedule"]["evidence"][0], materials["schedule"]["evidence"][0], outputs["prepare"]["evidence"][0]):
        row["text_quote"] = quote
    assert check("schedule", outputs, materials)[1] == []


@pytest.mark.parametrize("state", ["unknown", "conflict"])
def test_original_unknown_or_conflict_cannot_be_promoted(state):
    outputs, materials = fixtures()
    observation = next(row for row in materials["schedule"]["observations"] if row["field"] == "cross_section.width_mm")
    observation["fact"] = fact(None, ["schedule-source"], state=state, alternatives=(
        [{"value": 800, "evidence_ids": ["schedule-source"]}, {"value": 900, "evidence_ids": ["schedule-source"]}] if state == "conflict" else []))
    with pytest.raises(HarnessContractError, match="source_fact_mismatch"):
        check("schedule", outputs, materials)
    outputs["schedule"]["member_types"][0]["cross_section"]["width_mm"] = deepcopy(observation["fact"])
    normalized, issues = check("schedule", outputs, materials)
    assert normalized["member_types"][0]["cross_section"]["width_mm"]["value"] is None
    assert "E_FACT_" + state.upper() in issues


def test_source_unresolved_and_omitted_observations_cannot_disappear():
    outputs, materials = fixtures()
    materials["schedule"]["unresolved"] = ["source_conflict"]
    outputs["schedule"]["member_types"] = []
    _, issues = check("schedule", outputs, materials)
    assert "source_conflict" in issues and "source_observations_omitted" in issues


def test_source_page_bounds_even_when_caller_and_model_agree():
    outputs, materials = fixtures()
    for output in (outputs["prepare"], materials["prepare"]):
        output["evidence"][0]["page"] = 999
    outputs["prepare"]["pages"][0]["page"] = 999
    with pytest.raises(HarnessContractError, match="invalid_source_evidence"):
        check("prepare", outputs, materials)


def test_duplicate_catalog_field_rejected_before_trusting_first_value():
    outputs, materials = fixtures()
    materials["schedule"]["observations"].append(deepcopy(materials["schedule"]["observations"][0]))
    with pytest.raises(HarnessContractError, match="duplicate_source_observation"):
        check("schedule", outputs, materials)


@pytest.mark.asyncio
async def test_handler_does_not_expose_mutable_trusted_claim_to_model():
    outputs, materials = fixtures()
    claim = claim_for("prepare", materials["prepare"], {})
    before = deepcopy(claim)
    async def callback(request):
        request.clear()
        result = deepcopy(outputs["prepare"])
        result["evidence"][0]["text_quote"] = "forged schedule"
        return result
    with pytest.raises(HarnessContractError, match="ungrounded_evidence"):
        await build_stage_artifact(stage="prepare", unit_id="main", claim=claim, model_callable=callback)
    assert claim == before


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["source", "prompt", "unit", "material"])
async def test_source_version_unit_input_mismatch_precedes_model_call(change):
    outputs, materials = fixtures()
    claim = claim_for("prepare", materials["prepare"], {})
    if change == "source": claim["input"]["material"]["source_sha256"] = "b" * 64
    elif change == "material": claim["input"]["material"]["unresolved"] = ["new"]
    elif change == "prompt": claim["input_fingerprint"] = "c" * 64
    called = []
    async def callback(_): called.append(True); return outputs["prepare"]
    with pytest.raises(HarnessContractError, match="claim_source_or_version_mismatch"):
        await build_stage_artifact(stage="prepare", unit_id="other" if change == "unit" else "main", claim=claim, model_callable=callback)
    assert called == []


@pytest.mark.asyncio
async def test_faces_is_explicitly_deferred_without_model_call():
    outputs, _ = fixtures()
    material = {"source_sha256": SOURCE, "evidence": [], "observations": []}
    claim = claim_for("faces", material, dependencies_for("faces", outputs))
    async def callback(_): raise AssertionError("model must not invent topology")
    artifact = await build_stage_artifact(stage="faces", unit_id="main", claim=claim, model_callable=callback)
    assert artifact["payload"]["status"] == "deferred"
    assert artifact["unresolved"] == ["E_STAGE_DEFERRED"]


@pytest.mark.parametrize("state", ["unknown", "conflict"])
def test_conservative_uncertainty_downgrade_is_preserved_for_review(state):
    outputs, materials = fixtures()
    unresolved = fact(None, ["schedule-source"], state=state, alternatives=(
        [{"value": 800, "evidence_ids": ["schedule-source"]}, {"value": 900, "evidence_ids": ["schedule-source"]}]
        if state == "conflict" else []))
    outputs["schedule"]["member_types"][0]["cross_section"]["width_mm"] = unresolved
    normalized, issues = check("schedule", outputs, materials)
    assert normalized["member_types"][0]["cross_section"]["width_mm"] == unresolved
    assert "source_fact_disagreement" in issues and "E_FACT_" + state.upper() in issues


@pytest.mark.parametrize("quote", ["schedule beam B1 800 mm^2 1200 mm", "schedule beam B1 800 mm/m 1200 mm", "schedule beam B1 800 mm / s 1200 mm"])
def test_compound_units_cannot_support_linear_dimensions(quote):
    outputs, materials = fixtures()
    for row in (outputs["schedule"]["evidence"][0], materials["schedule"]["evidence"][0], outputs["prepare"]["evidence"][0]):
        row["text_quote"] = quote
    assert "unverified_source_interpretation" in check("schedule", outputs, materials)[1]


@pytest.mark.parametrize("number", ["\u2212800 mm", "e-800 mm", "+-800 mm", "\u00b1800 mm", "800 mm * mm", "800 mm \u00d7 mm", "800 mm\u00b7mm"])
def test_ambiguous_signed_or_compound_tokens_are_not_linear_positive_values(number):
    outputs, materials = fixtures()
    for row in (outputs["schedule"]["evidence"][0], materials["schedule"]["evidence"][0], outputs["prepare"]["evidence"][0]):
        row["text_quote"] = "schedule beam B1 " + number + " 1200 mm"
    assert "unverified_source_interpretation" in check("schedule", outputs, materials)[1]
