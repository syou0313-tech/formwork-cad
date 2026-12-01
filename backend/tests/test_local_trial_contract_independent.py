"""Independent checks: literal inputs, synthetic bytes and no producer test helpers.

These tests prove only the offline and fixed-recorder boundary. They do not
exercise a real provider, real authorization, customer-file upload or database.
"""
import ast
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import inspect
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from src.services import local_trial_contract as trial

START = datetime(2026, 11, 9, 12, 0, 0, 123456, tzinfo=timezone.utc)
END = START + timedelta(seconds=5)
ORG = "00000000-0000-4000-8000-000000000001"
ACTOR = "00000000-0000-4000-8000-000000000002"
CALL = "large_foundation-0:extract"
OTHER = "large_slab-1:classify"


def real_inputs():
    return dict(source_refs={"large_foundation": "/never-read/foundation.pdf", "large_slab": "/never-read/slab.pdf"},
                roi_refs={"large_foundation-0": "/never-read/foundation0.png", "large_foundation-1": "/never-read/foundation1.png",
                          "large_slab-0": "/never-read/slab0.png", "large_slab-1": "/never-read/slab1.png"},
                organization_id=ORG, actor_id=ACTOR, created_at=START, expires_at=END)


def fixture():
    contract = trial.fixed_fixture_contract(created_at=START, expires_at=END)
    dispatcher = trial.FixedFixtureDispatcher(contract, now=START)
    dispatcher.approve_fixture(contract_digest=contract.digest, organization_id=ORG, actor_id=ACTOR)
    return contract, dispatcher


def replay(dispatcher, contract, call=CALL, outcome="success"):
    return dispatcher.replay(contract=contract, call_id=call, organization_id=ORG, actor_id=ACTOR, outcome=outcome)


def changed(contract, mutate):
    body = json.loads(contract.canonical_body)
    mutate(body)
    blob = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()
    return trial.LocalTrialContract(blob, hashlib.sha256(blob).hexdigest())


