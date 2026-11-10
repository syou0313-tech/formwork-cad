"""Persistent, opt-in correspondence checkpoint on an existing import harness.

This is a deterministic phase-4 extension, not a second execution engine. Its
input is an independently prepared/trusted correspondence request, NOT an
automatic conversion of the single-source phase-3 fields. A completed match and
its candidates remain unchanged. Generic harness entry points refuse bound
sessions; downstream faces/calculation/approval are not connected.

Freshness is checked lazily on each dedicated operation, including reads and
resume, against every authorized Drawing and its actual source bytes. No event
watcher or filesystem lock makes a returned snapshot permanently current.
Changes invalidate the saved machine checkpoint and pause the harness, without
editing any human candidate or formal Member. Terminal invalidated views are
audit-only and deliberately omit the old proposal. A new session is required.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict
from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from src.db.models import Drawing, ImportCandidate
from src.services.drawing_correspondence import (
    SCHEMA_VERSION as RESOLVER_VERSION, resolve_drawing_correspondence,
)
from src.services.drawing_correspondence_adapter import validate_linked_source_request
from src.services.import_harness_contract import (
    HarnessContractError, Limits, canonical_digest, canonical_json,
    input_fingerprint, validate_artifact,
)
from src.services.import_harness_service import (
    MAX_CHECKPOINT_BYTES, HarnessStateError, ImportHarnessService,
)
from src.services.linked_source_snapshot import (
    LinkedSourceRecord, LinkedSourceSnapshotError, LinkedSourceSnapshotVerifier,
)

SERVICE_VERSION = "drawing-correspondence-harness-v1"
_UPSTREAM = ("prepare", "schedule", "plan", "match")
_LIMITATIONS = [
    "proposal_only_human_review_required",
    "source_freshness_checked_lazily_on_each_operation",
    "source_may_change_after_return",
    "floor_scope_revision_semantics_are_independently_supplied_not_database_verified",
    "observations_are_not_automatically_derived_from_phase_three",
    "downstream_geometry_calculation_and_adoption_not_connected",
]


class DrawingCorrespondenceHarnessService:
    """Use the exact configured parent harness, including its context validators."""

    def __init__(self, harness: ImportHarnessService, *, verifier=None):
        if not isinstance(harness, ImportHarnessService):
            raise HarnessStateError("HARNESS_REQUIRED")
        self.harness = harness
        self.factory = harness.factory
        self.limits = harness.limits
        self.verifier = verifier if verifier is not None else LinkedSourceSnapshotVerifier()
        if not isinstance(self.verifier, LinkedSourceSnapshotVerifier):
            raise HarnessStateError("SOURCE_VERIFIER_REQUIRED")

    @staticmethod
    def _version(value):
        if type(value) is not int or value < 1:
            raise HarnessStateError("INVALID_EXPECTED_VERSION")

    async def _authorized(self, db, ctx):
        # Authorization first, then lock. allow_stale here ONLY allows us to
        # retain an invalidation when the second, full check finds changed data.
        return await self.harness._locked(
            db, **ctx, allow_stale=True, _correspondence_access=True,
        )

    async def _binding(self, db, row, state):
        """Validate the saved upstream graph, then bind its immutable content."""
        expected_status = "CANCELLED" if state["cancelled"] else "INCOMPLETE" if state["paused"] else "PENDING"
        if row.status != expected_status:
            raise HarnessStateError("SESSION_STATE_CHANGED")
        upstream = {}
        for key, unit in state["units"].items():
            if unit["stage"] not in _UPSTREAM:
                if unit["status"] != "PENDING" or unit.get("input_fingerprint") is not None:
                    raise HarnessStateError("DOWNSTREAM_ALREADY_STARTED")
                continue
            if unit["status"] != "COMPLETED":
                raise HarnessStateError("DEPENDENCY_INCOMPLETE")
            deps = self.harness._dependencies(state, unit["stage"])
            manifest = state["manifest"]
            fingerprint = input_fingerprint(
                stage=unit["stage"], unit_id=unit["unit_id"],
                source_sha256=row.source_sha256,
                prompt_version=manifest["prompt_versions"][unit["stage"]],
                schema_version=manifest["schema_version"],
                material_input=unit["material_input"],
                dependency_digests={name: item["digest"] for name, item in deps.items()},
                limits=self.limits,
            )
            artifact = validate_artifact(unit["artifact"],
                                         expected_fingerprint=fingerprint, limits=self.limits)
            if (fingerprint != unit["input_fingerprint"] or artifact["unresolved"]
                    or canonical_digest(artifact, self.limits, kind="output") != unit["output_digest"]
                    or self.harness.validators[unit["stage"]](deepcopy(artifact["payload"])) != []):
                raise HarnessStateError("CHECKPOINT_CORRUPT")
            self.harness._validate_saved_unit(state, unit)
            upstream[key] = {
                "input_fingerprint": fingerprint, "output_digest": unit["output_digest"],
            }
        # The generic guard protects payloads/version/review flags. Also protect
        # detached candidate columns used by legacy or future adoption paths.
        candidates = (await db.execute(select(ImportCandidate).where(
            ImportCandidate.session_id == row.id).order_by(ImportCandidate.ordinal)
            .with_for_update())).scalars().all()
        match = next(unit for unit in state["units"].values() if unit["stage"] == "match")
        expected = match["artifact"]["payload"]["candidates"]
        if len(candidates) != len(expected):
            raise HarnessStateError("HUMAN_REVIEW_CHANGED_NEW_SESSION_REQUIRED")
        snapshots = []
        detached = ("column_role", "bottom_elevation", "top_elevation", "height",
                    "pos_z", "elevation_reference")
        for index, candidate in enumerate(candidates):
            if (candidate.member_type != expected[index].get("type")
                    or candidate.name != expected[index].get("name")
                    or any(getattr(candidate, field) is not None for field in detached)
                    or candidate.review_reasons != ["原図と値別根拠の確認が必要です"]):
                raise HarnessStateError("HUMAN_REVIEW_CHANGED_NEW_SESSION_REQUIRED")
            snapshot = {}
            for column in ImportCandidate.__table__.columns:
                value = getattr(candidate, column.name)
                if isinstance(value, (UUID, datetime)):
                    value = str(value) if isinstance(value, UUID) else value.isoformat()
                snapshot[column.name] = deepcopy(value)
            snapshots.append(snapshot)
        return {
            "harness_manifest_digest": state["manifest_digest"],
            "upstream": upstream,
            "candidate_digest": canonical_digest(snapshots, self.limits, kind="output"),
        }

    async def _sources(self, db, row, request):
        manifest = request["source_manifest"]
        primary = next((item for item in manifest
                        if item["document_id"] == str(row.drawing_id)), None)
        if primary is None or primary["source_sha256"] != row.source_sha256:
            raise HarnessStateError("PRIMARY_SOURCE_NOT_LINKED")
        ids = [UUID(item["document_id"]) for item in manifest]
        drawings = (await db.execute(select(Drawing).where(
            Drawing.id.in_(ids), Drawing.project_id == row.project_id,
        ).order_by(Drawing.id).with_for_update(read=True)
          .execution_options(populate_existing=True))).scalars().all()
        if len(drawings) != len(manifest):
            raise HarnessStateError("SOURCE_NOT_FOUND")
        registry = {str(drawing.id): drawing for drawing in drawings}
        for item in manifest:
            drawing = registry[item["document_id"]]
            if (drawing.content_sha256 != item["source_sha256"]
                    or type(drawing.page_count) is not int
                    or drawing.page_count != item["page_count"]):
                raise HarnessStateError("SOURCE_CHANGED")
        records = tuple(LinkedSourceRecord.from_drawing(drawing) for drawing in drawings)
        # Bounded, local read-only hashing under the DB locks. No model/network
        # operation happens here. The verifier rejects path escapes and aliases.
        return records, await self.verifier.capture(records, manifest)

    def _content(self, request, binding, snapshot):
        payload = resolve_drawing_correspondence(**deepcopy(request), limits=self.limits)
        return {
            "service_version": SERVICE_VERSION, "resolver_version": RESOLVER_VERSION,
            "request": deepcopy(request), "request_digest": canonical_digest(request, self.limits),
            "binding": deepcopy(binding), "source_snapshot": snapshot.to_dict(),
            "source_verifier_limits": asdict(self.verifier.limits),
            "payload": payload, "payload_digest": canonical_digest(payload, self.limits, kind="output"),
        }

    def _validate_saved(self, saved):
        if (type(saved) is not dict or saved.get("version") != 1
                or saved.get("status") not in ("UNCONFIRMED", "INVALIDATED")
                or type(saved.get("content")) is not dict):
            raise HarnessStateError("CORRESPONDENCE_CHECKPOINT_CORRUPT")
        content = saved["content"]
        if (content.get("service_version") != SERVICE_VERSION
                or content.get("resolver_version") != RESOLVER_VERSION
                or content.get("source_verifier_limits") != asdict(self.verifier.limits)):
            raise HarnessStateError("CORRESPONDENCE_EXECUTION_VERSION_CHANGED")
        if canonical_digest(content, self._budget(), kind="output") != saved.get("content_digest"):
            raise HarnessStateError("CORRESPONDENCE_CHECKPOINT_CORRUPT")
        return content

    def _budget(self):
        return Limits(max_input_bytes=MAX_CHECKPOINT_BYTES, max_output_bytes=MAX_CHECKPOINT_BYTES,
                      max_items=100000, max_depth=32,
                      max_attempts=self.limits.max_attempts, lease_seconds=self.limits.lease_seconds)

    def _store(self, row, state, checkpoint):
        metadata = {**(row.extraction_metadata or {}), "correspondence": deepcopy(checkpoint)}
        # Cap the combined sidecar and parent checkpoint, not each in isolation.
        canonical_json(metadata, self._budget(), kind="output")
        row.extraction_metadata = metadata
        self.harness._save(row, state)

    def _invalidate(self, row, state, saved, reason, now):
        checkpoint = deepcopy(saved) if type(saved) is dict else {}
        checkpoint.update(version=1, status="INVALIDATED",
                          invalidation_reason=reason, invalidated_at=now.isoformat())
        state["generation"] += 1
        state["paused"] = True
        for unit in state["units"].values():
            if unit["status"] == "RUNNING":
                unit.update(status="INTERRUPTED", token=None, error_code="E_CORRESPONDENCE_INVALIDATED")
        previous_status = row.status
        self._store(row, state, checkpoint)
        if previous_status not in ("PENDING", "INCOMPLETE", "EXTRACTING"):
            # Invalidate our proposal without rewinding an external lifecycle
            # transition such as APPLIED or COMMITTING.
            row.status = previous_status
        return checkpoint

    @staticmethod
    def _view(row, state, saved, *, verified):
        valid = (verified and saved.get("status") == "UNCONFIRMED"
                 and not state["paused"] and not state["cancelled"])
        content = saved.get("content") or {}
        return {
            "session_id": str(row.id), "version": row.version, "status": row.status,
            "generation": state["generation"], "checkpoint_status": saved.get("status"),
            "paused": state["paused"], "cancelled": state["cancelled"],
            "snapshot_valid": valid, "requires_review": True, "confirmation": "unconfirmed",
            "payload": deepcopy(content.get("payload")) if valid else None,
            "request_digest": content.get("request_digest"),
            "invalidation_reason": saved.get("invalidation_reason"),
            "source_check": "verified_current_operation" if verified else "not_revalidated_terminal",
            "limitations": list(_LIMITATIONS),
        }

    async def _verify(self, db, ctx, row, state, saved, now, *, current_request=None):
        """Return verified input or persist terminal invalidation in this transaction."""
        if type(saved) is dict and saved.get("status") == "INVALIDATED":
            return saved, None
        try:
            content = self._validate_saved(saved)
            original = validate_linked_source_request(content["request"], limits=self.limits)
            if current_request is not None and original != current_request:
                raise HarnessStateError("INPUT_CHANGED_NEW_SESSION_REQUIRED")
            row, checked_state, _ = await self.harness._locked(
                db, **ctx, _correspondence_access=True)
            state.clear()
            state.update(checked_state)
            binding = await self._binding(db, row, state)
            if binding != content["binding"]:
                raise HarnessStateError("HARNESS_INPUT_CHANGED_NEW_SESSION_REQUIRED")
            records, snapshot = await self._sources(db, row, original)
            if snapshot.to_dict() != content["source_snapshot"]:
                raise HarnessStateError("SOURCE_CHANGED")
            expected = self._content(original, binding, snapshot)
            if expected != content:
                raise HarnessStateError("CORRESPONDENCE_CHECKPOINT_CORRUPT")
            await self.verifier.recheck(snapshot, records, original["source_manifest"])
            return saved, original
        except (HarnessStateError, HarnessContractError, LinkedSourceSnapshotError,
                KeyError, TypeError, StopIteration) as exc:
            reason = exc.code if hasattr(exc, "code") else "CORRESPONDENCE_CHECKPOINT_CORRUPT"
            return self._invalidate(row, state, saved, reason, now), None

    async def persist(self, *, session_id, organization_id, actor_id, expected_version, request):
        """Create once, or idempotently recheck the identical immutable request."""
        self._version(expected_version)
        original = validate_linked_source_request(request, limits=self.limits)
        # Reject malformed evidence before acquiring any database session.
        resolve_drawing_correspondence(**deepcopy(original), limits=self.limits)
        ctx = dict(session_id=session_id, organization_id=organization_id, actor_id=actor_id)
        async with self.factory() as db, db.begin():
            row, state, now = await self._authorized(db, ctx)
            saved = (row.extraction_metadata or {}).get("correspondence")
            if saved is not None:
                initial_version = saved.get("initial_version") if isinstance(saved, dict) else None
                if expected_version != row.version and (
                        expected_version != initial_version
                        or (saved.get("content") or {}).get("request") != original):
                    raise HarnessStateError("VERSION_CONFLICT")
                if type(saved) is dict and saved.get("status") != "INVALIDATED":
                    self.harness._active(state)
                saved, checked = await self._verify(
                    db, ctx, row, state, saved, now, current_request=original)
                return self._view(row, state, saved, verified=checked is not None)
            if row.version != expected_version:
                raise HarnessStateError("VERSION_CONFLICT")
            self.harness._active(state)
            row, state, _ = await self.harness._locked(db, **ctx, _correspondence_access=True)
            binding = await self._binding(db, row, state)
            try:
                records, snapshot = await self._sources(db, row, original)
                content = self._content(original, binding, snapshot)
                saved = {
                    "version": 1, "status": "UNCONFIRMED", "initial_version": row.version,
                    "created_at": now.isoformat(), "invalidation_reason": None,
                    "content": content,
                    "content_digest": canonical_digest(content, self._budget(), kind="output"),
                }
                await self.verifier.recheck(snapshot, records, original["source_manifest"])
            except LinkedSourceSnapshotError as exc:
                raise HarnessStateError(exc.code) from None
            self._store(row, state, saved)
            return self._view(row, state, saved, verified=True)

    async def inspect(self, *, session_id, organization_id, actor_id):
        """Fresh snapshot or payload-free invalidated audit state; never old READY."""
        ctx = dict(session_id=session_id, organization_id=organization_id, actor_id=actor_id)
        async with self.factory() as db, db.begin():
            row, state, now = await self._authorized(db, ctx)
            if "correspondence" not in (row.extraction_metadata or {}):
                raise HarnessStateError("CORRESPONDENCE_NOT_BOUND")
            saved, checked = await self._verify(
                db, ctx, row, state, row.extraction_metadata["correspondence"], now)
            return self._view(row, state, saved, verified=checked is not None)

    async def revalidate(self, *, session_id, organization_id, actor_id, expected_version, request):
        """Recheck the caller's explicit current applicability/revision snapshot."""
        self._version(expected_version)
        original = validate_linked_source_request(request, limits=self.limits)
        resolve_drawing_correspondence(**deepcopy(original), limits=self.limits)
        ctx = dict(session_id=session_id, organization_id=organization_id, actor_id=actor_id)
        async with self.factory() as db, db.begin():
            row, state, now = await self._authorized(db, ctx)
            if row.version != expected_version:
                raise HarnessStateError("VERSION_CONFLICT")
            saved = (row.extraction_metadata or {}).get("correspondence")
            if saved is None:
                raise HarnessStateError("CORRESPONDENCE_NOT_BOUND")
            if type(saved) is dict and saved.get("status") != "INVALIDATED":
                self.harness._active(state)
            saved, checked = await self._verify(
                db, ctx, row, state, saved, now, current_request=original)
            return self._view(row, state, saved, verified=checked is not None)

    async def control(self, *, session_id, organization_id, actor_id, expected_version, action):
        """Pause/resume/cancel this bound session; resume cannot bypass verification."""
        self._version(expected_version)
        if action not in ("pause", "resume", "cancel"):
            raise HarnessStateError("INVALID_ACTION")
        ctx = dict(session_id=session_id, organization_id=organization_id, actor_id=actor_id)
        async with self.factory() as db, db.begin():
            row, state, now = await self._authorized(db, ctx)
            if row.version != expected_version:
                raise HarnessStateError("VERSION_CONFLICT")
            saved = (row.extraction_metadata or {}).get("correspondence")
            if saved is None:
                raise HarnessStateError("CORRESPONDENCE_NOT_BOUND")
            saved, checked = await self._verify(db, ctx, row, state, saved, now)
            if checked is None:
                return self._view(row, state, saved, verified=False)
            if state["cancelled"]:
                raise HarnessStateError("SESSION_CANCELLED")
            if action == "resume" and not state["paused"]:
                raise HarnessStateError("NOT_PAUSED")
            state["generation"] += 1
            state["paused"] = action == "pause"
            state["cancelled"] = action == "cancel"
            for unit in state["units"].values():
                if unit["status"] == "RUNNING":
                    unit.update(status="INTERRUPTED", token=None, error_code="E_INTERRUPTED")
            self._store(row, state, saved)
            return self._view(row, state, saved, verified=True)
