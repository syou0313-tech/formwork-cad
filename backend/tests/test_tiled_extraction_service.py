"""Pure orchestration, deterministic merge, and global-coordinate tests."""

import copy
import io
import json
from collections import Counter
from contextlib import contextmanager
from uuid import uuid4

import pytest
from PIL import Image

from src.services.image_tiling_service import ImageTilingService, TileCrop
from src.services.tiled_extraction_service import TiledExtractionService


def _png(width: int = 700, height: int = 700) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(output, format="PNG")
    return output.getvalue()


def _context(**updates):
    result = {
        "success": True,
        "page_type": "FLOOR_PLAN",
        "page_type_reason": "基礎伏図",
        "building_dimensions": {
            "width": 20.0,
            "depth": 8.0,
            "grid_labels_x": [
                {"label": "X1", "position": 0.0},
                {"label": "X2", "position": 10.0},
                {"label": "X3", "position": 20.0},
            ],
            "grid_labels_y": [
                {"label": "Y1", "position": 0.0},
                {"label": "Y2", "position": 8.0},
            ],
        },
        "scale_info": {"unit": "mm", "scale": "1/200"},
        "model_used": "context-model",
        "model_fallback": False,
    }
    result.update(updates)
    return result


def _member(type_="COL", name="C1", bbox=None, **updates):
    value = {
        "type": type_,
        "name": name,
        "width": 0.6,
        "depth": 0.6,
        "height": 3.0,
        "confidence": 0.8,
        "bbox_2d": bbox or [0.1, 0.1, 0.2, 0.2],
    }
    value.update(updates)
    return value


class FakeAI:
    def __init__(self, context=None, tile_results=None):
        self.context_result = context or _context()
        self.tile_results = tile_results or {}
        self.context_calls = []
        self.tile_calls = []

    async def extract_anchor_context(self, image_data, project_id, mime_type="image/png"):
        image = Image.open(io.BytesIO(image_data))
        self.context_calls.append((project_id, mime_type, image.size))
        return copy.deepcopy(self.context_result)

    async def extract_anchor_tile(
        self,
        image_data,
        global_context,
        tile_metadata,
        project_id,
        mime_type="image/png",
    ):
        image = Image.open(io.BytesIO(image_data))
        self.tile_calls.append(
            (tile_metadata["tile_id"], project_id, mime_type, image.size, global_context)
        )
        result = self.tile_results.get(tile_metadata["tile_id"], {"success": True, "members": []})
        if isinstance(result, Exception):
            raise result
        return copy.deepcopy(result)


class ProgressSpy:
    def __init__(self):
        self.active_checks = 0
        self.reports = []

    async def ensure_active(self):
        self.active_checks += 1

    async def report(self, phase, progress, message, extra=None):
        self.reports.append((phase, progress, message, extra))


@pytest.mark.asyncio
async def test_context_once_all_tiles_once_sequential_and_summary_complete():
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    ai = FakeAI(
        tile_results={
            0: {
                "success": True,
                "members": [
                    _member(grid_x="X1", grid_y="Y1", bbox=[0.1, 0.1, 0.2, 0.2])
                ],
            }
        }
    )
    progress = ProgressSpy()

    result = await service.extract(_png(), ai, uuid4(), progress=progress)

    assert result["success"] is True
    assert len(ai.context_calls) == 1
    assert [call[0] for call in ai.tile_calls] == [0, 1, 2, 3]
    assert progress.active_checks == 6
    percentages = [report[1] for report in progress.reports]
    assert percentages == sorted(percentages)
    assert percentages[0] == 15
    assert percentages[-1] == 44
    assert "全体" in progress.reports[0][2]
    assert [report[2] for report in progress.reports[1:]] == [
        "タイル 1/4 を解析しています",
        "タイル 2/4 を解析しています",
        "タイル 3/4 を解析しています",
        "タイル 4/4 を解析しています",
    ]
    assert result["tiled_import"] == {
        "tile_count": 4,
        "raw_observation_count": 1,
        "duplicate_count": 0,
        "conflict_count": 0,
        "page_size": {"width_px": 700, "height_px": 700},
    }
    assert result["page_type"] == "FLOOR_PLAN"
    assert result["scale_info"] == {"unit": "mm", "scale": "1/200"}
    assert result["models_used"] == ["context-model"]


