"""積算に必要な寸法。候補の保存を妨げず、計算と入力確認で同じ不足を示す。"""
from __future__ import annotations

import math


_SOLID_DIMENSIONS = ("width", "depth", "height")
REQUIRED_DIMENSIONS_BY_TYPE: dict[str, tuple[str, ...]] = {
    member_type: _SOLID_DIMENSIONS
    for member_type in (
        "COL", "GIR", "BEM", "WAL", "SLB", "FND", "FGB", "PAR", "STR",
        "RWL", "PIT", "DOM", "EVE", "HRW", "MIZ", "KMB",
    )
}
REQUIRED_DIMENSIONS_BY_TYPE.update({
    # 特殊型枠の未使用軸は0を許す。通常躯体の断面欠落とは区別する。
    "JTK": ("width", "depth"),
    "YDS": ("depth", "height"),
    "SUC": ("depth", "height"),
    "LAS": ("width", "height"),
    "UCH": ("width", "height"),
})
DIMENSION_LABELS_JA = {"width": "幅", "depth": "奥行", "height": "高さ"}


def required_dimension_fields(member_type: str, properties: dict | None = None) -> list[str]:
    """階段の追加属性は基本寸法の代替ではないため、推測による免除をしない。"""
    kind = str(getattr(member_type, "value", member_type) or "").upper()
    return list(REQUIRED_DIMENSIONS_BY_TYPE.get(kind, _SOLID_DIMENSIONS))


def missing_required_dimensions(
    member_type: str,
    width: float | None,
    depth: float | None,
    height: float | None,
    properties: dict | None = None,
) -> list[str]:
    """未入力・0・負数・非有限値を必要寸法の不足として返す。"""
    dimensions = {"width": width, "depth": depth, "height": height}
    missing = []
    for field in required_dimension_fields(member_type, properties):
        value = dimensions[field]
        try:
            valid = not isinstance(value, bool) and math.isfinite(float(value)) and float(value) > 0
        except (TypeError, ValueError, OverflowError):
            valid = False
        if not valid:
            missing.append(field)
    return missing


def dimension_issue_message(fields: list[str]) -> str:
    return "、".join(f"{DIMENSION_LABELS_JA[field]}({field})が未入力または不正" for field in fields)


def calculation_completion(
    calculated_count: int, excluded_count: int, unconfirmed_count: int, *, stale: bool = False,
) -> dict:
    """既存合計は計算できた部材の小計。候補が残る状態を完了と呼ばない。"""
    return {
        "status": "partial" if stale or excluded_count or unconfirmed_count else "complete",
        "calculated_count": calculated_count,
        "excluded_count": excluded_count,
        "unconfirmed_count": unconfirmed_count,
    }
