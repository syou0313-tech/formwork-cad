"""DXF図形を部材の下書きへ変換するサービス。"""
from __future__ import annotations

import io
import logging
from collections.abc import Iterable, Iterator
from typing import Any
from uuid import UUID, uuid4

from ezdxf import recover, transform, units
from ezdxf.math import Matrix44
from shapely.geometry import Polygon

from src.services.member_input_review import DXF_Z_BOTTOM_AT_FLOOR

logger = logging.getLogger(__name__)

_DEFAULT_UNIT_TO_METERS = 0.001
_POLYLINE_TYPES = frozenset({"LWPOLYLINE", "POLYLINE"})
_SKIPPED_LAYERS = frozenset({"0", "TEXT", "DIM", "DIMS", "DEFPOINTS"})
_MAX_INSERT_DEPTH = 8
_MAX_BLOCK_EXPANSION = 100_000
# 図面に無い高さを作らない。人が入れるまで未入力のままにし、積算と承認の既存の不足判定に乗せる
DXF_HEIGHT_REVIEW_REASON = "DXF は平面形状だけです。高さを入力してください"


def _member_type_for_layer(layer: str) -> str:
    """既存のレイヤー規約を正典の短形式部材型へ対応付ける。"""
    if "COLUMN" in layer or "COL" in layer or layer == "C":
        return "COL"
    if "BEAM" in layer or "GIR" in layer or layer == "G":
        return "GIR"
    if "SLAB" in layer or "SLB" in layer or layer == "S":
        return "SLB"
    if "WALL" in layer or "WAL" in layer or layer == "W":
        return "WAL"
    # 従来互換: 名前を認識できないレイヤーの閉ポリラインは壁の下書きにする。
    return "WAL"


def _effective_entities(
    entities: Iterable[Any],
    diagnostics: dict[str, Any],
    inherited_layer: str | None = None,
    depth: int = 0,
    parent_matrix: Matrix44 | None = None,
) -> Iterator[tuple[Any, str]]:
    """各ブロックの配列をそのローカル座標で展開し、親の変換を最後に適用する。"""
    for entity in entities:
        raw_layer = str(entity.dxf.get("layer", "0"))
        layer = inherited_layer if raw_layer == "0" and inherited_layer else raw_layer

        if entity.dxftype() != "INSERT":
            if parent_matrix is None:
                yield entity, layer
            else:
                diagnostics["block_entities"] += 1
                if diagnostics["block_entities"] > _MAX_BLOCK_EXPANSION:
                    raise ValueError(f"DXFのブロック展開が上限（{_MAX_BLOCK_EXPANSION:,}図形）を超えます。図面を分割してください")
                if entity.dxftype() != "ATTDEF":
                    _, copies = transform.copies([entity], parent_matrix)
                    if (layer.strip().upper() not in _SKIPPED_LAYERS
                            and entity.dxftype() in _POLYLINE_TYPES
                            and (entity.closed if entity.dxftype() == "LWPOLYLINE" else entity.is_closed)
                            and not any(copy.dxftype() in _POLYLINE_TYPES for copy in copies)):
                        raise ValueError("DXFのブロック内の閉じた輪郭を座標変換できません。"
                                         "CADで輪郭を閉じたポリラインに変換し直してください")
                    for copy in copies:
                        yield copy, layer
            continue

        diagnostics["insert_count"] += 1
        if depth >= _MAX_INSERT_DEPTH:
            raise ValueError(f"DXFのブロックの入れ子が上限（{_MAX_INSERT_DEPTH}段）を超えます。ブロックを分解してください")

        count = entity.mcount
        diagnostics["block_instances"] += count
        if diagnostics["block_instances"] > _MAX_BLOCK_EXPANSION:
            raise ValueError(f"DXFのブロック配置が上限（{_MAX_BLOCK_EXPANSION:,}個）を超えます。図面を分割してください")
        block = entity.block()
        if block is None:
            raise ValueError("DXFのブロック定義が見つかりません。図面を確認してください")

        if count > 1:
            # 間隔0の軸は同じ位置。multi_insertが同一点を何度も調べるのを避ける。
            entity = entity.copy()
            if not entity.dxf.row_spacing:
                entity.dxf.row_count = 1
            if not entity.dxf.column_spacing:
                entity.dxf.column_count = 1
            instances = entity.multi_insert()
        else:
            instances = (entity,)
        for instance in instances:
            matrix = instance.matrix44()
            if parent_matrix is not None:
                matrix = matrix @ parent_matrix
            yield from _effective_entities(block, diagnostics, layer, depth + 1, matrix)


