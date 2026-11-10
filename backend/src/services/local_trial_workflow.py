"""Persistent selection -> immutable images -> consent -> budget -> review.

Only the separately gated worker can send. Every HTTP attempt is durably claimed
before transport; missing outcomes retain reservations and are never retried.
"""
import asyncio
import logging
import re
from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4, uuid5

from sqlalchemy import select, func, literal_column
from sqlalchemy.dialects.postgresql import insert

from src.config import settings
from src.core.permissions import Role, has_permission
from src.db.models import (AIBudget, AIBudgetAttempt, Drawing, Floor, Grid, Member,
                           LocalTrialPreparation, LocalTrialCancellation, Project, User)
from src.services.ai_usage_budget import RateManifest, Usage, rated_cost
from src.services.local_trial_preview import inspect_local_trial_preview
from src.services.local_trial_policy import (
    build_trial_policy, build_trial_payload, canonical_sha256, require_trial_policy_current,
    validate_trial_result, compare_independent_results,
)
from src.services.local_trial_render import render_trial_regions
from src.services.local_trial_storage import read_verified, store_trial_files, verify_trial_files
from src.services.linked_source_snapshot import LinkedSourceRecord, LinkedSourceSnapshotVerifier
from src.services.persistent_ai_budget import PersistentBudgetService

ACTIVE = {"prepared", "approved", "running"}
logger = logging.getLogger(__name__)


class TrialWorkflowError(ValueError):
    pass


async def scope_fingerprint(db, floor_id):
    # PostgreSQL tuple versions change even when a field is edited and restored.
    # This deliberately invalidates conservatively on any material row update.
    rows = {}
    floor = await db.get(Floor, floor_id)
    if floor is None:
        raise TrialWorkflowError("input_changed")
    for model, clause in ((Floor, Floor.id == floor_id), (Project, Project.id == floor.project_id),
                          (Member, Member.floor_id == floor_id), (Grid, Grid.floor_id == floor_id)):
        result = await db.execute(select(model.id, literal_column(f"{model.__tablename__}.xmin::text")).where(clause).order_by(model.id))
        rows[model.__tablename__] = [[str(a), b] for a, b in result]
    return canonical_sha256(rows)


async def source_snapshot(drawing):
    record = LinkedSourceRecord.from_drawing(drawing)
    verifier = LinkedSourceSnapshotVerifier()
    snapshot = await verifier.capture([record], [{"document_id": record.document_id,
        "source_sha256": record.content_sha256, "page_count": record.page_count}])
    result = snapshot.to_dict()
    # API and Celery have different container roots. Persist the identity of the
    # shared upload root and its descendants, not the private container's / or
    # application directory. capture() still no-follows and rechecks every parent
    # inside each process; shared-root replacement and file ABA remain detectable.
    from pathlib import Path
    from src.services.drawing_service import _upload_root
    root_depth = len(Path(_upload_root()).absolute().parts) - 1
    result["version"] = "local-trial-shared-source-v1"
    for source in result["files"]:
        source["directory_identity"] = source["directory_identity"][root_depth:]
        if not source["directory_identity"]:
            raise TrialWorkflowError("source_root_unverified")
    return record, result


async def require_fresh(db, row):
    if await db.get(LocalTrialCancellation, row.id, populate_existing=True):
        raise TrialWorkflowError("trial_cancelled")
    if canonical_sha256(row.manifest) != row.contract_digest:
        raise TrialWorkflowError("contract_changed")
    now = await db.scalar(select(func.clock_timestamp()))
    if row.expires_at <= now:
        raise TrialWorkflowError("trial_expired")
    require_trial_policy_current(row.manifest["policy"], now)
    actor = await db.get(User, row.actor_id, populate_existing=True)
    project = await db.get(Project, row.project_id, populate_existing=True)
    if (not actor or not actor.is_active or actor.organization_id != row.organization_id
            or not has_permission(actor.role, Role.MEMBER) or not project
            or project.organization_id != row.organization_id):
        raise TrialWorkflowError("trial_access_changed")
    if await scope_fingerprint(db, row.floor_id) != row.input_fingerprint:
        raise TrialWorkflowError("input_changed")
    drawing = await db.get(Drawing, row.drawing_id, populate_existing=True)
    if not drawing or drawing.project_id != row.project_id:
        raise TrialWorkflowError("source_changed")
    _, snapshot = await source_snapshot(drawing)
    if snapshot != row.source_snapshot:
        raise TrialWorkflowError("source_changed")
    return await asyncio.to_thread(verify_trial_files, row)