@pytest.mark.asyncio
async def test_mixed_fallback_models_report_actual_legacy_model_and_stable_unique_list():
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    context = _context(model_used="gemini-pro", model_fallback=False)
    ai = FakeAI(
        context=context,
        tile_results={
            0: {
                "success": True,
                "members": [_member(grid_x="X1", grid_y="Y1")],
                "model_used": "gemini-pro",
                "model_fallback": False,
            },
            1: {
                "success": True,
                "members": [],
                "model_used": "gemini-flash",
                "model_fallback": True,
            },
            2: {
                "success": True,
                "members": [],
                "model_used": "gemini-flash",
                "model_fallback": True,
            },
        },
    )

    result = await service.extract(_png(), ai, uuid4())

    assert result["success"] is True
    assert result["models_used"] == ["gemini-pro", "gemini-flash"]
    assert result["model_fallback"] is True
    assert result["model_used"] == "gemini-flash"


@pytest.mark.asyncio
async def test_invalid_budget_is_rejected_before_context_or_tile_ai_call():
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=3)
    ai = FakeAI()

    result = await service.extract(_png(), ai, uuid4())

    assert result["success"] is False
    assert result["step"] == "TILE_PLAN"
    assert result["error_code"] == "E_TILE_CONTEXT_CONFLICT"
    assert ai.context_calls == []
    assert ai.tile_calls == []


@pytest.mark.asyncio
async def test_invalid_png_and_overview_failure_are_structured_without_raw_detail(monkeypatch):
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    ai = FakeAI()

    invalid = await service.extract(b"secret non-png payload", ai, uuid4())
    assert invalid["success"] is False
    assert invalid["step"] == "TILE_PLAN"
    assert invalid["error_code"] == "E_TILE_CONTEXT_CONFLICT"
    assert "secret non-png payload" not in json.dumps(invalid)

    monkeypatch.setattr(
        service.tiler,
        "overview_png",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("raw secret")),
    )
    overview = await service.extract(_png(), ai, uuid4())
    assert overview["success"] is False
    assert overview["step"] == "TILE_PLAN"
    assert "raw secret" not in json.dumps(overview)


@pytest.mark.asyncio
async def test_final_post_merge_cancellation_checkpoint_propagates():
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    ai = FakeAI(
        tile_results={
            0: {
                "success": True,
                "members": [_member(grid_x="X1", grid_y="Y1")],
            }
        }
    )

    class CancelAfterMerge(ProgressSpy):
        async def ensure_active(self):
            await super().ensure_active()
            if self.active_checks == 6:
                raise RuntimeError("cancelled after merge")

    progress = CancelAfterMerge()
    with pytest.raises(RuntimeError, match="cancelled after merge"):
        await service.extract(_png(), ai, uuid4(), progress=progress)

    assert progress.active_checks == 6


@pytest.mark.asyncio
async def test_failed_tile_is_hard_failure_but_all_scheduled_tiles_are_checked():
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    ai = FakeAI(
        tile_results={
            1: {
                "success": False,
                "error": "secret raw response must not escape",
                "error_code": "E_AI_PARSE",
                "raw_response": "confidential image content",
            }
        }
    )

    result = await service.extract(_png(), ai, uuid4())

    assert result["success"] is False
    assert result["data_committed"] is False
    assert result["step"] == "AI_TILE"
    assert result["error_code"] == "E_TILE_INCOMPLETE"
    assert [call[0] for call in ai.tile_calls] == [0, 1]
    encoded = json.dumps(result, ensure_ascii=False)
    assert "secret raw response" not in encoded
    assert "confidential image content" not in encoded
    assert result["tile_findings"][0]["detail"]["tile_id"] == 1
    assert result["tile_findings"][0]["detail"]["source_error_code"] == "E_AI_PARSE"


@pytest.mark.asyncio
async def test_early_tile_failure_closes_lazy_crop_iterator(monkeypatch):
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    tiles = service.tiler.plan((700, 700))
    closed = []
    produced = []

    def crops():
        for tile in tiles[:2]:
            produced.append(tile.tile_id)
            yield TileCrop(tile=tile, image_data=_png(400, 400))

    @contextmanager
    def lazy_crops(_page_png, _tiles):
        try:
            yield crops()
        finally:
            closed.append(True)

    monkeypatch.setattr(service.tiler, "iter_crop_png", lazy_crops)
    monkeypatch.setattr(
        service.tiler,
        "crop_png",
        lambda *_args, **_kwargs: pytest.fail("orchestrator must crop lazily"),
    )
    ai = FakeAI(tile_results={0: {"success": False, "error_code": "E_AI_PARSE"}})

    result = await service.extract(_png(), ai, uuid4())

    assert result["error_code"] == "E_TILE_INCOMPLETE"
    assert produced == [0]
    assert closed == [True]


