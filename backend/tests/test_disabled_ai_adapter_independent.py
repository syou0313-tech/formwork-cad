"""Independent adversarial adapter checks; fixed bytes and isolated DB only.

Producer fixtures are used only for DB construction. Expected reservations,
mutations and safety conclusions below are independently specified.
"""
import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import inspect
import json
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from src.db.models import AIBudget, AIBudgetAttempt, SyntheticDispatchApproval
from src.services import disabled_ai_adapter as adapter
from src.services import local_trial_contract as trial

START = datetime(2026, 11, 9, tzinfo=timezone.utc)
END = START + timedelta(days=1)
ORG = UUID("00000000-0000-4000-8000-000000000051")
ACTOR = UUID("00000000-0000-4000-8000-000000000052")
CALL = "large_foundation-0:extract"
SECOND = "large_slab-1:independent_reread"
SOURCE_BYTES = (b"fixed local trial source zero\n", b"fixed local trial source one\n")


def inputs():
    return dict(contract=trial.fixed_fixture_contract(created_at=START, expires_at=END),
        organization_id=ORG, actor_id=ACTOR,
        source_manifest=[dict(document_id=str(UUID(int=100 + i)),
            source_sha256=hashlib.sha256(blob).hexdigest(), page_count=1,
            revision_id="independent-revision", scope_id="independent-scope")
            for i, blob in enumerate(SOURCE_BYTES)])


def changed_contract(contract, mutate):
    body = json.loads(contract.canonical_body)
    mutate(body)
    blob = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()
    return trial.LocalTrialContract(blob, hashlib.sha256(blob).hexdigest())


@pytest.mark.parametrize("mutation", ["model", "prompt", "roi", "scope", "retry", "cost_proof", "approval", "image_hash"])
def test_independent_contract_settings_and_scope_cannot_be_resealed(mutation):
    data = inputs()
    def mutate(body):
        if mutation == "model": body["settings"]["stages"][0]["model"] = "different-model"
        elif mutation == "prompt": body["settings"]["system"] += " changed"
        elif mutation == "roi": body["rois"][0]["pixel_bbox"][2] += 1
        elif mutation == "scope": body["requested_scope"]["full_pages"] = True
        elif mutation == "retry": body["settings"]["http_retries"] = 1
        elif mutation == "cost_proof": body["budget"]["guaranteed_upper_bound"] = True
        elif mutation == "approval": body["authorization"]["status"] = "approved"
        else: body["rois"][0]["png_byte_sha256"] = "a" * 64
    data["contract"] = changed_contract(data["contract"], mutate)
    with pytest.raises(ValueError): adapter.prepare_disabled_fixture(**data)


@pytest.mark.parametrize("mutation", ["duplicate", "swapped", "bytes", "page_bool", "extra_page", "scope_blank", "extra_key", "identity_string"])
def test_independent_manifest_and_identity_are_not_caller_assertions(mutation):
    data = inputs()
    manifest = data["source_manifest"]
    if mutation == "duplicate": manifest[1]["document_id"] = manifest[0]["document_id"]
    elif mutation == "swapped": manifest.reverse()
    elif mutation == "bytes": manifest[0]["source_sha256"] = "a" * 64
    elif mutation == "page_bool": manifest[0]["page_count"] = True
    elif mutation == "extra_page": manifest[0]["page_count"] = 2
    elif mutation == "scope_blank": manifest[0]["scope_id"] = " "
    elif mutation == "extra_key": manifest[0]["ready"] = True
    else: data["actor_id"] = str(ACTOR)
    with pytest.raises(ValueError): adapter.prepare_disabled_fixture(**data)


def test_independent_frozen_bytes_and_views_do_not_accept_replacement():
    data = inputs()
    prepared = adapter.prepare_disabled_fixture(**data)
    original = prepared.canonical_body, prepared.digest
    data["source_manifest"][0]["scope_id"] = "caller-changed"
    assert (prepared.canonical_body, prepared.digest) == original
    assert prepared.source_snapshots == SOURCE_BYTES
    for modified in (
        replace(prepared, source_snapshots=(b"customer bytes", prepared.source_snapshots[1])),
        replace(prepared, image_snapshots=(b"PNG bytes",) + prepared.image_snapshots[1:]),
        replace(prepared, canonical_body=bytearray(prepared.canonical_body)),
    ):
        with pytest.raises(ValueError): adapter._validated(modified)


def test_independent_prepared_identity_and_settings_changes_are_bound():
    original = adapter.prepare_disabled_fixture(**inputs())
    for key, value in (("organization_id", str(uuid4())), ("actor_id", str(uuid4())),
                       ("provider", "anthropic"), ("total_limit", "999"),
                       ("real_authorization", True), ("transport", "network")):
        body = json.loads(original.canonical_body)
        body[key] = value
        forged = replace(original, canonical_body=json.dumps(body, sort_keys=True, separators=(",", ":")).encode())
        # A new identity is a new immutable fixture, not the old approval. Its
        # digest must differ even when the fixture shape itself is valid.
        if key in {"organization_id", "actor_id"}:
            assert forged.digest != original.digest
        else:
            with pytest.raises(ValueError): adapter._validated(forged)


