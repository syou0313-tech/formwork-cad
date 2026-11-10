"""Closed, non-network HTTP-shaped rehearsal for the four comparison arms.

Only fixed synthetic enums cross this boundary. No URL, SDK, credential,
transport or user callable is accepted. Use only an isolated internal-network
database runner; importing this module is not a process security boundary.
"""
from copy import deepcopy
from decimal import Decimal

from src.services.import_harness_contract import canonical_digest, canonical_json
from src.services.offline_comparison_adapters import validate_run_binding
from src.services.ai_usage_budget import Usage

OUTCOMES = frozenset({"success", "429", "529", "timeout", "commit_unknown"})


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def fixed_http_record(*, outcome, payload_digest, attempt_id):
    """Data-only recorder; no dispatch capability and no configurable response."""
    _require(type(outcome) is str and outcome in OUTCOMES - {"commit_unknown"},
             "fixed_http_outcome_required")
    canonical_json({"payload_digest": payload_digest, "attempt_id": attempt_id})
    response = {"fixture": "fixed-synthetic-http-v1", "candidates": [],
                "extraction_status": "not_run"} if outcome == "success" else None
    return {"event": "fixed_local_http_record", "attempt_id": attempt_id,
            "payload_digest": payload_digest,
            "status_code": {"success": 200, "429": 429, "529": 529, "timeout": None}[outcome],
            "response": response, "outcome": outcome}


async def replay_preflight_http(*, service, budget_context, contract, method,
                                configuration, attempt_id, request_id,
                                upper_bound, outcome):
    """Reserve and commit claim before the fixed recorder, never real HTTP.

    An unknown commit simulation consumes a committed claim but deliberately
    makes no recorder call. Every retry requires an explicit new attempt and
    reservation. Errors/timeouts have unknown usage, not a zero-cost settlement.
    """
    from src.services.preflight_dispatch import PreflightDispatchBudgetService
    _require(type(service) is PreflightDispatchBudgetService, "preflight_service_required")
    canonical_json({"contract": contract, "configuration": configuration, "outcome": outcome})
    contract, configuration, budget_context = deepcopy((contract, configuration, budget_context))
    _require(type(outcome) is str and outcome in OUTCOMES, "fixed_http_outcome_required")
    digest = validate_run_binding(contract, method, configuration)
    _require(service.dispatch_contract_digest == digest, "dispatch_contract_mismatch")
    binding = budget_context["binding"]
    _require(configuration["model"]["provider"] == binding["provider"] and
             configuration["model"]["model_snapshot"] == binding["rate"]["model"],
             "ledger_model_mismatch")
    _require(configuration["budget"]["rate_sha256"] == canonical_digest(binding["rate"]),
             "ledger_rate_mismatch")
    _require(configuration["source_manifest"] == service.source_manifest and
             binding["source_sha256"] in {s["source_sha256"] for s in configuration["source_manifest"]},
             "ledger_source_mismatch")
    snapshot = await service.snapshot(**budget_context)
    _require(all(Decimal(configuration["budget"][k]) == snapshot[k]
                 for k in ("total_limit", "per_attempt_limit")) and
             configuration["budget"]["max_attempts"] == snapshot["max_attempts"],
             "ledger_limits_mismatch")
    payload_digest = canonical_digest({"contract_digest": digest, "method": method,
        "configuration": configuration, "outcome": outcome,
        "response_origin": "fixed_synthetic_http_not_model_extraction"})
    trace = [{"event": "contract_bound", "contract_digest": digest}]
    await service.reserve(contract_digest=digest, **budget_context, attempt_id=attempt_id, request_id=request_id,
                          payload_sha256=payload_digest, upper_bound=upper_bound)
    trace.append({"event": "reservation_committed"})
    claimed = await service.claim(contract_digest=digest, **budget_context, attempt_id=attempt_id)
    result = {"mode": "synthetic_preflight_http", "status": "not_dispatched",
              "provider_calls": 0, "mock_calls": 0, "response": None,
              "contract_digest": digest, "payload_digest": payload_digest,
              "real_method_status": "not_run", "real_metrics": None,
              "actual_billed_usd": None, "adoption_permitted": False,
              "harness_stage_progress": False, "trace": trace}
    if not claimed:
        trace.append({"event": "claim_not_won"})
        return result
    trace.append({"event": "claim_committed"})
    if outcome == "commit_unknown":
        await service.mark_unknown(**budget_context, attempt_id=attempt_id)
        trace.append({"event": "simulated_commit_ack_unknown_no_dispatch"})
        result["status"] = "unknown_no_dispatch"
        return result
    record = fixed_http_record(outcome=outcome, payload_digest=payload_digest, attempt_id=attempt_id)
    trace.append(record)
    result.update(mock_calls=1, status="synthetic_" + outcome, response=record["response"])
    if outcome == "success":
        await service.settle(**budget_context, attempt_id=attempt_id, usage=Usage(100, 20))
        trace.append({"event": "fixed_synthetic_usage_settled"})
    else:
        await service.mark_unknown(**budget_context, attempt_id=attempt_id)
        trace.append({"event": "unknown_usage_hold_no_automatic_retry"})
    result["usage_origin"] = "fixed_synthetic_counts_not_token_measurement"
    return result