@pytest.mark.asyncio
async def test_success_payload_missing_members_is_an_incomplete_tile():
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    ai = FakeAI(tile_results={0: {"success": True, "model_used": "fake"}})

    result = await service.extract(_png(), ai, uuid4())

    assert result["success"] is False
    assert result["data_committed"] is False
    assert result["error_code"] == "E_TILE_INCOMPLETE"
    assert [call[0] for call in ai.tile_calls] == [0]


@pytest.mark.asyncio
async def test_context_conflicts_fail_before_tile_calls():
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    context = _context()
    context["building_dimensions"]["grid_labels_x"].append(
        {"label": "Ｘ－１", "position": 3.0}
    )
    ai = FakeAI(context=context)

    result = await service.extract(_png(), ai, uuid4())

    assert result["success"] is False
    assert result["data_committed"] is False
    assert result["error_code"] == "E_TILE_CONTEXT_CONFLICT"
    assert ai.tile_calls == []


@pytest.mark.asyncio
async def test_context_ai_failure_is_masked_without_leaking_raw_content():
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    ai = FakeAI(
        context={
            "success": False,
            "error": "secret raw model response",
            "error_code": "E_AI_PARSE",
            "raw_response": "confidential image content",
        }
    )

    result = await service.extract(_png(), ai, uuid4())

    assert result["success"] is False
    assert result["error_code"] == "E_AI_PARSE"
    encoded = json.dumps(result, ensure_ascii=False)
    assert "secret raw model response" not in encoded
    assert "confidential image content" not in encoded


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "dimensions",
    [
        {
            "width": 0.0,
            "depth": 8.0,
            "grid_labels_x": [{"label": "X1", "position": 0.0}],
            "grid_labels_y": [{"label": "Y1", "position": 0.0}],
        },
        {
            "width": 20.0,
            "depth": -1.0,
            "grid_labels_x": [{"label": "X1", "position": 0.0}],
            "grid_labels_y": [{"label": "Y1", "position": 0.0}],
        },
        {"width": 20.0, "depth": 8.0, "grid_labels_x": [], "grid_labels_y": []},
        {"width": 20.0, "depth": 8.0},
        {
            "width": 10**400,
            "depth": 8.0,
            "grid_labels_x": [{"label": "X1", "position": 0.0}],
            "grid_labels_y": [{"label": "Y1", "position": 0.0}],
        },
    ],
)
async def test_invalid_dimensions_or_missing_grid_tables_fail_before_tiles(dimensions):
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    ai = FakeAI(context=_context(building_dimensions=dimensions))

    result = await service.extract(_png(), ai, uuid4())

    assert result["success"] is False
    assert result["data_committed"] is False
    assert result["error_code"] == "E_TILE_CONTEXT_CONFLICT"
    assert ai.tile_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "grid_labels_x",
    [
        [
            {"label": "X1", "position": -0.1},
            {"label": "X3", "position": 20.0},
        ],
        [
            {"label": "X1", "position": 0.0},
            {"label": "X4", "position": 21.0},
        ],
        [
            {"label": "X1", "position": 0.5},
            {"label": "X3", "position": 20.0},
        ],
        [
            {"label": "X1", "position": 0.0},
            {"label": "X3", "position": 19.0},
        ],
        [
            {"label": "X1", "position": 0.0100005},
            {"label": "X3", "position": 20.0},
        ],
    ],
    ids=(
        "negative",
        "out_of_range",
        "nonzero_origin",
        "width_max_mismatch",
        "just_over_tolerance",
    ),
)
async def test_invalid_grid_extents_fail_before_tile_calls(grid_labels_x):
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    dimensions = copy.deepcopy(_context()["building_dimensions"])
    dimensions["grid_labels_x"] = grid_labels_x
    ai = FakeAI(context=_context(building_dimensions=dimensions))

    result = await service.extract(_png(), ai, uuid4())

    assert result["success"] is False
    assert result["error_code"] == "E_TILE_CONTEXT_CONFLICT"
    assert ai.tile_calls == []


