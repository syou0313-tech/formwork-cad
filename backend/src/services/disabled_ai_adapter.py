"""Non-network adapter: real contracts always fail closed; fixtures stay fixtures.

The durable seam below only accepts built-in non-image bytes. It connects the
local contract, authorized correspondence snapshots, and persistent budget under
DB row locks. No URL/client/key/callback is accepted, and no route installs it.
Claims commit before a second locked validation and fixed data-only recorder.
This is not a production HTTP revocation barrier or immutable real-file store.
"""
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
import hashlib
import json
from uuid import UUID

from sqlalchemy import select, func
from src.db.models import AIBudgetAttempt
from src.services.ai_usage_budget import RateManifest, Usage, rated_cost
from src.services.fake_http_comparison import fixed_http_record, OUTCOMES
from src.services.local_trial_contract import (
    LocalTrialContract, FIXTURE_SOURCES, FIXTURE_IMAGES,
    validate_local_trial_contract, require_live_dispatch,
)
from src.services.persistent_ai_budget import _rate
from src.services.preflight_dispatch import PreflightDispatchBudgetService

FIXTURE_RATE = RateManifest("disabled-fixture-rate-v1", "disabled-fixture-model-v1", Decimal(1), Decimal(2))
FIXTURE_PROVIDER = "disabled-fixed-fixture"


def _require(ok, code):
    if not ok:
        raise ValueError(code)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _sha(value):
    return hashlib.sha256(value).hexdigest()


@dataclass(frozen=True, slots=True)
class PreparedDisabledFixture:
    canonical_body: bytes
    contract: LocalTrialContract
    source_snapshots: tuple
    image_snapshots: tuple

    @property
    def digest(self):
        return _sha(self.canonical_body)


def prepare_disabled_fixture(*, contract, source_manifest, organization_id, actor_id):
    """Construct only synthetic immutable snapshots, never accept customer bytes.

    Contract fixture identities are labels. DB organization/actor are separately
    bound and checked by the existing harness; neither is a real consent grant.
    """
    body = validate_local_trial_contract(contract)
    _require(body["profile"] == "fixed_synthetic_fixture", "FIXED_SYNTHETIC_ONLY")
    _require(isinstance(organization_id, UUID) and isinstance(actor_id, UUID), "DB_UUID_REQUIRED")
    _require(type(source_manifest) is list and len(source_manifest) == 2, "EXACT_SOURCE_MANIFEST_REQUIRED")
    ids = set()
    for index, entry in enumerate(source_manifest):
        _require(type(entry) is dict and set(entry) == {
            "document_id", "source_sha256", "page_count", "revision_id", "scope_id"}, "EXACT_SOURCE_MANIFEST_REQUIRED")
        _require(type(entry["document_id"]) is str and str(UUID(entry["document_id"])) == entry["document_id"], "DOCUMENT_UUID_REQUIRED")
        _require(entry["document_id"] not in ids, "DISTINCT_SOURCES_REQUIRED")
        ids.add(entry["document_id"])
        _require(entry["source_sha256"] == body["sources"][index]["sha256"] == _sha(FIXTURE_SOURCES[index])
                 and type(entry["page_count"]) is int and entry["page_count"] == 1, "FIXTURE_SOURCE_MISMATCH")
        _require(all(type(entry[k]) is str and 0 < len(entry[k]) <= 256 and entry[k].strip()
                     for k in ("revision_id", "scope_id")), "EXPLICIT_SCOPE_REQUIRED")
    envelope = dict(version="disabled-persistent-fixture-v1", contract_sha256=contract.digest,
        organization_id=str(organization_id), actor_id=str(actor_id), source_manifest=source_manifest,
        fixture_source_map=[dict(contract_source=s["id"], document_id=m["document_id"])
                            for s, m in zip(body["sources"], source_manifest)],
        transport="fixed_local_record_only", provider=FIXTURE_PROVIDER, rate=_rate(FIXTURE_RATE),
        total_limit="12", per_attempt_limit="1", max_attempts_per_call=1,
        planned_calls=12, real_authorization=False, real_cost_bound_proven=False)
    return PreparedDisabledFixture(_json(envelope), contract, FIXTURE_SOURCES, FIXTURE_IMAGES)


