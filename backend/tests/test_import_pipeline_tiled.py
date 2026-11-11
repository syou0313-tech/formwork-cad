"""大判JWWのタイル抽出を既存取込境界へ接続する回帰テスト。"""

from __future__ import annotations

import copy
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.import_pipeline_service import (
    ImportPipelineService,
    _safe_tile_findings,
    _safe_tiled_import,
)


class _NoRowResult:
    def first(self):
        return None


class _NoMutationDb:
    def __init__(self):
        self.executed = []

    async def execute(self, statement, params=None):
        self.executed.append((statement, params))
        return _NoRowResult()

    def add(self, _value):
        raise AssertionError("business mutation must not start")

    async def flush(self):
        raise AssertionError("business mutation must not start")

    async def rollback(self):
        raise AssertionError("pre-gate failure must not open the business transaction")


def _successful_tiled_result(*, page_type="FLOOR_PLAN"):
    return {
        "success": True,
        "page_type": page_type,
        "page_type_reason": "基礎伏図" if page_type == "FLOOR_PLAN" else "断面図",
        "members": [
            {
                "type": "COL",
                "name": "C1",
                "width": 0.6,
                "depth": 0.6,
                "height": 3.0,
                "grid_x": "X1",
                "grid_y": "Y1",
                "relative_x": 0.0,
                "relative_y": 0.0,
                "pickup_order": 1,
                "is_anchor": True,
                "confidence": 0.9,
                "bbox_2d": [0.1, 0.1, 0.2, 0.2],
            }
        ],
        "building_dimensions": {
            "width": 10.0,
            "depth": 8.0,
            "grid_spacings_x": [10.0],
            "grid_spacings_y": [8.0],
            "grid_labels_x": [
                {"label": "X1", "position": 0.0},
                {"label": "X2", "position": 10.0},
            ],
            "grid_labels_y": [
                {"label": "Y1", "position": 0.0},
                {"label": "Y2", "position": 8.0},
            ],
        },
        "tiled_import": {
            "tile_count": 6,
            "raw_observation_count": 2,
            "duplicate_count": 1,
            "conflict_count": 1,
            "page_size": {"width_px": 8192, "height_px": 4096},
        },
        "tile_findings": [
            {
                "code": "W_TILE_CONFLICT",
                "severity": "review",
                "message": "untrusted message must be rebuilt",
                "detail": {
                    "identity": "POINT|COL|C1|X1|Y1",
                    "tile_ids": [0, 1],
                    "conflicts": [
                        {
                            "field": "width",
                            "tile_ids": [0, 1],
                            "chosen_value": 0.6,
                            "chosen_tile_id": 0,
                            "chosen_item_index": 0,
                            "choices": [
                                {"tile_id": 0, "item_index": 0, "value": 0.6},
                                {"tile_id": 1, "item_index": 0, "value": 0.8},
                            ],
                        }
                    ],
                    "raw_response": "must not propagate",
                },
            },
            {
                "code": "W_ARBITRARY_AI_FINDING",
                "severity": "review",
                "message": "must be dropped",
            },
        ],
    }


def test_safe_tile_findings_drops_untrusted_values_but_keeps_valid_conflict():
    finding = copy.deepcopy(_successful_tiled_result()["tile_findings"][0])
    finding["detail"]["conflicts"].extend([
        {
            "field": "grid_x",
            "chosen_value": {"api_key": "FAKE_SECRET"},
            "chosen_tile_id": 0,
            "chosen_item_index": 0,
            "tile_ids": [0, 1],
            "choices": [
                {"tile_id": 0, "item_index": 0,
                 "value": {"api_key": "FAKE_SECRET"}},
                {"tile_id": 1, "item_index": 0, "value": "X2"},
            ],
        },
        {
            "field": "grid_y",
            "chosen_value": "api_key=FAKE_SECRET",
            "chosen_tile_id": 0,
            "chosen_item_index": 0,
            "tile_ids": [0, 1],
            "choices": [
                {"tile_id": 0, "item_index": 0,
                 "value": "api_key=FAKE_SECRET"},
                {"tile_id": 1, "item_index": 0, "value": "Y2"},
            ],
        },
        {
            "field": "width",
            "chosen_value": float("nan"),
            "chosen_tile_id": 0,
            "chosen_item_index": 0,
            "tile_ids": [0, 1],
            "choices": [
                {"tile_id": 0, "item_index": 0, "value": float("nan")},
                {"tile_id": 1, "item_index": 0, "value": float("inf")},
            ],
        },
        {
            "field": "height",
            "chosen_value": 10**5000,
            "chosen_tile_id": 0,
            "chosen_item_index": 0,
            "tile_ids": [0, 1],
            "choices": [
                {"tile_id": 0, "item_index": 0, "value": 10**5000},
                {"tile_id": 1, "item_index": 0, "value": True},
            ],
        },
    ])

    safe = _safe_tile_findings([finding])

    assert [item["field"] for item in safe[0]["detail"]["conflicts"]] == [
        "width"
    ]
    encoded = json.dumps(safe, allow_nan=False)
    assert "FAKE_SECRET" not in encoded


