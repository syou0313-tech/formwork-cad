"""Fixed synthetic preparation; DB cases require the disposable internal runner."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from uuid import uuid4
import pytest
import pytest_asyncio

from src.services.prepared_fake_request import (
    FIXTURE_SOURCES, MOCK_CAP, PreparedFakeRequest, prepare_fake_request,
    bind_prepared_contract, replay_prepared_fake,
)
from src.services.import_harness_contract import canonical_json, canonical_digest
from src.services.ai_usage_budget import RateManifest
from src.services.persistent_ai_budget import _rate
from src.services.preflight_dispatch import PreflightDispatchBudgetService
from src.db.models import ImportSession, SyntheticDispatchApproval
from test_offline_comparison_adapters import configurations
from test_drawing_correspondence_harness import persistent_correspondence, persist


def inputs(manifest=None):
    manifest = manifest or [dict(document_id=str(i), source_sha256=hashlib.sha256(b).hexdigest(),
        page_count=1, revision_id="synthetic-r1", scope_id="synthetic-s1") for i,b in enumerate(FIXTURE_SOURCES)]
    budget = dict(currency="USD", total_limit="4", per_attempt_limit="1", max_attempts=4,
                  rate_sha256=canonical_digest(_rate(RateManifest("fixed-v1", "mock-v1", Decimal(1), Decimal(2)))))
    return dict(source_manifest=deepcopy(manifest), source_snapshots=FIXTURE_SOURCES,
        render_plan=[dict(document_id=s["document_id"], page=page, width=64, height=64,
                         dpi=200, rotation=0, renderer="fixed_mock_not_pdf_render",
                         tiles=[[0,0,32,32],[32,0,64,32],[0,32,32,64],[32,32,64,64]])
                     for s in manifest for page in range(1,s["page_count"]+1)],
        model_cap=deepcopy(MOCK_CAP), cost_plan=dict(kind="synthetic_fixture",budget=budget,
                                                   planned_attempts=4,upper_bound="1"))


def bound(data):
    prepared = prepare_fake_request(**data)
    configs = configurations()
    for config in configs.values():
        config.update(source_manifest=data["source_manifest"], budget=data["cost_plan"]["budget"],
                      model=dict(provider="mock",model_snapshot="mock-v1",parameters={}))
    return prepared, bind_prepared_contract(prepared, configs)


def test_snapshot_detached_and_transitively_bound():
    data = inputs(); prepared, contract = bound(data)
    assert all(c["preprocessing_sha256"] == prepared.digest for c in contract["configurations"].values())
    digest = prepared.digest
    data["render_plan"][0]["tiles"].clear()
    assert prepared.digest == digest
    assert prepared.source_snapshots == FIXTURE_SOURCES
    assert b"fixed-synthetic-render" not in prepared.canonical_body


@pytest.mark.parametrize("change", ["bytes", "mutable_bytes", "hash", "missing_source", "missing_page", "partial", "oversize", "duplicate", "unknown_cap", "bool_cap", "unknown_cost", "over_cost", "over_attempt", "real_renderer"])
def test_preparation_fails_closed(change):
    data = inputs()
    if change == "bytes": data["source_snapshots"] = (b"actual document bytes", FIXTURE_SOURCES[1])
    elif change == "mutable_bytes": data["source_snapshots"] = tuple(bytearray(x) for x in FIXTURE_SOURCES)
    elif change == "hash": data["source_manifest"][0]["source_sha256"] = "0"*64
    elif change == "missing_source": data["source_manifest"].pop()
    elif change == "missing_page": data["render_plan"].pop()
    elif change == "partial": data["render_plan"][0]["tiles"].pop()
    elif change == "oversize": data["render_plan"][0]["tiles"] = [[0,0,64,64]]
    elif change == "duplicate": data["render_plan"][0]["tiles"].append([0,0,32,32])
    elif change == "unknown_cap": data["model_cap"]["max_width"] = None
    elif change == "bool_cap": data["render_plan"][0]["tiles"][0][0] = False
    elif change == "unknown_cost": data["cost_plan"]["upper_bound"] = "NaN"
    elif change == "over_cost": data["cost_plan"]["upper_bound"] = "1.01"
    elif change == "over_attempt": data["cost_plan"]["planned_attempts"] = 5
    else: data["render_plan"][0]["renderer"] = "actual_pdf"
    with pytest.raises(ValueError): prepare_fake_request(**data)


def test_self_consistent_snapshot_edit_cannot_use_old_contract():
    data = inputs(); old, contract = bound(data)
    data["render_plan"][0]["tiles"] = [[0,0,32,32],[32,0,64,32],[0,32,32,64],[32,32,64,64],[16,16,32,32]]
    new = prepare_fake_request(**data)
    assert old.digest != new.digest
    assert bind_prepared_contract(new, contract["configurations"]) != contract


@pytest.mark.parametrize("field", ["snapshots", "mock_payload", "extra"])
def test_forged_body_is_rebuilt_not_trusted(field):
    prepared, contract = bound(inputs()); body = json.loads(prepared.canonical_body)
    if field == "snapshots": body[field][0]["size_bytes"] += 1
    elif field == "mock_payload": body[field]["image_sha256"] = "0"*64
    else: body[field] = "untrusted"
    forged = PreparedFakeRequest(canonical_json(body), FIXTURE_SOURCES)
    with pytest.raises(ValueError, match="prepared_snapshot_changed"):
        bind_prepared_contract(forged, contract["configurations"])


@pytest_asyncio.fixture
async def prepared_env(persistent_correspondence):
    env = persistent_correspondence
    await persist(env)
    prepared, contract = bound(inputs(env["request"]["source_manifest"]))
    service = PreflightDispatchBudgetService(env["factory"], correspondence=env["service"],
        actor_id=env["ctx"]["actor_id"], dispatch_contract_digest=contract["contract_digest"],
        source_manifest=env["request"]["source_manifest"], synthetic_only=True)
    created = await service.create(budget_id=uuid4(), session_id=env["ctx"]["session_id"],
        organization_id=env["ctx"]["organization_id"], authorization_id="prepared-fixture-"+uuid4().hex,
        provider="mock",rate=RateManifest("fixed-v1","mock-v1",Decimal(1),Decimal(2)),
        total_limit=Decimal(4),per_attempt_limit=Decimal(1),max_attempts=4)
    ctx = {**created, "organization_id":env["ctx"]["organization_id"]}
    async with env["factory"]() as db:
        row = await db.get(ImportSession,env["ctx"]["session_id"])
        generation = row.extraction_metadata["harness"]["generation"]
        digest = row.extraction_metadata["correspondence"]["content_digest"]
    approval = dict(**ctx,expected_generation=generation, expected_correspondence_digest=digest,
        expected_dispatch_contract_digest=contract["contract_digest"],
        expires_at=datetime.now(timezone.utc)+timedelta(hours=1),evidence="synthetic-fixture-explicit")
    return dict(env=env,service=service,ctx=ctx,prepared=prepared,contract=contract,approval=approval)


async def replay(e, **overrides):
    args = dict(prepared=e["prepared"], service=e["service"],budget_context=e["ctx"],
                contract=e["contract"],method="current_bulk",attempt_id="a",request_id="r",outcome="success")
    args.update(overrides)
    return await replay_prepared_fake(**args)


@pytest.mark.asyncio
async def test_prepared_digest_reaches_committed_recorder(prepared_env):
    e = prepared_env
    await e["service"].create_fixture_approval(**e["approval"])
    result = await replay(e)
    assert result["mock_calls"] == 1 and result["provider_calls"] == 0
    assert result["prepared_digest"] == e["prepared"].digest
    record = next(x for x in result["trace"] if x["event"] == "fixed_local_http_record")
    assert record["payload_digest"] == result["payload_digest"]
    attempt = (await e["service"].snapshot(**e["ctx"]))["attempts"][0]
    assert attempt["payload_sha256"] == record["payload_digest"]
    assert not result["real_render_verified"] and result["actual_billed_usd"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["unapproved", "source", "revoked", "expired", "prepared"])
async def test_prepared_gate_rejects_before_reservation(prepared_env, change):
    e = prepared_env
    if change != "unapproved": await e["service"].create_fixture_approval(**e["approval"])
    if change == "source": e["env"]["paths"][1].write_bytes(b"synthetic replacement")
    elif change == "revoked":
        await e["service"].revoke_fixture_approval(authorization_id=e["ctx"]["binding"]["authorization_id"],organization_id=e["ctx"]["organization_id"])
    elif change == "expired":
        from sqlalchemy import select
        async with e["env"]["factory"]() as db, db.begin():
            row = await db.scalar(select(SyntheticDispatchApproval).where(SyntheticDispatchApproval.authorization_id==e["ctx"]["binding"]["authorization_id"]))
            row.expires_at = datetime.now(timezone.utc)-timedelta(seconds=1)
    elif change == "prepared":
        data = inputs(e["env"]["request"]["source_manifest"])
        data["render_plan"][0]["tiles"].append([16,16,32,32])
        e["prepared"] = prepare_fake_request(**data)
    with pytest.raises(ValueError): await replay(e)
    assert (await e["service"].snapshot(**e["ctx"]))["attempts"] == []
