"""Durable PostgreSQL budget accounting rehearsal. NO real HTTP integration.

A successful claim is consumed permanently before transport. It is NOT an
exactly-once delivery guarantee: a crash can lose a send or leave its outcome
unknown. No timeout/lease automatically releases funds or permits a resend.
Authorization ID is a binding supplied by a trusted caller, not proof of consent.
Production authorization/revocation and upper-bound proof remain unconnected.
"""
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal, Context, localcontext
import re
from sqlalchemy import select, func
from src.db.models import AIBudget, AIBudgetAttempt, ImportSession, Project
from src.services.ai_usage_budget import RateManifest, Usage, money, rated_cost, identifier


def _id(value):
    identifier(value)
    if len(value) > 128:
        raise ValueError("identifier too long")
    return value


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("canonical SHA256 required")
    return value


def _rate(rate):
    return {k: str(v) if isinstance(v, Decimal) else v for k, v in asdict(rate).items()}


def _restore_rate(raw):
    return RateManifest(**{k: Decimal(v) if k.endswith("per_million") and v is not None else v for k, v in raw.items()})


def _attempt(row):
    return {"attempt_id": row.attempt_id, "request_id": row.request_id,
            "payload_sha256": row.payload_sha256, "upper_bound": row.upper_bound,
            "state": row.state, "usage": row.usage, "estimated_usd": row.estimated}