def _polyline_points(entity: Any) -> tuple[list[tuple[float, float]], bool]:
    """新旧ポリラインからXY点列と閉鎖状態を返す。"""
    if entity.dxftype() == "LWPOLYLINE":
        vertices = entity.vertices_in_wcs()
        is_closed = bool(entity.closed)
    else:
        vertices = entity.points()
        if entity.is_2d_polyline:
            # 反転を含むブロックでは、保存された頂点座標と図面上の座標が異なる。
            elevation = entity.dxf.elevation.z
            ocs = entity.ocs()
            vertices = (ocs.to_wcs(v.replace(z=elevation)) for v in vertices)
        is_closed = bool(entity.is_closed)

    points = [(v.x, v.y) for v in vertices]
    if points and points[0] == points[-1]:
        is_closed = True
    elif points and is_closed:
        points.append(points[0])
    return points, is_closed


def _unit_scale_to_meters(doc: Any) -> tuple[float, str, str | None]:
    """$INSUNITSをm換算係数へ変換。未設定は従来互換でmmとみなす。"""
    unit_code = int(doc.units or 0)
    if unit_code == 0:
        return (
            _DEFAULT_UNIT_TO_METERS,
            "unitless (assumed millimeters)",
            "DXFに単位設定がないため、従来互換でmmとして読み込みました",
        )
    try:
        scale = float(units.conversion_factor(unit_code, units.M))
        unit_name = units.InsertUnits(unit_code).name
        return scale, unit_name, None
    except (IndexError, TypeError, ValueError) as exc:
        logger.warning("未認識のDXF単位をmmとして扱う: code=%s error=%s", unit_code, exc)
        return (
            _DEFAULT_UNIT_TO_METERS,
            f"unknown ({unit_code}, assumed millimeters)",
            f"DXFの単位設定（{unit_code}）を認識できないため、mmとして読み込みました",
        )


def _empty_import_message(diagnostics: dict[str, Any]) -> str:
    """0件時に、人がCAD側で直せる具体的な案内を組み立てる。"""
    if diagnostics["open_polylines"] > 0 and diagnostics["closed_polylines"] == 0:
        cause = "ポリラインはありますが、閉じていないため部材輪郭にできませんでした。"
    elif diagnostics["skipped_layer_zero"] > 0:
        cause = "閉じた形状がレイヤー0にあり、部材種別を判定できませんでした。"
    elif diagnostics["invalid_polygons"] > 0:
        cause = "閉じたポリラインを面へ変換できませんでした（交差・面積0など）。"
    else:
        cause = "取り込める閉じたLWPOLYLINE/POLYLINEが見つかりませんでした。"
    return (
        cause
        + " CAD側で部材輪郭を閉じたポリラインにし、"
        "COL/COLUMN・GIR/BEAM・WAL/WALL・SLB/SLAB等のレイヤーへ分けて"
        "DXF保存してください。LINE・HATCHだけの図面は直接取込の対象外です。"
    )