@pytest.mark.asyncio
async def test_grid_rounding_tolerance_builds_one_shared_sanitized_anchor_context():
    service = TiledExtractionService(tile_size=400, overlap=100, max_tiles=12)
    dimensions = {
        "width": 20.0,
        "depth": 8.0,
        "grid_labels_x": [
            {"label": "Ｘ－３", "position": 20.0},
            {"label": "Ｘ－１", "position": 0.01},
            {"label": "X2", "position": 10.0},
        ],
        "grid_labels_y": [
            {"label": "Ｙ－２", "position": 7.995},
            {"label": "Ｙ－１", "position": 0.004},
        ],
        "grid_spacings_x": [10.0, 10.0],
        "grid_spacings_y": [8.0],
        "nested_sentinel": {"raw": "must-not-reach-tiles-or-result"},
    }
    context = _context(building_dimensions=dimensions)
    context["raw_response"] = "must-not-reach-tiles-or-result"
    context["scale_info"]["unknown"] = {"raw": "must-not-reach-tiles-or-result"}
    ai = FakeAI(
        context=context,
        tile_results={
            0: {
                "success": True,
                "members": [_member(grid_x="X1", grid_y="Y1")],
            }
        },
    )

    result = await service.extract(_png(), ai, uuid4())

    assert result["success"] is True
    shared_context = ai.tile_calls[0][4]
    assert all(call[4] is shared_context for call in ai.tile_calls)
    assert shared_context["building_dimensions"]["grid_labels_x"] == [
        {"label": "X1", "position": 0.0},
        {"label": "X2", "position": 10.0},
        {"label": "X3", "position": 20.0},
    ]
    assert shared_context["building_dimensions"]["grid_labels_y"] == [
        {"label": "Y1", "position": 0.0},
        {"label": "Y2", "position": 8.0},
    ]
    assert shared_context["canonical_anchor"] == {
        "grid_x": {"label": "X3", "position": 20.0},
        "grid_y": {"label": "Y1", "position": 0.0},
    }
    assert "grid_spacings_x" not in shared_context["building_dimensions"]
    assert "grid_spacings_y" not in shared_context["building_dimensions"]
    assert "must-not-reach-tiles-or-result" not in json.dumps(
        shared_context, ensure_ascii=False
    )
    encoded_result = json.dumps(result, ensure_ascii=False)
    assert "canonical_anchor" not in encoded_result
    assert "must-not-reach-tiles-or-result" not in encoded_result
    assert result["building_dimensions"]["grid_spacings_x"] == [10.0, 10.0]
    assert result["building_dimensions"]["grid_spacings_y"] == [8.0]


def _tile_results_for_overlap(member_left, member_right):
    tiles = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))
    return [
        (tiles[0], {"success": True, "members": [member_left]}),
        (tiles[1], {"success": True, "members": [member_right]}),
        (tiles[2], {"success": True, "members": []}),
        (tiles[3], {"success": True, "members": []}),
    ]


def test_overlap_duplicate_merges_and_owner_core_selects_whole_observation():
    service = TiledExtractionService(tile_size=400, overlap=100)
    # Both boxes map to page pixels (330, 100)-(370, 140); center x=350 belongs to tile 1.
    left = _member(
        width=0.9,
        depth=0.9,
        height=4.0,
        confidence=0.99,
        grid_x="X2",
        grid_y="Y1",
        bbox=[0.825, 0.25, 0.925, 0.35],
    )
    right = _member(
        width=0.6,
        depth=0.6,
        height=None,
        confidence=0.4,
        grid_x="X2",
        grid_y="Y1",
        bbox=[0.0875, 0.25, 0.1875, 0.35],
    )

    merged = service.merge_tile_results(
        _context(), _tile_results_for_overlap(left, right)
    )

    assert len(merged.members) == 1
    assert merged.members[0]["width"] == 0.6
    assert merged.members[0]["depth"] == 0.6
    assert merged.members[0]["height"] is None, "winner must not be filled from a loser"
    assert merged.members[0]["bbox_2d"] == pytest.approx(
        [330 / 700, 100 / 700, 375 / 700, 140 / 700]
    )
    assert merged.raw_observation_count == 2
    assert merged.duplicate_count == 1


def test_unique_strong_locator_is_applied_to_weak_owner_quantity_winner():
    service = TiledExtractionService(tile_size=400, overlap=100)
    located_loser = _member(
        width=0.9,
        depth=0.9,
        height=4.0,
        grid_x="X2",
        grid_y="Y1",
        bbox=[0.825, 0.25, 0.925, 0.35],
    )
    owner_winner = _member(
        width=0.6,
        depth=0.6,
        height=3.0,
        direction="X",
        from_grid="X1",
        to_grid=None,
        relative_x=None,
        relative_y=None,
        bbox=[0.0875, 0.25, 0.1875, 0.35],
    )

    merged = service.merge_tile_results(
        _context(), _tile_results_for_overlap(located_loser, owner_winner)
    )

    assert merged.success is True
    assert len(merged.members) == 1
    member = merged.members[0]
    assert (member["width"], member["depth"], member["height"]) == (0.6, 0.6, 3.0)
    assert (member["grid_x"], member["grid_y"]) == ("X2", "Y1")
    assert (member["relative_x"], member["relative_y"]) == (0.0, 0.0)
    width_conflict = next(
        conflict
        for conflict in merged.findings[0]["detail"]["conflicts"]
        if conflict["field"] == "width"
    )
    assert width_conflict["chosen_value"] == 0.6
    assert width_conflict["chosen_tile_id"] == 1


