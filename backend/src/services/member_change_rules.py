"""部材の部分更新の判定（HTTP に依存しない純関数）。

なぜ項目単位か（2026-11-05 編集の安定化）:
    画面が部材全体を送り返すと、古い画面の別項目が他の人の変更を黙って戻す。
    Member に版の列はなく、input_fingerprint は輪郭・ロック・削除を覆わない。
    そこで変更する項目ごとに「画面が見ていた値」を受け取り、今の値と照合する。
    別の項目の編集は衝突せず、同じ項目を他の人が変えていた時だけ止まる。
"""
from __future__ import annotations

import math
from enum import Enum
from typing import Any
from uuid import UUID

from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from shapely import wkt as shapely_wkt
from shapely.errors import ShapelyError

_NUMERIC_TOLERANCE = 1e-9
# 裏の再計算の丸め 0.001 m とスナップ 0.0005 m で、輪郭の照合が誤検知しない幅
_OUTLINE_TOLERANCE_M = 0.001
# 確認印と人の編集の印・見張りで作った部材の印（member_input_review.WATCH_FILL_KEY）は画面から書けない
# （member_input_review.human_properties）
# 取込の時の値の契約（value_contract.VALUE_CONTRACT_KEY）も同じ（2026-11-28）
# 底盤の既定の出どころ（base_slab_defaults.BASE_SLAB_DEFAULT_KEY・2026-11-30）も同じ
_SERVER_PROPERTY_KEYS = frozenset({"input_confirmation", "human_modified", "watch_fill", "value_contract",
                                   "bottom_face_policy_default"})


def plain(value: Any) -> Any:
    """照合と応答に使う素の値へ落とす（列挙は .value、UUID は文字列、輪郭は WKT）"""
    if isinstance(value, (WKBElement, WKTElement)):
        try:
            return to_shape(value).wkt
        except Exception:
            return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    return value


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _outlines_match(a: Any, b: Any) -> bool:
    try:
        first, second = shapely_wkt.loads(str(a)), shapely_wkt.loads(str(b))
        if first.equals_exact(second, _OUTLINE_TOLERANCE_M):
            return True
        # 同じ形でも頂点の始点や向きが違うことがある
        return first.normalize().equals_exact(second.normalize(), _OUTLINE_TOLERANCE_M)
    except (ShapelyError, ValueError, TypeError):
        return str(a) == str(b)


def _deep_match(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if _is_number(a) and _is_number(b):
        if not (math.isfinite(a) and math.isfinite(b)):
            return a == b
        return abs(a - b) <= _NUMERIC_TOLERANCE
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_deep_match(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_deep_match(a[key], b[key]) for key in a)
    return a == b


def values_match(field: str, a: Any, b: Any) -> bool:
    """同じ値か。None と 0 は別の値として扱う（未入力と 0 を混同しない）"""
    a, b = plain(a), plain(b)
    if a is None or b is None:
        return a is None and b is None
    if field == "geometry":
        return _outlines_match(a, b)
    return _deep_match(a, b)


def client_property_changes(requested: dict) -> dict:
    """画面から書ける properties のキーだけを残す"""
    return {key: value for key, value in requested.items() if key not in _SERVER_PROPERTY_KEYS}


def changed_values(member: Any, changes: dict) -> dict:
    """今の値と違う項目だけを返す。properties はキー単位。"""
    result: dict = {}
    for field, requested in changes.items():
        if field == "properties":
            saved = getattr(member, "properties", None) or {}
            properties = {
                key: value for key, value in client_property_changes(requested or {}).items()
                if not values_match(field, saved.get(key), value)
            }
            if properties:
                result["properties"] = properties
        elif not values_match(field, getattr(member, field, None), requested):
            result[field] = requested
    return result


def find_conflicts(member: Any, changes: dict, expected: dict) -> list[dict]:
    """変更する項目ごとに、画面が見ていた値と今の値を比べる。

    今の値が既に要求どおりなら競合にしない（同じ値へ直した 2 人を止めない）。
    """
    conflicts: list[dict] = []
    for field, requested in changes.items():
        if field == "properties":
            saved = getattr(member, "properties", None) or {}
            seen = expected.get("properties") or {}
            for key, value in client_property_changes(requested or {}).items():
                current = saved.get(key)
                if values_match(field, current, value) or values_match(field, current, seen.get(key)):
                    continue
                conflicts.append({"field": field, "property_key": key, "expected": plain(seen.get(key)),
                                  "current": plain(current), "requested": plain(value)})
            continue
        current = getattr(member, field, None)
        if values_match(field, current, requested) or values_match(field, current, expected.get(field)):
            continue
        conflicts.append({"field": field, "property_key": None, "expected": plain(expected.get(field)),
                          "current": plain(current), "requested": plain(requested)})
    return conflicts


def merge_properties(saved: dict | None, changes: dict) -> dict:
    """変更するキーだけを重ねる。null のキーは削除する（空欄＝未入力）"""
    merged = dict(saved or {})
    for key, value in changes.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged
