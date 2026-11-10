"""Non-network size-plan tests. No real files, identities, DB or provider calls."""
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from src.services.local_trial_contract import (
    FIXTURE_ACTOR, FIXTURE_ORGANIZATION, LocalTrialContract, ROI_SPECS,
    fixed_fixture_contract, prepare_local_trial_contract,
    require_live_dispatch, validate_local_trial_contract,
)
from src.services.trial_size_modes import (
    MEDIUM_ROI_IDS, TrialSizePlan, prepare_trial_size_plan,
    require_matching_trial_size_plan, require_trial_size_live_dispatch,
    trial_size_live_dispatch_blockers, validate_trial_size_plan,
)

NOW = datetime(2026, 11, 10, tzinfo=timezone.utc)
END = NOW + timedelta(hours=1)


def base_inputs():
    return dict(
        source_refs={"large_foundation": "/not-read/foundation.pdf", "large_slab": "/not-read/slab.pdf"},
        roi_refs={spec[0]: "/not-read/" + spec[0] + ".png" for spec in ROI_SPECS},
        organization_id=FIXTURE_ORGANIZATION, actor_id=FIXTURE_ACTOR,
        created_at=NOW, expires_at=END,
    )


def base():
    return prepare_local_trial_contract(**base_inputs())


def plan(mode="large", roi=None, contract=None):
    return prepare_trial_size_plan(contract=contract or base(), mode=mode, selected_roi_id=roi)


def changed(value, mutate, rehash=True):
    body = json.loads(value.canonical_body)
    mutate(body)
    blob = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()
    return replace(value, canonical_body=blob,
                   content_sha256=hashlib.sha256(blob).hexdigest() if rehash else value.digest)