@pytest.mark.parametrize(
    ("field_name", "present_value"),
    [
        ("width", 0.9),
        ("depth", 0.9),
        ("height", 4.0),
        ("pos_z", 1.2),
        ("properties.count", 0),
        ("properties.step_count", 12),
        ("properties.pitch_mm", 450.0),
        ("properties.riser", 180.0),
        ("properties.tread", 250.0),
    ],
)
def test_missing_contract_quantity_conflicts_with_present_value(
    field_name, present_value
):
    service = TiledExtractionService(tile_size=400, overlap=100)
    left = _member(
        grid_x="X2", grid_y="Y1", bbox=[0.825, 0.25, 0.925, 0.35]
    )
    right = _member(
        grid_x="X2", grid_y="Y1", bbox=[0.0875, 0.25, 0.1875, 0.35]
    )
    left["observation_marker"] = "loser"
    right["observation_marker"] = "winner"
    if field_name.startswith("properties."):
        property_name = field_name.split(".", 1)[1]
        left["properties"] = {property_name: present_value}
        right["properties"] = {}
    else:
        left[field_name] = present_value
        right[field_name] = None

    tile_results = _tile_results_for_overlap(left, right)
    merged = service.merge_tile_results(_context(), tile_results)
    reversed_merge = service.merge_tile_results(_context(), list(reversed(tile_results)))

    assert merged.success is True
    assert merged.as_normalized_dict() == reversed_merge.as_normalized_dict()
    assert len(merged.findings) == 1
    conflict = merged.findings[0]["detail"]["conflicts"]
    assert conflict == [
        {
            "field": field_name,
            "choices": [
                {"tile_id": 0, "item_index": 0, "value": present_value},
                {"tile_id": 1, "item_index": 0, "value": None},
            ],
            "tile_ids": [0, 1],
            "chosen_value": None,
            "chosen_tile_id": 1,
            "chosen_item_index": 0,
        }
    ]
    assert merged.members[0]["observation_marker"] == "winner"
    if field_name.startswith("properties."):
        assert merged.members[0]["properties"] == {}
    else:
        assert merged.members[0][field_name] is None


def test_strong_grid_identity_ignores_raw_relative_noise_and_derives_coordinates():
    service = TiledExtractionService(tile_size=400, overlap=100)
    left = _member(
        grid_x="X2",
        grid_y="Y1",
        relative_x=123.0,
        relative_y=-456.0,
        bbox=[0.825, 0.25, 0.925, 0.35],
    )
    right = _member(
        grid_x="X2",
        grid_y="Y1",
        relative_x=-999.0,
        relative_y=999.0,
        bbox=[0.075, 0.25, 0.175, 0.35],
    )

    merged = service.merge_tile_results(
        _context(), _tile_results_for_overlap(left, right)
    )

    assert merged.success is True
    assert merged.findings == []
    assert merged.members[0]["relative_x"] == 0.0
    assert merged.members[0]["relative_y"] == 0.0


def test_strong_identity_normalizes_symbols_endpoints_and_preserves_real_repeats():
    service = TiledExtractionService(tile_size=400, overlap=100)
    tiles = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))
    results = [
        (
            tiles[0],
            {
                "success": True,
                "members": [
                    _member(
                        "FGB", "ＦＧ－１１", direction="X",
                        from_grid="X1", to_grid="X2", grid_y="Y1",
                    ),
                    _member("FND", "F1", grid_x="X1", grid_y="Y1", bbox=[0.2, 0.2, 0.24, 0.24]),
                    _member("COL", "C1", grid_x="X1", grid_y="Y1", bbox=[0.2, 0.2, 0.24, 0.24]),
                    _member("FND", "F1", grid_x="X2", grid_y="Y1", bbox=[0.5, 0.2, 0.54, 0.24]),
                ],
            },
        ),
        (
            tiles[1],
            {
                "success": True,
                "members": [
                    _member(
                        "FGB", "FG11", direction="X",
                        from_grid="X2", to_grid="X1", grid_y="Y1",
                    ),
                ],
            },
        ),
    ]

    merged = service.merge_tile_results(_context(), results)

    assert Counter(member["type"] for member in merged.members) == {
        "FGB": 1,
        "FND": 2,
        "COL": 1,
    }
    assert merged.duplicate_count == 1


