"""専用案件へ実JWW正解データを投入し、積算A/幾何Bを分離検証する。

既存の顧客案件は一切変更しない。組織内の専用案件
``JWW積算検証 2026-08-26`` だけを作成/再利用し、案件・通り芯・部材・図面の
入力状態を厳密照合してから再計算する。

数量の扱いは次の三分離とする。

* 積算A: 製品の部材式と同じ控除前手計算を364部材ごとに照合。
* 幾何B: pipelineの接触控除後値と、採用値を読むCalculationServiceを
  364部材ごとに照合。小口はA式比較条件を揃えるためexcludeとする。
* 実施工net: 梁のclear length、底面型枠の施工要否、梁断面の併記条件分割は
  一次平面だけでは決めない。このpassedは実施工netの確定を意味しない。
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import json
import math
from collections import Counter
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import (
    CalculationHistory,
    Drawing,
    Floor,
    FormworkType,
    Grid,
    LocationType,
    Member,
    Organization,
    Project,
)
from src.db.session import engine
from src.services.calculation_service import CalculationService
from src.services.calculation_staleness import clear_stale, is_stale
from src.services.coordinate_resolver_service import CoordinateResolverService
from src.services.drawing_service import DrawingService
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.utils.jis_round import jis_round


PROJECT_NAME = "JWW積算検証 2026-08-26"
PROJECT_DESCRIPTION = (
    "SHA-256固定の実JWWを用いた基礎・基礎柱・地中梁の隔離積算検証専用案件"
)
DEFAULT_ORGANIZATION_NAME = "Default Org"
VALIDATION_ID = "jww-manual-2026-08-26-foundation-column-ground-beam-v2"
LEGACY_VALIDATION_ID = "jww-manual-2026-08-26-foundation-column-v1"
VALIDATION_METADATA_KEY = "jww_manual_validation"
EDGE_FACE_POLICY = "exclude"
QUANTITY_BASIS = "shop"
EXPECTED_SCHEMA_VERSION = 2
EXPECTED_GRID_COUNT = 20
EXPECTED_LEGACY_MEMBER_COUNT = 192
EXPECTED_MEMBER_COUNT = 364
EXPECTED_GROUND_BEAM_COUNT = 172
EXPECTED_GROUND_BEAM_GROSS_M2 = 8715.79
EXPECTED_MANUAL_CONCRETE_M3 = 5967.848
EXPECTED_DIMENSION_ASSUMPTION_IDS = {
    "FGB-X-X1-Y4-X2-Y4-SECTION-UPPER",
    "FG13A-OUTER-HEIGHT-UPPER-2150",
    "FGB-Y-X9-Y7-X9-Y8-BOX-Z-UPPER",
    "FGB-Y-X12-Y4-X12-Y5-SECTION-UPPER",
}

# session-level advisory lock。内部サービスが途中でcommitしても、
# 同じDB connectionを保持する限り解除されない。
VALIDATION_LOCK_KEY = int.from_bytes(
    hashlib.sha256(VALIDATION_ID.encode("utf-8")).digest()[:8],
    byteorder="big",
    signed=True,
)


def enum_value(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def display_number(value: float, digits: int) -> float:
    rounded = round(float(value), digits)
    return 0.0 if rounded == 0 else rounded


def current_project_settings(project_id: UUID, source_sha256: str) -> dict[str, Any]:
    return {
        "status": "draft",
        "safety_factor": 1.0,
        # 幾何BのFGB小口2面を除外し、A式（底面+側面2面）と
        # 比較可能な条件にする。図面からの推測ではなく検証用の明示設定。
        "edge_face_policy": EDGE_FACE_POLICY,
        VALIDATION_METADATA_KEY: {
            "validation_id": VALIDATION_ID,
            "project_id": str(project_id),
            "source_sha256": source_sha256,
            "ground_truth_schema_version": EXPECTED_SCHEMA_VERSION,
            "quantity_basis": {
                "value": QUANTITY_BASIS,
                "reason": "構造外形ではなく各側10mm増打ちの施工外形を投入する",
            },
            "edge_face_policy": {
                "value": EDGE_FACE_POLICY,
                "reason": "積算Aと幾何Bを底面1面+側面2面の同条件で比較する",
                "drawing_inference": False,
            },
            "fg13a_assumption_id": "FG13A-OUTER-HEIGHT-UPPER-2150",
            "ground_beam_dimension_assumption_ids": sorted(
                EXPECTED_DIMENSION_ASSUMPTION_IDS
            ),
            "quantity_boundaries": {
                "ground_beam_centerline_length": "contract_A_gross_only",
                "clear_length": "not_confirmed_from_primary_plan",
                "ground_beam_bottom_formwork": "product_formula_assumption_not_drawing_confirmed",
                "actual_construction_net": "not_claimed",
            },
        },
    }


def legacy_project_settings(project_id: UUID, source_sha256: str) -> dict[str, Any]:
    """専用案件に安全な旧192部材がある場合だけ認める移行元。"""
    return {
        "status": "draft",
        "safety_factor": 1.0,
        VALIDATION_METADATA_KEY: {
            "validation_id": LEGACY_VALIDATION_ID,
            "project_id": str(project_id),
            "source_sha256": source_sha256,
            "ground_truth_schema_version": 1,
        },
    }


def fnd_name(placement: dict[str, Any]) -> str:
    grid_name = f"{placement['grid']['x']}-{placement['grid']['y']}"
    return f"FND-{placement['foundation']['symbol']}@{grid_name}"


def col_name(placement: dict[str, Any]) -> str:
    grid_name = f"{placement['grid']['x']}-{placement['grid']['y']}"
    column = placement["column"]
    return f"COL-{column['symbol']}-{column['baseplate_symbol']}@{grid_name}"


def fgb_name(beam: dict[str, Any]) -> str:
    start = f"{beam['start_grid']['x']}-{beam['start_grid']['y']}"
    end = f"{beam['end_grid']['x']}-{beam['end_grid']['y']}"
    return f"FGB-{beam['symbol']}@{start}:{end}"


def _base_spec(
    *,
    name: str,
    member_type: str,
    grid_x_label: str,
    grid_y_label: str,
    offset_x: float,
    offset_y: float,
    width: float,
    height: float,
    depth: float,
    pos_x: float,
    pos_y: float,
    pos_z: float,
    source_bbox: list[float],
    source_drawing_id: UUID,
    ai_extracted: dict[str, Any],
    is_confirmed: bool = True,
    confidence: float = 1.0,
    needs_review: bool = False,
    review_source: str | None = None,
    review_reason: str | None = None,
    offset_z: float | None = None,
    is_anchor: bool = False,
    use_relative_coordinates: bool = True,
) -> dict[str, Any]:
    return {
        "name": name,
        "type": member_type,
        "grid_x_label": grid_x_label,
        "grid_y_label": grid_y_label,
        "offset_x": offset_x,
        "offset_y": offset_y,
        # pos_zは階内相対の部材中心。現行データではZの入力値も失わない。
        # 安全な旧v1照合だけは当時の0.0を呼出側から明示する。
        "offset_z": pos_z if offset_z is None else offset_z,
        "pos_x": pos_x,
        "pos_y": pos_y,
        "pos_z": pos_z,
        "width": width,
        "height": height,
        "depth": depth,
        "is_confirmed": is_confirmed,
        "is_locked": False,
        "is_locked_by_approval": False,
        "is_deleted": False,
        "is_snapped": False,
        "confidence_score": confidence,
        "formwork_type": "NORMAL",
        "location_type": "FOUNDATION",
        "integrity_status": "VALID",
        "integrity_message": None,
        "rebar_size": "D10",
        "needs_review": needs_review,
        "review_source": review_source,
        "review_reason": review_reason,
        "bottom_face_policy": None,
        "parent_member_id": None,
        "offset_from_parent_x": None,
        "offset_from_parent_y": None,
        "offset_from_parent_z": None,
        "is_anchor": is_anchor if use_relative_coordinates else False,
        "relative_x": pos_x if use_relative_coordinates else None,
        "relative_y": pos_y if use_relative_coordinates else None,
        "pickup_order": None,
        "source_page": 1,
        "source_bbox": source_bbox,
        "source_drawing_id": str(source_drawing_id),
        "properties": None,
        "ai_extracted": ai_extracted,
    }


def current_member_specs(
    ground_truth: dict[str, Any], source_drawing_id: UUID
) -> dict[str, dict[str, Any]]:
    source_sha256 = ground_truth["source"]["sha256"]
    result: dict[str, dict[str, Any]] = {}
    for placement in ground_truth["placements"]:
        grid = placement["grid"]
        position = placement["position_m"]
        foundation = placement["foundation"]
        fw = foundation["formwork_width_mm"] / 1000
        fd = foundation["formwork_depth_mm"] / 1000
        fh = foundation["height_mm"] / 1000
        bottom = foundation["bottom_mm_from_1fl"] / 1000
        top = foundation["top_mm_from_1fl"] / 1000
        name = fnd_name(placement)
        result[name] = _base_spec(
            name=name,
            member_type="FND",
            grid_x_label=grid["x"],
            grid_y_label=grid["y"],
            offset_x=0.0,
            offset_y=0.0,
            width=fw,
            height=fh,
            depth=fd,
            pos_x=position["x"],
            pos_y=position["y"],
            pos_z=(bottom + top) / 2,
            source_bbox=foundation["source_bbox"],
            source_drawing_id=source_drawing_id,
            is_anchor=grid == {"x": "X1", "y": "Y1"},
            ai_extracted={
                "symbol": foundation["symbol"],
                "width": fw,
                "height": fh,
                "depth": fd,
                "bottom_mm_from_1fl": foundation["bottom_mm_from_1fl"],
                "top_mm_from_1fl": foundation["top_mm_from_1fl"],
                "structural_width_mm": foundation["structural_width_mm"],
                "structural_depth_mm": foundation["structural_depth_mm"],
                "dimension_basis": "formwork_outer_with_10mm_each_side",
                "level_semantics": "h=bottom,d=height,top=h+d",
                "confidence": 1.0,
                "validation_id": VALIDATION_ID,
                "extraction_method": "codex_manual_verified_jww_entities",
                "source_sha256": source_sha256,
                "grid": grid,
            },
        )

        column = placement["column"]
        cw = column["width_mm"] / 1000
        cd = column["depth_mm"] / 1000
        ch = column["height_mm"] / 1000
        c_bottom = column["bottom_mm_from_1fl"] / 1000
        c_top = column["top_mm_from_1fl"] / 1000
        name = col_name(placement)
        result[name] = _base_spec(
            name=name,
            member_type="COL",
            grid_x_label=grid["x"],
            grid_y_label=grid["y"],
            offset_x=0.0,
            offset_y=0.0,
            width=cw,
            height=ch,
            depth=cd,
            pos_x=position["x"],
            pos_y=position["y"],
            pos_z=(c_bottom + c_top) / 2,
            source_bbox=column["source_bbox"],
            source_drawing_id=source_drawing_id,
            ai_extracted={
                "symbol": column["symbol"],
                "baseplate_symbol": column["baseplate_symbol"],
                "width": cw,
                "height": ch,
                "depth": cd,
                "top_mm_from_1fl": column["top_mm_from_1fl"],
                "bottom_mm_from_1fl": column["bottom_mm_from_1fl"],
                "bottom_basis": "foundation_top=h+d",
                "confidence": 1.0,
                "validation_id": VALIDATION_ID,
                "extraction_method": "codex_manual_verified_jww_entities",
                "source_sha256": source_sha256,
                "grid": grid,
            },
        )

    for beam in ground_truth["ground_beams"]:
        direction = beam["direction"]
        length = beam["centerline_length_mm"] / 1000
        outer_width = beam["outer_width_mm"] / 1000
        height = beam["selected_outer_height_mm_for_injection"] / 1000
        bottom = beam["selected_outer_bottom_mm_from_1fl_for_injection"] / 1000
        top = beam["selected_outer_top_mm_from_1fl_for_injection"] / 1000
        offset_x = length / 2 if direction == "X" else 0.0
        offset_y = length / 2 if direction == "Y" else 0.0
        width = length if direction == "X" else outer_width
        depth = outer_width if direction == "X" else length
        name = fgb_name(beam)
        has_assumption = beam["assumption"] is not None
        review_reason = None
        if has_assumption:
            review_reason = (
                f"{beam['assumption']['unresolved_from_drawing']}。"
                f"投入方針: {beam['assumption']['selected_for_injection']['policy']}"
            )
        result[name] = _base_spec(
            name=name,
            member_type="FGB",
            grid_x_label=beam["start_grid"]["x"],
            grid_y_label=beam["start_grid"]["y"],
            offset_x=offset_x,
            offset_y=offset_y,
            width=width,
            height=height,
            depth=depth,
            pos_x=beam["start_position_m"]["x"] + offset_x,
            pos_y=beam["start_position_m"]["y"] + offset_y,
            pos_z=(bottom + top) / 2,
            source_bbox=beam["source_bbox"],
            source_drawing_id=source_drawing_id,
            is_confirmed=not has_assumption,
            confidence=0.5 if has_assumption else 1.0,
            needs_review=has_assumption,
            review_source="human" if has_assumption else None,
            review_reason=review_reason,
            ai_extracted={
                "symbol": beam["symbol"],
                "direction": direction,
                "start_grid": beam["start_grid"],
                "end_grid": beam["end_grid"],
                "start_position_m": beam["start_position_m"],
                "end_position_m": beam["end_position_m"],
                "centerline_length_mm": beam["centerline_length_mm"],
                "outer_width_mm": beam["outer_width_mm"],
                "outer_width_range_mm": beam["outer_width_range_mm"],
                "outer_height_range_mm": beam["outer_height_range_mm"],
                "outer_top_range_mm_from_1fl": beam["outer_top_range_mm_from_1fl"],
                "outer_bottom_range_mm_from_1fl": beam[
                    "outer_bottom_range_mm_from_1fl"
                ],
                "outer_bottom_mm_from_1fl": beam["outer_bottom_mm_from_1fl"],
                "selected_outer_height_mm_for_injection": beam[
                    "selected_outer_height_mm_for_injection"
                ],
                "selected_outer_top_mm_from_1fl_for_injection": beam[
                    "selected_outer_top_mm_from_1fl_for_injection"
                ],
                "selected_outer_bottom_mm_from_1fl_for_injection": beam[
                    "selected_outer_bottom_mm_from_1fl_for_injection"
                ],
                "structural_width_mm": beam["structural_width_mm"],
                "structural_depth_variants_mm": beam["structural_depth_variants_mm"],
                "dimension_basis": (
                    "source_adjacent_notation_outer_with_fukashi_and_grid_centerline_length"
                ),
                "dimension_certainty": beam["dimension_certainty"],
                "assumption": beam["assumption"],
                "source_evidence": beam["source_evidence"],
                "confidence": 0.5 if has_assumption else 1.0,
                "validation_id": VALIDATION_ID,
                "extraction_method": "codex_manual_verified_jww_entities",
                "source_sha256": source_sha256,
            },
        )
    if len(result) != EXPECTED_MEMBER_COUNT:
        raise RuntimeError(f"正解部材数が想定外です: {len(result)}")
    return result


def interrupted_position_member_specs(
    ground_truth: dict[str, Any], source_drawing_id: UUID
) -> dict[str, dict[str, Any]]:
    """この検証器の既知中断状態だけを厳密照合する。

    2026-08-27の初回投入は、現DBに ``trg_sync_member_position`` が無いことを
    検出する前に364件をcommitしたため、通り芯・offset・Z・寸法・出所は正しいが、
    全件のpos_x/pos_yが0、relative座標とanchorが未設定で停止した。この完全一致
    状態だけは、製品のCoordinateResolverServiceへ移行して修復してよい。
    """
    result = copy.deepcopy(current_member_specs(ground_truth, source_drawing_id))
    for spec in result.values():
        spec["pos_x"] = 0.0
        spec["pos_y"] = 0.0
        spec["is_anchor"] = False
        spec["relative_x"] = None
        spec["relative_y"] = None
    return result


def _legacy_unmargined_bbox(source_bbox: list[float]) -> list[float]:
    """v1が保存したrenderer margin適用前の正規化枠を復元する。"""
    drawing_min_x, drawing_min_y, drawing_max_x, drawing_max_y = (
        -841.0,
        -594.0,
        841.0,
        594.0,
    )
    source_width = drawing_max_x - drawing_min_x
    source_height = drawing_max_y - drawing_min_y
    long_side = 3072
    canvas_width = long_side
    canvas_height = round(long_side * source_height / source_width)
    margin = max(16, long_side // 100)
    scale = min(
        (canvas_width - 2 * margin) / source_width,
        (canvas_height - 2 * margin) / source_height,
    )

    def raw_x(normalized: float) -> float:
        return (normalized * canvas_width - margin) / scale + drawing_min_x

    def raw_y(normalized: float) -> float:
        return drawing_max_y - (normalized * canvas_height - margin) / scale

    min_x = raw_x(source_bbox[0])
    max_y = raw_y(source_bbox[1])
    max_x = raw_x(source_bbox[2])
    min_y = raw_y(source_bbox[3])
    return [
        round((min_x - drawing_min_x) / source_width, 6),
        round((drawing_max_y - max_y) / source_height, 6),
        round((max_x - drawing_min_x) / source_width, 6),
        round((drawing_max_y - min_y) / source_height, 6),
    ]


def legacy_member_specs(
    ground_truth: dict[str, Any], source_drawing_id: UUID
) -> dict[str, dict[str, Any]]:
    """v1のh=天端誤読データを、書換え前に全フィールド照合する。"""
    source_sha256 = ground_truth["source"]["sha256"]
    result: dict[str, dict[str, Any]] = {}
    for placement in ground_truth["placements"]:
        grid = placement["grid"]
        position = placement["position_m"]
        foundation = placement["foundation"]
        width = foundation["formwork_width_mm"] / 1000
        depth = foundation["formwork_depth_mm"] / 1000
        height = foundation["height_mm"] / 1000
        mistaken_top = foundation["bottom_mm_from_1fl"] / 1000
        name = fnd_name(placement)
        result[name] = _base_spec(
            name=name,
            member_type="FND",
            grid_x_label=grid["x"],
            grid_y_label=grid["y"],
            offset_x=0.0,
            offset_y=0.0,
            width=width,
            height=height,
            depth=depth,
            pos_x=position["x"],
            pos_y=position["y"],
            pos_z=mistaken_top - height / 2,
            source_bbox=_legacy_unmargined_bbox(foundation["source_bbox"]),
            source_drawing_id=source_drawing_id,
            offset_z=0.0,
            use_relative_coordinates=False,
            ai_extracted={
                "symbol": foundation["symbol"],
                "width": width,
                "height": height,
                "depth": depth,
                "top_mm_from_1fl": foundation["bottom_mm_from_1fl"],
                "structural_width_mm": foundation["structural_width_mm"],
                "structural_depth_mm": foundation["structural_depth_mm"],
                "dimension_basis": "formwork_outer_with_10mm_each_side",
                "confidence": 1.0,
                "validation_id": LEGACY_VALIDATION_ID,
                "extraction_method": "codex_manual_verified_jww_entities",
                "source_sha256": source_sha256,
                "grid": grid,
            },
        )

        column = placement["column"]
        width = column["width_mm"] / 1000
        depth = column["depth_mm"] / 1000
        mistaken_bottom_mm = foundation["bottom_mm_from_1fl"]
        legacy_height_mm = column["top_mm_from_1fl"] - mistaken_bottom_mm
        height = legacy_height_mm / 1000
        top = column["top_mm_from_1fl"] / 1000
        name = col_name(placement)
        result[name] = _base_spec(
            name=name,
            member_type="COL",
            grid_x_label=grid["x"],
            grid_y_label=grid["y"],
            offset_x=0.0,
            offset_y=0.0,
            width=width,
            height=height,
            depth=depth,
            pos_x=position["x"],
            pos_y=position["y"],
            pos_z=top - height / 2,
            source_bbox=_legacy_unmargined_bbox(column["source_bbox"]),
            source_drawing_id=source_drawing_id,
            offset_z=0.0,
            use_relative_coordinates=False,
            ai_extracted={
                "symbol": column["symbol"],
                "baseplate_symbol": column["baseplate_symbol"],
                "width": width,
                "height": height,
                "depth": depth,
                "top_mm_from_1fl": column["top_mm_from_1fl"],
                "bottom_mm_from_1fl": mistaken_bottom_mm,
                "confidence": 1.0,
                "validation_id": LEGACY_VALIDATION_ID,
                "extraction_method": "codex_manual_verified_jww_entities",
                "source_sha256": source_sha256,
                "grid": grid,
            },
        )
    if len(result) != EXPECTED_LEGACY_MEMBER_COUNT:
        raise RuntimeError(f"旧式部材数が想定外です: {len(result)}")
    return result


def expected_formula_members(
    ground_truth: dict[str, Any], specs: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for name, spec in specs.items():
        width = spec["width"]
        height = spec["height"]
        depth = spec["depth"]
        if spec["type"] == "FGB":
            span = max(width, depth)
            beam_width = min(width, depth)
            area = (beam_width + 2 * height) * span
            volume = beam_width * height * span
        else:
            area = 2 * (width + depth) * height
            volume = width * depth * height
        result[name] = {
            "type": spec["type"],
            "formwork_area": jis_round(area, 2),
            "concrete_volume": jis_round(volume, 3),
        }
    expected_area = jis_round(sum(row["formwork_area"] for row in result.values()), 2)
    expected_volume = jis_round(sum(row["concrete_volume"] for row in result.values()), 3)
    manual = ground_truth["manual_totals"]
    if expected_area != manual["total_formwork_m2"]:
        raise RuntimeError(f"正解データのA式合計が部材和と一致しません: {expected_area}")
    if expected_volume != manual["total_concrete_m3"]:
        raise RuntimeError(f"正解データの体積合計が部材和と一致しません: {expected_volume}")
    if manual["ground_beam_gross_formwork_m2"] != EXPECTED_GROUND_BEAM_GROSS_M2:
        raise RuntimeError("地中梁控除前A式合計が固定値と一致しません")
    return result


def expected_grid_rows(ground_truth: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for axis, labels_key, coordinates_key in (
        ("X", "x_labels", "x_coordinates_m"),
        ("Y", "y_labels", "y_coordinates_m"),
    ):
        for label, coordinate in zip(
            ground_truth["grids"][labels_key],
            ground_truth["grids"][coordinates_key],
            strict=True,
        ):
            result[label] = {
                "axis_type": axis,
                "label": label,
                "coordinate": coordinate,
                "geometry": None,
            }
    return result


def _compare_value(actual: Any, expected: Any, path: str, errors: list[str]) -> None:
    actual = enum_value(actual)
    expected = enum_value(expected)
    if isinstance(actual, UUID):
        actual = str(actual)
    if isinstance(expected, UUID):
        expected = str(expected)
    if isinstance(actual, dict) and isinstance(expected, dict):
        if set(actual) != set(expected):
            errors.append(
                f"{path}: keys actual={sorted(actual)} expected={sorted(expected)}"
            )
            return
        for key in sorted(expected):
            _compare_value(actual[key], expected[key], f"{path}.{key}", errors)
        return
    if isinstance(actual, (list, tuple)) and isinstance(expected, (list, tuple)):
        if len(actual) != len(expected):
            errors.append(f"{path}: len actual={len(actual)} expected={len(expected)}")
            return
        for index, (actual_item, expected_item) in enumerate(zip(actual, expected)):
            _compare_value(actual_item, expected_item, f"{path}[{index}]", errors)
        return
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        if abs(float(actual) - float(expected)) > 2e-6:
            errors.append(f"{path}: actual={actual!r} expected={expected!r}")
        return
    if actual != expected:
        errors.append(f"{path}: actual={actual!r} expected={expected!r}")


def validate_grids(
    grids: list[Grid], floor: Floor, ground_truth: dict[str, Any]
) -> dict[str, Grid]:
    expected = expected_grid_rows(ground_truth)
    if len(grids) != EXPECTED_GRID_COUNT:
        raise RuntimeError(f"通り芯数が想定外です: {len(grids)}")
    actual_by_label: dict[str, Grid] = {}
    errors: list[str] = []
    for grid in grids:
        if grid.label in actual_by_label:
            errors.append(f"通り芯ラベル重複: {grid.label}")
            continue
        actual_by_label[grid.label] = grid
    if set(actual_by_label) != set(expected):
        errors.append(
            f"通り芯ラベル: actual={sorted(actual_by_label)} expected={sorted(expected)}"
        )
    for label in sorted(set(actual_by_label) & set(expected)):
        row = actual_by_label[label]
        actual = {
            "axis_type": row.axis_type,
            "label": row.label,
            "coordinate": row.coordinate,
            "geometry": None if row.geometry is None else str(row.geometry),
            "floor_id": str(row.floor_id),
        }
        wanted = {**expected[label], "floor_id": str(floor.id)}
        _compare_value(actual, wanted, f"grid[{label}]", errors)
    if errors:
        raise RuntimeError(
            "通り芯入力が検証正解から改変されています:\n- "
            + "\n- ".join(errors[:30])
        )
    return actual_by_label


def actual_member_input(member: Member, grid_labels: dict[UUID, str]) -> dict[str, Any]:
    return {
        "name": member.name,
        "type": member.type,
        "grid_x_label": grid_labels.get(member.grid_id_x),
        "grid_y_label": grid_labels.get(member.grid_id_y),
        "offset_x": member.offset_x,
        "offset_y": member.offset_y,
        "offset_z": member.offset_z,
        "pos_x": member.pos_x,
        "pos_y": member.pos_y,
        "pos_z": member.pos_z,
        "width": member.width,
        "height": member.height,
        "depth": member.depth,
        "is_confirmed": member.is_confirmed,
        "is_locked": member.is_locked,
        "is_locked_by_approval": member.is_locked_by_approval,
        "is_deleted": member.is_deleted,
        "is_snapped": member.is_snapped,
        "confidence_score": member.confidence_score,
        "formwork_type": enum_value(member.formwork_type),
        "location_type": enum_value(member.location_type),
        "integrity_status": enum_value(member.integrity_status),
        "integrity_message": member.integrity_message,
        "rebar_size": member.rebar_size,
        "needs_review": member.needs_review,
        "review_source": member.review_source,
        "review_reason": member.review_reason,
        "bottom_face_policy": member.bottom_face_policy,
        "parent_member_id": (
            str(member.parent_member_id) if member.parent_member_id is not None else None
        ),
        "offset_from_parent_x": member.offset_from_parent_x,
        "offset_from_parent_y": member.offset_from_parent_y,
        "offset_from_parent_z": member.offset_from_parent_z,
        "is_anchor": member.is_anchor,
        "relative_x": member.relative_x,
        "relative_y": member.relative_y,
        "pickup_order": member.pickup_order,
        "source_page": member.source_page,
        "source_bbox": member.source_bbox,
        "source_drawing_id": (
            str(member.source_drawing_id) if member.source_drawing_id is not None else None
        ),
        "properties": member.properties,
        "ai_extracted": member.ai_extracted,
    }


def validate_members(
    members: list[Member],
    grids: list[Grid],
    expected: dict[str, dict[str, Any]],
    label: str,
) -> dict[str, Member]:
    actual_by_name: dict[str, Member] = {}
    errors: list[str] = []
    for member in members:
        if member.name in actual_by_name:
            errors.append(f"部材名重複: {member.name}")
            continue
        actual_by_name[member.name] = member
    if set(actual_by_name) != set(expected):
        missing = sorted(set(expected) - set(actual_by_name))
        unexpected = sorted(set(actual_by_name) - set(expected))
        errors.append(f"部材集合: missing={missing[:20]} unexpected={unexpected[:20]}")
    grid_labels = {grid.id: grid.label for grid in grids}
    for name in sorted(set(actual_by_name) & set(expected)):
        actual = actual_member_input(actual_by_name[name], grid_labels)
        _compare_value(actual, expected[name], f"member[{name}]", errors)
    if errors:
        raise RuntimeError(
            f"{label}部材の寸法・通り芯・位置・出所が正解から改変されています:\n- "
            + "\n- ".join(errors[:50])
        )
    return actual_by_name


async def resolve_organization(db: AsyncSession, args: argparse.Namespace) -> Organization:
    if args.organization_id is not None:
        rows = (
            await db.execute(
                select(Organization).where(Organization.id == args.organization_id)
            )
        ).scalars().all()
        selection = f"id={args.organization_id}"
    else:
        name = args.organization_name or DEFAULT_ORGANIZATION_NAME
        rows = (
            await db.execute(select(Organization).where(Organization.name == name))
        ).scalars().all()
        selection = f"name={name!r}"
    if len(rows) != 1:
        raise RuntimeError(f"組織を一意に選択できません: {selection} count={len(rows)}")
    organization = rows[0]
    if not organization.is_active:
        raise RuntimeError(f"停止中の組織は検証先にできません: {organization.name}")
    return organization


async def get_or_create_project(
    db: AsyncSession,
    organization: Organization,
    source_sha256: str,
) -> tuple[Project, bool, str]:
    # 別組織の同名案件も含め、名前だけを信用して新規作成しない。
    rows = (
        await db.execute(select(Project).where(Project.name == PROJECT_NAME))
    ).scalars().all()
    if len(rows) > 1:
        raise RuntimeError(f"検証専用案件が複数あります: {len(rows)}")
    if not rows:
        project_id = uuid4()
        project = Project(
            id=project_id,
            name=PROJECT_NAME,
            description=PROJECT_DESCRIPTION,
            organization_id=organization.id,
            settings=current_project_settings(project_id, source_sha256),
            quantity_basis=QUANTITY_BASIS,
        )
        floor = Floor(id=uuid4(), project=project, name="1F", elevation=0.0)
        db.add_all([project, floor])
        await db.flush()
        return project, True, "current"

    project = rows[0]
    if project.organization_id != organization.id:
        raise RuntimeError(
            "同名の検証案件が別組織に存在するため停止しました: "
            f"project={project.id} organization={project.organization_id}"
        )
    if project.description != PROJECT_DESCRIPTION or project.quantity_basis != QUANTITY_BASIS:
        raise RuntimeError("検証専用案件の識別情報が改変されています")
    current = current_project_settings(project.id, source_sha256)
    legacy = legacy_project_settings(project.id, source_sha256)
    if project.settings == current:
        version = "current"
    elif project.settings == legacy:
        version = "legacy"
    else:
        metadata = (project.settings or {}).get(VALIDATION_METADATA_KEY)
        raise RuntimeError(
            "同名案件のvalidation_id/project_id/source SHA/検証設定が想定外です: "
            f"project={project.id} metadata={metadata!r}"
        )
    return project, False, version


async def inspect_floor(db: AsyncSession, project: Project) -> Floor:
    floors = (
        await db.execute(select(Floor).where(Floor.project_id == project.id))
    ).scalars().all()
    if len(floors) != 1:
        raise RuntimeError(f"検証案件の階数が1ではありません: {len(floors)}")
    floor = floors[0]
    if floor.name != "1F" or abs(float(floor.elevation)) > 1e-9 or floor.story_height is not None:
        raise RuntimeError(
            "検証専用1Fが改変されています: "
            f"name={floor.name!r} elevation={floor.elevation} story_height={floor.story_height}"
        )
    return floor


async def source_drawing(
    db: AsyncSession,
    project: Project,
    source_bytes: bytes,
    filename: str,
    expected_sha256: str,
    dataset_is_empty: bool,
) -> tuple[Drawing, bool]:
    drawings = (
        await db.execute(select(Drawing).where(Drawing.project_id == project.id))
    ).scalars().all()
    if len(drawings) > 1:
        raise RuntimeError("検証案件の図面が複数あるため停止しました")
    if drawings:
        drawing = drawings[0]
        stored_sha256 = hashlib.sha256(DrawingService.read_bytes(drawing)).hexdigest()
        if (
            drawing.filename != filename
            or drawing.size_bytes != len(source_bytes)
            or drawing.page_count != 1
            or stored_sha256 != expected_sha256
        ):
            raise RuntimeError("検証案件の保管図面が固定JWW原本と一致しません")
        return drawing, False
    if not dataset_is_empty:
        raise RuntimeError("部材があるのに出所JWW図面がありません")
    # 通り芯/部材が空であることを先に検査済み。session-level lock下で
    # save_uploadを呼ぶため、この内部commitを跨いで並列投入を防げる。
    return (
        await DrawingService.save_upload(db, project.id, filename, source_bytes),
        True,
    )


def create_grid_rows(
    db: AsyncSession, floor: Floor, ground_truth: dict[str, Any]
) -> dict[str, Grid]:
    result: dict[str, Grid] = {}
    for label, expected in expected_grid_rows(ground_truth).items():
        row = Grid(
            id=uuid4(),
            floor_id=floor.id,
            axis_type=expected["axis_type"],
            label=label,
            coordinate=expected["coordinate"],
        )
        db.add(row)
        result[label] = row
    return result


def apply_spec(member: Member, spec: dict[str, Any], grids: dict[str, Grid], floor: Floor) -> None:
    member.floor_id = floor.id
    member.grid_id_x = grids[spec["grid_x_label"]].id
    member.grid_id_y = grids[spec["grid_y_label"]].id
    for field in (
        "offset_x",
        "offset_y",
        "offset_z",
        "pos_z",
        "type",
        "name",
        "width",
        "height",
        "depth",
        "is_confirmed",
        "is_locked",
        "is_locked_by_approval",
        "is_deleted",
        "is_snapped",
        "confidence_score",
        "integrity_message",
        "rebar_size",
        "needs_review",
        "review_source",
        "review_reason",
        "bottom_face_policy",
        "parent_member_id",
        "offset_from_parent_x",
        "offset_from_parent_y",
        "offset_from_parent_z",
        "is_anchor",
        "relative_x",
        "relative_y",
        "pickup_order",
        "source_page",
        "source_bbox",
        "properties",
        "ai_extracted",
    ):
        setattr(member, field, spec[field])
    member.formwork_type = FormworkType.NORMAL
    member.location_type = LocationType.FOUNDATION
    member.source_drawing_id = UUID(spec["source_drawing_id"])


def new_member(spec: dict[str, Any], grids: dict[str, Grid], floor: Floor) -> Member:
    member = Member(id=uuid4(), floor_id=floor.id, type=spec["type"], name=spec["name"])
    apply_spec(member, spec, grids, floor)
    return member


async def ensure_dataset(
    db: AsyncSession,
    project: Project,
    project_version: str,
    ground_truth: dict[str, Any],
    source_bytes: bytes,
) -> tuple[Floor, Drawing, dict[str, Any]]:
    floor = await inspect_floor(db, project)
    grids = (
        await db.execute(select(Grid).where(Grid.floor_id == floor.id))
    ).scalars().all()
    members = (
        await db.execute(select(Member).where(Member.floor_id == floor.id))
    ).scalars().all()
    members_before = len(members)
    dataset_is_empty = not grids and not members

    if dataset_is_empty:
        dataset_mode = "empty"
        if project_version != "current":
            raise RuntimeError("旧validation metadataの案件に部材がありません")
    elif len(grids) == EXPECTED_GRID_COUNT and len(members) == EXPECTED_LEGACY_MEMBER_COUNT:
        ids = {(member.ai_extracted or {}).get("validation_id") for member in members}
        if ids != {LEGACY_VALIDATION_ID} or project_version != "legacy":
            raise RuntimeError(f"192部材のvalidation_id/案件metadataが想定外です: {ids}")
        dataset_mode = "legacy"
    elif len(grids) == EXPECTED_GRID_COUNT and len(members) == EXPECTED_MEMBER_COUNT:
        ids = {(member.ai_extracted or {}).get("validation_id") for member in members}
        if ids != {VALIDATION_ID} or project_version != "current":
            raise RuntimeError(f"364部材のvalidation_id/案件metadataが想定外です: {ids}")
        dataset_mode = "current_candidate"
    else:
        raise RuntimeError(
            "検証案件の通り芯/部材状態が空・安全な旧192件・現行364件の"
            f"いずれでもありません: grids={len(grids)} members={len(members)}"
        )

    drawing, drawing_created = await source_drawing(
        db,
        project,
        source_bytes,
        ground_truth["source"]["filename"],
        ground_truth["source"]["sha256"],
        dataset_is_empty,
    )
    current_specs = current_member_specs(ground_truth, drawing.id)
    members_added = 0
    members_updated = 0

    if dataset_mode == "empty":
        grid_by_label = create_grid_rows(db, floor, ground_truth)
        await db.flush()
        for spec in current_specs.values():
            db.add(new_member(spec, grid_by_label, floor))
        members_added = len(current_specs)
        action = "created_364"
    else:
        grid_by_label = validate_grids(grids, floor, ground_truth)
        if dataset_mode == "legacy":
            legacy_specs = legacy_member_specs(ground_truth, drawing.id)
            legacy_by_name = validate_members(
                members, grids, legacy_specs, "安全な旧v1"
            )
            for name, member in legacy_by_name.items():
                apply_spec(member, current_specs[name], grid_by_label, floor)
            for spec in current_specs.values():
                if spec["type"] == "FGB":
                    db.add(new_member(spec, grid_by_label, floor))
                    members_added += 1
            members_updated = len(legacy_by_name)
            project.settings = current_project_settings(
                project.id, ground_truth["source"]["sha256"]
            )
            action = "upgraded_legacy_192_plus_172"
        else:
            try:
                validate_members(members, grids, current_specs, "現行v2")
                action = "reused_exact_364"
            except RuntimeError as current_error:
                # 既存顧客データや一般的な改変は直さない。初回実行で判明した
                # 「全pos_x/y=0・relative/anchor未設定」かつ他全入力が一致する
                # 隔離案件の既知中断状態だけを、正規resolver契約へ移行する。
                interrupted_specs = interrupted_position_member_specs(
                    ground_truth, drawing.id
                )
                try:
                    interrupted_by_name = validate_members(
                        members,
                        grids,
                        interrupted_specs,
                        "既知中断（位置未解決）",
                    )
                except RuntimeError:
                    raise current_error
                for name, member in interrupted_by_name.items():
                    apply_spec(member, current_specs[name], grid_by_label, floor)
                members_updated = len(interrupted_by_name)
                action = "repaired_exact_interrupted_position_364"

    # 新規/移行はここで一括commit。その後、製品の正規座標サービスへ
    # relative_x/yを渡してpos_x/yを生成する。global triggerは変更しない。
    await db.commit()
    coordinate_resolved = await CoordinateResolverService.resolve_coordinates(
        db, project.id
    )
    if coordinate_resolved != EXPECTED_MEMBER_COUNT - 1:
        raise RuntimeError(
            "CoordinateResolverServiceの位置解決件数が想定外です: "
            f"{coordinate_resolved} != {EXPECTED_MEMBER_COUNT - 1}"
        )
    grids = (
        await db.execute(select(Grid).where(Grid.floor_id == floor.id))
    ).scalars().all()
    members = (
        await db.execute(
            select(Member)
            .where(Member.floor_id == floor.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    validate_grids(grids, floor, ground_truth)
    validate_members(members, grids, current_specs, "投入後v2")
    return floor, drawing, {
        "action": action,
        "members_before": members_before,
        "members_added": members_added,
        "members_updated": members_updated,
        "members_after": len(members),
        "drawing_created": drawing_created,
        "coordinate_resolver": {
            "service": "CoordinateResolverService.resolve_coordinates",
            "anchor": "FND@X1-Y1",
            "resolved_non_anchor_members": coordinate_resolved,
            "pos_xy_basis": "relative_x/relative_y",
            "pos_z_basis": "direct_existing_product_contract",
            "pos_z_limitation": "no_offset_z_resolver_in_current_product",
        },
    }


def compare_formula_a(
    expected: dict[str, dict[str, Any]], estimation: dict[str, Any]
) -> dict[str, Any]:
    actual = {row["member_name"]: row for row in estimation["results"]}
    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    mismatches: list[dict[str, Any]] = []
    error_members: list[str] = []
    for name in sorted(set(expected) & set(actual)):
        expected_row = expected[name]
        actual_row = actual[name]
        if actual_row.get("has_error"):
            error_members.append(name)
        area_error = jis_round(
            actual_row["net_area"] - expected_row["formwork_area"], 2
        )
        volume_error = jis_round(
            actual_row["concrete_volume"] - expected_row["concrete_volume"], 3
        )
        if area_error != 0 or volume_error != 0:
            mismatches.append(
                {
                    "name": name,
                    "type": expected_row["type"],
                    "expected_formwork_m2": expected_row["formwork_area"],
                    "actual_formwork_m2": actual_row["net_area"],
                    "formwork_error_m2": area_error,
                    "expected_concrete_m3": expected_row["concrete_volume"],
                    "actual_concrete_m3": actual_row["concrete_volume"],
                    "concrete_error_m3": volume_error,
                }
            )
    return {
        "basis": "manual_pre_deduction_formula_A",
        "expected_count": len(expected),
        "actual_count": len(actual),
        "missing": missing,
        "unexpected": unexpected,
        "error_members": error_members,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
    }


def compare_adopted_b(
    estimation: dict[str, Any], calculation: dict[str, Any]
) -> dict[str, Any]:
    expected = {row["member_name"]: row for row in estimation["results"]}
    actual = {row["name"]: row for row in calculation["details"]}
    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    mismatches: list[dict[str, Any]] = []
    for name in sorted(set(expected) & set(actual)):
        expected_row = expected[name]
        actual_row = actual[name]
        area_error = jis_round(
            actual_row["formwork_area"] - expected_row["adopted_area"], 2
        )
        volume_error = jis_round(
            actual_row["concrete_volume"] - expected_row["concrete_volume"], 3
        )
        source_error = actual_row["area_source"] != expected_row["area_source"]
        if area_error != 0 or volume_error != 0 or source_error:
            mismatches.append(
                {
                    "name": name,
                    "type": expected_row["member_type"],
                    "estimation_adopted_formwork_m2": expected_row["adopted_area"],
                    "calculation_formwork_m2": actual_row["formwork_area"],
                    "formwork_error_m2": area_error,
                    "estimation_concrete_m3": expected_row["concrete_volume"],
                    "calculation_concrete_m3": actual_row["concrete_volume"],
                    "concrete_error_m3": volume_error,
                    "estimation_area_source": expected_row["area_source"],
                    "calculation_area_source": actual_row["area_source"],
                    "area_source_error": source_error,
                }
            )
    return {
        "basis": "estimation_adopted_geometry_B_vs_calculation_service",
        "expected_count": len(expected),
        "actual_count": len(actual),
        "missing": missing,
        "unexpected": unexpected,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "area_sources": dict(
            sorted(Counter(row["area_source"] for row in calculation["details"]).items())
        ),
    }


def a_b_delta(estimation: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for row in estimation["results"]:
        delta = jis_round(row["adopted_area"] - row["net_area"], 2)
        if delta != 0:
            rows.append(
                {
                    "name": row["member_name"],
                    "type": row["member_type"],
                    "formula_a_m2": row["net_area"],
                    "adopted_b_m2": row["adopted_area"],
                    "b_minus_a_m2": delta,
                }
            )
    return {
        "changed_member_count": len(rows),
        "formula_a_total_m2": jis_round(
            sum(row["net_area"] for row in estimation["results"]), 2
        ),
        "adopted_b_total_m2": jis_round(
            sum(row["adopted_area"] for row in estimation["results"]), 2
        ),
        "members": rows,
    }


def audit_geometry_volumes(
    volume_rows: list[dict[str, Any]],
    specs: dict[str, dict[str, Any]],
    expected: dict[str, dict[str, Any]],
    pipeline: dict[str, Any],
) -> dict[str, Any]:
    """非丸め入力体積・3Dソリッド・部材別3桁丸め和を分離照合する。"""
    rows_by_name = {row["name"]: row for row in volume_rows}
    missing = sorted(set(specs) - set(rows_by_name))
    unexpected = sorted(set(rows_by_name) - set(specs))
    mismatches: list[dict[str, Any]] = []
    input_volumes: list[float] = []
    solid_volumes: list[float] = []
    for name in sorted(set(specs) & set(rows_by_name)):
        spec = specs[name]
        row = rows_by_name[name]
        input_volume = float(spec["width"] * spec["depth"] * spec["height"])
        solid_volume = float(row["solid_volume"] or 0)
        error = solid_volume - input_volume
        input_volumes.append(input_volume)
        solid_volumes.append(solid_volume)
        if abs(error) > 1e-9:
            mismatches.append(
                {
                    "name": name,
                    "type": spec["type"],
                    "input_width_m": spec["width"],
                    "input_depth_m": spec["depth"],
                    "geometry_width_m": display_number(row["geometry_width"], 6),
                    "geometry_depth_m": display_number(row["geometry_depth"], 6),
                    "height_m": spec["height"],
                    "input_unrounded_m3": display_number(input_volume, 9),
                    "solid_m3": display_number(solid_volume, 9),
                    "solid_minus_input_m3": display_number(error, 9),
                }
            )

    input_total = math.fsum(input_volumes)
    solid_total = math.fsum(solid_volumes)
    member_rounded_total = math.fsum(
        row["concrete_volume"] for row in expected.values()
    )
    pipeline_solid_total = float(
        (pipeline.get("verification") or {}).get("total_solid_volume") or 0
    )
    solid_minus_input = solid_total - input_total
    rounded_minus_input = member_rounded_total - input_total
    solid_minus_rounded = solid_total - member_rounded_total
    checks = {
        "member_set_exact": not missing and not unexpected,
        "pipeline_total_matches_member_solids": (
            abs(pipeline_solid_total - solid_total) <= 1e-9
        ),
        "manual_total_matches_member_rounded_sum": (
            abs(member_rounded_total - EXPECTED_MANUAL_CONCRETE_M3) <= 1e-9
        ),
        "solid_matches_unrounded_member_inputs": not mismatches,
        "difference_decomposition_balances": abs(
            solid_minus_rounded - (solid_minus_input - rounded_minus_input)
        )
        <= 1e-9,
    }
    known_one_mm_snap = len(mismatches) == 12 and all(
        row["type"] == "FGB"
        and row["input_depth_m"] == 10.525
        and row["geometry_depth_m"] == 10.526
        for row in mismatches
    )
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "input_unrounded_total_m3": display_number(input_total, 9),
        "manual_member_rounded_total_m3": display_number(member_rounded_total, 9),
        "solid_total_m3": display_number(solid_total, 9),
        "manual_minus_input_m3": display_number(rounded_minus_input, 9),
        "solid_minus_input_m3": display_number(solid_minus_input, 9),
        "solid_minus_manual_m3": display_number(solid_minus_rounded, 9),
        "mismatch_count": len(mismatches),
        "missing": missing,
        "unexpected": unexpected,
        "mismatches": mismatches,
        "observed_cause": (
            "12本のY方向FGB（入力中心線長10.525m）の2D外形が製品の"
            "1mm SnapToGrid経路で10.526mへ拡張され、各ソリッド体積が"
            "0.001m長分だけ増加。部材別3桁丸めだけでは説明できない"
            if known_one_mm_snap
            else (
                "非丸め入力寸法と3Dソリッド体積に未分類の差がある"
                if mismatches
                else None
            )
        ),
    }


def pipeline_health(
    pipeline: dict[str, Any],
    expected_count: int,
    polygon_count: int,
    derived_counts: dict[str, int],
    area_sources: dict[str, int],
    geometry_volume: dict[str, Any],
) -> dict[str, Any]:
    verification = pipeline.get("verification") or {}
    formwork_updated = pipeline.get("formwork_updated") or {}
    checks = {
        "status_success": pipeline.get("status") == "success",
        "not_skipped": not bool(pipeline.get("skipped")),
        "verification_is_valid": verification.get("is_valid") is True,
        "invalid_geometry_count_zero": verification.get("invalid_geometry_count") == 0,
        "polygons_generated_all_members": polygon_count == expected_count,
        "geometry_present_all_members": derived_counts["geometry"] == expected_count,
        "solid_present_all_members": derived_counts["solid_geometry"] == expected_count,
        "net_present_all_members": derived_counts["net_geometry"] == expected_count,
        "geometry_b_area_present_all_members": (
            derived_counts["formwork_area_sfcgal"] == expected_count
        ),
        "geometry_b_calculated_all_members": (
            formwork_updated.get("calculated") == expected_count
        ),
        "geometry_b_adopted_all_members": area_sources == {
            "geometry_b": expected_count
        },
        "formwork_total_all_members": formwork_updated.get("total") == expected_count,
        "solid_volume_positive": verification.get("total_solid_volume", 0) > 0,
        "net_volume_positive": verification.get("total_net_volume", 0) > 0,
        "solid_volume_matches_unrounded_inputs": geometry_volume["checks"][
            "solid_matches_unrounded_member_inputs"
        ],
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "derived_counts": derived_counts,
    }


def comparison_passed(comparison: dict[str, Any], *, formula_a: bool = False) -> bool:
    return (
        not comparison["missing"]
        and not comparison["unexpected"]
        and comparison["mismatch_count"] == 0
        and (not formula_a or not comparison["error_members"])
    )


def validate_ground_beam_assumptions(ground_truth: dict[str, Any]) -> list[dict[str, Any]]:
    """範囲付き梁の選択値と、トップレベル監査証跡を相互照合する。"""
    beams = ground_truth.get("ground_beams") or []
    assumptions = ground_truth.get("ground_beam_assumptions") or []
    assumption_by_id: dict[str, dict[str, Any]] = {}
    for assumption in assumptions:
        assumption_id = assumption.get("id")
        if not assumption_id or assumption_id in assumption_by_id:
            raise RuntimeError(f"地中梁仮定IDが空または重複しています: {assumption_id!r}")
        assumption_by_id[assumption_id] = assumption
    if set(assumption_by_id) != EXPECTED_DIMENSION_ASSUMPTION_IDS:
        raise RuntimeError(
            "固定SHA原本で確認済みの地中梁寸法仮定集合と一致しません: "
            f"actual={sorted(assumption_by_id)}"
        )

    beam_assumption_ids: set[str] = set()
    for beam in beams:
        ranges = {
            "outer_width_mm": beam["outer_width_range_mm"],
            "outer_height_mm": beam["outer_height_range_mm"],
            "outer_top_mm_from_1fl": beam["outer_top_range_mm_from_1fl"],
            "outer_bottom_mm_from_1fl": beam["outer_bottom_range_mm_from_1fl"],
        }
        has_range = any(
            value["lower"] != value["upper"] for value in ranges.values()
        )
        assumption = beam.get("assumption")
        if has_range != (assumption is not None):
            raise RuntimeError(
                f"範囲付き梁の明示仮定が不整合です: {beam.get('id')} "
                f"has_range={has_range} assumption={assumption!r}"
            )
        if assumption is None:
            continue
        assumption_id = assumption.get("id")
        if assumption_by_id.get(assumption_id) != assumption:
            raise RuntimeError(
                f"梁内とトップレベルの仮定が一致しません: {beam.get('id')}"
            )
        selected = assumption.get("selected_for_injection") or {}
        expected_selected = {
            "outer_width_mm": beam["outer_width_mm"],
            "outer_height_mm": beam["selected_outer_height_mm_for_injection"],
            "outer_top_mm_from_1fl": beam[
                "selected_outer_top_mm_from_1fl_for_injection"
            ],
            "outer_bottom_mm_from_1fl": beam[
                "selected_outer_bottom_mm_from_1fl_for_injection"
            ],
        }
        for key, expected_value in expected_selected.items():
            if selected.get(key) != expected_value:
                raise RuntimeError(
                    f"{beam.get('id')}の仮定選択値が投入値と一致しません: "
                    f"{key}={selected.get(key)!r} expected={expected_value!r}"
                )
        beam_assumption_ids.add(assumption_id)
    if beam_assumption_ids != set(assumption_by_id):
        raise RuntimeError("トップレベルに部材へ紐付かない地中梁仮定があります")

    fg13a = assumption_by_id["FG13A-OUTER-HEIGHT-UPPER-2150"]
    if fg13a.get("selected_for_injection", {}).get("outer_height_mm") != 2150:
        raise RuntimeError("FG13Aの保守的投入値が2150mmではありません")
    return assumptions


async def run_locked(args: argparse.Namespace) -> dict[str, Any]:
    ground_truth = json.loads(args.ground_truth.read_text(encoding="utf-8"))
    if ground_truth.get("schema_version") != EXPECTED_SCHEMA_VERSION:
        raise RuntimeError(
            f"正解データschema_versionが{EXPECTED_SCHEMA_VERSION}ではありません"
        )
    if len(ground_truth.get("ground_beams") or []) != EXPECTED_GROUND_BEAM_COUNT:
        raise RuntimeError("正解データの地中梁が172本ではありません")
    assumptions = validate_ground_beam_assumptions(ground_truth)

    source_bytes = args.source.read_bytes()
    source_sha256 = hashlib.sha256(source_bytes).hexdigest()
    if source_sha256 != ground_truth["source"]["sha256"]:
        raise RuntimeError("投入するJWWと正解データのSHA-256が一致しません")

    organization = await resolve_organization(args.db, args)
    project, project_created, project_version = await get_or_create_project(
        args.db, organization, source_sha256
    )
    floor, drawing, dataset = await ensure_dataset(
        args.db,
        project,
        project_version,
        ground_truth,
        source_bytes,
    )

    specs = current_member_specs(ground_truth, drawing.id)
    expected = expected_formula_members(ground_truth, specs)

    # optimized pipeline は2D geometryを「取込済み」として扱う製品契約なので、
    # 専用案件の正典パラメータから製品サービス経路で明示生成する。
    polygon_count = await SpatialCalculationServiceV2.generate_polygons_from_params(
        args.db, project.id
    )
    if polygon_count != len(expected):
        raise RuntimeError(
            "製品geometry生成件数が投入部材数と一致しません: "
            f"generated={polygon_count} expected={len(expected)}"
        )
    dataset["geometry_generator"] = {
        "service": "SpatialCalculationServiceV2.generate_polygons_from_params",
        "generated_members": polygon_count,
    }

    # 毎回明示的にstaleを立ててcommitし、その後に計算開始時刻を取る。
    project.calculation_stale_at = datetime.utcnow()
    project.calculation_stale_reason = "実JWW検証パイプラインの強制再計算"
    await args.db.commit()
    calculation_started_at = datetime.utcnow()

    pipeline = await SpatialCalculationServiceV2.run_optimized_pipeline(
        db=args.db,
        project_id=project.id,
        task_id=None,
        force_recalc=True,
    )
    derived_row = (
        await args.db.execute(
            text(
                """
                SELECT
                    COUNT(*) FILTER (WHERE m.geometry IS NOT NULL) AS geometry,
                    COUNT(*) FILTER (WHERE m.solid_geometry IS NOT NULL) AS solid_geometry,
                    COUNT(*) FILTER (WHERE m.net_geometry IS NOT NULL) AS net_geometry,
                    COUNT(*) FILTER (
                        WHERE m.formwork_area_sfcgal IS NOT NULL
                    ) AS formwork_area_sfcgal
                FROM members m
                JOIN floors f ON f.id = m.floor_id
                WHERE f.project_id = :project_id
                  AND COALESCE(m.is_deleted, false) = false
                """
            ),
            {"project_id": str(project.id)},
        )
    ).mappings().one()
    derived_counts = {key: int(value or 0) for key, value in derived_row.items()}
    volume_rows = (
        await args.db.execute(
            text(
                """
                SELECT
                    m.name,
                    ST_Volume(m.solid_geometry) AS solid_volume,
                    ST_XMax(m.geometry) - ST_XMin(m.geometry) AS geometry_width,
                    ST_YMax(m.geometry) - ST_YMin(m.geometry) AS geometry_depth
                FROM members m
                JOIN floors f ON f.id = m.floor_id
                WHERE f.project_id = :project_id
                  AND COALESCE(m.is_deleted, false) = false
                ORDER BY m.name
                """
            ),
            {"project_id": str(project.id)},
        )
    ).mappings().all()
    geometry_volume = audit_geometry_volumes(
        [dict(row) for row in volume_rows], specs, expected, pipeline
    )
    estimation = await EstimationService.calculate_project(args.db, project.id)
    history_before = await CalculationService.get_latest_history(args.db, project.id)
    calculation = await CalculationService.calculate_project_formwork(
        args.db, project.id, save_history=True
    )
    history_after = (
        await args.db.execute(
            select(CalculationHistory)
            .where(CalculationHistory.project_id == project.id)
            .order_by(CalculationHistory.created_at.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    history_detail = (history_after.detail_json if history_after else None) or {}
    history_checks = {
        "new_history_written": (
            history_after is not None
            and (history_before is None or history_after.id != history_before.id)
        ),
        "history_formwork_matches": (
            history_after is not None
            and jis_round(history_after.total_formwork_area, 2)
            == calculation["total_formwork_area"]
        ),
        "history_concrete_matches": (
            history_after is not None
            and jis_round(history_after.total_concrete_volume, 3)
            == calculation["total_concrete_volume"]
        ),
        "history_contains_all_members": (
            len(history_detail.get("details") or []) == len(expected)
        ),
    }
    history_health = {
        "passed": all(history_checks.values()),
        "checks": history_checks,
        "history_id": str(history_after.id) if history_after else None,
        "created_at": (
            history_after.created_at.isoformat() if history_after else None
        ),
    }
    stale_cleared = await clear_stale(args.db, project.id, calculation_started_at)
    await args.db.commit()
    stale_remaining = await is_stale(args.db, project.id)

    formula_a_comparison = compare_formula_a(expected, estimation)
    adopted_b_comparison = compare_adopted_b(estimation, calculation)
    delta = a_b_delta(estimation)
    health = pipeline_health(
        pipeline,
        len(expected),
        polygon_count,
        derived_counts,
        adopted_b_comparison["area_sources"],
        geometry_volume,
    )
    formula_a_total = delta["formula_a_total_m2"]
    manual = ground_truth["manual_totals"]
    formula_a_total_error = jis_round(
        formula_a_total - manual["total_formwork_m2"], 2
    )
    formula_a_volume = jis_round(
        sum(row["concrete_volume"] for row in estimation["results"]), 3
    )
    formula_a_volume_error = jis_round(
        formula_a_volume - manual["total_concrete_m3"], 3
    )
    stale_ok = stale_cleared and not stale_remaining
    passed = (
        comparison_passed(formula_a_comparison, formula_a=True)
        and comparison_passed(adopted_b_comparison)
        and formula_a_total_error == 0
        and formula_a_volume_error == 0
        and health["passed"]
        and geometry_volume["passed"]
        and history_health["passed"]
        and stale_ok
    )

    # 計算後に入力フィールドを再照合。幾何/数量の導出列は明示的に除く。
    final_grids = (
        await args.db.execute(select(Grid).where(Grid.floor_id == floor.id))
    ).scalars().all()
    final_members = (
        await args.db.execute(
            select(Member)
            .where(Member.floor_id == floor.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    validate_grids(final_grids, floor, ground_truth)
    validate_members(final_members, final_grids, specs, "計算後v2")

    pipeline_result = json.loads(json.dumps(pipeline, default=str))
    verification_result = pipeline_result.get("verification") or {}
    for key in ("total_solid_volume", "total_net_volume", "volume_difference"):
        if key in verification_result:
            verification_result[key] = display_number(verification_result[key], 9)

    return {
        "validation_id": VALIDATION_ID,
        "executed_at": datetime.utcnow().isoformat() + "Z",
        "passed": passed,
        "claim": (
            "積算Aの控除前部材式と手計算の一致、幾何B pipelineの内部検証、"
            "B採用値読取経路、stale解除の成功"
        ),
        "not_claimed": [
            "地中梁の基礎/柱内食い込みを除いた実施工clear lengthの図面正解",
            "地中梁底面に実際に型枠が必要かという施工条件",
            "FG2・FG13・FG13Aの外形上面/高さ2条件のスパン内適用区間",
            "FG3Aの端部・中央レベル差を一様な直方体へ置換したZ位置",
            "幾何Bの接触控除後数量が実施工netの第三者正解と一致すること",
            "offset_zからpos_zを生成するresolver（現製品には未実装）",
        ],
        "project": {
            "id": str(project.id),
            "name": project.name,
            "created_this_run": project_created,
            "organization_id": str(organization.id),
            "organization_name": organization.name,
            "floor_id": str(floor.id),
            "drawing_id": str(drawing.id),
            "quantity_basis": QUANTITY_BASIS,
            "dataset": dataset,
            "stale_cleared": stale_cleared,
            "stale_remaining": stale_remaining,
        },
        "source": ground_truth["source"],
        "scope": ground_truth["scope"],
        "validation_settings": {
            "quantity_basis": QUANTITY_BASIS,
            "quantity_basis_reason": "各側10mm増打ちを含む施工外形の投入値",
            "edge_face_policy": EDGE_FACE_POLICY,
            "edge_face_policy_reason": (
                "積算Aと幾何Bを底面1面+側面2面の同条件で比較するため"
            ),
            "edge_face_policy_is_drawing_inference": False,
            "ground_beam_bottom_face_policy": (
                "製品FGB式の底面計上を使用。図面単独で施工要否は未確定"
            ),
            "position_contract": {
                "pos_x_pos_y": (
                    "relative_x/relative_y + CoordinateResolverService"
                ),
                "anchor": "X1-Y1のFNDのみ",
                "pos_z": "既存import/APIと同じ直接設定",
                "pos_z_limitation": "no_offset_z_resolver_in_current_product",
                "global_member_triggers_modified": False,
            },
            "geometry_contract": {
                "geometry": (
                    "SpatialCalculationServiceV2.generate_polygons_from_params"
                ),
                "solid_and_net": (
                    "SpatialCalculationServiceV2.run_optimized_pipeline"
                ),
                "expected_each": len(expected),
            },
            "ground_beam_assumptions": assumptions,
        },
        "expected_formula_a": manual,
        "formula_a": {
            "total_formwork_m2": formula_a_total,
            "total_concrete_m3": formula_a_volume,
            "total_formwork_error_m2": formula_a_total_error,
            "total_concrete_error_m3": formula_a_volume_error,
            "member_comparison": formula_a_comparison,
        },
        "geometry_b_adopted": {
            "status": "provisional_until_construction_conditions_confirmed",
            "total_formwork_m2": calculation["total_formwork_area"],
            "total_concrete_m3": calculation["total_concrete_volume"],
            "by_type": calculation["by_type"],
            "member_comparison": adopted_b_comparison,
        },
        "formula_a_vs_geometry_b": delta,
        "pipeline_health": health,
        "pipeline": pipeline_result,
        "geometry_volume_integrity": geometry_volume,
        "calculation_history": history_health,
        "structural_dimension_reference": ground_truth[
            "structural_dimension_reference_totals"
        ],
    }


async def run(args: argparse.Namespace) -> dict[str, Any]:
    # AsyncSessionを1本のconnectionへ固定し、session-level lockをすべての
    # 内部commit越しで保つ。
    async with engine.connect() as connection:
        await connection.execute(
            text("SELECT pg_advisory_lock(:lock_key)"),
            {"lock_key": VALIDATION_LOCK_KEY},
        )
        await connection.commit()
        try:
            async with AsyncSession(bind=connection, expire_on_commit=False) as db:
                args.db = db
                try:
                    return await run_locked(args)
                except Exception:
                    await db.rollback()
                    raise
        finally:
            if connection.in_transaction():
                await connection.rollback()
            unlocked = (
                await connection.execute(
                    text("SELECT pg_advisory_unlock(:lock_key)"),
                    {"lock_key": VALIDATION_LOCK_KEY},
                )
            ).scalar_one()
            await connection.commit()
            if not unlocked:
                raise RuntimeError("検証案件のadvisory lockを解除できません")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("ground_truth", type=Path)
    organization = parser.add_mutually_exclusive_group()
    organization.add_argument("--organization-id", type=UUID)
    organization.add_argument("--organization-name")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fail-on-mismatch", action="store_true")
    args = parser.parse_args()
    result = asyncio.run(run(args))
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "passed": result["passed"],
                "project": result["project"],
                "formula_a": {
                    key: value
                    for key, value in result["formula_a"].items()
                    if key != "member_comparison"
                },
                "geometry_b_adopted": {
                    "status": result["geometry_b_adopted"]["status"],
                    "total_formwork_m2": result["geometry_b_adopted"][
                        "total_formwork_m2"
                    ],
                    "total_concrete_m3": result["geometry_b_adopted"][
                        "total_concrete_m3"
                    ],
                },
                "pipeline_health": result["pipeline_health"],
                "geometry_volume_integrity": {
                    key: value
                    for key, value in result["geometry_volume_integrity"].items()
                    if key != "mismatches"
                },
                "calculation_history": result["calculation_history"],
                "output": str(args.output),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if args.fail_on_mismatch and not result["passed"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
