"""Data-only synthetic replay. No provider, credentials, IO or adapter injection.

Run ONLY inside the network-none wrapper. This is not a security sandbox when
imported by an arbitrary Python process. Four real methods remain not_run.
"""
from copy import deepcopy
from dataclasses import asdict
from decimal import Decimal
from src.services.ai_usage_budget import OfflineBudgetLedger, RateManifest, Usage
from src.services.import_harness_contract import (
    canonical_json, canonical_digest, input_fingerprint, DEPENDENCIES,
)
from src.services.import_stage_prompts import PROMPT_VERSIONS, SCHEMA_VERSION
from src.services.import_stage_adapter import build_stage_artifact
from src.services.independent_reading_review import compare_independent_reading

METHODS = ("current_bulk", "prompt_schema_only", "staged", "staged_crosscheck_independent")

def comparison_manifest():
    blockers = {
        "current_bulk": ["frozen_legacy_adapter_and_configuration_not_connected"],
        "prompt_schema_only": ["bulk_with_format_only_delta_not_connected"],
        "staged": ["real_handler_and_independent_field_catalog_not_connected", "faces_and_later_stage_progress_not_connected"],
        "staged_crosscheck_independent": ["real_handler_and_independent_field_catalog_not_connected", "authenticated_original_rereading_not_connected"],
    }
    return {"schema_version": "offline-comparison-v1", "real_methods": {
        key: {"status": "not_run", "execution_support": "unsupported", "blockers": blockers[key],
              "metrics": None} for key in METHODS},
        "controlled_conditions": {
            "source": "same_immutable_source_sha_pages_revision_scope",
            "oracle": "separately_human_adjudicated_member_ids_dimensions_orientation_quantities_and_holds",
            "model": "same_explicit_provider_model_snapshot_and_parameters",
            "budget": "same_preapproved_caps_report_actual_usage_and_stops",
            "trials": "paired_prespecified_repetitions_no_best_run_selection",
            "timing": "same_review_protocol_blinded_order_report_abstentions",
            "format_only": "bulk_input_and_semantics_unchanged_only_prompt_schema_delta",
            "crosscheck": "staged_output_plus_separate_original_source_observations_never_candidate_replay"},
        "synthetic_execution": "separate_component_replays_not_four_way_results",
        "selection_or_rollout_permitted": False}

async def replay_stages(outputs, materials):
    # Reject callables, custom objects, non-finite values before copying/invoking.
    canonical_json({"outputs": outputs, "materials": materials})
    if set(outputs) != {"prepare", "schedule", "plan", "match"} or set(materials) != set(outputs):
        raise ValueError("exact_four_synthetic_stage_inputs_required")
    outputs, materials = deepcopy((outputs, materials))
    completed, records, calls = {}, [], []
    ledger = OfflineBudgetLedger(Decimal("5"), Decimal("1"), 1)
    rate = RateManifest("synthetic-rate-v1", "synthetic-no-provider", Decimal("1"), Decimal("2"))
    for stage in ("prepare", "schedule", "plan", "match", "faces"):
        deps = {name + ":main": {"digest": canonical_digest(completed[name]), "payload": completed[name]}
                for name in DEPENDENCIES[stage]}
        material = materials.get(stage, {"source_sha256": materials["prepare"]["source_sha256"],
                                        "evidence": [], "observations": []})
        claim = {"input": {"material": material, "dependencies": deps}, "page_count": 2,
                 "input_fingerprint": input_fingerprint(stage=stage, unit_id="main",
                     source_sha256=material["source_sha256"], prompt_version=PROMPT_VERSIONS[stage],
                     schema_version=SCHEMA_VERSION, material_input=material,
                     dependency_digests={k:v["digest"] for k,v in deps.items()})}
        def mock_handler(request):
            # Reservation precedes the fixed mock response, never real transport.
            ledger.reserve(stage, stage, Decimal("1"))
            calls.append(stage)
            response = deepcopy(outputs[stage])
            ledger.settle(stage, Usage(100, 20), rate)
            return response
        artifact = await build_stage_artifact(stage=stage, unit_id="main", claim=claim,
                                              model_callable=mock_handler)
        records.append({"stage": stage, "claim": claim, "artifact": artifact})
        completed[stage] = artifact["payload"]
        if artifact["unresolved"]:
            break
    return {"mode": "synthetic_stage_adapter_replay", "mock_calls": calls,
            "provider_calls": 0, "records": records, "db_harness_executed": False,
            "synthetic_budget": {"rate_manifest": _json_value(asdict(rate)),
                "ledger": _json_value(ledger.snapshot()), "usage_origin": "fixed_synthetic_counts_not_token_measurement"},
            "automatic_correspondence_bridge": "unsupported", "adoption_permitted": False}

def replay_review(request, packet):
    canonical_json({"request": request, "packet": packet})
    if type(packet) is not dict or packet.get("origin", {}).get("kind") != "synthetic_fixture":
        raise ValueError("synthetic_packet_required")
    return compare_independent_reading(deepcopy(request), deepcopy(packet))


def _json_value(value):
    if isinstance(value, Decimal):
        return str(value)
    if hasattr(value, "__dataclass_fields__"):
        return _json_value(asdict(value))
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    return value


