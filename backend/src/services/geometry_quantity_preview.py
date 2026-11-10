"""Source-checked review preview; never saves quantities or advances a harness.

The existing dedicated correspondence service owns authorization, source-byte
verification, parent-checkpoint checks and invalidation. This wrapper does not
open a generic harness path. An invalidating inspect can write its existing
audit/pause state; the preview itself never edits input, candidates or Members.
"""
from __future__ import annotations

from copy import deepcopy

from src.services.drawing_correspondence_harness import DrawingCorrespondenceHarnessService
from src.services.geometry_quantity_bridge import (
    BRIDGE_VERSION, propose_geometry_quantities,
)
from src.services.import_harness_contract import canonical_digest, canonical_json
from src.services.import_harness_service import HarnessStateError

PREVIEW_VERSION = "geometry-quantity-preview-v1"
_REQUEST_KEYS = ("member_types", "instances", "source_manifest", "trusted_evidence")


class GeometryQuantityPreviewService:
    def __init__(self, correspondence: DrawingCorrespondenceHarnessService):
        if not isinstance(correspondence, DrawingCorrespondenceHarnessService):
            raise HarnessStateError("GUARDED_CORRESPONDENCE_SERVICE_REQUIRED")
        self.correspondence = correspondence
        self.limits = correspondence.limits

    @staticmethod
    def _usable(view: dict) -> bool:
        return (view.get("snapshot_valid") is True and view.get("checkpoint_status") == "UNCONFIRMED"
                and view.get("status") == "PENDING" and not view.get("paused") and not view.get("cancelled")
                and type(view.get("payload")) is dict
                and view.get("source_check") == "verified_current_operation")

    def _binding(self, view: dict) -> dict:
        return {**{name: view[name] for name in
                   ("session_id", "version", "generation", "status", "checkpoint_status", "request_digest")},
                "payload_digest": canonical_digest(view["payload"], self.limits, kind="output")}

    def _withheld(self, view: dict, reason: str) -> dict:
        result = {
            "schema_version": PREVIEW_VERSION, "bridge_version": BRIDGE_VERSION,
            "session_id": view["session_id"], "session_version": view["version"],
            "status": "unresolved", "authority": "proposal_only", "confirmation": "unconfirmed",
            "adoption_permitted": False, "requires_review": True, "preview": None,
            "unresolved_reasons": [reason], "source_check": view.get("source_check"),
            "checkpoint_status": view.get("checkpoint_status"),
            "limitations": ["no_quantity_persistence_or_harness_stage_progress",
                            "source_may_change_after_final_inspect"],
        }
        canonical_json(result, self.limits, kind="output")
        return result

    async def preview(self, *, session_id, organization_id, actor_id, expected_version,
                      validated_geometry=None) -> dict:
        # Snapshot caller inputs before awaiting. They are never built from model
        # outputs or the correspondence proposal's cross-section dimensions.
        canonical_json(validated_geometry, self.limits)
        geometry = deepcopy(validated_geometry)
        context = dict(session_id=session_id, organization_id=organization_id, actor_id=actor_id)
        before = await self.correspondence.inspect(**context)
        if not self._usable(before):
            return self._withheld(before, "correspondence_snapshot_unavailable")
        if type(expected_version) is not int or expected_version < 1:
            raise HarnessStateError("INVALID_EXPECTED_VERSION")
        if before["version"] != expected_version:
            raise HarnessStateError("VERSION_CONFLICT")
        binding = self._binding(before)
        request = {key: deepcopy(before["payload"][key]) for key in _REQUEST_KEYS}
        if canonical_digest(request, self.limits) != before["request_digest"]:
            raise HarnessStateError("CORRESPONDENCE_PREVIEW_BINDING_MISMATCH")
        result = propose_geometry_quantities(request, validated_geometry=geometry, limits=self.limits)
        if result["correspondence"] != before["payload"]:
            raise HarnessStateError("CORRESPONDENCE_PREVIEW_REPLAY_MISMATCH")
        after = await self.correspondence.inspect(**context)
        if not self._usable(after) or self._binding(after) != binding:
            return self._withheld(after, "correspondence_changed_during_quantity_preview")
        response = {
            "schema_version": PREVIEW_VERSION, "bridge_version": BRIDGE_VERSION,
            "session_id": before["session_id"], "session_version": before["version"],
            "status": result["status"], "authority": "proposal_only", "confirmation": "unconfirmed",
            "adoption_permitted": False, "requires_review": True, "preview": result,
            "unresolved_reasons": [], "binding": binding,
            "source_check": "verified_before_and_after_preview",
            "limitations": ["no_quantity_persistence_or_harness_stage_progress",
                            "independent_geometry_validation_not_authenticated",
                            "source_may_change_after_final_inspect"],
        }
        canonical_json(response, self.limits, kind="output")
        return response

