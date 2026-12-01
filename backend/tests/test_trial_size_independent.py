"""Independent literal expectations for offline trial sizes, never real dispatch.

No producer test helpers, customer files, provider calls, or database writes.
These checks do not establish project binding, approval history, cost, or accuracy.
"""
import ast
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
import hashlib
import inspect
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from src.services import local_trial_contract as contract_api
from src.services import trial_size_modes as size_api

START = datetime(2026, 11, 9, 19, 0, 0, tzinfo=timezone.utc)
END = START + timedelta(minutes=5)
ROI_IDS = ("large_foundation-0", "large_foundation-1", "large_slab-0", "large_slab-1")
STAGES = ("extract", "independent_reread", "classify")


def inputs():
    return dict(
        source_refs={"large_foundation": "/not-opened/foundation.pdf", "large_slab": "/not-opened/slab.pdf"},
        roi_refs={"large_foundation-0": "/not-opened/a.png", "large_foundation-1": "/not-opened/b.png",
                  "large_slab-0": "/not-opened/c.png", "large_slab-1": "/not-opened/d.png"},
        organization_id="00000000-0000-4000-8000-000000000171",
        actor_id="00000000-0000-4000-8000-000000000172",
        created_at=START, expires_at=END)


def plan(mode="small", selected="large_slab-1", contract=None):
    return size_api.prepare_trial_size_plan(
        contract=contract if contract is not None else contract_api.prepare_local_trial_contract(**inputs()),
        mode=mode, selected_roi_id=selected if mode == "small" else None)


def reseal(original, mutate):
    body = json.loads(original.canonical_body)
    mutate(body)
    blob = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()
    return replace(original, canonical_body=blob, content_sha256=hashlib.sha256(blob).hexdigest())


