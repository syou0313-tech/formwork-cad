"""柱の上下端から高さ・中心Zを決める純粋ドメイン規則。"""

from __future__ import annotations

import math

import pytest

from src.services.column_height_service import (
    FOUNDATION_COLUMN,
    STOREY_COLUMN,
    TOP_COLUMN,
    UNKNOWN,
    column_role_label,
    normalize_candidate,
    normalize_elevation_reference,
)


def _codes(findings: tuple[dict[str, object], ...]) -> set[str]:
    return {str(finding["code"]) for finding in findings}


def _valid_column(**overrides: object) -> dict[str, object]:
    member: dict[str, object] = {
        "type": "COL",
        "name": "C1",
        "column_role": FOUNDATION_COLUMN,
        "bottom_elevation": -0.5,
        "top_elevation": 0.25,
        "elevation_reference": "1FL",
    }
    member.update(overrides)
    return member


def test_non_column_is_returned_unchanged_as_a_deep_copy():
    member = {
        "type": "BEAM",
        "name": "G1",
        "height": 0.8,
        "properties": {"nested": [1, 2]},
    }

    result = normalize_candidate(member, expected_reference="1F")

    assert result.is_column is False
    assert result.candidate == member
    assert result.candidate is not member
    assert result.candidate["properties"] is not member["properties"]
    assert result.requires_review is False
    assert result.review_reasons == ()
    assert result.warnings == ()

    result.candidate["properties"]["nested"].append(3)
    assert member["properties"] == {"nested": [1, 2]}


def test_valid_foundation_column_allows_negative_bottom_and_derives_values():
    member = _valid_column(
        column_role=" foundation_column ",
        bottom_elevation="-0.5",
        top_elevation="0.25",
        elevation_reference=" 1FL ",
    )

    result = normalize_candidate(member, expected_reference="1f")

    assert result.requires_review is False
    assert result.column_role == FOUNDATION_COLUMN
    assert result.bottom_elevation == pytest.approx(-0.5)
    assert result.top_elevation == pytest.approx(0.25)
    assert result.elevation_reference == "1FL"
    assert result.derived_height == pytest.approx(0.75)
    assert result.derived_pos_z == pytest.approx(-0.125)
    assert result.candidate["height"] == pytest.approx(0.75)
    assert result.candidate["pos_z"] == pytest.approx(-0.125)
    assert member["bottom_elevation"] == "-0.5", "入力辞書を書き換えない"


@pytest.mark.parametrize("role", [None, "", UNKNOWN, "ordinary_column", 123])
def test_missing_or_invalid_role_becomes_unknown_and_blocks_review(role: object):
    result = normalize_candidate(
        _valid_column(column_role=role),
        expected_reference="1F",
    )

    assert result.column_role == UNKNOWN
    assert result.candidate["column_role"] == UNKNOWN
    assert result.requires_review is True
    assert "COLUMN_ROLE_UNKNOWN" in _codes(result.review_reasons)
    # 上下端と基準が正しければ、役割確認中でも表示用の導出値は作れる。
    assert result.derived_height == pytest.approx(0.75)


@pytest.mark.parametrize(
    ("overrides", "reason_code"),
    [
        ({"bottom_elevation": None, "top_elevation": None},
         "COLUMN_ELEVATIONS_REQUIRED"),
        ({"bottom_elevation": 0.0, "top_elevation": None},
         "COLUMN_ELEVATIONS_INCOMPLETE"),
        ({"bottom_elevation": "not-a-number", "top_elevation": 3.0},
         "COLUMN_ELEVATIONS_INVALID"),
        ({"bottom_elevation": math.nan, "top_elevation": 3.0},
         "COLUMN_ELEVATIONS_INVALID"),
        ({"bottom_elevation": 0.0, "top_elevation": math.inf},
         "COLUMN_ELEVATIONS_INVALID"),
    ],
)
def test_missing_unparseable_or_nonfinite_bounds_block_review(
    overrides: dict[str, object],
    reason_code: str,
):
    result = normalize_candidate(
        _valid_column(**overrides),
        expected_reference="1F",
    )

    assert result.requires_review is True
    assert reason_code in _codes(result.review_reasons)
    assert result.bottom_elevation is None
    assert result.top_elevation is None
    assert result.derived_height is None
    assert result.derived_pos_z is None