class TrialSizeModesTests(unittest.TestCase):
    def test_counts_preserve_three_stages_and_original_image_settings(self):
        original = validate_local_trial_contract(base())
        for mode, count, calls, roi in [
            ("small", 1, 3, "large_slab-1"), ("medium", 2, 6, None), ("large", 4, 12, None)
        ]:
            with self.subTest(mode=mode):
                body = validate_trial_size_plan(plan(mode, roi))
                self.assertEqual(body["planned_roi_count"], count)
                self.assertEqual(body["planned_call_count"], calls)
                self.assertEqual(body["maximum_planned_attempts"], calls)
                self.assertEqual(body["settings"], original["settings"])
                self.assertEqual(body["requested_scope"]["actions"], ["extract", "independent_reread", "classify"])
                self.assertFalse(body["requested_scope"]["candidate_to_independent_reread"])
                self.assertFalse(body["settings"]["resize_allowed"])
                self.assertEqual(body["settings"]["http_retries"], 0)
                self.assertEqual(body["settings"]["sdk_retries"], 0)
                for selected in body["rois"]:
                    self.assertEqual(selected, next(r for r in original["rois"] if r["id"] == selected["id"]))
                    self.assertEqual([c["stage"] for c in body["calls"] if c["roi_id"] == selected["id"]],
                                     ["extract", "independent_reread", "classify"])

    def test_small_requires_explicit_known_roi_no_automatic_first_selection(self):
        for roi in [None, "", "unknown", True, 0, [], {"id": "large_slab-1"}]:
            with self.subTest(roi=roi), self.assertRaisesRegex(ValueError, "explicit_known_roi"):
                plan("small", roi)

    def test_small_accepts_each_known_roi_and_only_its_source(self):
        for roi, source, *_ in ROI_SPECS:
            body = validate_trial_size_plan(plan("small", roi))
            self.assertEqual(body["requested_scope"]["roi_ids"], [roi])
            self.assertEqual([s["id"] for s in body["sources"]], [source])
            self.assertEqual(body["selection_basis"], "explicit_single_roi")

    def test_medium_discloses_two_source_first_bbox_proposal(self):
        body = validate_trial_size_plan(plan("medium"))
        self.assertEqual(body["requested_scope"]["roi_ids"], ["large_foundation-0", "large_slab-0"])
        self.assertEqual(tuple(body["requested_scope"]["roi_ids"]), MEDIUM_ROI_IDS)
        self.assertEqual(len({r["source_id"] for r in body["rois"]}), 2)
        self.assertEqual(body["rois"][0]["pixel_bbox"], body["rois"][1]["pixel_bbox"])
        self.assertEqual(body["selection_basis"], "one_roi_per_source_same_bbox_proposal")
        self.assertFalse(body["representative_coverage_proven"])

    def test_large_still_means_four_local_rois_not_all_pages(self):
        body = validate_trial_size_plan(plan())
        self.assertEqual(body["selection_basis"], "all_four_prepared_rois_not_full_pages")
        self.assertFalse(body["requested_scope"]["full_pages"])
        self.assertFalse(body["automatic_drawing_size_classification"])
        self.assertFalse(body["accuracy_guaranteed"])
        self.assertEqual(body["threshold_status"], "provisional_one_two_four_roi_options")

    def test_invalid_mode_and_ignored_selection_are_rejected(self):
        for mode in [None, True, 1, [], "Small", "unlimited"]:
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                plan(mode)
        for mode in ["medium", "large"]:
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "only_for_small"):
                plan(mode, "large_foundation-0")

    def test_cost_unknown_is_not_zero_or_scaled_legacy_candidate_cap(self):
        for value in [plan("small", "large_foundation-0"), plan("medium"), plan()]:
            cost = validate_trial_size_plan(value)["cost"]
            self.assertEqual(cost["status"], "unconfirmed")
            for field in ["actual_billed_usd", "estimated_api_subtotal_usd",
                          "guaranteed_api_subtotal_limit_usd", "guaranteed_invoice_total_limit"]:
                self.assertIsNone(cost[field])
            self.assertFalse(cost["guaranteed_upper_bound"])
            self.assertFalse(cost["conditional_reference_is_cost_guarantee"])
            self.assertNotIn("candidate_api_subtotal_limit", cost)
            self.assertNotIn("rates_per_million", cost)
            self.assertEqual(cost["unknown_attempt_reservation"], "retain_full_and_stop_entire_run")
            self.assertFalse(cost["automatic_release_on_failure"])

    def test_every_mode_remains_unconnected_and_unauthorized(self):
        for value in [plan("small", "large_foundation-0"), plan("medium"), plan()]:
            body = validate_trial_size_plan(value)
            self.assertEqual(body["live_attempts_authorized"], 0)
            self.assertEqual(body["authorization"]["status"], "missing")
            self.assertIsNone(body["authorization"]["evidence_id"])
            for field in ["real_transport_available", "real_approval_api_available",
                          "production_budget_connected", "fixture_adapter_connected",
                          "ui_contract_connected", "immutable_real_file_snapshot_available"]:
                self.assertFalse(body[field])
            with self.assertRaisesRegex(ValueError, "live_dispatch_blocked"):
                require_trial_size_live_dispatch(value, now=NOW)

    def test_blockers_preserve_original_guaranteed_cost_and_transport_gate(self):
        blockers = trial_size_live_dispatch_blockers(plan(), now=NOW)
        for blocker in ["input_16384_upper_bound_unproven", "candidate_usd6_not_guaranteed",
                        "real_transport_unimplemented", "trial_size_plan_is_not_dispatch_contract",
                        "trial_size_guaranteed_cost_unconfirmed"]:
            self.assertIn(blocker, blockers)

    def test_matching_digest_checks_staleness_but_never_authorizes(self):
        value = plan()
        self.assertIsNone(require_matching_trial_size_plan(value, expected_digest=value.digest))
        self.assertFalse(validate_trial_size_plan(value)["authorization"]["digest_match_is_authorization"])
        with self.assertRaisesRegex(ValueError, "live_dispatch_blocked"):
            require_trial_size_live_dispatch(value, now=NOW)

    def test_mode_or_target_change_invalidates_previous_digest(self):
        values = [plan(), plan("medium")] + [plan("small", r[0]) for r in ROI_SPECS]
        self.assertEqual(len({p.digest for p in values}), len(values))
        for newer in values[1:]:
            with self.assertRaisesRegex(ValueError, "selection_changed"):
                require_matching_trial_size_plan(newer, expected_digest=values[0].digest)

    def test_reference_time_and_identity_changes_bind_even_unselected_references(self):
        previous = plan("small", "large_foundation-0")
        for field in ["source_refs", "roi_refs", "expires_at", "actor_id"]:
            inputs = base_inputs()
            if field == "source_refs":
                inputs[field]["large_slab"] = "/not-read/new-slab.pdf"
            elif field == "roi_refs":
                inputs[field]["large_slab-1"] = "/not-read/new-slab1.png"
            elif field == "expires_at":
                inputs[field] += timedelta(seconds=1)
            else:
                inputs[field] = "00000000-0000-4000-8000-000000000003"
            newer = plan("small", "large_foundation-0", prepare_local_trial_contract(**inputs))
            self.assertNotEqual(newer.digest, previous.digest)
            with self.assertRaisesRegex(ValueError, "selection_changed"):
                require_matching_trial_size_plan(newer, expected_digest=previous.digest)

    def test_fixed_settings_cannot_be_overridden_even_with_recomputed_digest(self):
        for mutation in [
            lambda b: b["settings"].update(http_retries=1),
            lambda b: b["settings"].update(input_bound_proven=True),
            lambda b: b["settings"]["stages"][0].update(model="other"),
            lambda b: b["settings"]["stages"][0].update(max_output_tokens_including_thinking=65536),
            lambda b: b["settings"]["stages"][1].update(prompt="prior candidate answer"),
        ]:
            with self.assertRaises(ValueError):
                validate_trial_size_plan(changed(plan(), mutation))
            with self.assertRaises(ValueError):
                plan(contract=changed(base(), mutation))

    def test_derived_scope_cost_and_authorization_tampering_cannot_be_rehashed(self):
        for mutation in [
            lambda b: b["calls"].pop(),
            lambda b: b["calls"][0].update(stage="classify"),
            lambda b: b["rois"][0].update(pixel_bbox=[0, 0, 1, 1]),
            lambda b: b["requested_scope"].update(full_pages=True),
            lambda b: b["requested_scope"].update(candidate_to_independent_reread=True),
            lambda b: b["cost"].update(guaranteed_upper_bound=True),
            lambda b: b["cost"].update(guaranteed_api_subtotal_limit_usd="6"),
            lambda b: b["authorization"].update(status="approved"),
            lambda b: b.update(real_transport_available=True),
            lambda b: b.update(live_attempts_authorized=12),
            lambda b: b.update(production_budget_connected=True),
            lambda b: b.update(fixture_adapter_connected=True),
            lambda b: b.update(extra="claim"),
        ]:
            with self.subTest(mutation=mutation), self.assertRaisesRegex(ValueError, "definition_changed"):
                validate_trial_size_plan(changed(plan(), mutation))

    def test_immutable_detached_canonical_data_and_strict_type(self):
        value = plan()
        with self.assertRaises(FrozenInstanceError):
            value.content_sha256 = "changed"
        body = validate_trial_size_plan(value)
        body["rois"].clear()
        self.assertEqual(len(validate_trial_size_plan(value)["rois"]), 4)
        with self.assertRaisesRegex(ValueError, "immutable_trial_size"):
            validate_trial_size_plan(replace(value, canonical_body=bytearray(value.canonical_body)))
        with self.assertRaisesRegex(ValueError, "trial_size_digest_changed"):
            validate_trial_size_plan(changed(value, lambda b: b.update(mode="medium"), False))
        with self.assertRaisesRegex(ValueError, "bounded_trial_size"):
            validate_trial_size_plan(replace(value, canonical_body=b"x" * 100001))

    def test_malformed_or_partial_body_is_rejected(self):
        for raw in [b"[]", b"null", b"{}", b"{", b"\xff"]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                validate_trial_size_plan(TrialSizePlan(raw, hashlib.sha256(raw).hexdigest(), base()))

    def test_invalid_expected_digest_is_not_treated_as_approval(self):
        for digest in [None, "", "0" * 63, "G" * 64, b"0" * 64, True]:
            with self.subTest(digest=digest), self.assertRaisesRegex(ValueError, "expected_trial_size"):
                require_matching_trial_size_plan(plan(), expected_digest=digest)

    def test_base_contract_cannot_be_replaced_behind_same_wrapper(self):
        value = plan()
        inputs = base_inputs(); inputs["expires_at"] += timedelta(seconds=1)
        replacement = prepare_local_trial_contract(**inputs)
        with self.assertRaisesRegex(ValueError, "definition_changed"):
            validate_trial_size_plan(replace(value, base_contract=replacement))

    def test_fixture_profile_stays_fixture_and_never_inherits_fixture_authorization(self):
        fixture = fixed_fixture_contract(created_at=NOW, expires_at=END)
        for mode, roi in [("small", "large_slab-1"), ("medium", None), ("large", None)]:
            value = plan(mode, roi, fixture)
            body = validate_trial_size_plan(value)
            self.assertEqual(body["base_profile"], "fixed_synthetic_fixture")
            self.assertFalse(body["fixture_adapter_connected"])
            self.assertFalse(body["authorization"]["old_approval_reusable"])
            self.assertIn("synthetic_fixture_not_real_authorization",
                          trial_size_live_dispatch_blockers(value, now=NOW))
            with self.assertRaisesRegex(ValueError, "live_dispatch_blocked"):
                require_trial_size_live_dispatch(value, now=NOW)

    def test_size_wrapper_is_not_accepted_by_existing_contract_or_live_gate(self):
        value = plan()
        with self.assertRaisesRegex(ValueError, "immutable_contract_required"):
            validate_local_trial_contract(value)
        with self.assertRaisesRegex(ValueError, "immutable_contract_required"):
            require_live_dispatch(value, now=NOW)

    def test_expired_base_stays_blocked(self):
        self.assertIn("expired", trial_size_live_dispatch_blockers(plan(), now=END))

    def test_prepare_validate_and_refuse_never_touch_local_file_paths(self):
        with patch.object(Path, "open", side_effect=AssertionError("no file read")), \
             patch.object(Path, "is_file", side_effect=AssertionError("no file stat")):
            value = plan("small", "large_slab-1")
            validate_trial_size_plan(value)
            require_matching_trial_size_plan(value, expected_digest=value.digest)
            with self.assertRaisesRegex(ValueError, "live_dispatch_blocked"):
                require_trial_size_live_dispatch(value, now=NOW)


if __name__ == "__main__":
    unittest.main()