def test_unambiguous_grid_location_is_strong_and_different_grid_survives():
    service = TiledExtractionService(tile_size=400, overlap=100)
    tiles = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))
    results = [
        (
            tiles[0],
            {"success": True, "members": [
                _member("FND", "F1", grid_location="X1-Y1", bbox=[0.82, 0.2, 0.92, 0.3]),
                _member("FND", "F1", grid_location="X2-Y1", bbox=[0.5, 0.5, 0.6, 0.6]),
            ]},
        ),
        (
            tiles[1],
            {"success": True, "members": [
                _member("FND", "Ｆ－１", grid_location="Ｘ１－Ｙ１", bbox=[0.07, 0.2, 0.17, 0.3]),
            ]},
        ),
    ]

    merged = service.merge_tile_results(_context(), results)

    assert merged.success is True
    assert len(merged.members) == 2
    assert merged.duplicate_count == 1
    assert {
        (member["relative_x"], member["relative_y"])
        for member in merged.members
    } == {(-10.0, 0.0), (0.0, 0.0)}


@pytest.mark.parametrize(
    "members",
    [
        [
            _member(
                "COL", "C1", grid_x="X99", grid_y="Y99",
                bbox=[0.1, 0.1, 0.2, 0.2], relative_x=-20.0, relative_y=0.0,
            ),
            _member(
                "COL", "C1", grid_x="X99", grid_y="Y99",
                bbox=[0.7, 0.1, 0.8, 0.2], relative_x=-10.0, relative_y=0.0,
            ),
        ],
        [
            _member(
                "FGB", "FG1", direction="X", from_grid="X98", to_grid="X99",
                grid_y="Y99", bbox=[0.1, 0.1, 0.2, 0.2],
                relative_x=-20.0, relative_y=0.0,
            ),
            _member(
                "FGB", "FG1", direction="X", from_grid="X98", to_grid="X99",
                grid_y="Y99", bbox=[0.7, 0.1, 0.8, 0.2],
                relative_x=-10.0, relative_y=0.0,
            ),
        ],
    ],
)
def test_unknown_grid_references_do_not_form_strong_identity(members):
    service = TiledExtractionService(tile_size=400, overlap=100)
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]

    merged = service.merge_tile_results(
        _context(), [(tile, {"success": True, "members": members})]
    )

    assert merged.success is True
    assert len(merged.members) == 2
    assert merged.duplicate_count == 0


def test_bbox_fallback_merges_only_nearby_observations_without_strong_locator():
    service = TiledExtractionService(tile_size=400, overlap=100)
    tiles = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))
    overlapping = [
        (
            tiles[0],
            {"success": True, "members": [
                _member(
                    "COL", "C9", bbox=[0.825, 0.25, 0.925, 0.35],
                    relative_x=-10.0, relative_y=0.0,
                )
            ]},
        ),
        (
            tiles[1],
            {"success": True, "members": [
                _member(
                    "COL", "C9", bbox=[0.075, 0.25, 0.175, 0.35],
                    relative_x=-10.0, relative_y=0.0,
                )
            ]},
        ),
    ]
    separated = [
        (
            tiles[0],
            {"success": True, "members": [
                _member(
                    "COL", "C9", bbox=[0.1, 0.1, 0.2, 0.2],
                    relative_x=-20.0, relative_y=0.0,
                )
            ]},
        ),
        (
            tiles[1],
            {"success": True, "members": [
                _member(
                    "COL", "C9", bbox=[0.8, 0.1, 0.9, 0.2],
                    relative_x=0.0, relative_y=0.0,
                )
            ]},
        ),
    ]

    merged_overlap = service.merge_tile_results(_context(), overlapping)
    merged_separated = service.merge_tile_results(_context(), separated)

    assert len(merged_overlap.members) == 1
    assert merged_overlap.duplicate_count == 1
    assert len(merged_separated.members) == 2
    assert merged_separated.duplicate_count == 0


def test_bbox_fallback_is_one_to_one_and_cannot_bridge_two_members_from_one_tile():
    service = TiledExtractionService(tile_size=400, overlap=100)
    tiles = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))
    results = [
        (
            tiles[0],
            {"success": True, "members": [
                _member(
                    "COL", "C9", bbox=[0.75, 0.1, 0.85, 0.2],
                    relative_x=-20.0, relative_y=0.0,
                ),
                _member(
                    "COL", "C9", bbox=[0.9, 0.1, 1.0, 0.2],
                    relative_x=-10.0, relative_y=0.0,
                ),
            ]},
        ),
        (
            tiles[1],
            {"success": True, "members": [
                _member(
                    "COL", "C9", bbox=[0.075, 0.1, 0.175, 0.2],
                    relative_x=-15.0, relative_y=0.0,
                )
            ]},
        ),
    ]

    merged = service.merge_tile_results(_context(), results)

    assert merged.success is True
    assert len(merged.members) == 2
    assert merged.duplicate_count == 1