def public_trial(row, cancellation=None):
    request = row.manifest["request"]
    policy = row.manifest["policy"]
    result = {**deepcopy(request), "id": str(row.id), "project_id": str(row.project_id),
        "floor_id": str(row.floor_id), "status": row.status, "generation": row.generation,
        "contract_digest": row.contract_digest, "expires_at": row.expires_at.isoformat(),
        "preview_digest": row.manifest["preview_digest"],
        "planned_call_count": len(row.manifest["render"]["images"]) * 3,
        "api_subtotal_upper_bound_usd": policy["total_limit_usd"],
        "live_enabled": settings.LOCAL_TRIAL_LIVE_ENABLED,
        "destination": "https://api.anthropic.com/v1/messages",
        "models": list(dict.fromkeys(stage["model"] for stage in policy["stages"])),
        "approval_status": "approved" if row.approval and row.status in {"approved", "running", "review_ready"}
                           else "revoked" if row.approval else "missing",
        "result": deepcopy(row.result), "images": []}
    for index, image in enumerate(row.manifest["render"]["images"]):
        result["images"].append({"index": index, "width": image["width"], "height": image["height"],
            "sha256": image["sha256"],
            "image_url": f"/api/floors/{row.floor_id}/local-trial-preparations/{row.id}/images/{index}"})
    if cancellation:
        result.update(status="revoked", generation=max(row.generation, cancellation.generation + 1),
                      approval_status="revoked" if row.approval else "missing")
    return result


async def cancel_preparation(db, row):
    await db.execute(insert(LocalTrialCancellation).values(trial_id=row.id, actor_id=row.actor_id,
        generation=row.generation).on_conflict_do_nothing(index_elements=["trial_id"]))


async def create_preparation(db, request, preview_digest, *, floor, actor):
    # Serialize creation/revocation/approval in the same floor. Keep the source
    # operation in one transaction, so a concurrent new preparation cannot revive old consent.
    await db.scalar(select(Floor).where(Floor.id == floor.id).with_for_update())
    drawing = await db.scalar(select(Drawing).where(Drawing.id == request.drawing_id,
                                                    Drawing.project_id == floor.project_id))
    if not drawing:
        raise TrialWorkflowError("drawing_not_found")
    checked = await inspect_local_trial_preview(request, drawing=drawing,
        project_id=floor.project_id, floor_id=floor.id, organization_id=actor.organization_id, actor_id=actor.id)
    if checked["preview_digest"] != preview_digest:
        raise TrialWorkflowError("preview_changed")
    now = await db.scalar(select(func.clock_timestamp()))
    policy = build_trial_policy(len(request.regions))
    require_trial_policy_current(policy, now)
    fingerprint = await scope_fingerprint(db, floor.id)
    record, snapshot = await source_snapshot(drawing)
    content = await asyncio.to_thread(read_verified, record.path, record.content_sha256, record.size_bytes)
    render = await asyncio.to_thread(render_trial_regions, content, request.page, request.regions)
    if render["source_sha256"] != request.source_sha256:
        raise TrialWorkflowError("source_changed")
    calls = [{"index": i, "stage": stage["stage"], "payload_sha256": canonical_sha256(
        build_trial_payload(policy, i, stage["stage"], image["png"]))}
        for i, image in enumerate(render["images"]) for stage in policy["stages"]]
    _, after = await source_snapshot(drawing)
    if after != snapshot:
        raise TrialWorkflowError("source_changed")
    trial_id = uuid4()
    await asyncio.to_thread(store_trial_files, trial_id, content, render["images"])
    render = {**render, "images": [{k: v for k, v in image.items() if k != "png"} for image in render["images"]]}
    manifest = {"schema": "local-trial-preparation-v1", "request": request.model_dump(mode="json"),
        "preview_digest": preview_digest, "source": {"sha256": record.content_sha256, "size_bytes": record.size_bytes},
        "render": render, "policy": policy, "calls": calls, "trial_id": str(trial_id), "actor_id": str(actor.id),
        "organization_id": str(actor.organization_id), "project_id": str(floor.project_id), "floor_id": str(floor.id)}
    old = await db.scalars(select(LocalTrialPreparation).where(LocalTrialPreparation.floor_id == floor.id,
        LocalTrialPreparation.actor_id == actor.id, LocalTrialPreparation.status.in_(ACTIVE)))
    for prior in old:
        await cancel_preparation(db, prior)
    row = LocalTrialPreparation(id=trial_id, organization_id=actor.organization_id, project_id=floor.project_id,
        floor_id=floor.id, drawing_id=drawing.id, actor_id=actor.id, status="prepared", generation=1,
        manifest=manifest, contract_digest=canonical_sha256(manifest), input_fingerprint=fingerprint,
        source_snapshot=snapshot, expires_at=min(now + timedelta(minutes=30),
            datetime.fromisoformat(policy["evidence"]["valid_until"])))
    db.add(row)
    await db.flush()
    return row