def _validated(prepared):
    _require(type(prepared) is PreparedDisabledFixture and type(prepared.canonical_body) is bytes
             and len(prepared.canonical_body) <= 20000, "IMMUTABLE_FIXTURE_REQUIRED")
    body = json.loads(prepared.canonical_body)
    rebuilt = prepare_disabled_fixture(contract=prepared.contract, source_manifest=body["source_manifest"],
        organization_id=UUID(body["organization_id"]), actor_id=UUID(body["actor_id"]))
    _require(prepared == rebuilt, "PREPARED_FIXTURE_CHANGED")
    return body, validate_local_trial_contract(prepared.contract)


def dispatch_real(*, contract, now):
    """No DB, source-file, credential, provider or network operation precedes refusal."""
    require_live_dispatch(contract, now=now)


class _FixtureBudget(PreflightDispatchBudgetService):
    def __init__(self, session_factory, *, correspondence, prepared):
        self.prepared = prepared
        body, _ = _validated(prepared)
        super().__init__(session_factory, correspondence=correspondence,
            actor_id=UUID(body["actor_id"]), dispatch_contract_digest=prepared.digest,
            source_manifest=body["source_manifest"], synthetic_only=True)

    def call(self, call_id):
        _, contract = _validated(self.prepared)
        _require(type(call_id) is str, "FIXED_CALL_REQUIRED")
        call = next((c for c in contract["calls"] if c["call_id"] == call_id), None)
        _require(call is not None, "FIXED_CALL_REQUIRED")
        # Outcome is intentionally absent: changing a fake response never creates
        # another permitted attempt or changes the bytes/configuration digest.
        digest = _sha(_json(dict(prepared_digest=self.prepared.digest, call=call,
            image=next(r for r in contract["rois"] if r["id"] == call["roi_id"]))))
        return "disabled-v1:" + call_id, digest

    async def _gate(self, db, budget_id, organization_id, binding):
        body, contract = _validated(self.prepared)
        _require(str(organization_id) == body["organization_id"], "FIXTURE_ORGANIZATION_MISMATCH")
        budget = await PreflightDispatchBudgetService._locked(
            self, db, budget_id, organization_id, binding, active=True)
        _require(binding["provider"] == FIXTURE_PROVIDER and binding["rate"] == _rate(FIXTURE_RATE)
                 and self._limits(budget) == dict(total_limit="12", per_attempt_limit="1", max_attempts=1),
                 "FIXTURE_BUDGET_CHANGED")
        now = await db.scalar(select(func.clock_timestamp()))
        _require(datetime.fromisoformat(contract["created_at"]) <= now < datetime.fromisoformat(contract["expires_at"]),
                 "FIXTURE_CONTRACT_EXPIRED_OR_NOT_YET_VALID")
        attempts = (await db.scalars(select(AIBudgetAttempt).where(AIBudgetAttempt.budget_id == budget_id))).all()
        allowed = {self.call(c["call_id"])[0]: self.call(c["call_id"])[1] for c in contract["calls"]}
        _require(all(a.attempt_id in allowed and a.request_id == a.attempt_id
                     and a.payload_sha256 == allowed[a.attempt_id] and a.upper_bound == Decimal(1)
                     for a in attempts), "UNBOUND_ATTEMPT_REQUIRES_STOP")
        return budget, attempts

    async def _locked(self, db, budget_id, organization_id, binding, active=False):
        if not active:
            return await super()._locked(db, budget_id, organization_id, binding)
        budget, attempts = await self._gate(db, budget_id, organization_id, binding)
        _require(not any(a.state in {"claimed", "unknown", "overrun"} for a in attempts),
                 "UNRESOLVED_ATTEMPT_REQUIRES_STOP")
        return budget

    async def finish_fixed(self, *, budget_context, call_id, outcome):
        attempt_id, payload_sha256 = self.call(call_id)
        record = None
        async with self.session_factory() as db, db.begin():
            # Approval -> project/session/source -> budget, matching existing gate.
            # Revocation/expiry/source checks run again AFTER claim committed.
            _, attempts = await self._gate(db, **budget_context)
            row = next((a for a in attempts if a.attempt_id == attempt_id), None)
            _require(row is not None and row.state == "claimed", "CLAIM_NOT_AVAILABLE")
            _require(not any(a.attempt_id != attempt_id and a.state in {"claimed", "unknown", "overrun"}
                             for a in attempts), "UNRESOLVED_ATTEMPT_REQUIRES_STOP")
            if outcome != "commit_unknown":
                record = fixed_http_record(outcome=outcome, payload_digest=payload_sha256, attempt_id=attempt_id)
            if outcome == "success":
                usage = Usage(100, 20)
                row.usage = asdict(usage)
                row.estimated = rated_cost(usage, FIXTURE_RATE)
                row.state = "estimated"
            else:
                row.state = "unknown"
        # A result is returned only after commit acknowledgement. A failure or
        # cancellation keeps the already committed claim, no release/retry.
        return record


