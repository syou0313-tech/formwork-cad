"""数量に使う軸の欠落と、特殊型枠で使わない0を区別する。"""
import math

import pytest

from src.services.member_input_requirements import missing_required_dimensions


@pytest.mark.parametrize("kind", [
    "COL", "GIR", "BEM", "WAL", "SLB", "FND", "FGB", "PAR", "STR",
    "RWL", "PIT", "DOM", "EVE", "HRW", "MIZ", "KMB", "OTH",
])
@pytest.mark.parametrize("field", ["width", "depth", "height"])
def test_each_used_axis_is_required(kind, field):
    dimensions = dict(width=2, depth=3, height=1)
    dimensions[field] = 0
    assert missing_required_dimensions(kind, **dimensions) == [field]


@pytest.mark.parametrize("value", [None, 0, -1, math.nan, math.inf, -math.inf, True, "bad"])
def test_invalid_required_value_is_not_a_quantity(value):
    assert missing_required_dimensions("FGB", 7.4, value, 3) == ["depth"]


@pytest.mark.parametrize("kind,dimensions", [
    ("JTK", (1, 2, 0)), ("YDS", (0, 2, .1)), ("SUC", (0, 2, .1)),
    ("LAS", (2, 0, 1)), ("UCH", (2, 0, 1)),
])
def test_unused_special_formwork_axis_may_be_zero(kind, dimensions):
    assert missing_required_dimensions(kind, *dimensions) == []


def test_stair_properties_do_not_invent_missing_basic_geometry():
    assert missing_required_dimensions("STR", 1, 0, 3, {"step_count": 20, "tread": 300}) == ["depth"]