def budget_id_for(row, stage):
    return uuid5(row.id, stage)


def stage_rate(stage):
    return RateManifest(version="local-trial-policy-v1", model=stage["model"],
        input_usd_per_million=Decimal(stage["input_usd_per_million"]),
        output_usd_per_million=Decimal(stage["output_usd_per_million"]))


async def approve_preparation(db, row, *, generation, digest, limit, consent):
    if not settings.LOCAL_TRIAL_LIVE_ENABLED:
        raise TrialWorkflowError("live_dispatch_disabled")
    if row.status != "prepared" or row.generation != generation or row.contract_digest != digest or consent is not True:
        raise TrialWorkflowError("stale_or_missing_consent")
    if limit != row.manifest["policy"]["total_limit_usd"]:
        raise TrialWorkflowError("cost_limit_changed")
    await require_fresh(db, row)
    row.approval = {"contract_digest": digest, "generation": generation, "actor_id": str(row.actor_id),
        "consent": True, "api_subtotal_limit_usd": limit,
        "approved_at": (await db.scalar(select(func.clock_timestamp()))).isoformat()}
    from dataclasses import asdict
    for stage in row.manifest["policy"]["stages"]:
        rate = stage_rate(stage)
        amount = Decimal(stage["per_attempt_limit_usd"])
        binding = {"trial_id": str(row.id), "organization_id": str(row.organization_id),
            "actor_id": str(row.actor_id), "generation": row.generation, "contract_digest": digest,
            "stage": stage["stage"], "rate": {k: str(v) if isinstance(v, Decimal) else v for k, v in asdict(rate).items()}}
        db.add(AIBudget(id=budget_id_for(row, stage["stage"]), trial_id=row.id, organization_id=row.organization_id,
            authorization_id=f"{row.id}:{stage['stage']}", binding=binding,
            total_limit=amount * len(row.manifest["render"]["images"]), per_attempt_limit=amount,
            committed=Decimal(0), max_attempts=1, blocked=False))
    row.status = "approved"


class TrialBudgetService(PersistentBudgetService):
    """Reuse the durable ledger; bind its active operations to real trial consent."""
    async def _locked(self, db, budget_id, organization_id, binding, active=False):
        if active:
            row = await db.scalar(select(LocalTrialPreparation).where(
                LocalTrialPreparation.id == UUID(binding["trial_id"])).with_for_update())
            if (not row or row.organization_id != organization_id or row.status != "running"
                    or row.generation != binding["generation"] or row.contract_digest != binding["contract_digest"]
                    or not row.approval or row.approval["generation"] != row.generation
                    or row.approval.get("contract_digest") != row.contract_digest
                    or row.approval.get("actor_id") != str(row.actor_id) or row.approval.get("consent") is not True
                    or row.approval.get("api_subtotal_limit_usd") != row.manifest["policy"]["total_limit_usd"]
                    or not settings.LOCAL_TRIAL_LIVE_ENABLED):
                raise TrialWorkflowError("trial_consent_changed")
            await require_fresh(db, row)
        budget = await super()._locked(db, budget_id, organization_id, binding, active=False)
        if active and budget.blocked:
            raise TrialWorkflowError("budget_blocked")
        return budget


