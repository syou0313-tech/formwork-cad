"""Pure fixed-fixture checks. No DB, HTTP, AI, keys or customer images."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest

from src.services.local_trial_contract import (
    ENDPOINT, FIXTURE_ACTOR, FIXTURE_ORGANIZATION, FixedFixtureDispatcher,
    LocalTrialContract, ROI_SPECS, SOURCE_SPECS, fixed_fixture_contract,
    inspect_local_references, live_dispatch_blockers, prepare_local_trial_contract,
    require_live_dispatch, validate_local_trial_contract,
)

NOW = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)
END = NOW + timedelta(minutes=5)


def inputs():
    return dict(source_refs={x[0]: "/local/source-" + str(i) for i, x in enumerate(SOURCE_SPECS)},
                roi_refs={x[0]: "/local/roi-" + str(i) for i, x in enumerate(ROI_SPECS)},
                created_at=NOW, expires_at=END)


def fixture():
    contract = fixed_fixture_contract(created_at=NOW, expires_at=END)
    return contract, FixedFixtureDispatcher(contract, now=NOW)


def approve(dispatcher, contract):
    dispatcher.approve_fixture(contract_digest=contract.digest,
                               organization_id=FIXTURE_ORGANIZATION, actor_id=FIXTURE_ACTOR)


def send(dispatcher, contract, **kwargs):
    values = dict(contract=contract, call_id="large_foundation-0:extract",
                  organization_id=FIXTURE_ORGANIZATION, actor_id=FIXTURE_ACTOR)
    values.update(kwargs)
    return dispatcher.replay(**values)


def forged(contract, mutate, rehash=True):
    body = json.loads(contract.canonical_body)
    mutate(body)
    blob = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return LocalTrialContract(blob, hashlib.sha256(blob).hexdigest() if rehash else contract.digest)


class LocalTrialContractTests(unittest.TestCase):
    def test_detached_bytes_and_digest_bind_every_field(self):
        values = inputs()
        contract = prepare_local_trial_contract(**values)
        self.assertIs(type(contract.canonical_body), bytes)
        digest = contract.digest
        values["roi_refs"].clear()
        self.assertEqual(contract.digest, digest)
        with self.assertRaises(FrozenInstanceError):
            contract.content_sha256 = "x"
        body = validate_local_trial_contract(contract)
        self.assertEqual(len(body["sources"]), 2)
        self.assertEqual(len(body["rois"]), 4)
        self.assertEqual(len(body["calls"]), 12)
        self.assertEqual(body["settings"]["endpoint"], ENDPOINT)
        self.assertEqual(body["budget"]["conditional_maximum_api_subtotal"], "3.883008")
        for roi, spec in zip(body["rois"], ROI_SPECS):
            self.assertEqual(roi["png_byte_sha256"], spec[3])
            self.assertEqual(roi["png_size_bytes"], spec[4])
            self.assertEqual(roi["pixel_bbox"], list(spec[2]))
        body["rois"].clear()
        self.assertEqual(len(validate_local_trial_contract(contract)["rois"]), 4)

    def test_actual_contract_has_no_raw_bytes_or_approval_or_token_proof(self):
        contract = prepare_local_trial_contract(**inputs())
        body = validate_local_trial_contract(contract)
        self.assertIsNone(body["authorization"]["evidence_id"])
        self.assertFalse(body["settings"]["input_bound_proven"])
        self.assertIsNone(body["budget"]["actual_billed_usd"])
        self.assertNotIn(b"data:image", contract.canonical_body)
        self.assertNotIn(b"base64", contract.canonical_body)
        blockers = live_dispatch_blockers(contract, now=NOW)
        self.assertIn("organization_or_actor_unbound", blockers)
        self.assertIn("input_16384_upper_bound_unproven", blockers)
        self.assertIn("candidate_usd6_not_guaranteed", blockers)
        with self.assertRaisesRegex(ValueError, "live_dispatch_blocked"):
            require_live_dispatch(contract, now=NOW)

    def test_bound_identity_and_future_expiry_cannot_enable_live(self):
        values = inputs()
        values.update(organization_id=FIXTURE_ORGANIZATION, actor_id=FIXTURE_ACTOR)
        contract = prepare_local_trial_contract(**values)
        self.assertNotIn("organization_or_actor_unbound", live_dispatch_blockers(contract, now=NOW))
        with self.assertRaises(ValueError):
            require_live_dispatch(contract, now=NOW)
        self.assertIn("expired", live_dispatch_blockers(contract, now=END))
        self.assertIn("not_yet_valid", live_dispatch_blockers(contract, now=NOW-timedelta(seconds=1)))

    def test_unknown_expiry_stays_unbound(self):
        values = inputs(); values["expires_at"] = None
        contract = prepare_local_trial_contract(**values)
        self.assertIn("expiry_unbound", live_dispatch_blockers(contract, now=NOW))

    def test_reject_mutable_body_hash_drift_and_extra_keys(self):
        contract = prepare_local_trial_contract(**inputs())
        with self.assertRaisesRegex(ValueError, "immutable_contract_required"):
            validate_local_trial_contract(replace(contract, canonical_body=bytearray(contract.canonical_body)))
        with self.assertRaisesRegex(ValueError, "contract_digest_changed"):
            validate_local_trial_contract(forged(contract, lambda b: b.update(actor_id=FIXTURE_ACTOR), False))
        with self.assertRaisesRegex(ValueError, "contract_definition_changed"):
            validate_local_trial_contract(forged(contract, lambda b: b.update(extra="invented approval")))

    def test_mutations_of_every_fixed_condition_fail_even_with_recomputed_digest(self):
        contract = prepare_local_trial_contract(**inputs())
        changes = [
            lambda b: b["settings"].update(endpoint="https://example.com"),
            lambda b: b["settings"].update(system="changed"),
            lambda b: b["settings"]["stages"][0].update(model="other"),
            lambda b: b["settings"]["stages"][0].update(prompt="changed"),
            lambda b: b["settings"]["stages"][0].update(max_output_tokens_including_thinking=65536),
            lambda b: b["settings"].update(schema={}),
            lambda b: b["settings"].update(sdk_retries=1),
            lambda b: b["settings"].update(http_retries=1),
            lambda b: b["settings"].update(compaction=True),
            lambda b: b["settings"].update(tools=[{"name": "web_search"}]),
            lambda b: b["settings"].update(cache_control={}),
            lambda b: b["settings"].update(fast_mode=True),
            lambda b: b["settings"].update(input_bound_proven=True),
            lambda b: b["authorization"].update(status="approved", real_identity_verified=True),
            lambda b: b["sources"][0].update(sha256="0"*64),
            lambda b: b["rois"][0].update(png_byte_sha256="0"*64),
            lambda b: b["rois"][0].update(png_size_bytes=1),
            lambda b: b["rois"][0].update(pixel_bbox=[0, 0, 1, 1]),
            lambda b: b["requested_scope"].update(full_pages=True),
            lambda b: b["requested_scope"].update(candidate_to_independent_reread=True),
            lambda b: b["budget"].update(candidate_api_subtotal_limit="200"),
            lambda b: b["budget"].update(maximum_http_attempts=13),
            lambda b: b["budget"].update(guaranteed_upper_bound=True),
            lambda b: b["calls"].pop(),
        ]
        for i, change in enumerate(changes):
            with self.subTest(change=i), self.assertRaises(ValueError):
                validate_local_trial_contract(forged(contract, change))

    def test_profile_switch_cannot_turn_real_plan_into_fixture(self):
        contract = prepare_local_trial_contract(**inputs())
        with self.assertRaises(ValueError):
            FixedFixtureDispatcher(contract, now=NOW)
        with self.assertRaises(ValueError):
            validate_local_trial_contract(forged(contract, lambda b: b.update(profile="fixed_synthetic_fixture")))

    def test_fixture_expiry_required_explicitly(self):
        with self.assertRaisesRegex(ValueError, "fixture_expiry_required"):
            fixed_fixture_contract(created_at=NOW, expires_at=None)

    def test_explicit_inputs_reject_invalid_times_scope_paths_and_extra_roi(self):
        for field, value in [
            ("created_at", NOW.replace(tzinfo=None)),
            ("expires_at", NOW), ("organization_id", True), ("actor_id", "not-a-uuid"),
        ]:
            values = inputs(); values[field] = value
            with self.subTest(field=field), self.assertRaises((ValueError, TypeError)):
                prepare_local_trial_contract(**values)
        for value in ["https://example.com/image.png", "relative.png", "", b"raw image",
                      "//server/share/image.png", "\\\\server\\share\\image.png"]:
            values = inputs(); values["roi_refs"]["large_slab-1"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                prepare_local_trial_contract(**values)
        values = inputs(); values["roi_refs"]["overview"] = "/local/overview.png"
        with self.assertRaises(ValueError):
            prepare_local_trial_contract(**values)

    def test_local_inspection_fails_closed_for_changed_source_no_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic-only.pdf"
            path.write_bytes(b"replacement source; not customer bytes")
            values = inputs()
            values["source_refs"]["large_foundation"] = str(path)
            contract = prepare_local_trial_contract(**values)
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "local_size_changed"):
                inspect_local_references(contract)
            self.assertEqual(path.read_bytes(), before)


class FixedFixtureDispatcherTests(unittest.TestCase):
    def test_no_approval_and_wrong_identity_block_without_record(self):
        contract, d = fixture()
        with self.assertRaisesRegex(ValueError, "fixture_approval_missing"):
            send(d, contract)
        with self.assertRaisesRegex(ValueError, "fixture_approval_scope_mismatch"):
            d.approve_fixture(contract_digest=contract.digest, organization_id=FIXTURE_ACTOR,
                              actor_id=FIXTURE_ORGANIZATION)
        approve(d, contract)
        with self.assertRaisesRegex(ValueError, "scope_mismatch"):
            send(d, contract, actor_id=FIXTURE_ORGANIZATION)
        self.assertEqual(d.snapshot()["records"], [])

    def test_one_record_per_call_and_all_twelve_budgeted(self):
        from decimal import Decimal
        contract, d = fixture(); approve(d, contract)
        for call in validate_local_trial_contract(contract)["calls"]:
            result = send(d, contract, call_id=call["call_id"])
            self.assertEqual(result["fake_records"], 1)
            self.assertEqual(result["provider_calls"], 0)
            self.assertIsNone(result["actual_billed_usd"])
            self.assertFalse(result["real_authorized"])
        records = d.snapshot()["records"]
        self.assertEqual(len(records), 12)
        self.assertEqual(sum(Decimal(x["reserved_conditional_usd"]) for x in records), Decimal("3.883008"))
        with self.assertRaisesRegex(ValueError, "attempt_already_claimed"):
            send(d, contract)
        with self.assertRaisesRegex(ValueError, "frozen_call_required"):
            send(d, contract, call_id="new repair request")

    def test_revoke_at_final_boundary_blocks_and_cannot_reapprove(self):
        contract, d = fixture(); approve(d, contract)
        self.assertFalse(d.revoke_fixture()["prior_records_recallable"])
        with self.assertRaisesRegex(ValueError, "revoked"):
            send(d, contract)
        with self.assertRaisesRegex(ValueError, "already_created"):
            approve(d, contract)
        self.assertEqual(d.snapshot()["records"], [])

    def test_expiry_at_exact_boundary_blocks(self):
        contract, d = fixture(); approve(d, contract)
        d.advance_fixture_time(END)
        with self.assertRaisesRegex(ValueError, "expired"):
            send(d, contract)
        self.assertEqual(d.snapshot()["records"], [])
        with self.assertRaisesRegex(ValueError, "cannot_reverse"):
            d.advance_fixture_time(NOW)

    def test_source_and_png_replacement_block(self):
        for kind, count in [("source", 2), ("image", 4)]:
            for index in range(count):
                contract, d = fixture(); approve(d, contract)
                d.replace_fixture_bytes(kind=kind, index=index)
                with self.subTest(kind=kind, index=index), self.assertRaisesRegex(ValueError, "changed"):
                    send(d, contract)
                self.assertEqual(d.snapshot()["records"], [])

    def test_contract_change_and_recomputed_hash_do_not_reuse_approval(self):
        contract, d = fixture(); approve(d, contract)
        changed = fixed_fixture_contract(created_at=NOW, expires_at=END+timedelta(minutes=1))
        with self.assertRaisesRegex(ValueError, "approved_contract_changed"):
            send(d, changed)
        with self.assertRaises(ValueError):
            send(d, forged(contract, lambda b: b["settings"].update(http_retries=1)))
        self.assertEqual(d.snapshot()["records"], [])

    def test_failed_unknown_attempts_retain_reservation_stop_and_never_retry(self):
        for outcome in ["429", "529", "timeout", "unknown_commit"]:
            contract, d = fixture(); approve(d, contract)
            result = send(d, contract, outcome=outcome)
            self.assertEqual(result["fake_records"], 0 if outcome == "unknown_commit" else 1)
            self.assertEqual(result["reserved_conditional_usd"], "0.458752")
            with self.subTest(outcome=outcome), self.assertRaisesRegex(ValueError, "stops_run"):
                send(d, contract, call_id="large_slab-1:classify")
            self.assertEqual(len(d.snapshot()["records"]), 1)

    def test_simultaneous_duplicate_dispatch_records_exactly_once_locally(self):
        contract, d = fixture(); approve(d, contract)
        start = threading.Barrier(8)
        def attempt(_):
            start.wait()
            try:
                return send(d, contract)["fake_records"]
            except ValueError:
                return 0
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt, range(8)))
        self.assertEqual(sum(results), 1)
        self.assertEqual(len(d.snapshot()["records"]), 1)
        self.assertFalse(d.snapshot()["production_claim_window_closed"])

    def test_simultaneous_all_calls_preserve_atomic_budget_and_count(self):
        contract, d = fixture(); approve(d, contract)
        calls = validate_local_trial_contract(contract)["calls"]
        start = threading.Barrier(12)
        def attempt(call):
            start.wait()
            return send(d, contract, call_id=call["call_id"])["fake_records"]
        with ThreadPoolExecutor(max_workers=12) as pool:
            self.assertEqual(sum(pool.map(attempt, calls)), 12)
        self.assertEqual(len(d.snapshot()["records"]), 12)

    def test_cancel_wins_lock_before_waiting_dispatch(self):
        contract, d = fixture(); approve(d, contract)
        waiting = threading.Event()
        def attempt():
            waiting.set()
            try:
                send(d, contract)
            except ValueError as error:
                return str(error)
            return "unexpected_success"
        # Holding this internal fixture lock provides deterministic scheduling,
        # not a production cancellation/HTTP integration test.
        with ThreadPoolExecutor(max_workers=1) as pool:
            with d._lock:
                future = pool.submit(attempt)
                self.assertTrue(waiting.wait(2))
                d.revoke_fixture()
            self.assertIn("revoked", future.result(timeout=2))
        self.assertEqual(d.snapshot()["records"], [])

    def test_dispatch_wins_then_cancel_cannot_recall_prior_record(self):
        contract, d = fixture(); approve(d, contract)
        send(d, contract)
        d.revoke_fixture()
        self.assertEqual(len(d.snapshot()["records"]), 1)
        with self.assertRaisesRegex(ValueError, "revoked"):
            send(d, contract, call_id="large_slab-1:classify")

    def test_snapshot_is_detached_and_real_dispatch_stays_denied_for_fixture(self):
        contract, d = fixture(); approve(d, contract)
        send(d, contract)
        snapshot = d.snapshot(); snapshot["records"].clear()
        self.assertEqual(len(d.snapshot()["records"]), 1)
        with self.assertRaisesRegex(ValueError, "synthetic_fixture_not_real_authorization"):
            require_live_dispatch(contract, now=NOW)


if __name__ == "__main__":
    unittest.main()
