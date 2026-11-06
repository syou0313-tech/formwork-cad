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
    # 階段の段数・蹴上・踏面は別の不足なので、ここでは揃えて寸法だけを見る
    properties = {"step_count": 10, "riser": 175, "tread": 300} if kind == "STR" else None
    assert missing_required_dimensions(kind, **dimensions, properties=properties) == [field]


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
    assert missing_required_dimensions("STR", 1, 0, 3, {"step_count": 20, "riser": 150, "tread": 300}) == ["depth"]


@pytest.mark.parametrize("properties,missing", [
    (None, ["step_count", "riser", "tread"]),
    ({}, ["step_count", "riser", "tread"]),
    ({"riser": 175, "tread": 300}, ["step_count"]),
    ({"step_count": 10, "tread": 300}, ["riser"]),
    ({"step_count": 10, "riser": 175}, ["tread"]),
    ({"step_count": 0, "riser": "bad", "tread": 300}, ["step_count", "riser"]),
    ({"step_count": 10, "riser": 175, "tread": 300}, []),
])
def test_stair_steps_are_required_inputs(properties, missing):
    """基準 (6)2) の踏面と蹴上げは段数が無いと計算できない。側板と踊り場は任意"""
    assert missing_required_dimensions("STR", 1.2, 3.0, 1.75, properties) == missing
