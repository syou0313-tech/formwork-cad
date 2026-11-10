"""Sequential tiled AI extraction and deterministic observation merge.

The service is deliberately pure with respect to the database.  It accepts one
already-rendered page PNG and either returns one complete legacy-shaped extraction
or a visible pre-commit failure; partial tile pages are never accepted.
"""

from __future__ import annotations

import copy
import inspect
import json
import math
from dataclasses import dataclass, field
from typing import Any, Sequence
from uuid import UUID

from src.core.error_codes import user_message
from src.services.image_tiling_service import (
    DEFAULT_MAX_TILES,
    DEFAULT_TILE_OVERLAP,
    DEFAULT_TILE_SIZE,
    ImageTilingService,
    TileDescriptor,
)
from src.services.member_schedule_service import normalize_symbol

# Merge tolerances are intentionally small and explicit.  Drawing dimensions use
# metres, so 0.001 is one millimetre.  Schedule properties ending in ``_mm`` use
# their native millimetre unit and tolerate one millimetre.
METRE_CONFLICT_TOLERANCE = 0.001
MILLIMETRE_CONFLICT_TOLERANCE = 1.0
GRID_POSITION_TOLERANCE = 1e-6
# Overview measurements can differ by a few millimetres after OCR/scale
# conversion. Origins and outer-grid extents within one centimetre are clamped
# to the declared page dimensions; larger disagreements reject the context.
CONTEXT_GRID_TOLERANCE_METRES = 0.01
# Full-width observations in adjacent default tiles overlap by about 0.055 IoU.
# A 0.05 floor keeps those clipped observations mergeable while the same-tile
# uniqueness guard below prevents weak many-to-one chains.
FALLBACK_MIN_IOU = 0.05
FALLBACK_MIN_CENTER_TOLERANCE_PX = 12.0
BBOX_EDGE_TOLERANCE = 1e-6

_POINT_TYPES = frozenset({"COL", "FND", "PIT", "DOM"})
_BUSINESS_TYPE_ORDER = {
    member_type: index
    for index, member_type in enumerate(
        (
            "COL", "GIR", "BEM", "WAL", "SLB", "FND", "FGB", "PAR",
            "STR", "RWL", "PIT", "DOM", "EVE", "HRW", "OTH",
        )
    )
}
_INTERNAL_MEMBER_KEYS = frozenset(
    {
        "tile_id", "tile_row", "tile_col", "item_index", "window_px",
        "core_px", "ownership_core_px", "provenance",
    }
)
_LOCATOR_FIELDS = (
    "direction", "from_grid", "to_grid", "grid_x", "grid_y", "grid_location",
)
_CONTRACT_QUANTITY_FIELDS = frozenset(
    {
        "width",
        "depth",
        "height",
        "length_m",
        "pos_z",
        "properties.count",
        "properties.step_count",
        "properties.pitch_mm",
        "properties.riser",
        "properties.tread",
        "properties.on_ground",
    }
)
_MEMBER_NUMERIC_FIELDS = (
    "width", "depth", "height", "length_m", "pos_z", "relative_x", "relative_y", "confidence",
)
_PROPERTY_NUMERIC_FIELDS = (
    "step_count", "riser", "tread", "pitch_mm", "count",
)


class _ContextConflict(ValueError):
    pass