async def resolve_trial_key(db, organization_id):
    from src.services.settings_service import SettingsService
    key = await SettingsService.get_secret(db, organization_id, "anthropic_api_key")
    if key:
        return key
    if str(organization_id) != settings.LOCAL_TRIAL_ENV_ORGANIZATION_ID:
        raise TrialWorkflowError("organization_key_required")
    from datetime import datetime, timezone
    if settings.ANTHROPIC_API_KEY_EXPIRES_AT:
        expiry = datetime.fromisoformat(settings.ANTHROPIC_API_KEY_EXPIRES_AT)
        if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
            raise TrialWorkflowError("credential_expired")
    if not settings.ANTHROPIC_API_KEY:
        raise TrialWorkflowError("organization_key_required")
    return settings.ANTHROPIC_API_KEY


async def send_trial_http(payload, key):
    """Single bounded HTTP attempt. No retries, redirects, fallback or body logging."""
    import httpx
    import json
    async with httpx.AsyncClient(timeout=httpx.Timeout(240, connect=20), follow_redirects=False,
                                 transport=httpx.AsyncHTTPTransport(retries=0), trust_env=False) as client:
        async with client.stream("POST", "https://api.anthropic.com/v1/messages", json=payload,
            headers={"x-api-key": key, "anthropic-version": "2023-06-01"}) as response:
            request_id = response.headers.get("request-id", "")
            if not re.fullmatch(r"req_[A-Za-z0-9_-]{1,124}", request_id):
                request_id = "-"
            logger.info("local_trial_provider_response status=%s request_id=%s", response.status_code, request_id)
            if response.status_code != 200:
                raise TrialWorkflowError("provider_outcome_unknown")
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > 2 * 1024 * 1024:
                    raise TrialWorkflowError("provider_response_limit")
            return json.loads(data)


def response_usage(response, stage):
    raw = response.get("usage")
    if not isinstance(raw, dict) or response.get("model") != stage["model"]:
        raise TrialWorkflowError("unknown_usage_or_model")
    # Only token billing with the standard global tier and speed is permitted.
    # Thinking is an output-token breakdown, not an additional billing category.
    allowed = {"input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
               "service_tier", "inference_geo", "server_tool_use", "cache_creation", "speed", "output_tokens_details"}
    if (set(raw) - allowed or raw.get("service_tier", "standard") != "standard"
            or raw.get("inference_geo", "global") != "global" or raw.get("speed", "standard") != "standard"):
        raise TrialWorkflowError("unsupported_usage_category")
    for name in ("server_tool_use", "cache_creation"):
        extra = raw.get(name)
        if extra is not None and (type(extra) is not dict or any(type(v) is not int or v != 0 for v in extra.values())):
            raise TrialWorkflowError("unsupported_usage_category")
    usage = Usage(input_tokens=raw.get("input_tokens"), output_tokens=raw.get("output_tokens"),
        cache_creation_input_tokens=raw.get("cache_creation_input_tokens", 0),
        cache_read_input_tokens=raw.get("cache_read_input_tokens", 0))
    if usage.cache_creation_input_tokens or usage.cache_read_input_tokens:
        raise TrialWorkflowError("unexpected_cache_usage")
    details = raw.get("output_tokens_details")
    if details is not None:
        if (type(details) is not dict or set(details) != {"thinking_tokens"}
                or type(details["thinking_tokens"]) is not int
                or not 0 <= details["thinking_tokens"] <= usage.output_tokens):
            raise TrialWorkflowError("unsupported_usage_category")
    return usage