def test_safe_tile_findings_keeps_known_locator_and_endpoint_shapes():
    finding = copy.deepcopy(_successful_tiled_result()["tile_findings"][0])
    finding["detail"]["conflicts"] = [
        {
            "field": "grid_location",
            "chosen_value": "X1-Y1",
            "chosen_tile_id": 0,
            "chosen_item_index": 0,
            "tile_ids": [0, 1],
            "choices": [
                {"tile_id": 0, "item_index": 0, "value": "X1-Y1"},
                {"tile_id": 1, "item_index": 0, "value": "X2-Y1"},
            ],
        },
        {
            "field": "direction",
            "chosen_value": "X",
            "chosen_tile_id": 0,
            "chosen_item_index": 0,
            "tile_ids": [0, 1],
            "choices": [
                {"tile_id": 0, "item_index": 0, "value": "X"},
                {"tile_id": 1, "item_index": 0, "value": "Y"},
            ],
        },
        {
            "field": "endpoints",
            "chosen_value": ["X1", "X2"],
            "chosen_tile_id": 0,
            "chosen_item_index": 0,
            "tile_ids": [0, 1],
            "choices": [
                {"tile_id": 0, "item_index": 0, "value": ["X1", "X2"]},
                {"tile_id": 1, "item_index": 0, "value": ["X1", "X3"]},
            ],
        },
    ]

    safe = _safe_tile_findings([finding])

    assert [item["field"] for item in safe[0]["detail"]["conflicts"]] == [
        "grid_location", "direction", "endpoints",
    ]
    assert safe[0]["detail"]["conflicts"][2]["chosen_value"] == ["X1", "X2"]


def test_safe_tiled_import_rejects_unbounded_and_nonfinite_values():
    huge = 10**5000

    safe = _safe_tiled_import(
        {
            "tile_count": huge,
            "raw_observation_count": huge,
            "duplicate_count": huge,
            "conflict_count": huge,
            "page_size": {"width_px": 8193, "height_px": float("inf")},
        },
        {"render_long_side": 8193, "entity_count": huge},
    )

    assert safe == {"enabled": True}
    assert json.dumps(safe, allow_nan=False) == '{"enabled": true}'


def test_safe_tiled_import_keeps_values_at_business_limits():
    safe = _safe_tiled_import(
        {
            "tile_count": 12,
            "raw_observation_count": 12_000_000,
            "duplicate_count": 12_000_000,
            "conflict_count": 12_000_000,
            "page_size": {"width_px": 8192, "height_px": 8192},
        },
        {"render_long_side": 8192, "entity_count": 1_000_000},
    )

    assert safe == {
        "enabled": True,
        "tile_count": 12,
        "raw_observation_count": 12_000_000,
        "duplicate_count": 12_000_000,
        "conflict_count": 12_000_000,
        "page_size": {"width_px": 8192, "height_px": 8192},
        "render_long_side": 8192,
        "entity_count": 1_000_000,
    }


def _patch_prepare(monkeypatch, *, tiled: bool, source: str = "jww"):
    prepared = (
        b"png",
        "image/png",
        {
            "source": source,
            "page": 1,
            "page_count": 1,
            "entity_count": 200_000 if tiled else 199_999,
            "render_long_side": 8192 if tiled else 4096,
            "use_tiled_extraction": tiled,
        },
    )

    async def run(function, *args, **kwargs):
        # 別スレッドで動かす処理は 2 つある（画像の用意と、PDF の文字の取り出し）。
        # 文字の取り出しへ画像の用意の結果を返すと、取込が「文字のある PDF」と誤って扱う（2026-11-11）
        if getattr(function, "__name__", "") == "_extract_pdf_text_evidence":
            return []
        return prepared

    prepare = AsyncMock(side_effect=run)
    monkeypatch.setattr(
        "src.services.import_pipeline_service.asyncio.to_thread", prepare,
    )
    return prepare


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["jww", "image", "pdf"])
async def test_small_jww_and_non_jww_keep_legacy_single_image_path(monkeypatch, source):
    from src.services.ai_vision_service import AIVisionService
    from src.services.tiled_extraction_service import TiledExtractionService

    _patch_prepare(monkeypatch, tiled=False, source=source)
    legacy = AsyncMock(return_value={
        "success": False,
        "error": "legacy stopped",
        "error_code": "E_AI_PARSE",
    })
    tiled = AsyncMock()
    monkeypatch.setattr(AIVisionService, "extract_anchor_layout", legacy)
    monkeypatch.setattr(TiledExtractionService, "extract", tiled)

    result = await ImportPipelineService.run_import_pipeline(
        db=_NoMutationDb(),
        project_id=uuid4(),
        image_data=b"source",
        floor_id=uuid4(),
    )

    assert result["status"] == "FAILED"
    assert result["step"] == "AI_VISION"
    legacy.assert_awaited_once()
    tiled.assert_not_awaited()