def replay_unknown_budget():
    """No response usage means reservation held, not zero price or free retry."""
    ledger = OfflineBudgetLedger(Decimal("1"), Decimal("1"), 1)
    ledger.reserve("interrupted", "synthetic-request", Decimal("1"))
    ledger.mark_unknown("interrupted")
    blocked = False
    try:
        ledger.reserve("retry", "synthetic-request", Decimal("1"))
    except ValueError:
        blocked = True
    return {"mode": "synthetic_unknown_usage", "retry_blocked": blocked,
            "ledger": _json_value(ledger.snapshot())}


def bridge_explicit_synthetic_catalog(stage_result, catalog):
    """Bind explicit supplemental observations, never infer absent semantics.

    Limited to observed/not-applicable facts and exact one-to-one synthetic IDs.
    Retains entire stage evidence and catalog separately; does not certify either.
    """
    from src.services.drawing_correspondence import resolve_drawing_correspondence
    canonical_json({"stage_result": stage_result, "catalog": catalog}, kind="output")
    def require(condition, code):
        if not condition:
            raise ValueError(code)
    require(type(catalog) is dict and set(catalog) == {
        "kind", "stage_digests", "request", "member_types", "instances"}, "explicit_catalog_required")
    require(catalog["kind"] == "synthetic_fixture", "synthetic_catalog_required")
    records = stage_result["records"]
    require([x["stage"] for x in records] == ["prepare", "schedule", "plan", "match", "faces"],
            "complete_stage_replay_required")
    artifacts = {x["stage"]: x["artifact"] for x in records[:4]}
    require(all(not x["unresolved"] for x in artifacts.values()), "unresolved_stage")
    require(catalog["stage_digests"] == {k: canonical_digest(v) for k,v in artifacts.items()},
            "stage_artifact_binding_stale")
    request = deepcopy(catalog["request"])
    resolve_drawing_correspondence(**request)  # strict complete catalog schema
    payloads = {k:v["payload"] for k,v in artifacts.items()}
    bound = {}
    for role, stage in (("member_types", "schedule"), ("instances", "plan")):
        source_rows, target_rows, mappings = payloads[stage][role], request[role], catalog[role]
        require(type(mappings) is list and len(mappings) == len(source_rows) == len(target_rows) > 0,
                "complete_one_to_one_mapping_required")
        require(all(type(m) is dict and set(m) == {"stage_id", "observation_id", "entity_id"} for m in mappings),
                "explicit_identity_mapping_required")
        require(len({m["stage_id"] for m in mappings}) == len(mappings)
                and len({m["observation_id"] for m in mappings}) == len(mappings)
                and len({m["entity_id"] for m in mappings}) == len(mappings), "duplicate_mapping")
        require({m["stage_id"] for m in mappings} == {x["id"] for x in source_rows}
                and {m["observation_id"] for m in mappings} == {x["id"] for x in target_rows}, "mapping_inventory_mismatch")
        evidence = {x["id"]:x for x in payloads[stage]["evidence"]}
        for mapping in mappings:
            source = next(x for x in source_rows if x["id"] == mapping["stage_id"])
            target = next(x for x in target_rows if x["id"] == mapping["observation_id"])
            require(target["entity_id"] == mapping["entity_id"], "physical_identity_mismatch")
            require(target["source"]["source_sha256"] == payloads[stage]["source_sha256"], "source_sha_mismatch")
            require(source["evidence_ids"] and all(
                evidence[e]["page"] == target["source"]["page"] for e in source["evidence_ids"]), "source_page_mismatch")
            def equal_fact(a, b):
                require(a["state"] in ("observed", "not_applicable") and b["state"] == a["state"]
                        and canonical_digest(a["value"]) == canonical_digest(b["value"])
                        and not a["alternatives"] and not b["alternatives"], "stage_catalog_fact_mismatch")
            if role == "member_types":
                require(source["type"] == target["member_kind"] and target["mark"]["state"] == "observed"
                        and source["mark"] == target["mark"]["value"], "stage_catalog_type_mismatch")
                for field, fact in source["cross_section"].items():
                    equal_fact(fact, target["cross_section"][field])
            else:
                equal_fact(source["mark"], target["mark"])
            bound[(role, source["id"])] = target
    candidates = payloads["match"]["candidates"]
    require(len(candidates) == len(request["instances"]), "match_inventory_mismatch")
    require(len({x["instance_id"] for x in candidates}) == len(candidates), "duplicate_match")
    for row in candidates:
        require(row["status"] == "matched", "unresolved_match")
        typ = bound.get(("member_types", row["member_type_id"]))
        instance = bound.get(("instances", row["instance_id"]))
        require(typ is not None and instance is not None
                and instance["candidate_type_observation_ids"] == [typ["id"]], "type_link_mismatch")
    return {"mode": "explicit_synthetic_catalog_binding", "correspondence_request": request,
            "stage_artifacts": deepcopy(artifacts), "catalog": deepcopy(catalog),
            "correspondence": resolve_drawing_correspondence(**request),
            "automatic_source_reading": False, "adoption_permitted": False}
