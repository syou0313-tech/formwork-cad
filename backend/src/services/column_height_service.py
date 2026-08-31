"""柱の上下端を、登録前に高さ・中心Zへ決定的に正規化する。

このモジュールはDBへ触れない。AIの申告値をそのまま信頼せず、対象階のFL基準と
一致する有限な上下端が揃った場合だけ導出する。階高や3.0mへのフォールバックは
行わない。
"""

from __future__ import annotations

import copy
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Mapping, TypedDict

from src.db.models import (
    ALLOWED_COLUMN_ROLES,
    COLUMN_ROLE_FOUNDATION,
    COLUMN_ROLE_STOREY,
    COLUMN_ROLE_TOP,
    COLUMN_ROLE_UNKNOWN,
)

FOUNDATION_COLUMN = COLUMN_ROLE_FOUNDATION
STOREY_COLUMN = COLUMN_ROLE_STOREY
TOP_COLUMN = COLUMN_ROLE_TOP
UNKNOWN = COLUMN_ROLE_UNKNOWN
ALLOWED_ROLES = ALLOWED_COLUMN_ROLES

COLUMN_ROLE_LABELS = {
    FOUNDATION_COLUMN: "基礎柱（柱脚コンクリート）",
    STOREY_COLUMN: "各階柱",
    TOP_COLUMN: "最上階柱",
    UNKNOWN: "柱（種別要確認）",
}

HEIGHT_TOLERANCE_M = 0.001
# float減算の丸めだけで1mm境界を越えた扱いにしないための比較用余白。
# 1pmであり、図面寸法の物理的な許容差として使う値ではない。
_FLOAT_COMPARISON_EPSILON_M = 1e-12


class ColumnHeightFinding(TypedDict, total=False):
    """画面表示と監査用JSONへそのまま保存できる検査結果。"""

    code: str
    message: str
    field: str
    declared: float
    derived: float
    delta_m: float
    tolerance_m: float
    actual: str
    expected: str
    missing_fields: list[str]


@dataclass(frozen=True, slots=True)
class ColumnHeightNormalization:
    candidate: dict[str, Any]
    is_column: bool
    requires_review: bool
    column_role: str | None
    bottom_elevation: float | None
    top_elevation: float | None
    elevation_reference: str | None
    derived_height: float | None
    derived_pos_z: float | None
    review_reasons: tuple[ColumnHeightFinding, ...]
    warnings: tuple[ColumnHeightFinding, ...]


def column_role_label(role: object) -> str:
    """未知値も「確認要」と表示し、通常柱へ誤分類しない。"""

    normalized = str(role).strip().upper() if isinstance(role, str) else UNKNOWN
    return COLUMN_ROLE_LABELS.get(normalized, COLUMN_ROLE_LABELS[UNKNOWN])


def normalize_elevation_reference(value: object) -> str | None:
    """比較専用の階基準トークンを返す。

    NFKC・空白・大小文字だけを一般化し、階名の推測はしない。例外は図面で同義に
    使われる ``1FL`` / ``1F``（同様にB1FL・RFL）の末尾Lだけである。
    """

    if not isinstance(value, str):
        return None
    token = unicodedata.normalize("NFKC", value).strip().casefold()
    token = re.sub(r"\s+", "", token)
    if not token:
        return None
    if re.fullmatch(r"(?:b?\d+|r|ph)fl", token):
        token = f"{token[:-2]}f"
    return token


