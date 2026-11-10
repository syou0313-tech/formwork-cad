"""Read-only inspection of manually selected display regions; never an AI permit.

The caller authorizes the floor and its drawing before invoking this service.
Normalized display coordinates are proposals, not verified original-image crops.
The selection UUID only correlates a browser request and is not approval history.
"""
import hashlib
import json
import math
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from src.services.drawing_service import CONTENT_VALIDATION_VERSION
from src.services.import_harness_contract import HarnessContractError
from src.services.linked_source_snapshot import (
    LinkedSourceLimits,
    LinkedSourceRecord,
    LinkedSourceSnapshotError,
    LinkedSourceSnapshotVerifier,
)

REGION_LIMITS = {"small": 1, "medium": 2, "large": 4}


class LocalTrialPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["small", "medium", "large"]
    drawing_id: UUID
    page: StrictInt = Field(ge=1, le=100000)
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    regions: tuple[tuple[float, float, float, float], ...] = Field(min_length=1, max_length=4)
    selection_id: UUID

    @field_validator("regions", mode="before")
    @classmethod
    def validate_coordinates(cls, value):
        if type(value) not in (list, tuple) or not 1 <= len(value) <= 4:
            raise ValueError("one_to_four_regions_required")
        seen = set()
        for region in value:
            if type(region) not in (list, tuple) or len(region) != 4:
                raise ValueError("four_region_coordinates_required")
            if any(type(item) not in (int, float) or not 0 <= item <= 1
                   or not math.isfinite(item) for item in region):
                raise ValueError("finite_normalized_coordinates_required")
            x0, y0, x1, y1 = region
            if not (x0 < x1 and y0 < y1):
                raise ValueError("positive_region_area_required")
            if tuple(region) in seen:
                raise ValueError("duplicate_region")
            seen.add(tuple(region))
        return value

    @model_validator(mode="after")
    def validate_mode_limit(self):
        if len(self.regions) > REGION_LIMITS[self.mode]:
            raise ValueError("selected_size_region_limit_exceeded")
        return self


class LocalTrialPreviewUnavailable(ValueError):
    """A stable code, deliberately excluding paths and customer contents."""


async def inspect_local_trial_preview(
    request: LocalTrialPreviewRequest, *, drawing, project_id: UUID, floor_id: UUID,
    organization_id: UUID, actor_id: UUID,
) -> dict:
    """Verify recorded bytes without refreshing metadata, saving or sending anything.

    Physical source changes after this bounded check remain possible. No stored
    snapshot, cost bound, model choice, approval, dispatch or budget is created.
    """
    if drawing.id != request.drawing_id or drawing.project_id != project_id:
        raise LocalTrialPreviewUnavailable("drawing_scope_changed")
    if (drawing.content_validation_version != CONTENT_VALIDATION_VERSION
            or drawing.content_sha256 != request.source_sha256):
        raise LocalTrialPreviewUnavailable("source_version_changed_or_unverified")
    try:
        record = LinkedSourceRecord.from_drawing(drawing)
        if request.page > record.page_count:
            raise LocalTrialPreviewUnavailable("source_page_unavailable")
        verifier = LinkedSourceSnapshotVerifier(limits=LinkedSourceLimits(max_files=1))
        snapshot = await verifier.capture([record], [{
            "document_id": record.document_id,
            "source_sha256": request.source_sha256,
            "page_count": record.page_count,
        }])
    except (HarnessContractError, LinkedSourceSnapshotError) as exc:
        raise LocalTrialPreviewUnavailable("source_unavailable_or_changed") from exc

    preview = {
        "profile": "local_trial_preview_only",
        "selection_id": str(request.selection_id),
        "mode": request.mode,
        "project_id": str(project_id),
        "floor_id": str(floor_id),
        "drawing_id": str(request.drawing_id),
        "page": request.page,
        "source_sha256": request.source_sha256,
        "regions": [list(region) for region in request.regions],
        "planned_call_count": len(request.regions) * 3,
        "cost_status": "unconfirmed",
        "estimated_cost": None,
        "guaranteed_cost_limit": None,
        "live_attempts_authorized": 0,
        "approval_status": "missing",
        "snapshot_retained": False,
        "render_geometry_verified": False,
        "dispatch_contract_connected": False,
        "model_status": "unconfigured",
        "budget_reserved": False,
    }
    # Include server-authenticated identity and the observed file identity in the
    # digest, but never disclose internal paths or treat this hash as a signature.
    digest_input = {"preview": preview, "organization_id": str(organization_id),
                    "actor_id": str(actor_id), "observed_source": snapshot.to_dict()}
    preview["preview_digest"] = hashlib.sha256(json.dumps(
        digest_input, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()
    return preview