@pytest.mark.parametrize(
    ("bottom", "top"),
    [(0.0, 0.0), (1.0, 0.5)],
)
def test_top_must_be_strictly_above_bottom(bottom: float, top: float):
    result = normalize_candidate(
        _valid_column(bottom_elevation=bottom, top_elevation=top),
        expected_reference="1F",
    )

    assert result.requires_review is True
    assert "COLUMN_ELEVATION_ORDER_INVALID" in _codes(result.review_reasons)
    assert result.bottom_elevation is None
    assert result.top_elevation is None
    assert result.derived_height is None


@pytest.mark.parametrize(
    ("member_reference", "expected_reference", "reason_code"),
    [
        (None, "1F", "COLUMN_REFERENCE_REQUIRED"),
        ("1FL", None, "COLUMN_REFERENCE_REQUIRED"),
        ("2FL", "1F", "COLUMN_REFERENCE_MISMATCH"),
    ],
)
def test_missing_or_mismatched_reference_blocks_without_guessing_datum(
    member_reference: object,
    expected_reference: str | None,
    reason_code: str,
):
    result = normalize_candidate(
        _valid_column(elevation_reference=member_reference),
        expected_reference=expected_reference,
    )

    assert result.requires_review is True
    assert reason_code in _codes(result.review_reasons)
    assert result.derived_height is None
    assert result.derived_pos_z is None
    assert "height" not in result.candidate
    assert "pos_z" not in result.candidate


@pytest.mark.parametrize(
    ("bottom", "top", "declared_height", "declared_pos_z"),
    [
        (0.0, 3.0, 3.001, 1.501),
        # 0.3 - 0.2 はbinary floatでは厳密な0.1にならない。
        (0.2, 0.3, 0.101, 0.251),
    ],
)
def test_one_millimetre_difference_is_accepted_and_overwritten(
    bottom: float,
    top: float,
    declared_height: float,
    declared_pos_z: float,
):
    result = normalize_candidate(
        _valid_column(
            bottom_elevation=bottom,
            top_elevation=top,
            height=declared_height,
            pos_z=declared_pos_z,
        ),
        expected_reference="1F",
    )

    assert result.requires_review is False
    assert result.review_reasons == ()
    assert result.warnings == ()
    assert result.candidate["height"] == pytest.approx(top - bottom)
    assert result.candidate["pos_z"] == pytest.approx((top + bottom) / 2.0)


def test_declared_height_or_pos_z_conflict_over_one_millimetre_blocks_commit():
    result = normalize_candidate(
        _valid_column(
            bottom_elevation=0.0,
            top_elevation=3.0,
            height=3.0011,
            pos_z=1.4988,
        ),
        expected_reference="1F",
    )

    assert result.requires_review is True
    assert _codes(result.review_reasons) >= {
        "COLUMN_HEIGHT_CONFLICT",
        "COLUMN_POS_Z_CONFLICT",
    }
    assert _codes(result.warnings) >= {
        "COLUMN_HEIGHT_CORRECTED",
        "COLUMN_POS_Z_CORRECTED",
    }
    assert result.candidate["height"] == pytest.approx(3.0)
    assert result.candidate["pos_z"] == pytest.approx(1.5)
    height_reason = next(
        finding
        for finding in result.review_reasons
        if finding["code"] == "COLUMN_HEIGHT_CONFLICT"
    )
    assert height_reason["declared"] == pytest.approx(3.0011)
    assert height_reason["derived"] == pytest.approx(3.0)
    assert height_reason["tolerance_m"] == pytest.approx(0.001)


def test_reference_normalization_is_conservative_but_accepts_fl_alias():
    assert normalize_elevation_reference(" １ＦＬ ") == "1f"
    assert normalize_elevation_reference("1F") == "1f"
    assert normalize_elevation_reference("RFL") == "rf"
    assert normalize_elevation_reference("1階") == "1階"
    assert normalize_elevation_reference(None) is None


def test_column_role_japanese_labels_are_unambiguous():
    assert column_role_label(FOUNDATION_COLUMN) == "基礎柱（柱脚コンクリート）"
    assert column_role_label(STOREY_COLUMN) == "各階柱"
    assert column_role_label(TOP_COLUMN) == "最上階柱"
    assert column_role_label(UNKNOWN) == "柱（種別要確認）"
    assert column_role_label("invalid") == "柱（種別要確認）"