class IndependentTrialSizeSafetyTests(unittest.TestCase):
    def test_exact_roi_and_call_lists_for_all_six_available_proposals(self):
        cases = [("small", roi, [roi]) for roi in ROI_IDS]
        cases += [("medium", None, ["large_foundation-0", "large_slab-0"]), ("large", None, list(ROI_IDS))]
        for mode, selected, expected in cases:
            with self.subTest(mode=mode, selected=selected):
                body = size_api.validate_trial_size_plan(plan(mode, selected))
                self.assertEqual(body["requested_scope"]["roi_ids"], expected)
                self.assertEqual([r["id"] for r in body["rois"]], expected)
                self.assertEqual(body["calls"], [dict(call_id=roi+":"+stage, roi_id=roi, stage=stage)
                                                for roi in expected for stage in STAGES])
                self.assertEqual(body["planned_roi_count"], len(expected))
                self.assertEqual(body["planned_call_count"], len(expected)*3)
                self.assertEqual(body["maximum_planned_attempts"], len(expected)*3)
                self.assertEqual(body["attempts_per_call"], 1)
                self.assertEqual({s["id"] for s in body["sources"]}, {r.rsplit("-", 1)[0] for r in expected})

    def test_all_sizes_keep_same_quality_and_all_independent_stages(self):
        bodies = [size_api.validate_trial_size_plan(plan(mode)) for mode in ("small", "medium", "large")]
        self.assertEqual(bodies[0]["settings"], bodies[1]["settings"])
        self.assertEqual(bodies[0]["settings"], bodies[2]["settings"])
        for body in bodies:
            settings = body["settings"]
            self.assertEqual([s["stage"] for s in settings["stages"]], list(STAGES))
            self.assertEqual([s["max_output_tokens_including_thinking"] for s in settings["stages"]], [8192, 8192, 2048])
            self.assertEqual([s["model"] for s in settings["stages"]], ["claude-fable-5-2", "claude-fable-5-2", "claude-sonnet-5-5"])
            for roi in body["rois"]:
                self.assertEqual(roi["dpi"], 200)
                self.assertEqual(roi["size_px"], [1792, 1792])
                self.assertIs(roi["resampled"], False)
            self.assertIs(settings["resize_allowed"], False)
            self.assertIs(settings["one_image_per_request"], True)
            self.assertIs(body["requested_scope"]["candidate_to_independent_reread"], False)
            for key in ("sdk_retries", "http_retries", "fallback_requests", "repair_requests", "continuation_requests"):
                self.assertEqual(settings[key], 0)

    def test_all_sizes_have_unknown_cost_and_no_authorization_or_coverage_claim(self):
        for mode in ("small", "medium", "large"):
            body = size_api.validate_trial_size_plan(plan(mode))
            self.assertEqual(body["scope_status"], "proposed_selection_only")
            self.assertEqual(body["authorization"]["status"], "missing")
            self.assertIsNone(body["authorization"]["evidence_id"])
            self.assertEqual(body["live_attempts_authorized"], 0)
            for key in ("actual_billed_usd", "estimated_api_subtotal_usd", "guaranteed_api_subtotal_limit_usd", "guaranteed_invoice_total_limit"):
                self.assertIsNone(body["cost"][key])
            for key in ("real_transport_available", "real_approval_api_available", "production_budget_connected", "fixture_adapter_connected", "ui_contract_connected", "accuracy_guaranteed", "representative_coverage_proven"):
                self.assertIs(body[key], False)
            for key in ("full_pages", "extra_calls", "quantity_adoption"):
                self.assertIs(body["requested_scope"][key], False)
            self.assertIs(body["cost"]["guaranteed_upper_bound"], False)
            self.assertIs(body["authorization"]["digest_match_is_authorization"], False)
            self.assertIs(body["authorization"]["old_approval_reusable"], False)

    def test_small_never_infers_an_unspecified_or_unknown_roi(self):
        for roi in (None, "", "large_slab", "large_slab-2", "large_slab-1 ", "*", 1, True, [], {}, ["large_slab-1"]):
            with self.subTest(roi=roi), self.assertRaises(ValueError):
                plan(selected=roi)

    def test_medium_and_large_refuse_a_smuggled_single_roi(self):
        for mode in ("medium", "large"):
            for roi in ("large_slab-1", "", [], False):
                with self.subTest(mode=mode, roi=roi), self.assertRaises(ValueError):
                    size_api.prepare_trial_size_plan(contract=contract_api.prepare_local_trial_contract(**inputs()), mode=mode, selected_roi_id=roi)

    def test_only_exact_mode_tokens_are_accepted(self):
        for mode in (None, "", "Small", "small ", "full", "high", 1, True, [], {}, ["small"]):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                size_api.prepare_trial_size_plan(contract=contract_api.prepare_local_trial_contract(**inputs()), mode=mode, selected_roi_id="large_slab-1")

    def test_selection_change_invalidates_previous_fingerprint(self):
        original = plan()
        alternatives = [plan("medium"), plan("large"), plan(selected="large_foundation-0")]
        for alternate in alternatives:
            self.assertNotEqual(original.digest, alternate.digest)
            with self.assertRaisesRegex(ValueError, "selection_changed"):
                size_api.require_matching_trial_size_plan(alternate, expected_digest=original.digest)

    def test_even_unselected_base_references_and_identity_are_bound(self):
        original = plan()
        for field in ("unselected_roi", "unselected_source", "organization", "actor", "created", "expiry"):
            changed = inputs()
            if field == "unselected_roi": changed["roi_refs"]["large_foundation-0"] = "/not-opened/changed.png"
            elif field == "unselected_source": changed["source_refs"]["large_foundation"] = "/not-opened/changed.pdf"
            elif field == "organization": changed["organization_id"] = "00000000-0000-4000-8000-000000000173"
            elif field == "actor": changed["actor_id"] = "00000000-0000-4000-8000-000000000174"
            elif field == "created": changed["created_at"] = START + timedelta(seconds=1)
            else: changed["expires_at"] = END + timedelta(seconds=1)
            base = contract_api.prepare_local_trial_contract(**changed)
            alternate = plan(contract=base)
            with self.subTest(field=field):
                self.assertNotEqual(original.digest, alternate.digest)
                with self.assertRaises(ValueError): size_api.require_matching_trial_size_plan(alternate, expected_digest=original.digest)
                with self.assertRaises(ValueError): size_api.validate_trial_size_plan(replace(original, base_contract=base))

    def test_resealed_settings_roi_scope_cost_and_consent_claims_are_rejected(self):
        mutations = [
            lambda b: b.update(mode="large"),
            lambda b: b.update(selected_roi_id="large_foundation-0"),
            lambda b: b["rois"][0].update(dpi=100),
            lambda b: b["rois"][0]["pixel_bbox"].__setitem__(0, 0),
            lambda b: b["settings"]["stages"][0].update(model="different-model"),
            lambda b: b["settings"]["stages"][1].update(prompt="reuse prior answer"),
            lambda b: b["settings"].update(resize_allowed=True, input_bound_proven=True),
            lambda b: b["settings"].update(http_retries=1),
            lambda b: b["settings"]["history"].append("old candidate"),
            lambda b: b["calls"].pop(),
            lambda b: b["requested_scope"].update(full_pages=True, quantity_adoption=True),
            lambda b: b["cost"].update(actual_billed_usd="0", guaranteed_upper_bound=True),
            lambda b: b["authorization"].update(status="approved", real_identity_verified=True),
            lambda b: b.update(live_attempts_authorized=3, real_transport_available=True),
            lambda b: b.update(production_budget_connected=True, fixture_adapter_connected=True),
        ]
        original = plan()
        for number, mutation in enumerate(mutations):
            with self.subTest(mutation=number), self.assertRaises(ValueError):
                size_api.validate_trial_size_plan(reseal(original, mutation))

    def test_changed_base_settings_cannot_be_resealed_into_a_valid_plan(self):
        original = plan()
        for key, value in (("http_retries", 1), ("resize_allowed", True), ("input_bound_proven", True)):
            base = original.base_contract
            body = json.loads(base.canonical_body)
            body["settings"][key] = value
            blob = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
            forged = replace(base, canonical_body=blob, content_sha256=hashlib.sha256(blob).hexdigest())
            with self.subTest(key=key), self.assertRaises(ValueError): plan(contract=forged)

    def test_invalid_envelopes_and_noncanonical_json_fail_closed(self):
        original = plan()
        blobs = [b"null", b"[]", b"{}", b"not json", bytes([255]), b" "*100001,
                 json.dumps(json.loads(original.canonical_body), indent=2).encode()]
        for blob in blobs:
            with self.subTest(blob=blob[:10]), self.assertRaises(ValueError):
                size_api.validate_trial_size_plan(replace(original, canonical_body=blob, content_sha256=hashlib.sha256(blob).hexdigest()))
        for malformed in (replace(original, canonical_body=bytearray(original.canonical_body)),
                          replace(original, content_sha256="0"*64),
                          replace(original, base_contract=None), None, {}):
            with self.assertRaises(ValueError): size_api.validate_trial_size_plan(malformed)

    def test_expected_digest_is_required_not_truthiness_or_coercion(self):
        original = plan()
        for digest in (None, "", "0"*63, "g"*64, original.digest.upper(), original.digest.encode(), True, [], {}):
            with self.subTest(digest=digest), self.assertRaises(ValueError):
                size_api.require_matching_trial_size_plan(original, expected_digest=digest)

    def test_frozen_input_output_aliases_do_not_change_a_plan(self):
        args = inputs()
        base = contract_api.prepare_local_trial_contract(**args)
        original = plan(contract=base)
        saved = original.canonical_body, original.digest
        args["roi_refs"]["large_slab-1"] = "/not-opened/new.png"
        body = size_api.validate_trial_size_plan(original)
        body["calls"].clear()
        body["authorization"]["status"] = "approved"
        body["settings"]["history"].append("injected prior answer")
        self.assertEqual((original.canonical_body, original.digest), saved)
        self.assertEqual(len(size_api.validate_trial_size_plan(original)["calls"]), 3)
        with self.assertRaises(FrozenInstanceError): original.content_sha256 = "0"*64

    def test_preparation_validation_matching_and_blocking_do_no_file_io(self):
        with patch.object(Path, "open", side_effect=AssertionError("file IO forbidden")), patch.object(Path, "is_file", side_effect=AssertionError("file stat forbidden")):
            original = plan()
            size_api.validate_trial_size_plan(original)
            size_api.require_matching_trial_size_plan(original, expected_digest=original.digest)
            with self.assertRaisesRegex(ValueError, "live_dispatch_blocked"):
                size_api.require_trial_size_live_dispatch(original, now=START)

    def test_matching_aba_and_synthetic_plans_never_become_approval(self):
        first = plan()
        size_api.require_matching_trial_size_plan(first, expected_digest=first.digest)
        plan("large")
        back = plan()
        self.assertEqual(first.digest, back.digest)  # Content fingerprint, not an approval generation.
        fixture = contract_api.fixed_fixture_contract(created_at=START, expires_at=END)
        for base in (first.base_contract, fixture):
            for mode in ("small", "medium", "large"):
                candidate = plan(mode, contract=base)
                size_api.require_matching_trial_size_plan(candidate, expected_digest=candidate.digest)
                for now in (START-timedelta(seconds=1), START, END):
                    with self.subTest(mode=mode, now=now), self.assertRaisesRegex(ValueError, "live_dispatch_blocked"):
                        size_api.require_trial_size_live_dispatch(candidate, now=now)
        with self.assertRaises(ValueError):
            contract_api.FixedFixtureDispatcher(back, now=START)

    def test_module_has_no_network_database_key_or_dispatch_adapter_dependency(self):
        tree = ast.parse(inspect.getsource(size_api))
        imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        imported.update(alias.name for n in ast.walk(tree) if isinstance(n, ast.Import) for alias in n.names)
        self.assertEqual(imported, {"dataclasses", "hashlib", "json", "src.services.local_trial_contract"})
        self.assertNotIn("transport", inspect.signature(size_api.prepare_trial_size_plan).parameters)


if __name__ == "__main__":
    unittest.main()