@pytest.mark.asyncio
async def test_mock_path_skips_preprocess_and_both_real_ai_paths(monkeypatch):
    from src.services.ai_vision_service import AIVisionService
    from src.services.tiled_extraction_service import TiledExtractionService

    prepare = AsyncMock()
    legacy = AsyncMock()
    tiled = AsyncMock()
    monkeypatch.setattr(
        "src.services.import_pipeline_service.asyncio.to_thread", prepare,
    )
    monkeypatch.setattr(AIVisionService, "extract_anchor_layout", legacy)
    monkeypatch.setattr(TiledExtractionService, "extract", tiled)
    monkeypatch.setattr(
        AIVisionService,
        "mock_extraction",
        lambda _self: {
            "success": False,
            "error": "mock stopped",
            "error_code": "E_AI_PARSE",
        },
    )

    result = await ImportPipelineService.run_import_pipeline(
        db=_NoMutationDb(),
        project_id=uuid4(),
        image_data=b"source",
        floor_id=uuid4(),
        use_mock=True,
    )

    assert result["status"] == "FAILED"
    prepare.assert_not_awaited()
    legacy.assert_not_awaited()
    tiled.assert_not_awaited()


@pytest.mark.asyncio
async def test_large_jww_uses_tiled_path_and_reaches_real_gate_before_mutation(monkeypatch):
    from src.services.ai_vision_service import AIVisionService
    from src.services.tiled_extraction_service import TiledExtractionService

    prepare = _patch_prepare(monkeypatch, tiled=True)
    tiled = AsyncMock(return_value=_successful_tiled_result(page_type="SECTION"))
    legacy = AsyncMock()
    monkeypatch.setattr(TiledExtractionService, "extract", tiled)
    monkeypatch.setattr(AIVisionService, "extract_anchor_layout", legacy)
    db = _NoMutationDb()

    result = await ImportPipelineService.run_import_pipeline(
        db=db,
        project_id=uuid4(),
        image_data=b"jww",
        floor_id=uuid4(),
    )

    assert result["status"] == "REJECTED"
    assert result["step"] == "VALIDATION_GATE"
    assert result["error_code"] == "E_PAGE_NOT_PLAN"
    assert result["tiled_import"]["tile_count"] == 6
    assert [finding["code"] for finding in result["tile_findings"]] == [
        "W_TILE_CONFLICT"
    ]
    assert "raw_response" not in str(result["tile_findings"])
    assert prepare.await_args.kwargs["enable_large_jww_tiling"] is True
    tiled.assert_awaited_once()
    legacy.assert_not_awaited()


async def _make_existing(db, org, user):
    project = Project(
        id=uuid4(), organization_id=org.id, name="大判JWW取込", created_by=user.id,
    )
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    old = Member(
        id=uuid4(), floor_id=floor.id, type="COL", name="既存C1",
        width=0.5, depth=0.5, height=3.0, pos_x=0, pos_y=0, pos_z=1.5,
    )
    db.add_all([project, floor, old])
    await db.commit()
    return project, floor


@pytest.mark.asyncio
async def test_tile_failure_preserves_diagnostics_and_performs_no_business_mutation(
    async_db_session, test_organization, test_user, monkeypatch,
):
    from src.services.tiled_extraction_service import TiledExtractionService

    project, floor = await _make_existing(
        async_db_session, test_organization, test_user,
    )
    _patch_prepare(monkeypatch, tiled=True)
    monkeypatch.setattr(
        TiledExtractionService,
        "extract",
        AsyncMock(return_value={
            "success": False,
            "step": "AI_TILE",
            "error": "タイル読取失敗",
            "error_code": "E_TILE_INCOMPLETE",
            "error_detail": "tile:2:E_AI_PARSE",
            "data_committed": False,
            "tile_findings": [{
                "code": "E_TILE_INCOMPLETE",
                "severity": "reject",
                "message": "untrusted",
                "detail": {
                    "tile_id": 2,
                    "row": 0,
                    "col": 2,
                    "source_error_code": "E_AI_PARSE",
                    "raw_response": "must not propagate",
                },
            }],
        }),
    )

    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session,
        project_id=project.id,
        image_data=b"jww",
        floor_id=floor.id,
        mode="replace",
    )

    assert result["status"] == "FAILED"
    assert result["step"] == "AI_TILE"
    assert result["error_code"] == "E_TILE_INCOMPLETE"
    assert result["error_detail"] == "tile:2:E_AI_PARSE"
    assert result["data_committed"] is False
    assert result["tiled_import"]["enabled"] is True
    assert result["tile_findings"][0]["detail"]["tile_id"] == 2
    assert "raw_response" not in str(result)
    assert (await async_db_session.execute(text(
        "SELECT array_agg(name ORDER BY name) FROM members WHERE floor_id=:fid"
    ), {"fid": str(floor.id)})).scalar_one() == ["既存C1"]
    assert (await async_db_session.execute(text(
        "SELECT count(*) FROM snapshots WHERE project_id=:pid"
    ), {"pid": str(project.id)})).scalar_one() == 0
    assert (await async_db_session.execute(text(
        "SELECT count(*) FROM operation_logs WHERE project_id=:pid"
    ), {"pid": str(project.id)})).scalar_one() == 0