def _display_reference(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = unicodedata.normalize("NFKC", value).strip()
    return normalized or None


def _finite_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _is_missing(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _finding(code: str, message: str, **details: Any) -> ColumnHeightFinding:
    return {"code": code, "message": message, **details}


def _exceeds_height_tolerance(delta_m: float) -> bool:
    return delta_m > HEIGHT_TOLERANCE_M and not math.isclose(
        delta_m,
        HEIGHT_TOLERANCE_M,
        rel_tol=0.0,
        abs_tol=_FLOAT_COMPARISON_EPSILON_M,
    )


def _empty_result(candidate: dict[str, Any]) -> ColumnHeightNormalization:
    return ColumnHeightNormalization(
        candidate=candidate,
        is_column=False,
        requires_review=False,
        column_role=None,
        bottom_elevation=None,
        top_elevation=None,
        elevation_reference=None,
        derived_height=None,
        derived_pos_z=None,
        review_reasons=(),
        warnings=(),
    )


def normalize_candidate(
    member: Mapping[str, Any],
    *,
    expected_reference: str | None,
) -> ColumnHeightNormalization:
    """柱候補を深いコピー上で正規化し、正式登録を止める理由を返す。"""

    candidate = copy.deepcopy(dict(member))
    member_type = str(candidate.get("type", "")).strip().upper()
    if member_type != "COL":
        return _empty_result(candidate)

    reasons: list[ColumnHeightFinding] = []
    warnings: list[ColumnHeightFinding] = []

    raw_role = candidate.get("column_role")
    role = str(raw_role).strip().upper() if isinstance(raw_role, str) else UNKNOWN
    if role not in ALLOWED_ROLES:
        role = UNKNOWN
    if role == UNKNOWN:
        reasons.append(_finding(
            "COLUMN_ROLE_UNKNOWN",
            "柱の種別（基礎柱・各階柱・最上階柱）を確認してください",
            field="column_role",
        ))
    candidate["column_role"] = role

    raw_bottom = candidate.get("bottom_elevation")
    raw_top = candidate.get("top_elevation")
    bottom_missing = _is_missing(raw_bottom)
    top_missing = _is_missing(raw_top)
    bottom = _finite_float(raw_bottom)
    top = _finite_float(raw_top)
    bounds_valid = False

    if bottom_missing and top_missing:
        reasons.append(_finding(
            "COLUMN_ELEVATIONS_REQUIRED",
            "柱の下端・上端がありません",
            missing_fields=["bottom_elevation", "top_elevation"],
        ))
    elif bottom_missing or top_missing:
        missing_fields = []
        if bottom_missing:
            missing_fields.append("bottom_elevation")
        if top_missing:
            missing_fields.append("top_elevation")
        reasons.append(_finding(
            "COLUMN_ELEVATIONS_INCOMPLETE",
            "柱の下端・上端は両方必要です",
            missing_fields=missing_fields,
        ))
    elif bottom is None or top is None:
        reasons.append(_finding(
            "COLUMN_ELEVATIONS_INVALID",
            "柱の下端・上端は有限な数値で指定してください",
            field="bottom_elevation" if bottom is None else "top_elevation",
        ))
    elif top <= bottom:
        candidate["bottom_elevation"] = bottom
        candidate["top_elevation"] = top
        reasons.append(_finding(
            "COLUMN_ELEVATION_ORDER_INVALID",
            "柱の上端は下端より高くしてください",
            field="top_elevation",
        ))
    else:
        candidate["bottom_elevation"] = bottom
        candidate["top_elevation"] = top
        bounds_valid = True

    member_reference = _display_reference(candidate.get("elevation_reference"))
    actual_reference = normalize_elevation_reference(member_reference)
    normalized_expected = normalize_elevation_reference(expected_reference)
    reference_valid = False
    if actual_reference is None or normalized_expected is None:
        missing_fields = []
        if actual_reference is None:
            missing_fields.append("elevation_reference")
        if normalized_expected is None:
            missing_fields.append("expected_reference")
        reasons.append(_finding(
            "COLUMN_REFERENCE_REQUIRED",
            "柱の上下端と対象階の高さ基準を確認してください",
            missing_fields=missing_fields,
        ))
    elif actual_reference != normalized_expected:
        reasons.append(_finding(
            "COLUMN_REFERENCE_MISMATCH",
            "柱の高さ基準が取込先の階と一致しません",
            field="elevation_reference",
            actual=actual_reference,
            expected=normalized_expected,
        ))
    else:
        reference_valid = True
        candidate["elevation_reference"] = member_reference

    derived_height: float | None = None
    derived_pos_z: float | None = None
    if bounds_valid and reference_valid:
        assert bottom is not None and top is not None
        derived_height = top - bottom
        derived_pos_z = (top + bottom) / 2.0

        declared_height = _finite_float(candidate.get("height"))
        if declared_height is not None and declared_height > 0:
            delta = abs(declared_height - derived_height)
            if _exceeds_height_tolerance(delta):
                details = {
                    "field": "height",
                    "declared": declared_height,
                    "derived": derived_height,
                    "delta_m": delta,
                    "tolerance_m": HEIGHT_TOLERANCE_M,
                }
                reasons.append(_finding(
                    "COLUMN_HEIGHT_CONFLICT",
                    "申告高さと上下端から計算した高さが1mmを超えて矛盾しています",
                    **details,
                ))
                warnings.append(_finding(
                    "COLUMN_HEIGHT_CORRECTED",
                    "高さを上下端から計算した値へ補正しました",
                    **details,
                ))

        declared_pos_z = _finite_float(candidate.get("pos_z"))
        if "pos_z" in candidate and declared_pos_z is not None:
            delta = abs(declared_pos_z - derived_pos_z)
            if _exceeds_height_tolerance(delta):
                details = {
                    "field": "pos_z",
                    "declared": declared_pos_z,
                    "derived": derived_pos_z,
                    "delta_m": delta,
                    "tolerance_m": HEIGHT_TOLERANCE_M,
                }
                reasons.append(_finding(
                    "COLUMN_POS_Z_CONFLICT",
                    "申告中心Zと上下端から計算した中心Zが1mmを超えて矛盾しています",
                    **details,
                ))
                warnings.append(_finding(
                    "COLUMN_POS_Z_CORRECTED",
                    "中心Zを上下端から計算した値へ補正しました",
                    **details,
                ))

        candidate["height"] = derived_height
        candidate["pos_z"] = derived_pos_z

    return ColumnHeightNormalization(
        candidate=candidate,
        is_column=True,
        requires_review=bool(reasons),
        column_role=role,
        # DBの対・順序制約と同じく、有効な組だけを正式フィールドとして返す。
        # 不正な原値はcandidate（および呼出側のoriginal_payload）に残る。
        bottom_elevation=bottom if bounds_valid else None,
        top_elevation=top if bounds_valid else None,
        elevation_reference=member_reference,
        derived_height=derived_height,
        derived_pos_z=derived_pos_z,
        review_reasons=tuple(reasons),
        warnings=tuple(warnings),
    )