class IndependentLocalTrialSafetyTests(unittest.TestCase):
    def test_preparation_and_validation_never_read_paths(self):
        with patch.object(Path, "open", side_effect=AssertionError("must not read")), \
             patch.object(Path, "is_file", side_effect=AssertionError("must not stat")):
            contract = trial.prepare_local_trial_contract(**real_inputs())
            body = trial.validate_local_trial_contract(contract)
            self.assertEqual(body["currently_permitted_scope"], "local_offline_preparation_only")
            with self.assertRaisesRegex(ValueError, "live_dispatch_blocked"):
                trial.require_live_dispatch(contract, now=START)

    def test_complete_identity_and_inspection_claims_are_not_consent(self):
        contract = trial.prepare_local_trial_contract(**real_inputs())
        claims = [
            lambda b: b["authorization"].update(status="approved", evidence_id="user-said-proceed", real_identity_verified=True),
            lambda b: b["settings"].update(input_total_tokens_proposed_cap=1000000, input_bound_proven=True),
            lambda b: b["settings"].update(provider_payload_serialization_verified=True),
            lambda b: b["budget"].update(candidate_api_subtotal_limit="100", guaranteed_upper_bound=True),
            lambda b: b.update(real_transport_available=True, real_approval_api_available=True),
            lambda b: b.update(post_claim_atomic_revocation_available=True),
            lambda b: b["requested_scope"].update(quantity_adoption=True),
        ]
        for number, claim in enumerate(claims):
            with self.subTest(claim=number), self.assertRaises(ValueError):
                trial.require_live_dispatch(changed(contract, claim), now=START)
        blockers = trial.live_dispatch_blockers(contract, now=START)
        self.assertIn("input_16384_upper_bound_unproven", blockers)
        self.assertIn("real_transport_unimplemented", blockers)
        self.assertIn("real_approval_identity_api_unimplemented", blockers)

    def test_input_and_validation_views_cannot_change_frozen_bytes(self):
        inputs = real_inputs()
        contract = trial.prepare_local_trial_contract(**inputs)
        old = contract.canonical_body, contract.digest
        inputs["roi_refs"]["large_foundation-0"] = "/different/file.png"
        body = trial.validate_local_trial_contract(contract)
        body["authorization"]["real_identity_verified"] = True
        body["calls"].clear()
        body["settings"]["history"].append("injected old candidate")
        self.assertEqual((contract.canonical_body, contract.digest), old)
        self.assertEqual(len(trial.validate_local_trial_contract(contract)["calls"]), 12)
        self.assertEqual(hashlib.sha256(contract.canonical_body).hexdigest(), contract.digest)

    def test_invalid_envelope_and_json_forms_fail_closed(self):
        contract = trial.prepare_local_trial_contract(**real_inputs())
        blobs = [b"null", b"[]", b"{}", b"[true]", b"not-json", b"\xff", b" " * 100001]
        for blob in blobs:
            with self.subTest(blob=blob[:10]), self.assertRaises(ValueError):
                trial.validate_local_trial_contract(trial.LocalTrialContract(blob, hashlib.sha256(blob).hexdigest()))
        with self.assertRaises(ValueError):
            trial.validate_local_trial_contract(replace(contract, canonical_body=memoryview(contract.canonical_body)))
        with self.assertRaises(ValueError):
            trial.validate_local_trial_contract(replace(contract, content_sha256="0" * 64))

    def test_network_references_rejected_before_any_path_access(self):
        values = [r"\\server\share\drawing.png", "//server/share/drawing.png", "https://host/drawing.png", "file://host/drawing.png"]
        values.extend(["/" + chr(92) + "server/share/drawing.png", "/" + chr(92) + "?/UNC/server/share/drawing.png"])
        for value in values:
            inputs = real_inputs(); inputs["roi_refs"]["large_slab-1"] = value
            with self.subTest(value=value), patch.object(Path, "open", side_effect=AssertionError("must not access")), self.assertRaises(ValueError):
                trial.prepare_local_trial_contract(**inputs)

    def test_fake_expiry_must_be_explicit(self):
        with self.assertRaises(ValueError):
            trial.fixed_fixture_contract(created_at=START, expires_at=None)

    def test_same_length_wrong_hash_and_symlink_fail_without_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            file = root / "wrong-synthetic.pdf"
            payload = b"x" * 798250
            file.write_bytes(payload)
            inputs = real_inputs(); inputs["source_refs"]["large_foundation"] = str(file)
            contract = trial.prepare_local_trial_contract(**inputs)
            with self.assertRaisesRegex(ValueError, "local_bytes_changed"):
                trial.inspect_local_references(contract)
            self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), hashlib.sha256(payload).hexdigest())
            link = root / "symlink.pdf"
            link.symlink_to(file)
            inputs["source_refs"]["large_foundation"] = str(link)
            with self.assertRaisesRegex(ValueError, "regular_local_file_required"):
                trial.inspect_local_references(trial.prepare_local_trial_contract(**inputs))

    def test_timezone_normalization_and_subsecond_expiry(self):
        offset = timezone(timedelta(hours=9))
        contract = trial.fixed_fixture_contract(created_at=START.astimezone(offset), expires_at=END.astimezone(offset))
        reference = trial.fixed_fixture_contract(created_at=START, expires_at=END)
        self.assertEqual(contract, reference)
        dispatcher = trial.FixedFixtureDispatcher(contract, now=END-timedelta(microseconds=1))
        dispatcher.approve_fixture(contract_digest=contract.digest, organization_id=ORG, actor_id=ACTOR)
        self.assertEqual(replay(dispatcher, contract)["fake_records"], 1)
        dispatcher.advance_fixture_time(END)
        with self.assertRaisesRegex(ValueError, "expired"):
            replay(dispatcher, contract, call=OTHER)

    def test_not_yet_valid_and_clock_reversal_are_rejected(self):
        contract = trial.fixed_fixture_contract(created_at=START, expires_at=END)
        dispatcher = trial.FixedFixtureDispatcher(contract, now=START-timedelta(microseconds=1))
        dispatcher.approve_fixture(contract_digest=contract.digest, organization_id=ORG, actor_id=ACTOR)
        with self.assertRaises(ValueError):
            replay(dispatcher, contract)
        dispatcher.advance_fixture_time(START)
        with self.assertRaisesRegex(ValueError, "cannot_reverse"):
            dispatcher.advance_fixture_time(START-timedelta(microseconds=1))
        self.assertEqual(dispatcher.snapshot()["records"], [])

    def test_waiting_dispatch_observes_last_moment_expiry_or_source_change(self):
        for change in ("expire", "source", "image", "revoke"):
            contract, dispatcher = fixture()
            queued = threading.Event()
            def waiting_send():
                queued.set()
                try:
                    replay(dispatcher, contract)
                except ValueError as error:
                    return str(error)
                return "unexpected_record"
            with self.subTest(change=change), ThreadPoolExecutor(max_workers=1) as pool:
                with dispatcher._lock:
                    pending = pool.submit(waiting_send)
                    self.assertTrue(queued.wait(2))
                    if change == "expire": dispatcher.advance_fixture_time(END)
                    elif change == "revoke": dispatcher.revoke_fixture()
                    else: dispatcher.replace_fixture_bytes(kind=change, index=1)
                error = pending.result(timeout=2)
                self.assertNotEqual(error, "unexpected_record")
                self.assertEqual(dispatcher.snapshot()["records"], [])

    def test_unknown_attempt_wins_before_waiting_different_call(self):
        contract, dispatcher = fixture()
        queued = threading.Event()
        def waiting_send():
            queued.set()
            try:
                replay(dispatcher, contract, call=OTHER)
            except ValueError as error:
                return str(error)
            return "unexpected_record"
        with ThreadPoolExecutor(max_workers=1) as pool:
            with dispatcher._lock:
                pending = pool.submit(waiting_send)
                self.assertTrue(queued.wait(2))
                result = replay(dispatcher, contract, outcome="unknown_commit")
            self.assertIn("unknown_outcome_stops_run", pending.result(timeout=2))
        self.assertEqual(result["fake_records"], 0)
        records = dispatcher.snapshot()["records"]
        self.assertEqual(len(records), 1)
        self.assertEqual(Decimal(records[0]["reserved_conditional_usd"]), Decimal("0.458752"))
        self.assertIsNone(records[0]["actual_billed_usd"])

    def test_revocation_before_approval_cannot_be_cleared_by_approval(self):
        contract = trial.fixed_fixture_contract(created_at=START, expires_at=END)
        dispatcher = trial.FixedFixtureDispatcher(contract, now=START)
        dispatcher.revoke_fixture()
        dispatcher.approve_fixture(contract_digest=contract.digest, organization_id=ORG, actor_id=ACTOR)
        with self.assertRaisesRegex(ValueError, "revoked"):
            replay(dispatcher, contract)
        self.assertEqual(dispatcher.snapshot()["records"], [])

    def test_dispatch_return_and_snapshot_cannot_rewrite_reservation(self):
        contract, dispatcher = fixture()
        result = replay(dispatcher, contract)
        result.update(reserved_conditional_usd="0", real_authorized=True, call_id=OTHER)
        snapshot = dispatcher.snapshot()
        snapshot["records"][0]["reserved_conditional_usd"] = "0"
        snapshot["records"].append({"call_id": OTHER})
        original = dispatcher.snapshot()["records"]
        self.assertEqual(len(original), 1)
        self.assertEqual(original[0]["call_id"], CALL)
        self.assertEqual(original[0]["reserved_conditional_usd"], "0.458752")
        self.assertIs(original[0]["real_authorized"], False)
        with self.assertRaisesRegex(ValueError, "attempt_already_claimed"):
            replay(dispatcher, contract)

    def test_parallel_duplicates_have_one_record_for_this_instance(self):
        contract, dispatcher = fixture()
        ready = threading.Barrier(6)
        def attempt(_):
            ready.wait(timeout=3)
            try:
                return replay(dispatcher, contract)["fake_records"]
            except ValueError as error:
                self.assertIn("attempt_already_claimed", str(error))
                return 0
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sum(pool.map(attempt, range(6))), 1)
        self.assertEqual(len(dispatcher.snapshot()["records"]), 1)

    def test_second_instance_demonstrates_no_durable_or_process_wide_idempotency(self):
        contract, first = fixture()
        same_contract, second = fixture()
        self.assertEqual(contract, same_contract)
        self.assertEqual(replay(first, contract)["fake_records"], 1)
        self.assertEqual(replay(second, same_contract)["fake_records"], 1)
        self.assertFalse(first.snapshot()["production_claim_window_closed"])
        self.assertFalse(second.snapshot()["production_claim_window_closed"])
        # This is the documented limit, not production duplicate-send acceptance.
        first.revoke_fixture()
        self.assertEqual(replay(second, same_contract, call=OTHER)["fake_records"], 1)

    def test_real_contract_and_real_markers_never_enter_fixture_dispatcher(self):
        real = trial.prepare_local_trial_contract(**real_inputs())
        with self.assertRaisesRegex(ValueError, "fixed_fixture_only"):
            trial.FixedFixtureDispatcher(real, now=START)
        contract, dispatcher = fixture()
        mutations = [lambda b: b.update(profile="real_local_references_only"),
                     lambda b: b["rois"][0].update(content_kind="png_reference"),
                     lambda b: b["rois"][0].update(png_byte_sha256="a83c564f8cb3b8a6a46bc683733b8a0fdb2aa136a731ece0e1c33bf567e05003"),
                     lambda b: b["roi_refs"].update({"large_foundation-0": "/real/customer.png"})]
        for number, mutate in enumerate(mutations):
            with self.subTest(mutation=number), self.assertRaises(ValueError):
                replay(dispatcher, changed(contract, mutate))
        self.assertEqual(dispatcher.snapshot()["records"], [])

    def test_literal_call_graph_cost_and_results_remain_conditional(self):
        contract, dispatcher = fixture()
        expected = [f"{source}-{roi}:{stage}" for source in ("large_foundation", "large_slab")
                    for roi in (0, 1) for stage in ("extract", "independent_reread", "classify")]
        body = trial.validate_local_trial_contract(contract)
        self.assertEqual([call["call_id"] for call in body["calls"]], expected)
        total = Decimal(0)
        for call in expected:
            record = replay(dispatcher, contract, call=call)
            cap = Decimal("0.053248") if call.endswith(":classify") else Decimal("0.458752")
            self.assertEqual(Decimal(record["reserved_conditional_usd"]), cap)
            total += cap
            self.assertEqual(record["provider_calls"], 0)
            self.assertIs(record["real_authorized"], False)
            self.assertIsNone(record["actual_billed_usd"])
        self.assertEqual(total, Decimal("3.883008"))
        self.assertFalse(body["budget"]["guaranteed_upper_bound"])
        self.assertFalse(body["settings"]["input_bound_proven"])
        self.assertIsNone(body["budget"]["invoice_total_limit"])
        with self.assertRaises(ValueError):
            trial.require_live_dispatch(contract, now=START)

    def test_public_surface_has_no_transport_or_live_provider_dependency(self):
        source = inspect.getsource(trial)
        tree = ast.parse(source)
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import): imports.update(x.name for x in node.names)
            if isinstance(node, ast.ImportFrom): imports.add(node.module)
        self.assertEqual(imports, {"dataclasses", "datetime", "decimal", "hashlib", "json", "pathlib", "threading", "uuid"})
        self.assertEqual(set(inspect.signature(trial.FixedFixtureDispatcher.replay).parameters),
                         {"self", "contract", "call_id", "organization_id", "actor_id", "outcome"})
        self.assertNotIn("transport", inspect.signature(trial.FixedFixtureDispatcher).parameters)
        self.assertFalse(any(isinstance(node, (ast.AsyncFunctionDef, ast.Await)) for node in ast.walk(tree)))


if __name__ == "__main__":
    unittest.main()
