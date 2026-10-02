#!/usr/bin/env python3
"""Project the fixed 364-member truth set through the production tile merger.

This verifier deliberately reads no JWW file, database, or external API.  It
turns the already-reviewed ``ground-truth.json`` bboxes into deterministic tile
observations and exercises the same coordinate mapping/deduplication code used
by the import pipeline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Sequence

from src.services.image_tiling_service import ImageTilingService, TileDescriptor
from src.services.tiled_extraction_service import TiledExtractionService


EXPECTED_GROUND_TRUTH_SHA256 = (
    "f4c0f604be69087d451fa757508847279172cb3056e5f60d326af9ce3d6d3540"
)
PAGE_SIZE = (8192, 5786)
EXPECTED_TILE_LOADS = [90, 119, 63, 56, 75, 39]
EXPECTED_RAW_OBSERVATIONS = 442
EXPECTED_MEMBER_COUNTS = {"FND": 96, "COL": 96, "FGB": 172}
BBOX_TOLERANCE = 1e-12


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _positive_intersection(
    bbox_px: tuple[float, float, float, float],
    window_px: tuple[int, int, int, int],
) -> tuple[float, float, float, float] | None:
    left = max(bbox_px[0], window_px[0])
    top = max(bbox_px[1], window_px[1])
    right = min(bbox_px[2], window_px[2])
    bottom = min(bbox_px[3], window_px[3])
    if left >= right or top >= bottom:
        return None
    return left, top, right, bottom


def _tile_local_bbox(
    clipped_px: tuple[float, float, float, float], tile: TileDescriptor
) -> list[float]:
    left, top, right, bottom = tile.window_px
    width = right - left
    height = bottom - top
    return [
        (clipped_px[0] - left) / width,
        (clipped_px[1] - top) / height,
        (clipped_px[2] - left) / width,
        (clipped_px[3] - top) / height,
    ]


def _page_bbox_px(bbox: list[float]) -> tuple[float, float, float, float]:
    width, height = PAGE_SIZE
    return bbox[0] * width, bbox[1] * height, bbox[2] * width, bbox[3] * height


def _point_member(
    member_type: str,
    source: dict[str, Any],
    grid: dict[str, str],
) -> dict[str, Any]:
    if member_type == "FND":
        width = source["formwork_width_mm"] / 1000
        depth = source["formwork_depth_mm"] / 1000
    else:
        width = source["width_mm"] / 1000
        depth = source["depth_mm"] / 1000
    bottom = source["bottom_mm_from_1fl"] / 1000
    top = source["top_mm_from_1fl"] / 1000
    return {
        "type": member_type,
        "name": source["symbol"],
        "width": width,
        "depth": depth,
        "height": source["height_mm"] / 1000,
        "pos_z": (bottom + top) / 2,
        "grid_x": grid["x"],
        "grid_y": grid["y"],
        "confidence": 1.0,
    }


def _beam_member(source: dict[str, Any]) -> dict[str, Any]:
    direction = source["direction"]
    length = source["centerline_length_mm"] / 1000
    outer_width = source["outer_width_mm"] / 1000
    bottom = source["selected_outer_bottom_mm_from_1fl_for_injection"] / 1000
    top = source["selected_outer_top_mm_from_1fl_for_injection"] / 1000
    if direction == "X":
        width, depth = length, outer_width
        from_grid = source["start_grid"]["x"]
        to_grid = source["end_grid"]["x"]
        perpendicular = {"grid_y": source["start_grid"]["y"]}
    else:
        width, depth = outer_width, length
        from_grid = source["start_grid"]["y"]
        to_grid = source["end_grid"]["y"]
        perpendicular = {"grid_x": source["start_grid"]["x"]}
    return {
        "type": "FGB",
        # The physical beam id is intentionally not mixed into the AI name.
        "name": source["symbol"],
        "direction": direction,
        "from_grid": from_grid,
        "to_grid": to_grid,
        **perpendicular,
        "width": width,
        "depth": depth,
        "height": source["selected_outer_height_mm_for_injection"] / 1000,
        "pos_z": (bottom + top) / 2,
        "confidence": 0.5 if source["assumption"] is not None else 1.0,
    }


def _truth_members(
    ground_truth: dict[str, Any],
) -> list[tuple[dict[str, Any], list[float]]]:
    members: list[tuple[dict[str, Any], list[float]]] = []
    for placement in ground_truth["placements"]:
        for member_type, key in (("FND", "foundation"), ("COL", "column")):
            source = placement[key]
            members.append(
                (_point_member(member_type, source, placement["grid"]), source["source_bbox"])
            )
    for beam in ground_truth["ground_beams"]:
        members.append((_beam_member(beam), beam["source_bbox"]))
    return members


def _global_context(ground_truth: dict[str, Any]) -> dict[str, Any]:
    grids = ground_truth["grids"]
    return {
        "page_type": "FLOOR_PLAN",
        "building_dimensions": {
            "width": grids["x_coordinates_m"][-1],
            "depth": grids["y_coordinates_m"][-1],
            "grid_labels_x": [
                {"label": label, "position": position}
                for label, position in zip(
                    grids["x_labels"], grids["x_coordinates_m"], strict=True
                )
            ],
            "grid_labels_y": [
                {"label": label, "position": position}
                for label, position in zip(
                    grids["y_labels"], grids["y_coordinates_m"], strict=True
                )
            ],
        },
    }


def _project_to_tiles(
    truth_members: Iterable[tuple[dict[str, Any], list[float]]],
    tiles: tuple[TileDescriptor, ...],
) -> list[tuple[TileDescriptor, dict[str, Any]]]:
    per_tile: dict[int, list[dict[str, Any]]] = {tile.tile_id: [] for tile in tiles}
    for member, source_bbox in truth_members:
        bbox_px = _page_bbox_px(source_bbox)
        for tile in tiles:
            clipped = _positive_intersection(bbox_px, tile.window_px)
            if clipped is None:
                continue
            observation = dict(member)
            observation["bbox_2d"] = _tile_local_bbox(clipped, tile)
            per_tile[tile.tile_id].append(observation)
    return [
        (tile, {"success": True, "members": per_tile[tile.tile_id]})
        for tile in tiles
    ]


def _identity(member: dict[str, Any]) -> tuple[str, ...]:
    if member["type"] in {"FND", "COL"}:
        return (
            "POINT",
            member["type"],
            member["name"],
            member["grid_x"],
            member["grid_y"],
        )
    direction = member["direction"]
    first, second = sorted((member["from_grid"], member["to_grid"]))
    perpendicular = member["grid_y" if direction == "X" else "grid_x"]
    return "LINEAR", member["type"], member["name"], direction, first, second, perpendicular


def _quantity_tuple(member: dict[str, Any]) -> tuple[Any, ...]:
    return (
        *_identity(member),
        member["width"],
        member["depth"],
        member["height"],
        member["pos_z"],
    )


def _expected_by_identity(
    truth_members: Iterable[tuple[dict[str, Any], list[float]]],
) -> tuple[dict[tuple[str, ...], tuple[dict[str, Any], list[float]]], bool]:
    result: dict[tuple[str, ...], tuple[dict[str, Any], list[float]]] = {}
    unique = True
    for member, bbox in truth_members:
        identity = _identity(member)
        if identity in result:
            unique = False
            continue
        result[identity] = member, bbox
    return result, unique


def _evaluate_merge(
    ground_truth: dict[str, Any],
    tiles: tuple[TileDescriptor, ...],
    tile_results: list[tuple[TileDescriptor, dict[str, Any]]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    truth_members = _truth_members(ground_truth)
    expected, identities_unique = _expected_by_identity(truth_members)
    context = _global_context(ground_truth)
    merged = TiledExtractionService.merge_tile_results(context, tile_results)
    members = merged.members if merged.success else []
    actual_counts = Counter(member.get("type") for member in members)
    expected_identity_counts = Counter(expected.keys())
    identities_valid = True
    try:
        actual_identity_counts = Counter(_identity(member) for member in members)
        actual_quantity_tuples = Counter(_quantity_tuple(member) for member in members)
    except (KeyError, TypeError, ValueError):
        identities_valid = False
        actual_identity_counts = Counter()
        actual_quantity_tuples = Counter()
    expected_quantity_tuples = Counter(
        _quantity_tuple(member) for member, _ in expected.values()
    )

    bbox_valid = identities_valid and len(members) == len(expected)
    max_bbox_error = 0.0
    if bbox_valid:
        for member in members:
            try:
                expected_bbox = expected[_identity(member)][1]
                actual_bbox = member["bbox_2d"]
                errors = [
                    abs(float(actual) - float(wanted))
                    for actual, wanted in zip(actual_bbox, expected_bbox, strict=True)
                ]
            except (KeyError, TypeError, ValueError):
                bbox_valid = False
                break
            max_bbox_error = max(max_bbox_error, *errors)

    anchors = [member for member in members if member.get("is_anchor") is True]
    anchor_identity = None
    if len(anchors) == 1:
        anchor_identity = (
            anchors[0].get("type"),
            anchors[0].get("grid_x"),
            anchors[0].get("grid_y"),
        )
    pickup_values = [member.get("pickup_order") for member in members]
    pickup_contiguous = pickup_values == list(range(1, 365))

    reversed_results = [
        (tile, {**result, "members": list(reversed(result["members"]))})
        for tile, result in reversed(tile_results)
    ]
    reversed_merged = TiledExtractionService.merge_tile_results(context, reversed_results)
    tile_loads = [len(result["members"]) for _, result in tile_results]
    assertions = {
        "truth_member_count_exact": len(truth_members) == 364,
        "truth_identities_unique": identities_unique and len(expected) == 364,
        "tile_count_exact": len(tiles) == 6,
        "tile_loads_exact": tile_loads == EXPECTED_TILE_LOADS,
        "projected_observation_count_exact": sum(tile_loads)
        == EXPECTED_RAW_OBSERVATIONS,
        "merge_success": merged.success,
        "raw_observations_exact": merged.raw_observation_count
        == EXPECTED_RAW_OBSERVATIONS,
        "merged_members_exact": len(members) == 364,
        "duplicate_count_exact": merged.duplicate_count == 78,
        "member_type_counts_exact": actual_counts == Counter(EXPECTED_MEMBER_COUNTS),
        "strong_identity_counter_exact": identities_valid
        and actual_identity_counts == expected_identity_counts,
        "quantity_tuples_exact": identities_valid
        and actual_quantity_tuples == expected_quantity_tuples,
        "conflicts_and_findings_zero": not merged.findings
        and merged.conflict_count == 0,
        "bbox_reconstruction_within_tolerance": bbox_valid
        and max_bbox_error <= BBOX_TOLERANCE,
        "only_x12_y1_column_is_anchor": anchor_identity == ("COL", "X12", "Y1"),
        "pickup_order_is_1_through_364": pickup_contiguous,
        "reversed_merge_success": reversed_merged.success,
        "reversed_tile_and_observation_order_equal": reversed_merged.success
        and merged.success
        and reversed_merged.as_normalized_dict() == merged.as_normalized_dict(),
    }
    metrics = {
        "tile_count": len(tiles),
        "tile_loads": tile_loads,
        "raw_observation_count": merged.raw_observation_count,
        "merged_member_count": len(members),
        "duplicate_count": merged.duplicate_count,
        "member_counts": {
            str(member_type): count
            for member_type, count in sorted(actual_counts.items(), key=lambda item: str(item[0]))
        },
        "conflict_count": merged.conflict_count,
        "finding_count": len(merged.findings),
        "max_bbox_absolute_error": max_bbox_error if bbox_valid else None,
        "anchor": (
            {
                "type": anchor_identity[0],
                "grid_x": anchor_identity[1],
                "grid_y": anchor_identity[2],
            }
            if anchor_identity is not None
            else None
        ),
        "pickup_order": {
            "first": pickup_values[0] if pickup_values else None,
            "last": pickup_values[-1] if pickup_values else None,
            "contiguous": pickup_contiguous,
        },
    }
    return metrics, assertions


def _build_result(ground_truth_path: Path) -> dict[str, Any]:
    repo_root = Path(__file__).resolve().parents[3]
    ground_truth_sha = _sha256(ground_truth_path)
    ground_truth = json.loads(ground_truth_path.read_text(encoding="utf-8"))

    tiler = ImageTilingService()
    tiles = tiler.plan(PAGE_SIZE)
    truth_members = _truth_members(ground_truth)
    tile_results = _project_to_tiles(truth_members, tiles)
    metrics, merge_assertions = _evaluate_merge(ground_truth, tiles, tile_results)
    assertions = {
        "ground_truth_sha_exact": ground_truth_sha
        == EXPECTED_GROUND_TRUTH_SHA256,
        **merge_assertions,
    }
    image_tiling_path = repo_root / "backend/src/services/image_tiling_service.py"
    tiled_extraction_path = repo_root / "backend/src/services/tiled_extraction_service.py"
    return {
        "schema_version": 1,
        "passed": all(assertions.values()),
        "scope": {
            "verified": (
                "fixed ground-truth bbox coordinate projection, overlap deduplication, "
                "strong-locator identity, quantity preservation, anchor and order"
            ),
            "not_verified": [
                "Gemini recognition",
                "the historical single-request 504 response",
                "AI prompt accuracy",
                "a live 364-member AI import",
            ],
            "source_access": "ground-truth.json only; no JWW, API, or database access",
            "ground_beam_bbox_note": (
                "FGB source_bbox is the label evidence region; physical identity is "
                "verified by symbol plus direction, unordered endpoints, and perpendicular grid"
            ),
        },
        "inputs": {
            "ground_truth_sha256": ground_truth_sha,
            "image_tiling_service_sha256": _sha256(image_tiling_path),
            "tiled_extraction_service_sha256": _sha256(tiled_extraction_path),
            "page_size_px": list(PAGE_SIZE),
            "tile_size_px": tiler.tile_size,
            "overlap_px": tiler.overlap,
            "max_tiles": tiler.max_tiles,
        },
        "merge": metrics,
        "assertions": assertions,
    }


def _failure_result() -> dict[str, Any]:
    """Return a stable fail-closed record without exposing exception content."""

    return {
        "schema_version": 1,
        "passed": False,
        "scope": {
            "verified": "none; verifier could not build the normal result",
            "not_verified": ["all tiled merge acceptance conditions"],
            "source_access": "no successful verification result",
        },
        "inputs": {},
        "merge": {},
        "assertions": {"result_built": False},
        "error_code": "E_VERIFIER_RESULT_BUILD",
    }


def _write_result(path: Path, result: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main(argv: Sequence[str] | None = None) -> int:
    directory = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ground-truth",
        type=Path,
        default=directory / "ground-truth.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=directory / "tiled-merge-result.json",
    )
    args = parser.parse_args(argv)

    try:
        result = _build_result(args.ground_truth.resolve())
    except Exception:
        result = _failure_result()
    try:
        _write_result(args.output, result)
    except Exception:
        print("tiled merge verification: result_write_failed", file=sys.stderr)
        return 2
    merge = result.get("merge") if isinstance(result.get("merge"), dict) else {}
    print(
        "tiled merge verification: "
        f"passed={result['passed']} raw={merge.get('raw_observation_count')} "
        f"merged={merge.get('merged_member_count')}"
    )
    return 0 if result["passed"] is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
