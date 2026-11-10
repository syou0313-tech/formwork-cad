"""Frozen four-arm contracts and data-only synthetic later-stage replay.

No real transport, automatic source reading, persistence or harness progression.
The contract records caller assertions, not authentication of source or oracle.
Use the network-none runner; importing this module is not a security sandbox.
"""
from copy import deepcopy
import re
from decimal import Decimal, InvalidOperation

from src.services.import_harness_contract import canonical_digest, canonical_json
from src.services.offline_comparison import (
    METHODS, replay_stages, bridge_explicit_synthetic_catalog,
)
from src.services.geometry_quantity_bridge import propose_geometry_quantities
from src.services.independent_reading_review import compare_independent_reading

VERSION = "offline-comparison-adapters-v1"
COMMON = {"source_manifest", "oracle_sha256", "model", "budget", "trials",
          "review_protocol", "calculation_rules_sha256", "preprocessing_sha256",
          "extraction_semantics_sha256"}
CONFIG = COMMON | {"prompt_sha256", "schema_sha256", "pipeline", "independent_check"}


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _sha(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def freeze_contract(configurations):
    """Freeze asserted conditions; only prompt/schema may differ in bulk arms.

    No implicit defaults. Real legacy capture and correctness of these declared
    hashes must be established separately before a real comparison is possible.
    """
    canonical_json(configurations)
    _require(type(configurations) is dict and set(configurations) == set(METHODS),
             "exact_four_configurations_required")
    baseline = configurations["current_bulk"]
    for method, config in configurations.items():
        _require(type(config) is dict and set(config) == CONFIG, "exact_configuration_required")
        _require(all(_sha(config[key]) for key in CONFIG if key.endswith("sha256")), "invalid_configuration_digest")
        manifest = config["source_manifest"]
        _require(type(manifest) is list and bool(manifest), "source_manifest_required")
        for source in manifest:
            _require(type(source) is dict and set(source) == {
                "document_id", "source_sha256", "page_count", "revision_id", "scope_id"}
                and _sha(source["source_sha256"]) and type(source["page_count"]) is int
                and source["page_count"] > 0 and all(type(source[k]) is str and bool(source[k].strip())
                for k in ("document_id", "revision_id", "scope_id")), "invalid_source_manifest")
        _require(len({s["document_id"] for s in manifest}) == len(manifest), "duplicate_source_document")
        model = config["model"]
        _require(type(model) is dict and set(model) == {"provider", "model_snapshot", "parameters"}
                 and all(type(model[k]) is str and bool(model[k].strip()) for k in ("provider", "model_snapshot"))
                 and type(model["parameters"]) is dict, "invalid_model_configuration")
        budget = config["budget"]
        _require(type(budget) is dict and set(budget) == {
            "currency", "total_limit", "per_attempt_limit", "max_attempts", "rate_sha256"}
            and budget["currency"] == "USD" and _sha(budget["rate_sha256"])
            and type(budget["max_attempts"]) is int and budget["max_attempts"] > 0,
            "invalid_budget_configuration")
        try:
            _require(all(type(budget[k]) is str and len(budget[k]) < 64
                         for k in ("total_limit", "per_attempt_limit")), "invalid_budget_limits")
            total, attempt = Decimal(budget["total_limit"]), Decimal(budget["per_attempt_limit"])
            _require(total.is_finite() and attempt.is_finite() and 0 < attempt <= total,
                     "invalid_budget_limits")
        except InvalidOperation as exc:
            raise ValueError("invalid_budget_limits") from exc
        trials = config["trials"]
        _require(type(trials) is dict and set(trials) == {"repetitions", "order"}
                 and type(trials["repetitions"]) is int and trials["repetitions"] > 0
                 and type(trials["order"]) is list and len(trials["order"]) == 4
                 and all(type(x) is str for x in trials["order"]) and set(trials["order"]) == set(METHODS),
                 "invalid_trial_configuration")
        protocol = config["review_protocol"]
        _require(type(protocol) is dict and set(protocol) == {"protocol_sha256", "blinded_order"}
                 and _sha(protocol["protocol_sha256"]) and protocol["blinded_order"] is True,
                 "invalid_review_protocol")
        _require(config["pipeline"] == ("bulk" if method in METHODS[:2] else "staged"), "pipeline_delta_forbidden")
        _require(type(config["independent_check"]) is bool and
                 config["independent_check"] == (method == METHODS[3]), "independent_check_delta_forbidden")
        _require(all(canonical_digest(config[key]) == canonical_digest(baseline[key]) for key in COMMON),
                 "comparison_condition_mismatch")
    _require(all(configurations["staged"][key] == configurations["staged_crosscheck_independent"][key]
                 for key in ("prompt_sha256", "schema_sha256")), "crosscheck_extraction_delta_forbidden")
    improved = configurations["prompt_schema_only"]
    _require(any(improved[k] != baseline[k] for k in ("prompt_sha256", "schema_sha256")),
             "format_delta_required")
    payload = {"schema_version": VERSION, "configurations": deepcopy(configurations),
               "binding_kind": "caller_assertions_not_authenticated_capture"}
    return {**payload, "contract_digest": canonical_digest(payload)}


def validate_run_binding(contract, method, configuration):
    canonical_json({"contract": contract, "configuration": configuration})
    _require(type(contract) is dict and set(contract) == {
        "schema_version", "configurations", "binding_kind", "contract_digest"}, "invalid_contract")
    expected = freeze_contract(contract["configurations"])
    _require(contract == expected, "contract_changed")
    _require(type(method) is str and method in METHODS, "unknown_method")
    _require(configuration == contract["configurations"][method], "run_configuration_changed")
    return contract["contract_digest"]


def replay_later_stages(packet):
    """Explicit supplied geometry -> proposal -> separate observation comparison.

    Faces are not newly extracted: their construction/shape assertions come only
    from supplied validated geometry. Missing/contact geometry stays unresolved.
    An absent, stale, conflicting or incomplete independent packet withholds the
    final quantity view. Earlier calculation proposals remain audit artifacts.
    """
    canonical_json(packet)
    _require(type(packet) is dict and set(packet) == {
        "kind", "correspondence_request", "validated_geometry", "independent_review"},
        "exact_later_stage_inputs_required")
    _require(packet["kind"] == "synthetic_fixture", "synthetic_input_required")
    request, geometry, review = deepcopy((packet["correspondence_request"],
                                         packet["validated_geometry"], packet["independent_review"]))
    if review is not None:
        _require(type(review) is dict and type(review.get("origin")) is dict and
                 review["origin"].get("kind") == "synthetic_fixture", "synthetic_review_required")
    quantity = propose_geometry_quantities(request, validated_geometry=geometry)
    verified = compare_independent_reading(request, review, validated_geometry=geometry)
    result = {
        "schema_version": VERSION, "mode": "synthetic_later_stage_replay",
        "faces": {"status": "supplied_geometry_only" if quantity["status"] == "ready_for_review" else "unresolved",
                  "automatic_face_extraction": False, "validated_geometry": geometry,
                  "member_holds": [{"instance_observation_id": row["instance_observation_id"],
                                    "unresolved_reasons": row["unresolved_reasons"]} for row in quantity["members"]]},
        "calculate": quantity, "verify": verified,
        "final_quantity_preview": verified["quantity_preview"],
        "provider_calls": 0, "real_method_status": "not_run", "real_metrics": None,
        "source_freshness": "unverified_synthetic_snapshot_only", "db_harness_executed": False,
        "harness_stage_progress": False, "adoption_permitted": False,
        "confirmation": "unconfirmed", "independent_rereading_verified": False,
        "input_digest": canonical_digest(packet),
    }
    canonical_json(result, kind="output")
    return result


async def replay_staged_later(outputs, materials, catalog, *, validated_geometry=None, independent_review=None):
    """All bindings validated in one invocation; no externally trusted stage result."""
    stages = await replay_stages(outputs, materials)
    binding = bridge_explicit_synthetic_catalog(stages, catalog)
    later = replay_later_stages({"kind": "synthetic_fixture",
        "correspondence_request": binding["correspondence_request"],
        "validated_geometry": validated_geometry, "independent_review": independent_review})
    result = {"mode": "synthetic_connected_replay", "stages": stages,
              "correspondence_binding": binding, "later_stages": later,
              "real_method_status": "not_run", "real_metrics": None,
              "adoption_permitted": False, "db_harness_executed": False}
    canonical_json(result, kind="output")
    return result


async def replay_budgeted_fixed_response(*, service, budget_context, contract, method,
                                        configuration, attempt_id, request_id,
                                        upper_bound, response):
    """Claim a persistent attempt before reading back a fixed synthetic response.

    No transport injection or model invocation. Fixed usage is a test assertion,
    never measured usage or real cost. A lost claim never replays the response.
    """
    from src.services.persistent_ai_budget import PersistentBudgetService
    from src.services.ai_usage_budget import Usage
    _require(type(service) is PersistentBudgetService, "persistent_budget_service_required")
    canonical_json({"contract": contract, "configuration": configuration, "response": response})
    contract, configuration, frozen_response, budget_context = deepcopy((
        contract, configuration, response, budget_context))
    digest = validate_run_binding(contract, method, configuration)
    binding = budget_context["binding"]
    _require(configuration["model"]["provider"] == binding["provider"] and
             configuration["model"]["model_snapshot"] == binding["rate"]["model"], "ledger_model_mismatch")
    _require(configuration["budget"]["rate_sha256"] == canonical_digest(binding["rate"]),
             "ledger_rate_mismatch")
    _require({s["source_sha256"] for s in configuration["source_manifest"]} == {binding["source_sha256"]},
             "ledger_source_mismatch")
    snapshot = await service.snapshot(**budget_context)
    _require(all(Decimal(configuration["budget"][key]) == snapshot[key]
                 for key in ("total_limit", "per_attempt_limit")) and
             configuration["budget"]["max_attempts"] == snapshot["max_attempts"], "ledger_limits_mismatch")
    payload_digest = canonical_digest({"contract_digest": digest, "method": method,
                                      "configuration": configuration, "response": frozen_response,
                                      "usage_origin": "fixed_synthetic_counts_not_token_measurement"})
    await service.reserve(**budget_context, attempt_id=attempt_id, request_id=request_id,
                          payload_sha256=payload_digest, upper_bound=upper_bound)
    claimed = await service.claim(**budget_context, attempt_id=attempt_id)
    if not claimed:
        return {"status": "not_replayed", "response": None, "mock_calls": 0,
                "provider_calls": 0, "real_method_status": "not_run"}
    # Only this branch represents the fixed mock call. No external callable.
    await service.settle(**budget_context, attempt_id=attempt_id, usage=Usage(100, 20))
    return {"status": "synthetic_response_replayed", "response": frozen_response,
            "response_authority": "unvalidated_fixture_not_extracted_truth",
            "mock_calls": 1, "provider_calls": 0, "contract_digest": digest,
            "payload_digest": payload_digest, "real_method_status": "not_run",
            "usage_origin": "fixed_synthetic_counts_not_token_measurement",
            "actual_billed_usd": None, "adoption_permitted": False}
