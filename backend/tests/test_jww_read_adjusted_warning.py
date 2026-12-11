"""JWW を読む時に補正・許容したことを、取込の警告として人へ届ける（2026-12-11 点検の指摘）。

ブロック定義の時刻を直して読んだ図面や、画層名の文字化けを許した図面は、
元の図面と見比べて確かめる対象になる。前処理の meta に入れるだけでは誰の目にも届かない。
"""
from src.services.import_pipeline_service import _jww_read_adjusted_warning


def test_no_warning_when_nothing_was_adjusted():
    assert _jww_read_adjusted_warning({"source": "jww", "block_time_corrections": 0}) is None
    assert _jww_read_adjusted_warning({"source": "pdf", "block_time_corrections": 3}) is None
    assert _jww_read_adjusted_warning({}) is None
    assert _jww_read_adjusted_warning(None) is None


def test_block_time_corrections_become_a_review_warning():
    warning = _jww_read_adjusted_warning({"source": "jww", "block_time_corrections": 47})

    assert warning["code"] == "W_JWW_READ_ADJUSTED"
    assert warning["severity"] == "review"
    assert "47" in warning["message"]
    assert warning["detail"] == {"block_time_corrections": 47, "tolerated_decode_fields": []}


def test_tolerated_layer_names_become_a_review_warning():
    fields = ["header.layer_groups[0].name", "header.layer_groups[1].layers[2].name"]

    warning = _jww_read_adjusted_warning({"source": "jww", "tolerated_decode_fields": fields})

    assert warning["code"] == "W_JWW_READ_ADJUSTED"
    assert "2" in warning["message"]
    assert warning["detail"]["tolerated_decode_fields"] == fields


def test_unexpected_meta_values_do_not_break_the_import():
    warning = _jww_read_adjusted_warning(
        {"source": "jww", "block_time_corrections": "x", "tolerated_decode_fields": "y"})

    assert warning is None


# ---------------------------------------------------------------------------
# 取込を通して届くこと（2026-12-12 点検の指摘: 却下・失敗の取込と断面リストで届いていなかった）
# ---------------------------------------------------------------------------
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.services.import_pipeline_service import ImportPipelineService
from tests.test_import_pipeline_tiled import _NoMutationDb, _successful_tiled_result

_ADJUSTED = {"block_time_corrections": 2, "tolerated_decode_fields": []}


def _patch_jww_prepare(monkeypatch):
    prepared = (b"png", "image/png", {
        "source": "jww", "page": 1, "page_count": 1, "entity_count": 200_000,
        "render_long_side": 8192, "use_tiled_extraction": True, **_ADJUSTED,
    })

    async def run(function, *args, **kwargs):
        if getattr(function, "__name__", "") == "_extract_pdf_text_evidence":
            return []
        return prepared

    monkeypatch.setattr("src.services.import_pipeline_service.asyncio.to_thread",
                        AsyncMock(side_effect=run))


def _codes(result):
    return [w["code"] for w in result.get("warnings") or []]


@pytest.mark.asyncio
async def test_rejected_import_still_tells_that_the_jww_was_adjusted(monkeypatch):
    from src.services.tiled_extraction_service import TiledExtractionService
    _patch_jww_prepare(monkeypatch)
    monkeypatch.setattr(TiledExtractionService, "extract",
                        AsyncMock(return_value=_successful_tiled_result(page_type="SECTION")))

    result = await ImportPipelineService.run_import_pipeline(
        db=_NoMutationDb(), project_id=uuid4(), image_data=b"jww", floor_id=uuid4())

    assert result["status"] == "REJECTED"
    assert "W_JWW_READ_ADJUSTED" in _codes(result)


@pytest.mark.asyncio
async def test_failed_reading_still_tells_that_the_jww_was_adjusted(monkeypatch):
    from src.services.tiled_extraction_service import TiledExtractionService
    _patch_jww_prepare(monkeypatch)
    monkeypatch.setattr(TiledExtractionService, "extract", AsyncMock(return_value={
        "success": False, "step": "AI_TILE", "error": "タイル読取失敗",
        "error_code": "E_TILE_INCOMPLETE", "error_detail": "tile:2:E_AI_PARSE",
        "data_committed": False, "tile_findings": [],
    }))

    result = await ImportPipelineService.run_import_pipeline(
        db=_NoMutationDb(), project_id=uuid4(), image_data=b"jww", floor_id=uuid4())

    assert result["status"] == "FAILED"
    assert "W_JWW_READ_ADJUSTED" in _codes(result)


@pytest.mark.asyncio
async def test_successful_import_carries_the_warning(
    async_db_session, test_organization, test_user, monkeypatch,
):
    from src.services.coordinate_resolver_service import CoordinateResolverService
    from src.services.member_schedule_service import MemberScheduleService
    from src.services.tiled_extraction_service import TiledExtractionService
    from tests.test_import_pipeline_tiled import _make_existing

    project, floor = await _make_existing(async_db_session, test_organization, test_user)
    _patch_jww_prepare(monkeypatch)
    monkeypatch.setattr(TiledExtractionService, "extract",
                        AsyncMock(return_value=_successful_tiled_result()))

    async def apply_schedules(_db, _project_id, members, floor_scope=None):
        return members, 0, 1

    monkeypatch.setattr(MemberScheduleService, "apply_to_members", staticmethod(apply_schedules))
    monkeypatch.setattr(MemberScheduleService, "floor_scope_for_floor",
                        staticmethod(AsyncMock(return_value="1F")))
    monkeypatch.setattr(CoordinateResolverService, "resolve_coordinates",
                        staticmethod(AsyncMock(return_value=1)))
    monkeypatch.setattr(CoordinateResolverService, "validate_total_length",
                        staticmethod(AsyncMock(return_value={"status": "OK"})))

    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session, project_id=project.id, image_data=b"jww",
        floor_id=floor.id, mode="append", run_calculation=False)

    assert result["status"] == "SUCCESS"
    assert _codes(result).count("W_JWW_READ_ADJUSTED") == 1


@pytest.mark.asyncio
async def test_schedule_page_read_from_an_adjusted_jww_carries_the_warning(monkeypatch):
    from src.services.batch_import_service import BatchImportService
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.task_progress import NullProgressReporter
    from tests.test_import_batch_pages import TestBatchOrdering as Batch

    Batch._patch_pipeline(monkeypatch, [])
    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(
        lambda content, page=1: (b"png", "image/png", {"source": "jww", **_ADJUSTED})))

    class FakeDB:
        async def rollback(self):
            pass

        async def commit(self):
            pass

    result = await BatchImportService.run(
        db=FakeDB(), ai=Batch._make_ai([]), content=b"jww", project_id=uuid4(),
        default_floor_id=uuid4(), drawing_id=uuid4(), mode="replace",
        pages_plan=[{"page": 1, "role": "SCHEDULE", "floor_id": None}],
        reporter=NullProgressReporter(),
    )

    assert "W_JWW_READ_ADJUSTED" in [w["code"] for w in result["result"]["warnings"]]
    assert "W_JWW_READ_ADJUSTED" in [w["code"] for w in result["result"]["pages"][0]["warnings"]]
