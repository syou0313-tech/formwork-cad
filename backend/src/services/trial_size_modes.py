"""Pure, offline small/medium/large scope proposals over the fixed four-ROI plan.

This is NOT a dispatch contract, approval, cost bound, or drawing-size classifier.
No file/DB/provider access or fixture execution is performed. Existing contract,
budget and disabled-adapter gates remain untouched. UI selection is not connected.
"""
from dataclasses import dataclass
import hashlib
import json

from src.services.local_trial_contract import (
    LocalTrialContract,
    STAGES,
    live_dispatch_blockers,
    validate_local_trial_contract,
)

MODES = ("small", "medium", "large")
MEDIUM_ROI_IDS = ("large_foundation-0", "large_slab-0")
_ROI_COUNTS = {"small": 1, "medium": 2, "large": 4}


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("utf-8")


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _selected(body, mode, selected_roi_id):
    _require(type(mode) is str and mode in MODES, "known_trial_size_required")
    all_ids = tuple(roi["id"] for roi in body["rois"])
    if mode == "small":
        _require(type(selected_roi_id) is str and selected_roi_id in all_ids,
                 "explicit_known_roi_required_for_small")
        return (selected_roi_id,), "explicit_single_roi"
    _require(selected_roi_id is None, "single_roi_selection_only_for_small")
    if mode == "medium":
        return MEDIUM_ROI_IDS, "one_roi_per_source_same_bbox_proposal"
    return all_ids, "all_four_prepared_rois_not_full_pages"


def _body(contract, mode, selected_roi_id):
    base = validate_local_trial_contract(contract)
    roi_ids, basis = _selected(base, mode, selected_roi_id)
    rois = [roi for roi in base["rois"] if roi["id"] in roi_ids]
    source_ids = {roi["source_id"] for roi in rois}
    calls = [call for call in base["calls"] if call["roi_id"] in roi_ids]
    _require(len(rois) == _ROI_COUNTS[mode] and len(calls) == len(rois) * 3,
             "fixed_three_stage_scope_required")
    for roi in rois:
        _require(tuple(c["stage"] for c in calls if c["roi_id"] == roi["id"]) == STAGES,
                 "all_safety_stages_required")
    return {
        "schema_version": "trial-size-plan-v1",
        "profile": "offline_scope_proposal_only",
        "base_contract_digest": contract.digest,
        "base_profile": base["profile"],
        "mode": mode,
        "selected_roi_id": selected_roi_id,
        "selection_basis": basis,
        "threshold_status": "provisional_one_two_four_roi_options",
        "automatic_drawing_size_classification": False,
        "representative_coverage_proven": False,
        "accuracy_guaranteed": False,
        "scope_status": "proposed_selection_only",
        "sources": [s for s in base["sources"] if s["id"] in source_ids],
        "rois": rois,
        "requested_scope": {
            "recipient": base["requested_scope"]["recipient"],
            "actions": list(STAGES),
            "roi_ids": list(roi_ids),
            "data": "one_original_roi_png_and_fixed_text_per_request",
            "full_pages": False,
            "extra_calls": False,
            "quantity_adoption": False,
            "candidate_to_independent_reread": False,
        },
        "settings": base["settings"],
        "calls": calls,
        "planned_roi_count": len(rois),
        "planned_call_count": len(calls),
        "maximum_planned_attempts": len(calls),
        "attempts_per_call": 1,
        "cost": {
            "status": "unconfirmed",
            "currency": "USD",
            "actual_billed_usd": None,
            "estimated_api_subtotal_usd": None,
            "guaranteed_api_subtotal_limit_usd": None,
            "guaranteed_invoice_total_limit": None,
            "guaranteed_upper_bound": False,
            "conditional_reference_is_cost_guarantee": False,
            "fees_tax_currency_conversion_confirmed": False,
            "unknown_attempt_reservation": "retain_full_and_stop_entire_run",
            "automatic_release_on_failure": False,
        },
        "authorization": {
            "status": "missing",
            "evidence_id": None,
            "real_identity_verified": False,
            "digest_match_is_authorization": False,
            "old_approval_reusable": False,
        },
        "currently_permitted_scope": "local_offline_preparation_only",
        "live_attempts_authorized": 0,
        "real_transport_available": False,
        "real_approval_api_available": False,
        "production_budget_connected": False,
        "fixture_adapter_connected": False,
        "ui_contract_connected": False,
        "immutable_real_file_snapshot_available": False,
        "post_claim_atomic_revocation_available": False,
    }


@dataclass(frozen=True, slots=True)
class TrialSizePlan:
    canonical_body: bytes
    content_sha256: str
    base_contract: LocalTrialContract

    @property
    def digest(self):
        return self.content_sha256


def prepare_trial_size_plan(*, contract, mode, selected_roi_id=None):
    """Freeze an offline proposal. Small requires an explicit known ROI.

    Medium's first ROI per source is a disclosed provisional choice, not evidence
    of sufficient coverage. It is not selected from the current UI drawing.
    The entire base contract is digest-bound, including unselected references.
    """
    blob = _canonical(_body(contract, mode, selected_roi_id))
    return TrialSizePlan(blob, _sha(blob), contract)


def validate_trial_size_plan(plan):
    """Rebuild every fixed field. A recomputed hash cannot change safety claims."""
    _require(type(plan) is TrialSizePlan and type(plan.canonical_body) is bytes,
             "immutable_trial_size_plan_required")
    _require(len(plan.canonical_body) <= 100000, "bounded_trial_size_plan_required")
    _require(type(plan.content_sha256) is str and _sha(plan.canonical_body) == plan.digest,
             "trial_size_digest_changed")
    try:
        body = json.loads(plan.canonical_body)
        rebuilt = _body(plan.base_contract, body["mode"], body["selected_roi_id"])
    except (KeyError, TypeError, UnicodeError, OverflowError) as exc:
        raise ValueError("invalid_trial_size_plan_shape") from exc
    _require(_canonical(rebuilt) == plan.canonical_body, "trial_size_definition_changed")
    return body


def require_matching_trial_size_plan(plan, *, expected_digest):
    """Check stale local selection only. A match never grants any authorization."""
    validate_trial_size_plan(plan)
    _require(type(expected_digest) is str and len(expected_digest) == 64
             and all(c in "0123456789abcdef" for c in expected_digest),
             "expected_trial_size_digest_required")
    _require(plan.digest == expected_digest, "trial_size_selection_changed")


def trial_size_live_dispatch_blockers(plan, *, now):
    """Always blocked, including a fully matching fixed synthetic proposal."""
    validate_trial_size_plan(plan)
    return (
        "trial_size_plan_is_not_dispatch_contract",
        "trial_size_real_authorization_unimplemented",
        "trial_size_guaranteed_cost_unconfirmed",
        "trial_size_production_budget_unconnected",
        "trial_size_fixture_adapter_unconnected",
        *live_dispatch_blockers(plan.base_contract, now=now),
    )


def require_trial_size_live_dispatch(plan, *, now):
    raise ValueError("live_dispatch_blocked:" + ",".join(
        trial_size_live_dispatch_blockers(plan, now=now)))
