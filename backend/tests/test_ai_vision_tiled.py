"""Structured Gemini contracts for tiled anchor extraction."""

import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.services.ai_vision_service import AIVisionService


@pytest.mark.asyncio
async def test_context_call_has_no_member_enumeration_and_preserves_gemini_error_code():
    service = AIVisionService(api_key=None)
    service.gemini.analyze_with_prompt = AsyncMock(
        return_value={
            "success": False,
            "error": "rate limited",
            "error_code": "E_AI_RATE_LIMIT",
            "error_detail": "429",
        }
    )

    result = await service.extract_anchor_context(b"overview", uuid4())

    assert result["error_code"] == "E_AI_RATE_LIMIT"
    kwargs = service.gemini.analyze_with_prompt.await_args.kwargs
    schema = kwargs["response_schema"]
    assert "members" not in schema["properties"]
    dimensions = schema["properties"]["building_dimensions"]["properties"]
    assert {"grid_labels_x", "grid_labels_y"} <= dimensions.keys()
    assert "canonical_anchor" not in schema["properties"]
    assert "部材を列挙" in kwargs["system_prompt"]
    assert "最東のX通り × 最南のY通り" in kwargs["system_prompt"]


@pytest.mark.asyncio
async def test_tile_call_schema_and_prompt_fix_global_anchor_and_edge_rules():
    service = AIVisionService(api_key=None)
    service.gemini.analyze_with_prompt = AsyncMock(
        return_value={"success": True, "members": [], "model_used": "fake"}
    )
    context = {
        "page_type": "FLOOR_PLAN",
        "building_dimensions": {
            "width": 10,
            "depth": 8,
            "grid_labels_x": [
                {"label": "X1", "position": 0.0},
                {"label": "X2", "position": 10.0},
            ],
            "grid_labels_y": [
                {"label": "Y1", "position": 0.0},
                {"label": "Y2", "position": 8.0},
            ],
        },
        "canonical_anchor": {
            "grid_x": {"label": "X2", "position": 10.0},
            "grid_y": {"label": "Y1", "position": 0.0},
        },
    }
    metadata = {
        "tile_id": 0,
        "row": 0,
        "col": 0,
        "page_size": [700, 700],
        "window_px": [0, 0, 400, 400],
        "core_px": [0, 0, 350, 350],
    }

    result = await service.extract_anchor_tile(
        b"tile", context, metadata, uuid4()
    )

    assert result["success"] is True
    kwargs = service.gemini.analyze_with_prompt.await_args.kwargs
    prompt = kwargs["system_prompt"]
    for required_text in (
        "同じグローバル座標系",
        "切り抜き境界",
        "重複領域",
        "創作しない",
        "m単位",
        "canonical_anchor",
        "relative_x / relative_y",
        "relative_x = member_global_x - canonical_anchor.grid_x.position",
        "relative_y = member_global_y - canonical_anchor.grid_y.position",
        "東・北を正",
        "grid_x と grid_y",
        "from_grid / to_grid",
    ):
        assert required_text in prompt
    member_fields = kwargs["response_schema"]["properties"]["members"]["items"][
        "properties"
    ]
    assert {
        "type",
        "name",
        "width",
        "depth",
        "height",
        "properties",
        "grid_x",
        "grid_y",
        "grid_location",
        "from_grid",
        "to_grid",
        "direction",
        "relative_x",
        "relative_y",
        "confidence",
        "bbox_2d",
    } <= member_fields.keys()
    item_schema = kwargs["response_schema"]["properties"]["members"]["items"]
    assert "bbox_2d" in item_schema["required"]
    assert member_fields["bbox_2d"].get("nullable") is not True
    context_line = next(
        line
        for line in kwargs["user_prompt"].splitlines()
        if line.startswith("global_context=")
    )
    prompt_context = json.loads(context_line.removeprefix("global_context="))
    assert prompt_context["canonical_anchor"] == context["canonical_anchor"]


@pytest.mark.asyncio
@pytest.mark.parametrize("call", ["extract_anchor_layout", "classify_page", "extract_member_schedule"])
async def test_plain_calls_keep_the_error_code(call):
    """理由の種類を落とすと、切れた頁の読み直しが動かず、画面の失敗の理由も「内部エラー」になる（2026-11-24）"""
    service = AIVisionService(api_key=None)
    service.gemini.analyze_with_prompt = AsyncMock(return_value={
        "success": False, "error": "応答が途中で切れました", "error_code": "E_AI_TRUNCATED"})
    method = getattr(service, call)
    result = await (method(b"page") if call == "classify_page" else method(b"page", "project-1"))
    assert result["success"] is False
    assert (result["error"], result["error_code"]) == ("応答が途中で切れました", "E_AI_TRUNCATED")


@pytest.mark.asyncio
async def test_tile_call_preserves_gemini_error_and_error_code():
    service = AIVisionService(api_key=None)
    expected = {
        "success": False,
        "error": "AI response was truncated",
        "error_code": "E_AI_TRUNCATED",
        "error_detail": "MAX_TOKENS",
    }
    service.gemini.analyze_with_prompt = AsyncMock(return_value=expected)

    result = await service.extract_anchor_tile(
        b"tile",
        {
            "page_type": "FLOOR_PLAN",
            "building_dimensions": {"width": 1, "depth": 1},
        },
        {
            "tile_id": 0,
            "row": 0,
            "col": 0,
            "page_size": [10, 10],
            "window_px": [0, 0, 10, 10],
            "core_px": [0, 0, 10, 10],
        },
        uuid4(),
    )

    assert result == expected


@pytest.mark.asyncio
async def test_tiled_model_fallback_is_sticky_but_legacy_call_still_starts_with_pro():
    service = AIVisionService(api_key=None)
    service.gemini.analyze_with_prompt = AsyncMock(
        side_effect=[
            {
                "success": True,
                "page_type": "FLOOR_PLAN",
                "building_dimensions": {
                    "width": 1,
                    "depth": 1,
                    "grid_labels_x": [{"label": "X1", "position": 0}],
                    "grid_labels_y": [{"label": "Y1", "position": 0}],
                },
                "model_used": "gemini-flash",
                "model_fallback": True,
            },
            {"success": True, "members": [], "model_used": "gemini-flash"},
            {
                "success": True,
                "members": [],
                "building_dimensions": {"width": 0, "depth": 0},
            },
        ]
    )

    await service.extract_anchor_context(b"overview", uuid4())
    await service.extract_anchor_tile(
        b"tile",
        {
            "page_type": "FLOOR_PLAN",
            "building_dimensions": {"width": 1, "depth": 1},
            "canonical_anchor": {},
        },
        {
            "tile_id": 0,
            "row": 0,
            "col": 0,
            "page_size": [10, 10],
            "window_px": [0, 0, 10, 10],
            "core_px": [0, 0, 10, 10],
        },
        uuid4(),
    )
    await service.extract_anchor_layout(b"single", uuid4())

    assert [
        call.kwargs["use_pro"]
        for call in service.gemini.analyze_with_prompt.await_args_list
    ] == [True, False, True]