async def execute_preparation(session_factory, trial_id):
    """Celery entry, restart-safe at-most-one attempt for each selected stage.

    A row lock covers the last consent/source check and the actual HTTP request.
    Revocation is a separate nonblocking tombstone: a cancellation committed
    before the final guard prevents sending. Once that guard passes the request
    is in flight and cannot be recalled; every later guard rejects the tombstone.
    The earlier committed claim prevents replay after worker/DB failure.
    """
    ledger = TrialBudgetService(session_factory)
    async with session_factory() as db, db.begin():
        row = await db.scalar(select(LocalTrialPreparation).where(LocalTrialPreparation.id == trial_id).with_for_update())
        if not row or row.status != "running" or row.worker_started_at is not None:
            return
        if not settings.LOCAL_TRIAL_LIVE_ENABLED:
            row.status = "invalidated"
            return
        row.worker_started_at = await db.scalar(select(func.clock_timestamp()))
        manifest, org_id = deepcopy(row.manifest), row.organization_id
    completed = []
    try:
        for index, image in enumerate(manifest["render"]["images"]):
            observations = {}
            for stage in manifest["policy"]["stages"]:
                budget_id = uuid5(trial_id, stage["stage"])
                async with session_factory() as db:
                    budget = await db.get(AIBudget, budget_id)
                    if not budget:
                        raise TrialWorkflowError("budget_missing")
                    binding = deepcopy(budget.binding)
                    row = await db.get(LocalTrialPreparation, trial_id)
                    images = await require_fresh(db, row)
                    payload = build_trial_payload(manifest["policy"], index, stage["stage"], images[index])
                    expected = next(c["payload_sha256"] for c in manifest["calls"]
                                    if c["index"] == index and c["stage"] == stage["stage"])
                    if canonical_sha256(payload) != expected:
                        raise TrialWorkflowError("prepared_payload_changed")
                attempt_id = f"{index}:{stage['stage']}"
                params = dict(budget_id=budget_id, organization_id=org_id, binding=binding, attempt_id=attempt_id)
                await ledger.reserve(**params, request_id=attempt_id, payload_sha256=canonical_sha256(payload),
                                     upper_bound=Decimal(stage["per_attempt_limit_usd"]))
                if not await ledger.claim(**params):
                    raise TrialWorkflowError("attempt_already_claimed")
                try:
                    async with session_factory() as db, db.begin():
                        await ledger._locked(db, budget_id, org_id, binding, active=True)
                        key = await resolve_trial_key(db, org_id)
                        # File verification and credential resolution can await.
                        # Recheck the independent cancellation immediately before
                        # entering the single transport attempt.
                        if (await db.get(LocalTrialCancellation, trial_id, populate_existing=True)
                                or not settings.LOCAL_TRIAL_LIVE_ENABLED):
                            raise TrialWorkflowError("trial_cancelled")
                        response = await send_trial_http(payload, key)
                    usage = response_usage(response, stage)
                    settled = await ledger.settle(**params, usage=usage)
                    if settled["state"] == "overrun" or usage.input_tokens > stage["max_input_tokens"] or usage.output_tokens > stage["max_output_tokens"]:
                        raise TrialWorkflowError("provider_bound_exceeded")
                    observations[stage["stage"]] = validate_trial_result(response, image["width"], image["height"])
                except BaseException:
                    # Settlement may have committed before a schema failure. Do
                    # not overwrite known usage; retain reservation either way.
                    try:
                        await ledger.mark_unknown(**params)
                    except ValueError:
                        pass
                    raise
            comparison = compare_independent_results(observations["extract"], observations["independent_reread"],
                                                      width=image["width"], height=image["height"])
            completed.append({"index": index, **observations, "comparison": comparison})
        async with session_factory() as db, db.begin():
            row = await db.scalar(select(LocalTrialPreparation).where(LocalTrialPreparation.id == trial_id).with_for_update())
            row.result = {"regions": completed, "quantity_adoption": False, "actual_billed_usd": None}
            if row.status == "running":
                await require_fresh(db, row)
                row.status = "review_ready"
    except BaseException:
        async with session_factory() as db, db.begin():
            row = await db.scalar(select(LocalTrialPreparation).where(LocalTrialPreparation.id == trial_id).with_for_update())
            if row and row.status == "running":
                row.status = "unknown"
                row.generation += 1
            if row:
                row.result = {"regions": completed, "quantity_adoption": False, "actual_billed_usd": None,
                              "message": "処理結果を確定できません。予約を保持し、自動再送を停止しました。"}
