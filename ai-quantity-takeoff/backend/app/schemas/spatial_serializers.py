"""
空間データのシリアライズロジック
Pydantic v2を使用したWKBElement ↔ GeoJSON変換
"""

from typing import Any, Dict, Optional
from pydantic import BeforeValidator, PlainSerializer
from typing_extensions import Annotated
from geoalchemy2.elements import WKBElement
from geoalchemy2.shape import to_shape
from shapely.geometry import mapping, shape
from shapely.geometry.base import BaseGeometry


def validate_geometry(value: Any) -> Optional[BaseGeometry]:
    """
    入力バリデーション: GeoJSON/WKT → Shapely Geometry
    
    Args:
        value: GeoJSON辞書、WKT文字列、またはShapelyオブジェクト
    
    Returns:
        Shapely GeometryオブジェクトまたはNone
    
    Raises:
        ValueError: 不正なジオメトリの場合
    """
    if value is None:
        return None
    
    if isinstance(value, BaseGeometry):
        # 既にShapelyオブジェクトの場合
        return value
    
    if isinstance(value, dict):
        # GeoJSON形式の場合
        try:
            geom = shape(value)
            if not geom.is_valid:
                raise ValueError(f"Invalid geometry: {geom.is_valid_reason}")
            return geom
        except Exception as e:
            raise ValueError(f"Failed to parse GeoJSON: {e}")
    
    if isinstance(value, str):
        # WKT形式の場合
        try:
            from shapely import wkt
            geom = wkt.loads(value)
            if not geom.is_valid:
                raise ValueError(f"Invalid geometry: {geom.is_valid_reason}")
            return geom
        except Exception as e:
            raise ValueError(f"Failed to parse WKT: {e}")
    
    raise ValueError(f"Unsupported geometry type: {type(value)}")


def serialize_geometry(value: Any) -> Optional[Dict[str, Any]]:
    """
    出力シリアライズ: WKBElement/Shapely → GeoJSON
    
    Args:
        value: WKBElement、Shapely、またはNone
    
    Returns:
        GeoJSON辞書またはNone
    """
    if value is None:
        return None
    
    if isinstance(value, WKBElement):
        # PostGISから取得したWKBElementをShapelyに変換
        try:
            geom = to_shape(value)
            return mapping(geom)
        except Exception as e:
            raise ValueError(f"Failed to convert WKBElement to GeoJSON: {e}")
    
    if isinstance(value, BaseGeometry):
        # ShapelyオブジェクトをGeoJSONに変換
        return mapping(value)
    
    # その他の場合はそのまま返す（エラーハンドリング）
    return value


# Pydantic v2用のAnnotated型定義
GeometryField = Annotated[
    Optional[BaseGeometry],
    BeforeValidator(validate_geometry),
    PlainSerializer(serialize_geometry, return_type=Optional[Dict[str, Any]])
]


# OpenAPIスキーマ拡張用のメタデータ
GEOJSON_SCHEMA_EXTRA = {
    "type": "object",
    "properties": {
        "type": {
            "type": "string",
            "enum": ["Point", "LineString", "Polygon", "MultiPoint", "MultiLineString", "MultiPolygon"]
        },
        "coordinates": {
            "type": "array",
            "description": "GeoJSON座標配列"
        }
    },
    "required": ["type", "coordinates"],
    "example": {
        "type": "Polygon",
        "coordinates": [
            [
                [139.7671, 35.6812],
                [139.7681, 35.6812],
                [139.7681, 35.6822],
                [139.7671, 35.6822],
                [139.7671, 35.6812]
            ]
        ]
    }
}