def test_independent_real_and_fixture_dispatch_always_refuse_before_io():
    data = inputs()
    real = trial.prepare_local_trial_contract(
        source_refs={"large_foundation": "/never-read/foundation.pdf", "large_slab": "/never-read/slab.pdf"},
        roi_refs={"large_foundation-0": "/never-read/a.png", "large_foundation-1": "/never-read/b.png",
                  "large_slab-0": "/never-read/c.png", "large_slab-1": "/never-read/d.png"},
        organization_id=str(ORG), actor_id=str(ACTOR), created_at=START, expires_at=END)
    with patch.object(Path, "open", side_effect=AssertionError("No file access")), \
         patch.object(Path, "is_file", side_effect=AssertionError("No file stat")):
        for contract in (real, data["contract"]):
            with pytest.raises(ValueError, match="live_dispatch_blocked"):
                adapter.dispatch_real(contract=contract, now=START)
        data["contract"] = real
        with pytest.raises(ValueError, match="FIXED_SYNTHETIC_ONLY"):
            adapter.prepare_disabled_fixture(**data)


def test_independent_adapter_has_no_network_or_credential_dependency():
    import ast
    tree = ast.parse(inspect.getsource(adapter))
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported.update(alias.name for n in ast.walk(tree) if isinstance(n, ast.Import) for alias in n.names)
    forbidden = ("httpx", "requests", "urllib", "socket", "anthropic", "google", "openai", "src.config")
    assert not any(name.startswith(forbidden) for name in imported)
    assert "transport" not in inspect.signature(adapter.DisabledAIAdapter).parameters


from test_disabled_ai_adapter import disabled_env  # construction only, no producer assertions


async def run(e, *, chosen=CALL, outcome="success", instance=None, context=None):
    return await (instance or e["adapter"]).replay_fixture(
        budget_context=context or e["ctx"], call_id=chosen, outcome=outcome)


def restarted(e, prepared=None):
    return adapter.DisabledAIAdapter(e["factory"], correspondence=e["correspondence"],
                                     prepared=prepared or e["prepared"])


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["actor", "scope", "revision", "document"])
async def test_independent_new_fixture_identity_cannot_reuse_previous_approval(disabled_env, change):
    e = disabled_env
    await e["adapter"].create_fixture_approval(**e["approval"])
    body = json.loads(e["prepared"].canonical_body)
    manifest = body["source_manifest"]
    actor = UUID(body["actor_id"])
    if change == "actor": actor = uuid4()
    elif change == "scope": manifest[1]["scope_id"] = "different-scope"
    elif change == "revision": manifest[1]["revision_id"] = "different-revision"
    else: manifest[1]["document_id"] = str(uuid4())
    prepared = adapter.prepare_disabled_fixture(contract=e["prepared"].contract,
        source_manifest=manifest, organization_id=e["ctx"]["organization_id"], actor_id=actor)
    assert prepared.digest != e["prepared"].digest
    with pytest.raises(ValueError): await run(e, instance=restarted(e, prepared))
    assert (await e["adapter"].snapshot(**e["ctx"]))["attempts"] == []


@pytest.mark.asyncio
async def test_independent_replaced_source_between_reservation_and_claim_is_held(disabled_env, monkeypatch):
    e = disabled_env
    await e["adapter"].create_fixture_approval(**e["approval"])
    reserve = e["adapter"]._service.reserve
    async def then_replace(**kwargs):
        result = await reserve(**kwargs)
        e["paths"][1].write_bytes(b"independent changed bytes")
        return result
    monkeypatch.setattr(e["adapter"]._service, "reserve", then_replace)
    records = []
    monkeypatch.setattr(adapter, "fixed_http_record", lambda **kw: records.append(kw))
    with pytest.raises(ValueError): await run(e)
    snapshot = await e["adapter"].snapshot(**e["ctx"])
    assert records == []
    assert snapshot["reserved_usd"] == Decimal("1")
    assert snapshot["attempts"][0]["state"] == "reserved"
    assert snapshot["actual_billed_usd"] is None


@pytest.mark.asyncio
async def test_independent_caller_context_mutation_during_await_is_detached(disabled_env, monkeypatch):
    e = disabled_env
    await e["adapter"].create_fixture_approval(**e["approval"])
    original_context = deepcopy(e["ctx"])
    reserve = e["adapter"]._service.reserve
    async def then_mutate(**kwargs):
        result = await reserve(**kwargs)
        e["ctx"]["binding"]["provider"] = "caller-attempted-network"
        return result
    monkeypatch.setattr(e["adapter"]._service, "reserve", then_mutate)
    result = await run(e)
    assert result["mock_calls"] == 1 and result["provider_calls"] == 0
    snapshot = await e["adapter"].snapshot(**original_context)
    assert snapshot["committed_upper_bound_usd"] == Decimal("1")
    assert snapshot["known_estimated_subtotal_usd"] == Decimal("0.00014")
    assert snapshot["actual_billed_usd"] is None