class DisabledAIAdapter:
    """No real dispatch method or configurable transport. No production API route."""
    def __init__(self, session_factory, *, correspondence, prepared):
        self._prepared = prepared
        self._service = _FixtureBudget(session_factory, correspondence=correspondence, prepared=prepared)

    @property
    def prepared(self):
        return self._prepared

    def _context(self, context):
        _require(type(context) is dict and set(context) == {"budget_id", "organization_id", "binding"}, "EXACT_BUDGET_CONTEXT_REQUIRED")
        body, _ = _validated(self.prepared)
        _require(str(context["organization_id"]) == body["organization_id"], "FIXTURE_ORGANIZATION_MISMATCH")
        return deepcopy(context)

    async def create_fixture_budget(self, *, budget_id, session_id, authorization_id):
        body, _ = _validated(self.prepared)
        organization_id = UUID(body["organization_id"])
        result = await self._service.create(budget_id=budget_id, session_id=session_id,
            organization_id=organization_id, authorization_id=authorization_id,
            provider=FIXTURE_PROVIDER, rate=FIXTURE_RATE, total_limit=Decimal(12),
            per_attempt_limit=Decimal(1), max_attempts=1)
        return {**result, "organization_id": organization_id}

    async def create_fixture_approval(self, **kwargs):
        return await self._service.create_fixture_approval(**deepcopy(kwargs))

    async def revoke_fixture_approval(self, **kwargs):
        return await self._service.revoke_fixture_approval(**deepcopy(kwargs))

    async def snapshot(self, **context):
        # Accounting access deliberately survives revocation/source changes.
        # Existing organization/binding isolation still applies. No route exposes it.
        return await self._service.snapshot(**self._context(context))

    async def replay_fixture(self, *, budget_context, call_id, outcome="success"):
        _require(type(outcome) is str and outcome in OUTCOMES, "FIXED_OUTCOME_REQUIRED")
        context = self._context(budget_context)
        attempt_id, payload = self._service.call(call_id)
        await self._service.reserve(**context, contract_digest=self.prepared.digest,
            attempt_id=attempt_id, request_id=attempt_id, payload_sha256=payload, upper_bound=Decimal(1))
        claimed = await self._service.claim(**context, contract_digest=self.prepared.digest, attempt_id=attempt_id)
        record = await self._service.finish_fixed(budget_context=context, call_id=call_id, outcome=outcome) if claimed else None
        return dict(mode="fixed_synthetic_only", claimed=claimed, provider_calls=0,
            mock_calls=int(record is not None), record=record, contract_digest=self.prepared.digest,
            payload_digest=payload, real_method_status="not_run", actual_billed_usd=None,
            real_authorization=False, real_cost_bound_proven=False, adoption_permitted=False,
            harness_stage_progress=False, response_origin="fixed_data_not_model_extraction")