def test_default_overlap_merges_one_long_clipped_observation_without_locator():
    service = TiledExtractionService()
    tiles = ImageTilingService().plan((8192, 5780))
    results = [
        (
            tiles[0],
            {"success": True, "members": [
                _member(
                    "FGB", "FG9", bbox=[0.0, 0.1, 1.0, 0.2],
                    relative_x=-10.0, relative_y=0.0,
                )
            ]},
        ),
        (
            tiles[1],
            {"success": True, "members": [
                _member(
                    "FGB", "FG9", bbox=[0.0, 0.1, 1.0, 0.2],
                    relative_x=-10.0, relative_y=0.0,
                )
            ]},
        ),
    ]

    merged = service.merge_tile_results(_context(), results)

    assert merged.success is True
    assert len(merged.members) == 1
    assert merged.duplicate_count == 1


def test_merge_is_order_invariant_conflict_is_visible_and_internal_fields_are_stripped():
    service = TiledExtractionService(tile_size=400, overlap=100)
    left = _member(
        width=0.6,
        confidence=0.8,
        grid_x="X2",
        grid_y="Y1",
        bbox=[0.825, 0.25, 0.925, 0.35],
        _tile_secret="remove-me",
        tile_id="remove-me-too",
    )
    right = _member(
        width=0.8,
        confidence=0.7,
        grid_x="X2",
        grid_y="Y1",
        bbox=[0.075, 0.25, 0.175, 0.35],
    )
    results = _tile_results_for_overlap(left, right)

    forward = service.merge_tile_results(_context(), results)
    reverse = service.merge_tile_results(_context(), list(reversed(results)))

    assert forward.as_normalized_dict() == reverse.as_normalized_dict()
    assert len(forward.findings) == 1
    warning = forward.findings[0]
    assert warning["code"] == "W_TILE_CONFLICT"
    assert warning["severity"] == "review"
    conflict = warning["detail"]["conflicts"][0]
    assert conflict["field"] == "width"
    assert conflict["chosen_value"] == forward.members[0]["width"]
    assert conflict["tile_ids"] == [0, 1]
    assert "_tile_secret" not in forward.members[0]
    assert "tile_id" not in forward.members[0]


def test_grid_coordinates_anchor_and_pickup_order_are_derived_deterministically():
    service = TiledExtractionService(tile_size=400, overlap=100)
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]
    results = [
        (
            tile,
            {
                "success": True,
                "members": [
                    _member(
                        "COL", "C-west", grid_x="X1", grid_y="Y1",
                        relative_x=99, relative_y=99,
                    ),
                    _member(
                        "COL", "C-se", grid_x="X3", grid_y="Y1",
                        relative_x=-99, relative_y=-99,
                    ),
                    _member("FGB", "FG1", direction="X", from_grid="X1", to_grid="X3", grid_y="Y2"),
                    _member("FGB", "FG2", direction="Y", from_grid="Y1", to_grid="Y2", grid_x="X2"),
                ],
            },
        )
    ]

    merged = service.merge_tile_results(_context(), results)
    by_name = {member["name"]: member for member in merged.members}

    assert (by_name["C-west"]["relative_x"], by_name["C-west"]["relative_y"]) == (-20.0, 0.0)
    assert (by_name["C-se"]["relative_x"], by_name["C-se"]["relative_y"]) == (0.0, 0.0)
    assert (by_name["FG1"]["relative_x"], by_name["FG1"]["relative_y"]) == (-10.0, 8.0)
    assert (by_name["FG2"]["relative_x"], by_name["FG2"]["relative_y"]) == (-10.0, 4.0)
    assert [member["name"] for member in merged.members if member["is_anchor"]] == ["C-se"]
    assert [member["pickup_order"] for member in merged.members] == list(
        range(1, len(merged.members) + 1)
    )


def test_coordinates_rebase_to_southeast_present_anchor_when_outer_grid_is_empty():
    service = TiledExtractionService(tile_size=400, overlap=100)
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]
    result = service.merge_tile_results(
        _context(),
        [
            (
                tile,
                {
                    "success": True,
                    "members": [
                        _member("COL", "C-west", grid_x="X1", grid_y="Y1"),
                        _member("COL", "C-se", grid_x="X2", grid_y="Y1"),
                        _member(
                            "FGB", "FG1", direction="X",
                            from_grid="X1", to_grid="X2", grid_y="Y2",
                        ),
                    ],
                },
            )
        ],
    )

    assert result.success is True
    by_name = {member["name"]: member for member in result.members}
    assert (by_name["C-se"]["relative_x"], by_name["C-se"]["relative_y"]) == (0.0, 0.0)
    assert by_name["C-se"]["is_anchor"] is True
    assert (by_name["C-west"]["relative_x"], by_name["C-west"]["relative_y"]) == (-10.0, 0.0)
    assert (by_name["FG1"]["relative_x"], by_name["FG1"]["relative_y"]) == (-5.0, 8.0)