@pytest.mark.asyncio
async def test_independent_pending_claim_blocks_different_call_and_timeout_survives_restart(disabled_env, monkeypatch):
    e = disabled_env
    await e["adapter"].create_fixture_approval(**e["approval"])
    claimed, release = asyncio.Event(), asyncio.Event()
    original = e["adapter"]._service.claim
    async def paused_claim(**kwargs):
        result = await original(**kwargs)
        claimed.set()
        await release.wait()
        return result
    monkeypatch.setattr(e["adapter"]._service, "claim", paused_claim)
    first = asyncio.create_task(run(e, outcome="timeout"))
    try:
        await asyncio.wait_for(claimed.wait(), 5)
        with pytest.raises(ValueError, match="UNRESOLVED_ATTEMPT"):
            await asyncio.wait_for(run(e, chosen=SECOND, instance=restarted(e)), 5)
    finally:
        release.set()
    result = await asyncio.wait_for(first, 5)
    assert result["mock_calls"] == 1 and result["provider_calls"] == 0
    again = restarted(e)
    with pytest.raises(ValueError, match="UNRESOLVED_ATTEMPT"):
        await run(e, chosen=SECOND, instance=again)
    snapshot = await again.snapshot(**e["ctx"])
    assert len(snapshot["attempts"]) == 1
    assert snapshot["unknown_held_usd"] == Decimal("1")
    assert snapshot["estimated_total_usd"] is None


@pytest.mark.asyncio
async def test_independent_finish_commit_failure_cannot_repeat_fixed_record(disabled_env, monkeypatch):
    e = disabled_env
    await e["adapter"].create_fixture_approval(**e["approval"])
    records = []
    recorder = adapter.fixed_http_record
    def record(**kwargs):
        records.append(kwargs)
        return recorder(**kwargs)
    def fail_final_commit(session):
        if any(isinstance(row, AIBudgetAttempt) and row.state == "estimated" for row in session.dirty):
            raise RuntimeError("independent simulated commit failure")
    monkeypatch.setattr(adapter, "fixed_http_record", record)
    event.listen(Session, "before_commit", fail_final_commit)
    try:
        with pytest.raises(RuntimeError, match="simulated commit failure"): await run(e)
    finally:
        event.remove(Session, "before_commit", fail_final_commit)
    assert len(records) == 1  # In-memory data record only, not an external send.
    again = restarted(e)
    with pytest.raises(ValueError, match="UNRESOLVED_ATTEMPT"): await run(e, instance=again)
    assert len(records) == 1
    snapshot = await again.snapshot(**e["ctx"])
    assert snapshot["attempts"][0]["state"] == "claimed"
    assert snapshot["unknown_held_usd"] == Decimal("1")
    assert snapshot["actual_billed_usd"] is None


@pytest.mark.asyncio
async def test_independent_approval_revocation_lock_winner_blocks_queued_request(disabled_env, monkeypatch):
    e = disabled_env
    await e["adapter"].create_fixture_approval(**e["approval"])
    records = []
    monkeypatch.setattr(adapter, "fixed_http_record", lambda **kw: records.append(kw))
    async with e["factory"]() as db, db.begin():
        approval = await db.scalar(select(SyntheticDispatchApproval).where(
            SyntheticDispatchApproval.authorization_id == e["ctx"]["binding"]["authorization_id"]).with_for_update())
        approval.revoked_at = datetime.now(timezone.utc)
        queued = asyncio.create_task(run(e))
        await asyncio.sleep(0.05)
        assert not queued.done()
    with pytest.raises(ValueError, match="REVOKED"): await asyncio.wait_for(queued, 5)
    assert records == []
    assert (await e["adapter"].snapshot(**e["ctx"]))["attempts"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["limits", "rate", "unbound_attempt"])
async def test_independent_persisted_budget_corruption_blocks_recorder(disabled_env, monkeypatch, mutation):
    e = disabled_env
    await e["adapter"].create_fixture_approval(**e["approval"])
    async with e["factory"]() as db, db.begin():
        budget = await db.get(AIBudget, e["ctx"]["budget_id"])
        if mutation == "limits": budget.total_limit = Decimal("12.000000000000000000000001")
        elif mutation == "rate":
            binding = deepcopy(budget.binding)
            binding["rate"]["version"] = "tampered-rate"
            budget.binding = binding
        else:
            db.add(AIBudgetAttempt(budget_id=budget.id, attempt_id="foreign-attempt", request_id="foreign-request",
                payload_sha256="f" * 64, upper_bound=Decimal("1"), state="reserved"))
            budget.committed = Decimal("1")
    records = []
    monkeypatch.setattr(adapter, "fixed_http_record", lambda **kw: records.append(kw))
    with pytest.raises(ValueError): await run(e)
    assert records == []