@pytest.mark.asyncio
async def test_success_propagates_safe_tile_summary_and_review_warning(
    async_db_session, test_organization, test_user, monkeypatch,
):
    from src.services.coordinate_resolver_service import CoordinateResolverService
    from src.services.member_schedule_service import MemberScheduleService
    from src.services.tiled_extraction_service import TiledExtractionService

    project, floor = await _make_existing(
        async_db_session, test_organization, test_user,
    )
    _patch_prepare(monkeypatch, tiled=True)
    monkeypatch.setattr(
        TiledExtractionService,
        "extract",
        AsyncMock(return_value=_successful_tiled_result()),
    )

    async def apply_schedules(_db, _project_id, members, floor_scope=None):
        return members, 0, 1

    monkeypatch.setattr(
        MemberScheduleService, "apply_to_members", staticmethod(apply_schedules),
    )
    monkeypatch.setattr(
        MemberScheduleService,
        "floor_scope_for_floor",
        staticmethod(AsyncMock(return_value="1F")),
    )
    monkeypatch.setattr(
        CoordinateResolverService,
        "resolve_coordinates",
        staticmethod(AsyncMock(return_value=1)),
    )
    monkeypatch.setattr(
        CoordinateResolverService,
        "validate_total_length",
        staticmethod(AsyncMock(return_value={"status": "OK"})),
    )

    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session,
        project_id=project.id,
        image_data=b"jww",
        floor_id=floor.id,
        mode="append",
        run_calculation=False,
    )

    assert result["status"] == "SUCCESS"
    assert result["tiled_import"]["tile_count"] == 6
    assert result["gate_verdict"] == "NEEDS_REVIEW"
    assert [finding["code"] for finding in result["tile_findings"]] == [
        "W_TILE_CONFLICT"
    ]
    assert "W_TILE_CONFLICT" in [warning["code"] for warning in result["warnings"]]
    assert "untrusted message" not in str(result)
    assert "raw_response" not in str(result)


@pytest.mark.asyncio
async def test_post_commit_failure_appends_warning_without_losing_tile_review(
    async_db_session, test_organization, test_user, monkeypatch,
):
    from src.services.coordinate_resolver_service import CoordinateResolverService
    from src.services.member_schedule_service import MemberScheduleService
    from src.services.tiled_extraction_service import TiledExtractionService

    project, floor = await _make_existing(
        async_db_session, test_organization, test_user,
    )
    _patch_prepare(monkeypatch, tiled=True)
    monkeypatch.setattr(
        TiledExtractionService,
        "extract",
        AsyncMock(return_value=_successful_tiled_result()),
    )

    async def apply_schedules(_db, _project_id, members, floor_scope=None):
        return members, 0, 1

    monkeypatch.setattr(
        MemberScheduleService, "apply_to_members", staticmethod(apply_schedules),
    )
    monkeypatch.setattr(
        MemberScheduleService,
        "floor_scope_for_floor",
        staticmethod(AsyncMock(return_value="1F")),
    )
    monkeypatch.setattr(
        CoordinateResolverService,
        "resolve_coordinates",
        staticmethod(AsyncMock(side_effect=RuntimeError("coordinate failed"))),
    )

    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session,
        project_id=project.id,
        image_data=b"jww",
        floor_id=floor.id,
        mode="append",
        run_calculation=False,
    )

    assert result["status"] == "PARTIAL"
    assert result["data_committed"] is True
    assert result["tiled_import"]["tile_count"] == 6
    assert [finding["code"] for finding in result["tile_findings"]] == [
        "W_TILE_CONFLICT"
    ]
    assert [warning["code"] for warning in result["warnings"]] == [
        "W_TILE_CONFLICT",
        "E_IMPORT_POST_COMMIT",
    ]