class PersistentBudgetService:
    """Every method owns its transaction; never pass an ambient AsyncSession.

    All mutations lock the same budget row, serializing across workers/processes.
    ImportSession is locked while reserving/claiming to bind its current generation.
    Caller must not use this rehearsal service as production authorization.
    """
    def __init__(self, session_factory):
        self.session_factory = session_factory

    async def create(self, *, budget_id, session_id, organization_id, authorization_id,
                     provider, rate: RateManifest, total_limit, per_attempt_limit, max_attempts):
        _id(authorization_id); _id(provider)
        money(total_limit); money(per_attempt_limit)
        if not 0 < per_attempt_limit <= total_limit or type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("invalid budget limits")
        async with self.session_factory() as db, db.begin():
            session = await db.scalar(select(ImportSession).where(ImportSession.id == session_id).with_for_update())
            if session is None or session.organization_id != organization_id:
                raise ValueError("session organization mismatch")
            binding = {"session_id": str(session_id), "organization_id": str(organization_id),
                       "session_version": session.version, "source_sha256": _sha(session.source_sha256),
                       "authorization_id": authorization_id, "provider": provider, "rate": _rate(rate)}
            prior = await db.get(AIBudget, budget_id)
            if prior:
                if (prior.binding, prior.total_limit, prior.per_attempt_limit, prior.max_attempts) != (binding, total_limit, per_attempt_limit, max_attempts):
                    raise ValueError("conflicting budget replay")
                return {"budget_id": budget_id, "binding": binding}
            db.add(AIBudget(id=budget_id, session_id=session_id, organization_id=organization_id,
                            authorization_id=authorization_id, binding=binding, total_limit=total_limit,
                            per_attempt_limit=per_attempt_limit, max_attempts=max_attempts,
                            committed=Decimal(0), blocked=False))
        return {"budget_id": budget_id, "binding": binding}

    async def _locked(self, db, budget_id, organization_id, binding, active=False):
        # Shared order with preflight/correspondence: project -> session -> budget.
        # Non-active accounting operations lock only the budget and never wait
        # for a project/session, avoiding the old budget/session inversion.
        if active:
            probe = await db.get(AIBudget, budget_id)
            if probe is None or probe.organization_id != organization_id or probe.binding != binding:
                raise ValueError("budget binding mismatch")
            source = await db.get(ImportSession, probe.session_id)
            if source is None or source.organization_id != organization_id:
                raise ValueError("session changed or inactive")
            await db.scalar(select(Project).where(Project.id == source.project_id).with_for_update())
            session = await db.scalar(select(ImportSession).where(ImportSession.id == probe.session_id)
                                      .with_for_update().execution_options(populate_existing=True))
            if (session is None or session.organization_id != organization_id
                or session.version != binding["session_version"]
                or session.source_sha256 != binding["source_sha256"]
                or session.status in {"CANCELLED", "EXPIRED", "FAILED", "APPLIED", "COMMITTING"}
                or (session.expires_at is not None and session.expires_at <= datetime.now(timezone.utc))):
                raise ValueError("session changed or inactive")
        budget = await db.scalar(select(AIBudget).where(AIBudget.id == budget_id).with_for_update()
                                 .execution_options(populate_existing=True))
        if budget is None or budget.organization_id != organization_id or budget.binding != binding:
            raise ValueError("budget binding mismatch")
        if active and budget.blocked:
            raise ValueError("budget blocked by overrun")
        return budget

    async def _find(self, db, budget_id, attempt_id):
        _id(attempt_id)
        row = await db.scalar(select(AIBudgetAttempt).where(AIBudgetAttempt.budget_id == budget_id,
                                                          AIBudgetAttempt.attempt_id == attempt_id))
        if row is None:
            raise ValueError("unknown attempt")
        return row

    async def reserve(self, *, budget_id, organization_id, binding, attempt_id, request_id,
                      payload_sha256, upper_bound):
        _id(attempt_id); _id(request_id); _sha(payload_sha256); money(upper_bound)
        if upper_bound <= 0:
            raise ValueError("positive independently proven bound required")
        async with self.session_factory() as db, db.begin():
            budget = await self._locked(db, budget_id, organization_id, binding, active=True)
            prior = await db.scalar(select(AIBudgetAttempt).where(AIBudgetAttempt.budget_id == budget_id,
                                                                  AIBudgetAttempt.attempt_id == attempt_id))
            if prior:
                if (prior.request_id, prior.payload_sha256, prior.upper_bound) != (request_id, payload_sha256, upper_bound):
                    raise ValueError("conflicting attempt replay")
                return _attempt(prior)
            count = await db.scalar(select(func.count()).select_from(AIBudgetAttempt).where(
                AIBudgetAttempt.budget_id == budget_id, AIBudgetAttempt.request_id == request_id))
            with localcontext(Context(prec=80)):
                new_total = budget.committed + upper_bound
            if count >= budget.max_attempts or upper_bound > budget.per_attempt_limit or new_total > budget.total_limit:
                raise ValueError("budget or retry cap exceeded")
            row = AIBudgetAttempt(budget_id=budget_id, attempt_id=attempt_id, request_id=request_id,
                                  payload_sha256=payload_sha256, upper_bound=upper_bound, state="reserved")
            db.add(row)
            budget.committed = new_total
            result = _attempt(row)
        return result

    async def claim(self, *, budget_id, organization_id, binding, attempt_id):
        async with self.session_factory() as db, db.begin():
            await self._locked(db, budget_id, organization_id, binding, active=True)
            row = await self._find(db, budget_id, attempt_id)
            if row.state != "reserved":
                return False
            row.state = "claimed"
            row.claimed_at = datetime.now(timezone.utc)
        return True

    async def mark_unknown(self, *, budget_id, organization_id, binding, attempt_id):
        async with self.session_factory() as db, db.begin():
            await self._locked(db, budget_id, organization_id, binding)
            row = await self._find(db, budget_id, attempt_id)
            if row.state in {"estimated", "overrun"}:
                raise ValueError("settled attempt cannot become unknown")
            row.state = "unknown"
            result = _attempt(row)
        return result

    async def settle(self, *, budget_id, organization_id, binding, attempt_id, usage: Usage):
        if not isinstance(usage, Usage):
            raise ValueError("validated Usage required")
        async with self.session_factory() as db, db.begin():
            budget = await self._locked(db, budget_id, organization_id, binding)
            row = await self._find(db, budget_id, attempt_id)
            if row.usage is not None:
                if row.usage != asdict(usage):
                    raise ValueError("conflicting settlement replay")
                return _attempt(row)
            if row.state not in {"claimed", "unknown"}:
                raise ValueError("cannot settle unclaimed attempt")
            estimate = rated_cost(usage, _restore_rate(budget.binding["rate"]))
            row.usage = asdict(usage)
            row.estimated = estimate
            row.state = "overrun" if estimate > row.upper_bound else "estimated"
            if row.state == "overrun":
                budget.blocked = True
                with localcontext(Context(prec=80)):
                    budget.committed += estimate - row.upper_bound
            result = _attempt(row)
        return result

    async def snapshot(self, *, budget_id, organization_id, binding):
        async with self.session_factory() as db, db.begin():
            budget = await self._locked(db, budget_id, organization_id, binding)
            rows = (await db.scalars(select(AIBudgetAttempt).where(AIBudgetAttempt.budget_id == budget_id)
                                    .order_by(AIBudgetAttempt.created_at, AIBudgetAttempt.attempt_id))).all()
            with localcontext(Context(prec=80)):
                known = sum((r.estimated for r in rows if r.estimated is not None), Decimal(0))
                unknown = any(r.usage is None for r in rows)
                return {"currency": "USD", "actual_billed_usd": None,
                        "total_limit": budget.total_limit, "per_attempt_limit": budget.per_attempt_limit,
                        "max_attempts": budget.max_attempts,
                        "known_estimated_subtotal_usd": known,
                        "estimated_total_usd": None if unknown else known,
                        "has_unknown_usage": unknown,
                        "committed_upper_bound_usd": budget.committed,
                        "reserved_usd": sum((r.upper_bound for r in rows if r.state == "reserved"), Decimal(0)),
                        "unknown_held_usd": sum((r.upper_bound for r in rows if r.state in {"claimed", "unknown"}), Decimal(0)),
                        "blocked_by_overrun": budget.blocked, "attempts": [_attempt(r) for r in rows]}
