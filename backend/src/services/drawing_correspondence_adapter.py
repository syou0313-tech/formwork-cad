"""Read-only, opt-in source snapshot adapter for correspondence proposals.

This is NOT the persisted import harness and is not an adoption/approval path.
Every explicit propose/replay checks the linked Drawing rows under shared row
locks. It checks stored SHA/page counts, not source-file bytes or OCR correctness.
Source/context observations still must be supplied independently by the caller.
A shared revision_id means a caller-established common applicability set, not
equal local sheet revision labels. The DB has no such revision/scope mapping.
A valid floor_id proves project membership, not that a drawing depicts that floor.
No phase-3 fields are filled in and no source is inferred from a matching mark.

There is no automatic invalidation after return, saved checkpoint, model/provider,
API/Celery integration, ImportCandidate/Member write or human-review overwrite.
Replay requires the original independently retained request. Hashes are integrity
comparisons, not signatures or proof that caller-provided observations are true.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any
from uuid import UUID

from sqlalchemy import select

from src.db.models import Drawing, Floor, Project, User
from src.services.drawing_correspondence import resolve_drawing_correspondence
from src.services.import_harness_contract import (
    HarnessContractError, Limits, canonical_digest, canonical_json, validate_sha256,
)
from src.services.import_harness_service import HarnessStateError

ADAPTER_VERSION = "drawing-correspondence-adapter-v1"
MAX_LINKED_DOCUMENTS = 16
_REQUEST_KEYS = {"member_types", "instances", "source_manifest", "trusted_evidence"}
_MANIFEST_KEYS = {"document_id", "source_sha256", "page_count", "revision_id", "scope_id"}
_LIMITATIONS = (
    "not_connected_to_persisted_import_harness",
    "no_automatic_invalidation_after_return",
    "not_approved_for_adoption",
    "source_bytes_and_observation_accuracy_not_verified",
    "floor_scope_revision_semantics_not_verified",
)


def _fail(code: str, path: str = "$") -> None:
    raise HarnessContractError(code, path)


def _uuid(value: Any, path: str) -> UUID:
    if isinstance(value, UUID):
        # asyncpg returns a UUID subclass. Normalize its binary value, while
        # keeping the separate canonical-string gate strict.
        return UUID(bytes=value.bytes)
    if type(value) is not str:
        _fail("invalid_database_id", path)
    try:
        result = UUID(value)
    except (ValueError, AttributeError):
        _fail("invalid_database_id", path)
    if str(result) != value:
        _fail("noncanonical_database_id", path)
    return result


def validate_linked_source_request(request: Any, *, limits: Limits = Limits()) -> dict:
    """Bound/copy a caller's exact request; never enrich absent scope metadata.

    The pure resolver owns its observation/evidence contract. This additional
    database adapter contract requires a canonical Drawing UUID per manifest row.
    revision_id/scope_id are observations, not trusted database metadata.
    """
    canonical_json(request, limits, kind="input")
    if type(request) is not dict or set(request) != _REQUEST_KEYS:
        _fail("invalid_correspondence_request")
    if any(type(request[key]) is not list for key in _REQUEST_KEYS):
        _fail("invalid_correspondence_request")
    manifest = request["source_manifest"]
    if not 1 <= len(manifest) <= MAX_LINKED_DOCUMENTS:
        _fail("linked_document_limit", "$.source_manifest")
    seen = set()
    for index, row in enumerate(manifest):
        path = f"$.source_manifest[{index}]"
        if type(row) is not dict or set(row) != _MANIFEST_KEYS:
            _fail("invalid_linked_source_manifest", path)
        # JSON identifiers must remain strings, not Python UUID instances.
        if type(row["document_id"]) is not str:
            _fail("invalid_database_id", path + ".document_id")
        identity = _uuid(row["document_id"], path + ".document_id")
        if identity in seen:
            _fail("duplicate_linked_document", path)
        seen.add(identity)
        source = validate_sha256(row["source_sha256"])
        if source != row["source_sha256"]:
            _fail("noncanonical_source_sha256", path)
        if type(row["page_count"]) is not int or not 1 <= row["page_count"] <= 100000:
            _fail("invalid_linked_page_count", path)
        for field in ("revision_id", "scope_id"):
            value = row[field]
            if value is not None and (type(value) is not str or not value.strip() or len(value) > 255):
                _fail("invalid_linked_context", path + "." + field)
    return deepcopy(request)


class DrawingCorrespondenceAdapter:
    """Snapshot-only DB authorization and deterministic proposal/replay.

    A fresh session factory is required, like the existing import harness.
    Database rows are never changed. Shared locks stabilize authorization and
    the bounded linked-source snapshot only until this method returns.
    """

    def __init__(self, session_factory, *, limits: Limits | None = None):
        if not callable(session_factory):
            _fail("session_factory_required")
        self.factory = session_factory
        self.limits = limits if limits is not None else Limits()
        if not isinstance(self.limits, Limits):
            _fail("invalid_limits")

    @staticmethod
    def _scope_ids(*, organization_id, project_id, floor_id, actor_id) -> dict[str, UUID]:
        return {
            key: _uuid(value, "$.scope." + key)
            for key, value in (
                ("organization_id", organization_id), ("project_id", project_id),
                ("floor_id", floor_id), ("actor_id", actor_id),
            )
        }

    async def _check_sources(self, db, scope: dict, manifest: list[dict]) -> None:
        # Same lock order as the harness: project, actor, floor, drawing IDs.
        project = (await db.execute(select(Project).where(
            Project.id == scope["project_id"],
            Project.organization_id == scope["organization_id"],
        ).with_for_update(read=True))).scalar_one_or_none()
        if project is None:
            raise HarnessStateError("NOT_FOUND")
        if (project.settings or {}).get("status") == "approved":
            raise HarnessStateError("PROJECT_APPROVED")
        actor = (await db.execute(select(User).where(
            User.id == scope["actor_id"],
            User.organization_id == scope["organization_id"],
        ).with_for_update(read=True))).scalar_one_or_none()
        if actor is None or actor.is_active is not True or actor.role not in ("owner", "admin", "member"):
            raise HarnessStateError("ACTOR_FORBIDDEN")
        floor = (await db.execute(select(Floor).where(
            Floor.id == scope["floor_id"], Floor.project_id == scope["project_id"],
        ).with_for_update(read=True))).scalar_one_or_none()
        if floor is None:
            raise HarnessStateError("SOURCE_NOT_FOUND")
        ids = [UUID(row["document_id"]) for row in manifest]
        drawings = (await db.execute(select(Drawing).where(
            Drawing.id.in_(ids), Drawing.project_id == scope["project_id"],
        ).order_by(Drawing.id).with_for_update(read=True))).scalars().all()
        registry = {str(drawing.id): drawing for drawing in drawings}
        if len(registry) != len(manifest):
            raise HarnessStateError("SOURCE_NOT_FOUND")
        for item in manifest:
            drawing = registry[item["document_id"]]
            if (drawing.content_sha256 != item["source_sha256"]
                    or type(drawing.page_count) is not int
                    or drawing.page_count != item["page_count"]):
                raise HarnessStateError("SOURCE_CHANGED")

    def _artifact(self, scope: dict, request: dict) -> dict:
        payload = resolve_drawing_correspondence(**deepcopy(request), limits=self.limits)
        identity = {key: str(value) for key, value in scope.items()}
        artifact = {
            "adapter_version": ADAPTER_VERSION,
            "scope": identity,
            "input_digest": canonical_digest(
                {"adapter_version": ADAPTER_VERSION, "scope": identity, "request": request},
                self.limits, kind="input",
            ),
            "payload": payload,
            "payload_digest": canonical_digest(payload, self.limits, kind="output"),
            "requires_review": True,
            "source_check": "database_metadata_snapshot_only",
            "persistence": "not_persisted",
            "limitations": list(_LIMITATIONS),
        }
        canonical_json(artifact, self.limits, kind="output")
        return artifact

    async def propose(self, *, organization_id, project_id, floor_id, actor_id,
                      request: dict) -> dict:
        """Return an unconfirmed proposal; no source file or model is accessed."""
        scope = self._scope_ids(organization_id=organization_id, project_id=project_id,
                                floor_id=floor_id, actor_id=actor_id)
        original = validate_linked_source_request(request, limits=self.limits)
        async with self.factory() as db, db.begin():
            with db.no_autoflush:
                await self._check_sources(db, scope, original["source_manifest"])
                return self._artifact(scope, original)

    async def replay(self, *, organization_id, project_id, floor_id, actor_id,
                     request: dict, artifact: dict) -> dict:
        """Recheck live source metadata and exact deterministic output.

        An artifact alone cannot authorize replay. The caller supplies the
        independently retained original request and current authorized actor.
        This is explicit revalidation, not a durable approval/freshness token.
        """
        scope = self._scope_ids(organization_id=organization_id, project_id=project_id,
                                floor_id=floor_id, actor_id=actor_id)
        original = validate_linked_source_request(request, limits=self.limits)
        canonical_json(artifact, self.limits, kind="output")
        saved = deepcopy(artifact)
        async with self.factory() as db, db.begin():
            with db.no_autoflush:
                await self._check_sources(db, scope, original["source_manifest"])
                expected = self._artifact(scope, original)
                if canonical_json(saved, self.limits, kind="output") != canonical_json(
                        expected, self.limits, kind="output"):
                    raise HarnessStateError("CORRESPONDENCE_REPLAY_CHANGED")
                return deepcopy(expected)