class ImportService:
    @staticmethod
    def parse_dxf(
        file_content: bytes,
        project_id: UUID,
        floor_id: UUID,
    ) -> list[dict[str, Any]]:
        """DXFをパースし、Memberモデル作成用の辞書を返す。"""
        members, _diagnostics = ImportService.parse_dxf_with_diagnostics(
            file_content, project_id, floor_id,
        )
        return members

    @staticmethod
    def parse_dxf_with_diagnostics(
        file_content: bytes,
        project_id: UUID,
        floor_id: UUID,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """DXFを回復読込し、部材候補と0件理由を返す。

        対応図形は閉じたLWPOLYLINE/POLYLINE。INSERT内の図形は座標変換後に
        展開し、ブロック内layer 0はINSERTのレイヤーを継承する。
        """
        if not file_content:
            raise ValueError("DXFファイルが空です")

        try:
            doc, auditor = recover.read(io.BytesIO(file_content))
            modelspace = doc.modelspace()
        except Exception as exc:
            raise ValueError(f"DXFを読み込めませんでした: {exc}") from exc

        unit_scale, unit_name, unit_warning = _unit_scale_to_meters(doc)
        diagnostics: dict[str, Any] = {
            "unit": unit_name,
            "unit_scale_to_meters": unit_scale,
            "unit_warning": unit_warning,
            "recover_errors": len(auditor.errors),
            "recover_fixes": len(auditor.fixes),
            "source_entities": len(modelspace),
            "expanded_entities": 0,
            "insert_count": 0,
            "block_instances": 0,
            "block_entities": 0,
            "insert_errors": 0,
            "closed_polylines": 0,
            "open_polylines": 0,
            "unsupported_entities": 0,
            "skipped_layers": 0,
            "skipped_layer_zero": 0,
            "invalid_polygons": 0,
            "height_missing": 0,
        }
        members: list[dict[str, Any]] = []

        for entity, effective_layer in _effective_entities(modelspace, diagnostics):
            diagnostics["expanded_entities"] += 1
            dxftype = entity.dxftype()
            layer = effective_layer.strip().upper()

            if dxftype not in _POLYLINE_TYPES:
                diagnostics["unsupported_entities"] += 1
                continue
            if layer in _SKIPPED_LAYERS:
                diagnostics["skipped_layers"] += 1
                if layer == "0":
                    diagnostics["skipped_layer_zero"] += 1
                continue

            points, is_closed = _polyline_points(entity)
            if not is_closed:
                diagnostics["open_polylines"] += 1
                continue
            diagnostics["closed_polylines"] += 1
            if entity.has_arc:
                raise ValueError(
                    f"レイヤー「{layer}」の閉じた輪郭に円弧が含まれています。"
                    "円弧を直線として積算できないため、部材は保存していません。"
                    "直線の輪郭を別図面で取り込み、曲面部材は個別に確認してください"
                )

            unique = set(points[:-1] if points and points[0] == points[-1] else points)
            if len(unique) < 3:
                diagnostics["invalid_polygons"] += 1
                continue

            polygon = Polygon([(x * unit_scale, y * unit_scale) for x, y in points])
            if not polygon.is_valid:
                polygon = polygon.buffer(0)
            if polygon.is_empty or polygon.geom_type != "Polygon" or polygon.area <= 0:
                diagnostics["invalid_polygons"] += 1
                continue

            min_x, min_y, max_x, max_y = polygon.bounds
            width = max_x - min_x
            depth = max_y - min_y
            if width <= 0 or depth <= 0:
                diagnostics["invalid_polygons"] += 1
                continue

            member_type = _member_type_for_layer(layer)
            members.append({
                "id": uuid4(),
                # Member自身はproject_idを持たない。API側が保存直前に除く既存契約を維持する。
                "project_id": project_id,
                "floor_id": floor_id,
                "type": member_type,
                "name": f"Imp-{layer}-{len(members) + 1}",
                "width": width,
                # 0.0 は未入力の保存形（部材の更新と同じ）。missing_required_dimensions が不足と判定する
                "height": 0.0,
                "depth": depth,
                # アプリ共通規約: posは部材中心、底面をFL(0)に置く。
                # 高さが入るまで中心は決まらない。入った時に高さの半分へ動く（follow_dxf_floor_z）
                "pos_x": (min_x + max_x) / 2.0,
                "pos_y": (min_y + max_y) / 2.0,
                "pos_z": 0.0,
                "geometry": polygon.wkt,
                "properties": {"dxf_import": {"layer": layer, "z_basis": DXF_Z_BOTTOM_AT_FLOOR}},
                "needs_review": True,
                "review_reason": DXF_HEIGHT_REVIEW_REASON,
                "is_confirmed": False,
                "is_locked": False,
            })

        diagnostics["members"] = len(members)
        diagnostics["height_missing"] = len(members)
        diagnostics["message"] = _empty_import_message(diagnostics) if not members else None
        if auditor.errors or auditor.fixes:
            logger.info(
                "DXF recovery audit: errors=%s fixes=%s",
                len(auditor.errors),
                len(auditor.fixes),
            )
        return members, diagnostics