class _InvalidMemberNumeric(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class _GridContext:
    width: float
    depth: float
    x: dict[str, float]
    y: dict[str, float]

    @property
    def eastmost(self) -> float:
        return max(self.x.values())

    @property
    def southmost(self) -> float:
        return min(self.y.values())


@dataclass(slots=True)
class _Observation:
    tile: TileDescriptor
    item_index: int
    member: dict[str, Any]
    local_bbox: tuple[float, float, float, float]
    global_bbox: tuple[float, float, float, float]
    strong_identity: tuple[str, ...] | None
    owner_core: bool
    not_clipped: bool
    completeness: int
    confidence: float

    @property
    def stable_key(self) -> tuple[int, int]:
        return self.tile.tile_id, self.item_index

    @property
    def type_name(self) -> tuple[str, str]:
        return (
            str(self.member.get("type") or "").strip().upper(),
            normalize_symbol(self.member.get("name") or ""),
        )


@dataclass(slots=True)
class TiledMergeResult:
    success: bool
    members: list[dict[str, Any]] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    raw_observation_count: int = 0
    duplicate_count: int = 0
    error: str | None = None
    error_code: str | None = None

    @property
    def conflict_count(self) -> int:
        return sum(1 for finding in self.findings if finding.get("code") == "W_TILE_CONFLICT")

    def as_normalized_dict(self) -> dict[str, Any]:
        """Stable, content-only representation used by regression tests/callers."""

        return {
            "success": self.success,
            "members": copy.deepcopy(self.members),
            "findings": copy.deepcopy(self.findings),
            "raw_observation_count": self.raw_observation_count,
            "duplicate_count": self.duplicate_count,
            "conflict_count": self.conflict_count,
            "error": self.error,
            "error_code": self.error_code,
        }


class TiledExtractionService:
    """Run one context call, sequential tile calls, and one deterministic merge."""

    def __init__(
        self,
        tile_size: int = DEFAULT_TILE_SIZE,
        overlap: int = DEFAULT_TILE_OVERLAP,
        max_tiles: int = DEFAULT_MAX_TILES,
    ) -> None:
        self.tiler = ImageTilingService(
            tile_size=tile_size,
            overlap=overlap,
            max_tiles=max_tiles,
        )

    @staticmethod
    async def _ensure_active(progress: Any | None) -> None:
        method = getattr(progress, "ensure_active", None)
        if method is None:
            return
        result = method()
        if inspect.isawaitable(result):
            await result

    @staticmethod
    async def _report(
        progress: Any | None,
        phase: str,
        percentage: int,
        message: str,
        *,
        extra: dict[str, Any] | None = None,
    ) -> None:
        method = getattr(progress, "report", None)
        if method is None:
            return
        result = method(phase, percentage, message, extra=extra)
        if inspect.isawaitable(result):
            await result

    @staticmethod
    def _failure(
        *,
        code: str,
        step: str,
        message: str | None = None,
        findings: list[dict[str, Any]] | None = None,
        error_detail: str | None = None,
    ) -> dict[str, Any]:
        return {
            "success": False,
            "data_committed": False,
            "step": step,
            "error": message or user_message(code),
            "error_code": code,
            "error_detail": error_detail,
            "tile_findings": findings or [],
        }

    @staticmethod
    def _context_failure(reason: str) -> dict[str, Any]:
        message = user_message("E_TILE_CONTEXT_CONFLICT")
        return TiledExtractionService._failure(
            code="E_TILE_CONTEXT_CONFLICT",
            step="AI_CONTEXT",
            message=message,
            error_detail=f"context_validation:{reason}",
            findings=[
                {
                    "code": "E_TILE_CONTEXT_CONFLICT",
                    "severity": "reject",
                    "message": message,
                    "detail": {"reason": reason},
                }
            ],
        )

    @staticmethod
    def _planning_failure() -> dict[str, Any]:
        return TiledExtractionService._failure(
            code="E_TILE_CONTEXT_CONFLICT",
            step="TILE_PLAN",
            message=user_message("E_TILE_CONTEXT_CONFLICT"),
            error_detail="invalid_page_or_tile_plan",
            findings=[
                {
                    "code": "E_TILE_CONTEXT_CONFLICT",
                    "severity": "reject",
                    "message": user_message("E_TILE_CONTEXT_CONFLICT"),
                    "detail": {"reason": "invalid_page_or_tile_plan"},
                }
            ],
        )

    @staticmethod
    def _incomplete_tile_failure(
        tile: TileDescriptor, source_error_code: str | None
    ) -> dict[str, Any]:
        message = user_message("E_TILE_INCOMPLETE", tile_id=tile.tile_id)
        finding = {
            "code": "E_TILE_INCOMPLETE",
            "severity": "reject",
            "message": message,
            "detail": {
                "tile_id": tile.tile_id,
                "row": tile.row,
                "col": tile.col,
                "source_error_code": source_error_code or "E_INTERNAL",
            },
        }
        return TiledExtractionService._failure(
            code="E_TILE_INCOMPLETE",
            step="AI_TILE",
            message=message,
            error_detail=f"tile:{tile.tile_id}:{source_error_code or 'E_INTERNAL'}",
            findings=[finding],
        )

    async def extract(
        self,
        page_png: bytes,
        ai_service: Any,
        project_id: UUID,
        progress: Any | None = None,
    ) -> dict[str, Any]:
        """Extract one complete page without making any database mutation."""

        try:
            page_size = self.tiler.png_size(page_png)
            # Planning happens before overview/context creation, so invalid overlap or a
            # tile-budget overflow cannot spend an AI request.
            tiles = self.tiler.plan(page_size)
            overview = self.tiler.overview_png(page_png)
        except ValueError:
            return self._planning_failure()

        await self._ensure_active(progress)
        await self._report(
            progress,
            "AI_CONTEXT",
            15,
            "図面全体の寸法と通り芯を解析しています",
            extra={"tile_count": len(tiles)},
        )
        try:
            context_result = await ai_service.extract_anchor_context(
                overview, project_id, mime_type="image/png"
            )
        except Exception:
            return self._failure(
                code="E_INTERNAL",
                step="AI_CONTEXT",
                message=user_message("E_INTERNAL"),
                error_detail="context_call_failed",
            )
        if not isinstance(context_result, dict) or not context_result.get("success"):
            source_code = (
                context_result.get("error_code")
                if isinstance(context_result, dict)
                else None
            )
            code = source_code or "E_TILE_CONTEXT_CONFLICT"
            # Gemini error bodies can contain raw model output.  The reusable core
            # exposes only the stable, actionable message and code.
            message = user_message(code)
            return self._failure(
                code=code,
                step="AI_CONTEXT",
                message=message,
                error_detail=f"context_error:{code}",
            )

        try:
            grids = self._validate_context(context_result)
        except _ContextConflict as exc:
            return self._context_failure(str(exc))
        tile_context = self._build_tile_context(context_result, grids)

        tile_results: list[tuple[TileDescriptor, dict[str, Any]]] = []
        try:
            with self.tiler.iter_crop_png(page_png, tiles) as crops:
                for tile_index, crop in enumerate(crops):
                    tile = crop.tile
                    try:
                        await self._ensure_active(progress)
                        percentage = (
                            44
                            if len(tiles) == 1
                            else 16 + round(tile_index * 28 / (len(tiles) - 1))
                        )
                        await self._report(
                            progress,
                            "AI_TILE",
                            percentage,
                            f"タイル {tile_index + 1}/{len(tiles)} を解析しています",
                            extra={
                                "current_tile": tile_index + 1,
                                "tile_count": len(tiles),
                            },
                        )
                        try:
                            result = await ai_service.extract_anchor_tile(
                                crop.image_data,
                                tile_context,
                                tile.as_metadata(),
                                project_id,
                                mime_type="image/png",
                            )
                        except Exception:
                            return self._incomplete_tile_failure(tile, "E_INTERNAL")
                        if (
                            not isinstance(result, dict)
                            or not result.get("success")
                            or not isinstance(result.get("members"), list)
                        ):
                            source_code = (
                                result.get("error_code")
                                if isinstance(result, dict)
                                else None
                            )
                            return self._incomplete_tile_failure(tile, source_code)
                        tile_results.append((tile, result))
                    finally:
                        # The result contains no image data.  Drop each encoded crop
                        # before asking the iterator to create the next one.
                        del crop
        except ValueError:
            return self._planning_failure()

        merged = self.merge_tile_results(tile_context, tile_results)
        await self._ensure_active(progress)
        if not merged.success:
            message = merged.error or user_message("E_TILE_CONTEXT_CONFLICT")
            return self._failure(
                code=merged.error_code or "E_TILE_CONTEXT_CONFLICT",
                step="AI_TILE",
                message=message,
                findings=merged.findings,
                error_detail="merge_validation_failed",
            )

        call_results = [context_result, *(result for _, result in tile_results)]
        models_used: list[str] = []
        fallback_models: list[str] = []
        model_fallback = False
        for call_result in call_results:
            raw_model = call_result.get("model_used")
            model = raw_model.strip() if isinstance(raw_model, str) else ""
            if model and model not in models_used:
                models_used.append(model)
            used_fallback = call_result.get("model_fallback") is True
            model_fallback = model_fallback or used_fallback
            if used_fallback and model and model not in fallback_models:
                fallback_models.append(model)
        if fallback_models:
            model_used = fallback_models[0]
        elif model_fallback and models_used:
            # A fallback flag without per-call model metadata is rare, but the
            # last observed member model is a safer legacy value than context pro.
            model_used = models_used[-1]
        else:
            model_used = models_used[0] if models_used else None
        legacy_dimensions = self._legacy_building_dimensions(
            context_result, tile_context
        )
        return {
            "success": True,
            "members": merged.members,
            "building_dimensions": legacy_dimensions,
            "page_type": context_result.get("page_type"),
            "page_type_reason": context_result.get("page_type_reason"),
            "scale_info": copy.deepcopy(tile_context.get("scale_info")),
            "model_used": model_used,
            "models_used": models_used,
            "model_fallback": model_fallback,
            "tiled_import": {
                "tile_count": len(tiles),
                "raw_observation_count": merged.raw_observation_count,
                "duplicate_count": merged.duplicate_count,
                "conflict_count": merged.conflict_count,
                "page_size": {
                    "width_px": page_size[0],
                    "height_px": page_size[1],
                },
            },
            "tile_findings": merged.findings,
        }

    @staticmethod
    def _finite_number(value: Any) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        try:
            number = float(value)
        except OverflowError:
            return None
        return number if math.isfinite(number) else None

    @classmethod
    def _validate_member_numerics(cls, member: dict[str, Any]) -> None:
        """Reject malformed nullable quantities before ranking can select them."""

        for field_name in _MEMBER_NUMERIC_FIELDS:
            value = member.get(field_name)
            if value is not None and cls._finite_number(value) is None:
                raise _InvalidMemberNumeric(field_name)

        if isinstance(member.get("input_evidence"), dict):
            from src.services.extraction_validation_service import ExtractionValidationService
            if ExtractionValidationService.validate_numeric_input({"members": [member]}) is not None:
                raise _InvalidMemberNumeric("input_evidence")

        properties = member.get("properties")
        if properties is None:
            return
        if not isinstance(properties, dict):
            raise _InvalidMemberNumeric("properties")
        on_ground = properties.get("on_ground")
        if on_ground is not None and type(on_ground) is not bool:
            raise _InvalidMemberNumeric("properties.on_ground")
        for field_name in _PROPERTY_NUMERIC_FIELDS:
            value = properties.get(field_name)
            if value is not None and cls._finite_number(value) is None:
                raise _InvalidMemberNumeric(f"properties.{field_name}")

    @classmethod
    def _validate_grid_table(cls, table: Any, axis: str) -> dict[str, float]:
        if not isinstance(table, list) or not table:
            raise _ContextConflict(f"missing_{axis}_grid_table")
        grid: dict[str, float] = {}
        for entry in table:
            if not isinstance(entry, dict):
                raise _ContextConflict(f"invalid_{axis}_grid_entry")
            label = normalize_symbol(entry.get("label") or "")
            position = cls._finite_number(entry.get("position"))
            if not label or position is None:
                raise _ContextConflict(f"invalid_{axis}_grid_entry")
            previous = grid.get(label)
            if previous is not None and abs(previous - position) > GRID_POSITION_TOLERANCE:
                raise _ContextConflict(f"contradictory_{axis}_grid_label")
            grid[label] = position
        return grid

    @classmethod
    def _validate_axis_extent(
        cls, grid: dict[str, float], dimension: float, axis: str
    ) -> dict[str, float]:
        """Validate and clamp an axis within the documented 1cm OCR tolerance."""

        positions = tuple(grid.values())
        origin = min(positions)
        outer = max(positions)

        def outside_tolerance(delta: float) -> bool:
            return delta > CONTEXT_GRID_TOLERANCE_METRES and not math.isclose(
                delta,
                CONTEXT_GRID_TOLERANCE_METRES,
                rel_tol=0.0,
                abs_tol=1e-12,
            )

        if outside_tolerance(abs(origin)):
            raise _ContextConflict(f"{axis}_grid_origin_not_zero")
        if any(position < 0 or position > dimension for position in positions):
            raise _ContextConflict(f"{axis}_grid_position_out_of_range")
        if outside_tolerance(abs(outer - dimension)):
            raise _ContextConflict(f"{axis}_grid_extent_mismatch")
        if outside_tolerance(abs((outer - origin) - dimension)):
            raise _ContextConflict(f"{axis}_grid_span_mismatch")

        normalized: dict[str, float] = {}
        for label, position in grid.items():
            if math.isclose(
                position, origin, rel_tol=0.0, abs_tol=GRID_POSITION_TOLERANCE
            ):
                normalized[label] = 0.0
            elif math.isclose(
                position, outer, rel_tol=0.0, abs_tol=GRID_POSITION_TOLERANCE
            ):
                normalized[label] = dimension
            else:
                normalized[label] = position
        return normalized

    @classmethod
    def _validate_context(cls, context: dict[str, Any]) -> _GridContext:
        if context.get("page_type") not in (None, "FLOOR_PLAN"):
            raise _ContextConflict("page_is_not_floor_plan")
        dimensions = context.get("building_dimensions")
        if not isinstance(dimensions, dict):
            raise _ContextConflict("missing_building_dimensions")
        width = cls._finite_number(dimensions.get("width"))
        depth = cls._finite_number(dimensions.get("depth"))
        if width is None or depth is None or width <= 0 or depth <= 0:
            raise _ContextConflict("nonpositive_building_dimensions")
        x_grid = cls._validate_grid_table(dimensions.get("grid_labels_x"), "x")
        y_grid = cls._validate_grid_table(dimensions.get("grid_labels_y"), "y")
        return _GridContext(
            width=width,
            depth=depth,
            x=cls._validate_axis_extent(x_grid, width, "x"),
            y=cls._validate_axis_extent(y_grid, depth, "y"),
        )

    @staticmethod
    def _anchor_label(grid: dict[str, float], position: float) -> str:
        """Choose one normalized label deterministically when aliases coincide."""

        return min(label for label, value in grid.items() if value == position)

    @classmethod
    def _build_tile_context(
        cls, context: dict[str, Any], grids: _GridContext
    ) -> dict[str, Any]:
        """Build the primitive-only context object shared by every tile call."""

        scale = context.get("scale_info")
        sanitized_scale = None
        if isinstance(scale, dict):
            sanitized_scale = {
                key: scale[key]
                for key in ("unit", "scale")
                if isinstance(scale.get(key), str)
            }
        eastmost = grids.eastmost
        southmost = grids.southmost
        return {
            "page_type": (
                context.get("page_type")
                if isinstance(context.get("page_type"), str)
                else None
            ),
            "building_dimensions": {
                "width": grids.width,
                "depth": grids.depth,
                "grid_labels_x": [
                    {"label": label, "position": position}
                    for label, position in sorted(
                        grids.x.items(), key=lambda item: (item[1], item[0])
                    )
                ],
                "grid_labels_y": [
                    {"label": label, "position": position}
                    for label, position in sorted(
                        grids.y.items(), key=lambda item: (item[1], item[0])
                    )
                ],
            },
            "scale_info": sanitized_scale,
            "canonical_anchor": {
                "grid_x": {
                    "label": cls._anchor_label(grids.x, eastmost),
                    "position": eastmost,
                },
                "grid_y": {
                    "label": cls._anchor_label(grids.y, southmost),
                    "position": southmost,
                },
            },
        }

    @classmethod
    def _legacy_building_dimensions(
        cls, context: dict[str, Any], tile_context: dict[str, Any]
    ) -> dict[str, Any]:
        """Project sanitized dimensions while retaining valid legacy spacings."""

        result = copy.deepcopy(tile_context["building_dimensions"])
        source = context.get("building_dimensions")
        if not isinstance(source, dict):
            return result
        for key in ("grid_spacings_x", "grid_spacings_y"):
            raw_values = source.get(key)
            if not isinstance(raw_values, list):
                continue
            values = [cls._finite_number(value) for value in raw_values]
            if all(value is not None and value >= 0 for value in values):
                result[key] = values
        return result

    @staticmethod
    def _grid_location_pair(
        member: dict[str, Any], grids: _GridContext
    ) -> tuple[str, str] | None:
        direct_x = normalize_symbol(member.get("grid_x") or "")
        direct_y = normalize_symbol(member.get("grid_y") or "")
        if direct_x in grids.x and direct_y in grids.y:
            return direct_x, direct_y

        location = normalize_symbol(member.get("grid_location") or "")
        if not location:
            return None
        matches = {
            (grid_x, grid_y)
            for grid_x in grids.x
            for grid_y in grids.y
            if location in (grid_x + grid_y, grid_y + grid_x)
        }
        return next(iter(matches)) if len(matches) == 1 else None

    @classmethod
    def _strong_identity(
        cls, member: dict[str, Any], grids: _GridContext
    ) -> tuple[str, ...] | None:
        member_type = str(member.get("type") or "").strip().upper()
        name = normalize_symbol(member.get("name") or "")
        if not member_type or not name:
            return None
        direction = str(member.get("direction") or "").strip().upper()
        if direction in ("X", "Y"):
            start = normalize_symbol(member.get("from_grid") or "")
            end = normalize_symbol(member.get("to_grid") or "")
            perpendicular = normalize_symbol(
                member.get("grid_y") if direction == "X" else member.get("grid_x")
            )
            travel_grid = grids.x if direction == "X" else grids.y
            perpendicular_grid = grids.y if direction == "X" else grids.x
            if (
                start in travel_grid
                and end in travel_grid
                and perpendicular in perpendicular_grid
            ):
                first, second = sorted((start, end))
                return (
                    "LINEAR", member_type, name, direction, first, second, perpendicular,
                )
            return None

        pair = cls._grid_location_pair(member, grids)
        if pair is not None and member_type in _POINT_TYPES:
            return "POINT", member_type, name, pair[0], pair[1]
        return None

    @classmethod
    def _completeness(cls, member: dict[str, Any]) -> int:
        fields = ("type", "name", "width", "depth", "height", "pos_z", "bbox_2d")
        score = sum(member.get(name) is not None and member.get(name) != "" for name in fields)
        direction = str(member.get("direction") or "").strip().upper()
        if direction in ("X", "Y"):
            score += sum(
                bool(member.get(name)) for name in ("direction", "from_grid", "to_grid")
            )
            score += bool(member.get("grid_y") if direction == "X" else member.get("grid_x"))
        else:
            score += sum(bool(member.get(name)) for name in ("grid_x", "grid_y", "grid_location"))
        properties = member.get("properties")
        if isinstance(properties, dict):
            score += sum(value is not None for value in properties.values())
        return int(score)

    @staticmethod
    def _map_field_readings(
        member: dict[str, Any], tile: TileDescriptor, item_index: int
    ) -> None:
        """Map only current-tile evidence; never reinterpret another view's box."""
        evidence = member.get("input_evidence")
        if not isinstance(evidence, dict) or "field_readings" not in evidence:
            return
        readings = evidence["field_readings"]
        # Nullable evidence is a legacy/missing observation, not malformed.
        if readings is None:
            return
        markers: list[str] = []
        if not isinstance(readings, list):
            markers.append("field_readings.malformed")
        else:
            for index, reading in enumerate(readings):
                if not isinstance(reading, dict):
                    markers.append("field_readings.malformed")
                    continue
                # These are server annotations, not claims accepted from the AI.
                reading.pop("tile_sources", None)
                reading.pop("bbox_coordinate_space", None)
                raw_bbox = copy.deepcopy(reading.get("bbox_2d"))
                reading["tile_sources"] = [{
                    "tile_id": tile.tile_id,
                    "item_index": item_index,
                    "field_reading_index": index,
                    "local_bbox_2d": raw_bbox if reading.get("source_scope") == "current_view" else None,
                    "reported_bbox_2d": raw_bbox,
                }]
                scope = reading.get("source_scope")
                if scope == "current_view":
                    try:
                        reading["bbox_2d"] = list(
                            ImageTilingService.map_bbox_to_page(raw_bbox, tile)
                        )
                        reading["bbox_coordinate_space"] = "page"
                    except (TypeError, ValueError, OverflowError):
                        # Keep the invalid original for review; do not invent a box.
                        reading["bbox_coordinate_space"] = "invalid_tile"
                        markers.append("field_readings.bbox")
                else:
                    reading["bbox_coordinate_space"] = (
                        "unresolved_reference" if scope == "referenced_view" else "unknown"
                    )
        if markers:
            unresolved = evidence.get("unresolved_fields")
            if not isinstance(unresolved, list):
                unresolved = [] if unresolved is None else [unresolved]
            evidence["unresolved_fields"] = [*unresolved, *dict.fromkeys(markers)]

    @staticmethod
    def _merge_field_readings(
        member: dict[str, Any], cluster: Sequence[_Observation]
    ) -> None:
        """Retain losing observations, deduplicating only identical evidence."""
        readings: list[Any] = []
        by_content: dict[str, dict[str, Any]] = {}
        markers: list[str] = []
        found = False
        for observation in sorted(cluster, key=lambda item: item.stable_key):
            evidence = observation.member.get("input_evidence")
            if not isinstance(evidence, dict):
                continue
            values = evidence.get("field_readings")
            if "field_readings" not in evidence:
                continue
            found = True
            if values is None:
                continue
            if not isinstance(values, list):
                # Preserve malformed original, visibly unresolved.
                values = [values]
                markers.append("field_readings.malformed")
            for reading in values:
                if not isinstance(reading, dict):
                    readings.append(copy.deepcopy(reading))
                    markers.append("field_readings.malformed")
                    continue
                content = {key: value for key, value in reading.items()
                           if key != "tile_sources"}
                signature = json.dumps(content, sort_keys=True, ensure_ascii=False)
                existing = by_content.get(signature)
                if existing is None:
                    existing = copy.deepcopy(reading)
                    readings.append(existing)
                    by_content[signature] = existing
                else:
                    for source in reading.get("tile_sources", []):
                        if source not in existing["tile_sources"]:
                            existing["tile_sources"].append(copy.deepcopy(source))
            unresolved_markers = evidence.get("unresolved_fields")
            if not isinstance(unresolved_markers, list):
                unresolved_markers = [unresolved_markers]
            for marker in unresolved_markers:
                if isinstance(marker, str) and marker.startswith("field_readings."):
                    markers.append(marker)
        if not found:
            return
        evidence = member.get("input_evidence")
        if not isinstance(evidence, dict):
            evidence = {}
            member["input_evidence"] = evidence
        evidence["field_readings"] = readings
        unresolved = evidence.get("unresolved_fields")
        if not isinstance(unresolved, list):
            unresolved = [] if unresolved is None else [unresolved]
        evidence["unresolved_fields"] = [
            *unresolved, *(marker for marker in dict.fromkeys(markers) if marker not in unresolved)
        ]

    @classmethod
    def _observation(
        cls,
        tile: TileDescriptor,
        item_index: int,
        member: dict[str, Any],
        grids: _GridContext,
    ) -> _Observation:
        cls._validate_member_numerics(member)
        raw_bbox = member.get("bbox_2d")
        global_bbox = ImageTilingService.map_bbox_to_page(raw_bbox, tile)
        # Convert only after strict validation, so bool/NaN do not become ordinary
        # floats before ``map_bbox_to_page`` has a chance to reject them.
        local_bbox = tuple(float(value) for value in raw_bbox)
        page_width, page_height = tile.page_size
        center_x_px = (global_bbox[0] + global_bbox[2]) * page_width / 2
        center_y_px = (global_bbox[1] + global_bbox[3]) * page_height / 2
        core_left, core_top, core_right, core_bottom = tile.core_px
        owner_core = (
            core_left <= center_x_px < core_right
            and core_top <= center_y_px < core_bottom
        )
        clipped = (
            local_bbox[0] <= BBOX_EDGE_TOLERANCE
            or local_bbox[1] <= BBOX_EDGE_TOLERANCE
            or local_bbox[2] >= 1 - BBOX_EDGE_TOLERANCE
            or local_bbox[3] >= 1 - BBOX_EDGE_TOLERANCE
        )
        confidence = cls._finite_number(member.get("confidence"))
        mapped_member = copy.deepcopy(member)
        mapped_member["bbox_2d"] = list(global_bbox)
        cls._map_field_readings(mapped_member, tile, item_index)
        return _Observation(
            tile=tile,
            item_index=item_index,
            member=mapped_member,
            local_bbox=local_bbox,
            global_bbox=global_bbox,
            strong_identity=cls._strong_identity(member, grids),
            owner_core=owner_core,
            not_clipped=not clipped,
            completeness=cls._completeness(member),
            confidence=confidence if confidence is not None else 0.0,
        )

    @staticmethod
    def _bbox_iou(
        first: tuple[float, float, float, float],
        second: tuple[float, float, float, float],
    ) -> float:
        left = max(first[0], second[0])
        top = max(first[1], second[1])
        right = min(first[2], second[2])
        bottom = min(first[3], second[3])
        intersection = max(0.0, right - left) * max(0.0, bottom - top)
        if intersection <= 0:
            return 0.0
        area_first = (first[2] - first[0]) * (first[3] - first[1])
        area_second = (second[2] - second[0]) * (second[3] - second[1])
        return intersection / (area_first + area_second - intersection)

    @staticmethod
    def _overlapping_tiles(first: TileDescriptor, second: TileDescriptor) -> bool:
        if first.tile_id == second.tile_id:
            return False
        a_left, a_top, a_right, a_bottom = first.window_px
        b_left, b_top, b_right, b_bottom = second.window_px
        return (
            max(a_left, b_left) < min(a_right, b_right)
            and max(a_top, b_top) < min(a_bottom, b_bottom)
        )

    @classmethod
    def _fallback_similarity(
        cls, first: _Observation, second: _Observation
    ) -> tuple[bool, float, float]:
        if first.type_name != second.type_name or not first.type_name[1]:
            return False, 0.0, math.inf
        if not cls._overlapping_tiles(first.tile, second.tile):
            return False, 0.0, math.inf
        iou = cls._bbox_iou(first.global_bbox, second.global_bbox)
        page_width, page_height = first.tile.page_size
        first_center = (
            (first.global_bbox[0] + first.global_bbox[2]) * page_width / 2,
            (first.global_bbox[1] + first.global_bbox[3]) * page_height / 2,
        )
        second_center = (
            (second.global_bbox[0] + second.global_bbox[2]) * page_width / 2,
            (second.global_bbox[1] + second.global_bbox[3]) * page_height / 2,
        )
        distance = math.dist(first_center, second_center)
        spans = [
            (bbox[2] - bbox[0]) * page_width
            for bbox in (first.global_bbox, second.global_bbox)
        ] + [
            (bbox[3] - bbox[1]) * page_height
            for bbox in (first.global_bbox, second.global_bbox)
        ]
        center_tolerance = max(FALLBACK_MIN_CENTER_TOLERANCE_PX, max(spans) / 2)
        return iou >= FALLBACK_MIN_IOU or distance <= center_tolerance, iou, distance

    @classmethod
    def _clusters(cls, observations: list[_Observation]) -> list[list[_Observation]]:
        parent = list(range(len(observations)))
        strong_sets = [
            ({observation.strong_identity} if observation.strong_identity else set())
            for observation in observations
        ]
        tile_sets = [{observation.tile.tile_id} for observation in observations]

        def find(index: int) -> int:
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        def union(
            first_index: int, second_index: int, *, fallback: bool = False
        ) -> bool:
            first_root = find(first_index)
            second_root = find(second_index)
            if first_root == second_root:
                return True
            combined = strong_sets[first_root] | strong_sets[second_root]
            if len(combined) > 1:
                return False
            if fallback and tile_sets[first_root] & tile_sets[second_root]:
                # Weak bbox evidence is one-to-one across tiles.  Otherwise one
                # ambiguous crop observation can bridge two real same-name members
                # emitted by its neighbor.
                return False
            if first_root > second_root:
                first_root, second_root = second_root, first_root
            parent[second_root] = first_root
            strong_sets[first_root] = combined
            tile_sets[first_root] |= tile_sets[second_root]
            return True

        by_identity: dict[tuple[str, ...], int] = {}
        for index, observation in enumerate(observations):
            identity = observation.strong_identity
            if identity is None:
                continue
            previous = by_identity.get(identity)
            if previous is None:
                by_identity[identity] = index
            else:
                union(previous, index)

        candidates: list[tuple[float, float, tuple[int, int], tuple[int, int], int, int]] = []
        for first_index, first in enumerate(observations):
            for second_index in range(first_index + 1, len(observations)):
                second = observations[second_index]
                if first.strong_identity is not None and second.strong_identity is not None:
                    continue
                compatible, iou, distance = cls._fallback_similarity(first, second)
                if compatible:
                    candidates.append(
                        (-iou, distance, first.stable_key, second.stable_key,
                         first_index, second_index)
                    )
        for _, _, _, _, first_index, second_index in sorted(candidates):
            union(first_index, second_index, fallback=True)

        grouped: dict[int, list[_Observation]] = {}
        for index, observation in enumerate(observations):
            grouped.setdefault(find(index), []).append(observation)
        clusters = [sorted(group, key=lambda item: item.stable_key) for group in grouped.values()]
        return sorted(clusters, key=lambda group: group[0].stable_key)

    @staticmethod
    def _winner(cluster: Sequence[_Observation]) -> _Observation:
        return min(
            cluster,
            key=lambda observation: (
                -int(observation.owner_core),
                -int(observation.not_clipped),
                -observation.completeness,
                -observation.confidence,
                observation.tile.tile_id,
                observation.item_index,
            ),
        )

    @staticmethod
    def _clean_member(member: dict[str, Any]) -> dict[str, Any]:
        return {
            key: copy.deepcopy(value)
            for key, value in member.items()
            if key not in _INTERNAL_MEMBER_KEYS
            and not key.startswith("_tile")
            and not key.startswith("_provenance")
        }

    @staticmethod
    def _canonical_locator_source(
        cluster: Sequence[_Observation],
    ) -> tuple[tuple[str, ...], _Observation] | None:
        """Return the sole strong locator and stable provenance in a cluster."""

        identities = {
            observation.strong_identity
            for observation in cluster
            if observation.strong_identity is not None
        }
        if len(identities) != 1:
            return None
        identity = next(iter(identities))
        source = min(
            (
                observation
                for observation in cluster
                if observation.strong_identity == identity
            ),
            key=lambda observation: observation.stable_key,
        )
        return identity, source

    @classmethod
    def _apply_canonical_locator(
        cls, member: dict[str, Any], cluster: Sequence[_Observation]
    ) -> _Observation | None:
        """Project only canonical locator fields onto the quantity winner."""

        resolved = cls._canonical_locator_source(cluster)
        if resolved is None:
            return None
        identity, source = resolved
        for field_name in _LOCATOR_FIELDS:
            member.pop(field_name, None)

        if identity[0] == "POINT":
            member["grid_x"] = identity[3]
            member["grid_y"] = identity[4]
        elif identity[0] == "LINEAR":
            direction = identity[3]
            member["direction"] = direction
            member["from_grid"] = identity[4]
            member["to_grid"] = identity[5]
            member["grid_y" if direction == "X" else "grid_x"] = identity[6]
        return source

    @staticmethod
    def _identity_text(cluster: Sequence[_Observation]) -> str:
        strong = next(
            (observation.strong_identity for observation in cluster if observation.strong_identity),
            None,
        )
        if strong:
            return "|".join(strong)
        member_type, name = cluster[0].type_name
        bbox = cluster[0].global_bbox
        return f"FALLBACK|{member_type}|{name}|{bbox[0]:.6f},{bbox[1]:.6f}"

    @staticmethod
    def _field_value(member: dict[str, Any], field_name: str) -> Any:
        if field_name.startswith("properties."):
            properties = member.get("properties")
            if isinstance(properties, dict):
                return properties.get(field_name.split(".", 1)[1])
            return None
        if field_name == "endpoints":
            start = member.get("from_grid")
            end = member.get("to_grid")
            return [start, end] if start is not None and end is not None else None
        return member.get(field_name)

    @staticmethod
    def _canonical_field(field_name: str, value: Any) -> Any:
        if field_name == "endpoints" and isinstance(value, list):
            return tuple(sorted(normalize_symbol(item or "") for item in value))
        if field_name in {"grid_x", "grid_y", "grid_location"}:
            return normalize_symbol(value or "")
        if field_name == "direction":
            return str(value or "").strip().upper()
        return value

    @classmethod
    def _values_conflict(cls, field_name: str, values: Sequence[Any]) -> bool:
        canonical = [cls._canonical_field(field_name, value) for value in values]
        if all(isinstance(value, (int, float)) and not isinstance(value, bool)
               for value in canonical):
            millimetre_fields = {
                "properties.pitch_mm", "properties.riser", "properties.tread",
            }
            tolerance = (
                MILLIMETRE_CONFLICT_TOLERANCE
                if field_name in millimetre_fields
                else METRE_CONFLICT_TOLERANCE
            )
            numbers = [float(value) for value in canonical]
            return max(numbers) - min(numbers) > tolerance
        return any(canonical[0] != value for value in canonical[1:])

    @classmethod
    def _conflict_finding(
        cls,
        cluster: Sequence[_Observation],
        winner: _Observation,
        grids: _GridContext,
        resolved_member: dict[str, Any],
        locator_source: _Observation | None,
    ) -> dict[str, Any] | None:
        field_names = (
            "width", "depth", "height", "length_m", "pos_z",
            "properties.count", "properties.step_count", "properties.pitch_mm",
            "properties.riser", "properties.tread", "properties.on_ground",
            "relative_x", "relative_y", "grid_x", "grid_y", "grid_location",
            "direction", "endpoints",
        )
        conflicts: list[dict[str, Any]] = []
        strong_grid_location = (
            locator_source is not None
            and cls._coordinates_from_grid(resolved_member, grids) is not None
        )
        for field_name in field_names:
            if strong_grid_location and field_name in {"relative_x", "relative_y"}:
                # These raw AI values are replaced by the validated grid map below;
                # warning about them would create review noise for a resolved position.
                continue
            choices = []
            for observation in cluster:
                value = cls._field_value(observation.member, field_name)
                if value is not None or field_name in _CONTRACT_QUANTITY_FIELDS:
                    choices.append(
                        {
                            "tile_id": observation.tile.tile_id,
                            "item_index": observation.item_index,
                            "value": copy.deepcopy(value),
                        }
                    )
            if len(choices) < 2 or not cls._values_conflict(
                field_name, [choice["value"] for choice in choices]
            ):
                continue
            use_locator = locator_source is not None and (
                field_name in _LOCATOR_FIELDS or field_name == "endpoints"
            )
            chosen_observation = locator_source if use_locator else winner
            chosen_member = resolved_member if use_locator else winner.member
            conflicts.append(
                {
                    "field": field_name,
                    "choices": choices,
                    "tile_ids": sorted({choice["tile_id"] for choice in choices}),
                    "chosen_value": copy.deepcopy(
                        cls._field_value(chosen_member, field_name)
                    ),
                    "chosen_tile_id": chosen_observation.tile.tile_id,
                    "chosen_item_index": chosen_observation.item_index,
                }
            )
        if not conflicts:
            return None
        identity = cls._identity_text(cluster)
        field_text = "・".join(conflict["field"] for conflict in conflicts)
        return {
            "code": "W_TILE_CONFLICT",
            "severity": "review",
            "message": user_message(
                "W_TILE_CONFLICT", identity=identity, fields=field_text
            ),
            "detail": {
                "identity": identity,
                "tile_ids": sorted({observation.tile.tile_id for observation in cluster}),
                "conflicts": conflicts,
            },
        }

    @classmethod
    def _coordinates_from_grid(
        cls, member: dict[str, Any], grids: _GridContext
    ) -> tuple[float, float] | None:
        direction = str(member.get("direction") or "").strip().upper()
        if direction in ("X", "Y"):
            start = normalize_symbol(member.get("from_grid") or "")
            end = normalize_symbol(member.get("to_grid") or "")
            if direction == "X":
                perpendicular = normalize_symbol(member.get("grid_y") or "")
                if start in grids.x and end in grids.x and perpendicular in grids.y:
                    return (grids.x[start] + grids.x[end]) / 2, grids.y[perpendicular]
            else:
                perpendicular = normalize_symbol(member.get("grid_x") or "")
                if start in grids.y and end in grids.y and perpendicular in grids.x:
                    return grids.x[perpendicular], (grids.y[start] + grids.y[end]) / 2
            return None

        pair = cls._grid_location_pair(member, grids)
        if pair and pair[0] in grids.x and pair[1] in grids.y:
            return grids.x[pair[0]], grids.y[pair[1]]
        return None

    @classmethod
    def _assign_coordinates_and_anchor(
        cls, members: list[dict[str, Any]], grids: _GridContext
    ) -> bool:
        if not members:
            return False
        located: list[int] = []
        grid_derived: set[int] = set()
        for index, member in enumerate(members):
            coordinate = cls._coordinates_from_grid(member, grids)
            if coordinate is not None:
                member["relative_x"] = coordinate[0] - grids.eastmost
                member["relative_y"] = coordinate[1] - grids.southmost
                grid_derived.add(index)
                located.append(index)
                continue
            relative_x = cls._finite_number(member.get("relative_x"))
            relative_y = cls._finite_number(member.get("relative_y"))
            if relative_x is not None and relative_y is not None:
                member["relative_x"] = relative_x
                member["relative_y"] = relative_y
                located.append(index)

        if len(located) != len(members):
            # Downstream legacy import paths coerce null coordinates to zero.  A
            # partially located page must therefore fail here instead of silently
            # stacking unresolved members on the anchor.
            return False
        distinct_positions = {
            (round(float(members[index]["relative_x"]), 9),
             round(float(members[index]["relative_y"]), 9))
            for index in located
        }
        if len(members) > 1 and len(distinct_positions) == 1 and not grid_derived:
            # A common failure response assigns every observation (0,0).  Without a
            # grid-derived point this is not a defensible global location.
            return False

        column_candidates = [
            index for index in located
            if str(members[index].get("type") or "").upper() == "COL"
        ]
        point_candidates = [
            index for index in located
            if str(members[index].get("type") or "").upper() in _POINT_TYPES
        ]
        candidates = column_candidates or point_candidates or located
        anchor_index = min(
            candidates,
            key=lambda index: (
                -float(members[index]["relative_x"]),
                float(members[index]["relative_y"]),
                normalize_symbol(members[index].get("name") or ""),
                index,
            ),
        )
        anchor_x = float(members[anchor_index]["relative_x"])
        anchor_y = float(members[anchor_index]["relative_y"])
        for member in members:
            # Grid-derived coordinates initially use the context's outer
            # east/south origin.  When no point member exists there, preserve all
            # pairwise offsets while moving the selected southeast member to the
            # legacy anchor origin required by downstream coordinate resolution.
            member["relative_x"] = float(member["relative_x"]) - anchor_x
            member["relative_y"] = float(member["relative_y"]) - anchor_y
        for index, member in enumerate(members):
            member["is_anchor"] = index == anchor_index
        return True

    @classmethod
    def _business_sort_key(cls, member: dict[str, Any]) -> tuple[Any, ...]:
        member_type = str(member.get("type") or "OTH").strip().upper()
        relative_x = cls._finite_number(member.get("relative_x"))
        relative_y = cls._finite_number(member.get("relative_y"))
        bbox = member.get("bbox_2d") if isinstance(member.get("bbox_2d"), list) else []
        return (
            _BUSINESS_TYPE_ORDER.get(member_type, len(_BUSINESS_TYPE_ORDER)),
            relative_y if relative_y is not None else math.inf,
            -relative_x if relative_x is not None else math.inf,
            normalize_symbol(member.get("name") or ""),
            member_type,
            tuple(round(float(value), 9) for value in bbox),
        )

    @classmethod
    def _merge_failure(cls, reason: str, raw_count: int = 0) -> TiledMergeResult:
        message = user_message("E_TILE_CONTEXT_CONFLICT")
        return TiledMergeResult(
            success=False,
            raw_observation_count=raw_count,
            error=message,
            error_code="E_TILE_CONTEXT_CONFLICT",
            findings=[
                {
                    "code": "E_TILE_CONTEXT_CONFLICT",
                    "severity": "reject",
                    "message": message,
                    "detail": {"reason": reason},
                }
            ],
        )

    @classmethod
    def merge_tile_results(
        cls,
        global_context: dict[str, Any],
        tile_results: Sequence[tuple[TileDescriptor, dict[str, Any]]],
    ) -> TiledMergeResult:
        """Map, deduplicate, rank, and globally locate tile observations."""

        try:
            grids = cls._validate_context(global_context)
        except _ContextConflict as exc:
            return cls._merge_failure(str(exc))

        observations: list[_Observation] = []
        for tile, result in sorted(tile_results, key=lambda item: item[0].tile_id):
            if not isinstance(result, dict) or not result.get("success"):
                message = user_message("E_TILE_INCOMPLETE", tile_id=tile.tile_id)
                return TiledMergeResult(
                    success=False,
                    error=message,
                    error_code="E_TILE_INCOMPLETE",
                    findings=[
                        {
                            "code": "E_TILE_INCOMPLETE",
                            "severity": "reject",
                            "message": message,
                            "detail": {"tile_id": tile.tile_id},
                        }
                    ],
                )
            members = result.get("members")
            if not isinstance(members, list):
                return cls._merge_failure("tile_members_missing", len(observations))
            for item_index, member in enumerate(members):
                if not isinstance(member, dict):
                    return cls._merge_failure("invalid_tile_member", len(observations))
                try:
                    observations.append(
                        cls._observation(tile, item_index, member, grids)
                    )
                except _InvalidMemberNumeric:
                    return cls._merge_failure(
                        "invalid_tile_member_numeric", len(observations) + 1
                    )
                except (TypeError, ValueError):
                    return cls._merge_failure("invalid_tile_bbox", len(observations) + 1)

        raw_count = len(observations)
        if raw_count == 0:
            return cls._merge_failure("no_mergeable_global_locations", raw_count)

        observations.sort(key=lambda item: item.stable_key)
        members: list[dict[str, Any]] = []
        findings: list[dict[str, Any]] = []
        for cluster in cls._clusters(observations):
            winner = cls._winner(cluster)
            member = cls._clean_member(winner.member)
            # 数値が同じでも「天端」と「中心」は異なる入力。別観測の意味を黙って捨てない。
            from src.services.extraction_validation_service import ExtractionValidationService
            alternatives = []
            seen_evidence: set[str] = set()
            for observation in cluster:
                if not isinstance(observation.member.get("input_evidence"), dict):
                    continue
                evidence = ExtractionValidationService.normalize_input_evidence(observation.member)
                signature = json.dumps(evidence, sort_keys=True, ensure_ascii=False)
                if signature not in seen_evidence:
                    seen_evidence.add(signature)
                    alternatives.append(evidence)
            if len(alternatives) > 1:
                member["_input_evidence_alternatives"] = alternatives[:8]
            meanings = {json.dumps({
                "level": evidence["level"],
                "dimensions": [{key: c.get(key) for key in ("basis", "width", "depth", "height", "top_m")}
                               for c in evidence["dimension_candidates"]],
                "variable_height": evidence["variable_height"],
            }, sort_keys=True) for evidence in alternatives}
            if len(meanings) > 1:
                evidence = ExtractionValidationService.normalize_input_evidence(member)
                evidence["unresolved_fields"].append("tile.input_evidence")
                # 勝者の基準で中心を算出してしまう前に、人の候補選択へ戻す。
                evidence["level"]["reference"] = "unknown"
                member["input_evidence"] = evidence
                member["_input_review_reason"] = "タイル間で寸法・高さ基準の候補が異なります。原図で適用する候補を確認してください"
            locator_source = cls._apply_canonical_locator(member, cluster)
            member["bbox_2d"] = [
                min(observation.global_bbox[0] for observation in cluster),
                min(observation.global_bbox[1] for observation in cluster),
                max(observation.global_bbox[2] for observation in cluster),
                max(observation.global_bbox[3] for observation in cluster),
            ]
            members.append(member)
            finding = cls._conflict_finding(
                cluster, winner, grids, member, locator_source
            )
            if finding is not None:
                # Candidate selection is not conflict resolution. Retain every
                # quantity/locator alternative for the shared reading contract,
                # and block ordinary confirmation until the source is checked.
                conflicts = finding["detail"]["conflicts"]
                fields = [conflict["field"] for conflict in conflicts]
                member["_reading_conflict_fields"] = fields
                member["_reading_conflicts"] = copy.deepcopy(conflicts)
                evidence = ExtractionValidationService.normalize_input_evidence(member)
                evidence["unresolved_fields"] = list(dict.fromkeys([
                    *evidence["unresolved_fields"],
                    *(f"tile.{field_name}" for field_name in fields),
                ]))
                member["input_evidence"] = evidence
                findings.append(finding)
            # Normalization above may retain only its known legacy keys. Attach
            # the union last so field-level source evidence cannot disappear.
            cls._merge_field_readings(member, cluster)

        findings.sort(
            key=lambda finding: (
                finding.get("code", ""),
                (finding.get("detail") or {}).get("identity", ""),
            )
        )
        if not cls._assign_coordinates_and_anchor(members, grids):
            failed = cls._merge_failure("no_mergeable_global_locations", raw_count)
            failed.findings = findings + failed.findings
            return failed

        members.sort(key=cls._business_sort_key)
        for pickup_order, member in enumerate(members, start=1):
            member["pickup_order"] = pickup_order
        return TiledMergeResult(
            success=True,
            members=members,
            findings=findings,
            raw_observation_count=raw_count,
            duplicate_count=raw_count - len(members),
        )