def test_no_defensible_global_location_fails_visibly():
    service = TiledExtractionService(tile_size=400, overlap=100)
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]
    result = service.merge_tile_results(
        _context(),
        [
            (
                tile,
                {
                    "success": True,
                    "members": [
                        _member("OTH", "A", relative_x=None, relative_y=None),
                        _member("OTH", "B", relative_x=None, relative_y=None),
                    ],
                },
            )
        ],
    )

    assert result.success is False
    assert result.error_code == "E_TILE_CONTEXT_CONFLICT"


def test_mixed_located_and_unlocated_members_fail_instead_of_coercing_to_origin():
    service = TiledExtractionService(tile_size=400, overlap=100)
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]
    result = service.merge_tile_results(
        _context(),
        [
            (
                tile,
                {
                    "success": True,
                    "members": [
                        _member("COL", "C1", grid_x="X1", grid_y="Y1"),
                        _member(
                            "OTH", "A", bbox=[0.5, 0.5, 0.6, 0.6],
                            relative_x=None, relative_y=None,
                        ),
                    ],
                },
            )
        ],
    )

    assert result.success is False
    assert result.error_code == "E_TILE_CONTEXT_CONFLICT"


@pytest.mark.parametrize(
    ("field_name", "invalid_value"),
    [
        ("width", True),
        ("depth", float("nan")),
        ("height", float("inf")),
        ("pos_z", float("-inf")),
        ("relative_x", "0"),
        ("relative_y", False),
        ("confidence", float("nan")),
        ("properties.step_count", True),
        ("properties.riser", float("nan")),
        ("properties.tread", float("inf")),
        ("properties.pitch_mm", "450"),
        ("properties.count", float("-inf")),
        ("width", 10**400),
    ],
)
def test_invalid_nullable_member_numeric_is_rejected(field_name, invalid_value):
    service = TiledExtractionService(tile_size=400, overlap=100)
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]
    member = _member(grid_x="X1", grid_y="Y1")
    if field_name.startswith("properties."):
        member["properties"] = {field_name.split(".", 1)[1]: invalid_value}
    else:
        member[field_name] = invalid_value

    result = service.merge_tile_results(
        _context(), [(tile, {"success": True, "members": [member]})]
    )

    assert result.success is False
    assert result.error_code == "E_TILE_CONTEXT_CONFLICT"
    assert result.findings[-1]["detail"]["reason"] == "invalid_tile_member_numeric"


def test_huge_bbox_integer_is_a_structured_context_conflict():
    service = TiledExtractionService(tile_size=400, overlap=100)
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]
    member = _member(grid_x="X1", grid_y="Y1", bbox=[0, 0, 10**400, 1])

    result = service.merge_tile_results(
        _context(), [(tile, {"success": True, "members": [member]})]
    )

    assert result.success is False
    assert result.error_code == "E_TILE_CONTEXT_CONFLICT"
    assert result.findings[-1]["detail"]["reason"] == "invalid_tile_bbox"


@pytest.mark.parametrize("properties", [[], "invalid", 1, True])
def test_member_properties_must_be_dict_or_none(properties):
    service = TiledExtractionService(tile_size=400, overlap=100)
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]
    member = _member(grid_x="X1", grid_y="Y1", properties=properties)

    result = service.merge_tile_results(
        _context(), [(tile, {"success": True, "members": [member]})]
    )

    assert result.success is False
    assert result.findings[-1]["detail"]["reason"] == "invalid_tile_member_numeric"


def test_zero_and_finite_member_numerics_remain_valid():
    service = TiledExtractionService(tile_size=400, overlap=100)
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]
    member = _member(
        grid_x="X1",
        grid_y="Y1",
        width=0,
        depth=1.25,
        height=0,
        pos_z=0,
        relative_x=0,
        relative_y=0,
        confidence=0,
        properties={
            "step_count": 0,
            "riser": 180.0,
            "tread": 0,
            "pitch_mm": 450.0,
            "count": 0,
        },
    )

    result = service.merge_tile_results(
        _context(), [(tile, {"success": True, "members": [member]})]
    )

    assert result.success is True
    merged = result.members[0]
    assert (merged["width"], merged["depth"], merged["height"], merged["pos_z"]) == (
        0,
        1.25,
        0,
        0,
    )
    assert merged["confidence"] == 0
    assert merged["properties"] == member["properties"]
