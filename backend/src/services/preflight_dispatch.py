"""Synthetic-only pre-dispatch rehearsal. No API, provider, keys or network.

The fixture record is not user consent. Database claims are at-most-once claims,
not exactly-once HTTP. Revocation linearizes at the approval row lock; revocation,
expiry or filesystem writes AFTER commit cannot recall a returned claim. Never
reuse this module to authorize real transport. Unknown commit outcomes never send.
"""
from copy import deepcopy
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, func
from src.db.models import SyntheticDispatchApproval
from src.services.persistent_ai_budget import PersistentBudgetService, _sha
from src.services.drawing_correspondence_harness import DrawingCorrespondenceHarnessService


def _decimal_text(value):
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


class PreflightDispatchBudgetService(PersistentBudgetService):
    def __init__(self, session_factory, *, correspondence, actor_id,
                 dispatch_contract_digest, source_manifest, synthetic_only):
        if synthetic_only is not True:
            raise ValueError("SYNTHETIC_ONLY")
        if not isinstance(correspondence, DrawingCorrespondenceHarnessService):
            raise ValueError("CORRESPONDENCE_REQUIRED")
        if correspondence.factory is not session_factory:
            raise ValueError("SAME_TRANSACTION_FACTORY_REQUIRED")
        self.correspondence = correspondence
        self.actor_id = UUID(str(actor_id))
        self._dispatch_contract_digest = _sha(dispatch_contract_digest)
        if type(source_manifest) is not list or not source_manifest:
            raise ValueError("EXPLICIT_SOURCE_MANIFEST_REQUIRED")
        self._source_manifest = deepcopy(source_manifest)
        super().__init__(session_factory)

    @property
    def dispatch_contract_digest(self):
        return self._dispatch_contract_digest

    @property
    def source_manifest(self):
        return deepcopy(self._source_manifest)

    async def _source(self, db, binding):
        ctx = dict(session_id=UUID(binding["session_id"]),
                   organization_id=UUID(binding["organization_id"]), actor_id=self.actor_id)
        row, state, now = await self.correspondence._authorized(db, ctx)
        self.correspondence.harness._active(state)
        saved = (row.extraction_metadata or {}).get("correspondence")
        if saved is None:
            raise ValueError("CORRESPONDENCE_REQUIRED")
        saved, checked = await self.correspondence._verify(db, ctx, row, state, saved, now)
        if checked is None:
            # This operation rolls back; later requests recheck and fail again.
            # Dedicated correspondence.inspect persists the invalidation audit.
            raise ValueError("SOURCE_OR_PARENT_INVALIDATED")
        if checked["source_manifest"] != self._source_manifest:
            raise ValueError("SOURCE_MANIFEST_CHANGED")
        return row, state, saved

    @staticmethod
    def _limits(budget):
        return dict(total_limit=_decimal_text(budget.total_limit),
                    per_attempt_limit=_decimal_text(budget.per_attempt_limit),
                    max_attempts=budget.max_attempts)

    async def create_fixture_approval(self, *, budget_id, organization_id, binding,
                                      expected_generation, expected_correspondence_digest,
                                      expected_dispatch_contract_digest, expires_at,
                                      evidence):
        """Test-fixture entry point ONLY. No real approval or identity is inferred."""
        binding = deepcopy(binding)
        if evidence != "synthetic-fixture-explicit":
            raise ValueError("EXPLICIT_SYNTHETIC_EVIDENCE_REQUIRED")
        if type(expected_generation) is not int or expected_generation < 0:
            raise ValueError("EXPLICIT_GENERATION_REQUIRED")
        _sha(expected_correspondence_digest)
        if _sha(expected_dispatch_contract_digest) != self.dispatch_contract_digest:
            raise ValueError("CONTRACT_CHANGED")
        if not isinstance(expires_at, datetime) or expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise ValueError("AWARE_EXPIRY_REQUIRED")
        async with self.session_factory() as db, db.begin():
            # All writers acquire approval first; missing row insertion races
            # lose to the unique key and are NOT automatically retried.
            prior = await db.scalar(select(SyntheticDispatchApproval).where(
                SyntheticDispatchApproval.authorization_id == binding["authorization_id"]).with_for_update())
            if prior is not None:
                raise ValueError("APPROVAL_ALREADY_EXISTS")
            row, state, saved = await self._source(db, binding)
            budget = await super()._locked(db, budget_id, organization_id, binding, active=True)
            if state["generation"] != expected_generation or saved["content_digest"] != expected_correspondence_digest:
                raise ValueError("EXPLICIT_SNAPSHOT_CHANGED")
            now = await db.scalar(select(func.clock_timestamp()))
            if expires_at <= now:
                raise ValueError("APPROVAL_EXPIRED")
            record = SyntheticDispatchApproval(
                authorization_id=binding["authorization_id"], budget_id=budget_id,
                organization_id=organization_id, actor_id=self.actor_id, synthetic_only=True,
                binding=deepcopy(binding), limits=self._limits(budget),
                generation=expected_generation, correspondence_digest=expected_correspondence_digest,
                dispatch_contract_digest=self.dispatch_contract_digest,
                expires_at=expires_at, evidence=evidence)
            db.add(record)
        return {"authorization_id": binding["authorization_id"], "synthetic_only": True}

    async def revoke_fixture_approval(self, *, authorization_id, organization_id):
        async with self.session_factory() as db, db.begin():
            record = await db.scalar(select(SyntheticDispatchApproval).where(
                SyntheticDispatchApproval.authorization_id == authorization_id).with_for_update())
            if record is None or record.organization_id != organization_id or record.actor_id != self.actor_id:
                raise ValueError("APPROVAL_SCOPE_MISMATCH")
            if record.revoked_at is None:
                record.revoked_at = await db.scalar(select(func.clock_timestamp()))
        return {"revoked": True, "cannot_recall_prior_claim": True}

    async def _locked(self, db, budget_id, organization_id, binding, active=False):
        if not active:
            return await super()._locked(db, budget_id, organization_id, binding)
        approval = await db.scalar(select(SyntheticDispatchApproval).where(
            SyntheticDispatchApproval.authorization_id == binding["authorization_id"]).with_for_update())
        if (approval is None or approval.synthetic_only is not True
                or approval.organization_id != organization_id or approval.actor_id != self.actor_id
                or approval.budget_id != budget_id or approval.binding != binding
                or approval.dispatch_contract_digest != self.dispatch_contract_digest
                or approval.evidence != "synthetic-fixture-explicit"):
            raise ValueError("APPROVAL_SCOPE_MISMATCH")
        if approval.revoked_at is not None:
            raise ValueError("APPROVAL_REVOKED")
        row, state, saved = await self._source(db, binding)
        budget = await super()._locked(db, budget_id, organization_id, binding, active=True)
        if (state["generation"] != approval.generation
                or saved["content_digest"] != approval.correspondence_digest
                or self._limits(budget) != approval.limits):
            raise ValueError("APPROVAL_SNAPSHOT_CHANGED")
        # clock_timestamp, NOT transaction-start now(), after potentially slow IO.
        now = await db.scalar(select(func.clock_timestamp()))
        if approval.expires_at <= now or (row.expires_at is not None and row.expires_at <= now):
            raise ValueError("APPROVAL_OR_SESSION_EXPIRED")
        return budget

    async def reserve(self, *, contract_digest, **kwargs):
        if _sha(contract_digest) != self.dispatch_contract_digest:
            raise ValueError("CONTRACT_CHANGED")
        return await super().reserve(**deepcopy(kwargs))

    async def claim(self, *, contract_digest, **kwargs):
        if _sha(contract_digest) != self.dispatch_contract_digest:
            raise ValueError("CONTRACT_CHANGED")
        return await super().claim(**deepcopy(kwargs))
