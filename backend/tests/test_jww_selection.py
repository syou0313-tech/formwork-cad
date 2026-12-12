"""取込範囲を画面から処理担当まで運び、原図の差し替えや選択外の送信を防ぐ。"""
import base64
import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import event

from src.services.batch_import_service import BatchImportService
from src.services.drawing_service import CONTENT_VALIDATION_VERSION
from src.services.jww_preprocess_service import JWW_MAGIC
from src.services.jww_selection import JwwSelection, parse_selection
from src.services.task_progress import NullProgressReporter
from tests.test_import_batch_pages import TestBatchOrdering as BatchFixtures
from tests.test_import_batch_pages import _cookies, _make_project_with_drawing
from tests.test_jww_preprocess import FakeDrawing

RAW = JWW_MAGIC + b"test"
SHA = hashlib.sha256(RAW).hexdigest()
A = {"x1": 1, "y1": 0, "x2": 4, "y2": 3}
B = {"x1": 6, "y1": 2, "x2": 10, "y2": 5}
VALID = {"source_sha256": SHA, "regions": [B, A]}
STALE = {**VALID, "source_sha256": "f" * 64}


@pytest.mark.parametrize("regions", [
    [], [A] * 17, [{**A, "x2": 1}], [{**A, "y1": None}], [{**A, "x1": True}],
    [{**A, "y1": float("nan")}], [{**A, "x1": "1"}], [{**A, "page": 2}],
])
def test_invalid_region_rejected(regions):
    with pytest.raises(ValueError):
        parse_selection(json.dumps({**VALID, "regions": regions}))


def test_normalize_order_dedupe_and_check_format():
    assert JwwSelection(**{**VALID, "regions": [B, B, A]}).checked(RAW) == [A, B]
    with pytest.raises(ValueError, match="JWW"):
        JwwSelection(**VALID).checked(b"%PDF")
    with pytest.raises(ValueError):
        parse_selection(" " * 8193)


@pytest.mark.parametrize("stored", [True, False])
async def test_approved_project_preview_is_read_only_and_import_stays_blocked(
    client, async_db_session, test_organization, test_user, tmp_path, stored,
):
    project, floor, drawing = await _make_project_with_drawing(
        async_db_session, test_organization, test_user, tmp_path, page_count=1)
    project.settings = {"status": "approved"}
    path = Path(drawing.path)
    path.write_bytes(RAW)
    drawing.filename = "plan.jww"
    drawing.mime = "application/x-jww"
    drawing.size_bytes = len(RAW)
    drawing.content_sha256 = SHA
    await async_db_session.commit()
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    cookie = _cookies(test_user)
    source = {"drawing_id": str(drawing.id)}
    files = {"file": ("plan.jww", RAW, "application/octet-stream")}
    base = f"/api/projects/{project.id}"
    engine = async_db_session.bind.sync_engine
    statements = []

    def record_sql(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.strip().split()[0].upper())

    with patch("src.services.jww_preprocess_service._read_jww", return_value=FakeDrawing()), \
            patch("src.tasks.calculation_tasks.import_ai_layout_task") as worker:
        event.listen(engine, "before_cursor_execute", record_sql)
        try:
            result = await client.post(
                f"{base}/drawings/jww-preview", cookies=cookie, files=None if stored else files,
                data={"selection": json.dumps(VALID), **(source if stored else {})})
        finally:
            event.remove(engine, "before_cursor_execute", record_sql)
        assert result.status_code == 200, result.text
        assert result.json()["jww_regions"] == [A, B]
        assert set(statements) == {"SELECT"}
        assert not (async_db_session.new or async_db_session.dirty or async_db_session.deleted)
        assert (path.read_bytes(), path.stat().st_mtime_ns) == before
        denied = await client.post(
            f"{base}/floors/{floor.id}/import/ai", cookies=cookie, params=source if stored else None,
            files=None if stored else files, data={"jww_selection": json.dumps(VALID)})
        assert denied.status_code == 409, denied.text
        worker.apply_async.assert_not_called()
        worker.delay.assert_not_called()
    await async_db_session.refresh(project)
    assert project.settings["status"] == "approved"


async def test_select_preview_and_queue(client, async_db_session, test_organization, test_user, tmp_path):
    project, floor, drawing = await _make_project_with_drawing(
        async_db_session, test_organization, test_user, tmp_path, page_count=1)
    Path(drawing.path).write_bytes(RAW)
    drawing.filename = "plan.jww"
    drawing.content_sha256 = SHA
    drawing.content_validation_version = CONTENT_VALIDATION_VERSION
    drawing.size_bytes = len(RAW)
    drawing.mime = "application/x-jww"
    await async_db_session.commit()
    cookie = _cookies(test_user)
    preview = f"/api/projects/{project.id}/drawings/jww-preview"
    source = {"drawing_id": str(drawing.id)}
    files = {"file": ("plan.jww", RAW, "application/octet-stream")}
    with patch("src.services.jww_preprocess_service._read_jww", return_value=FakeDrawing()):
        full = await client.post(preview, files=files, cookies=cookie)
        assert full.status_code == 200 and full.headers["cache-control"] == "private, no-store"
        assert full.json()["source_sha256"] == SHA and not full.json()["jww_regions"]
        crop = await client.post(preview, data={**source, "selection": json.dumps(VALID)}, cookies=cookie)
        assert crop.status_code == 200
        assert crop.json()["jww_regions"] == [A, B]
        assert base64.b64decode(crop.json()["image"]).startswith(b"\x89PNG")
        assert crop.json()["bbox"]["min_x"] == 1
        assert (await client.post(preview, files=files, data=source, cookies=cookie)).status_code == 400
        assert (await client.post(preview, files=files, data={"selection": json.dumps(STALE)},
                                  cookies=cookie)).status_code == 409

    api = f"/api/projects/{project.id}/floors/{floor.id}/import/ai"
    with patch("src.tasks.calculation_tasks.import_ai_layout_task") as worker:
        stale = await client.post(api, params=source, data={"jww_selection": json.dumps(STALE)}, cookies=cookie)
        assert stale.status_code == 409
        worker.apply_async.assert_not_called()
        ok = await client.post(api, params=source, data={"jww_selection": json.dumps(VALID)}, cookies=cookie)
        assert ok.status_code == 202
        assert worker.apply_async.call_args.kwargs["kwargs"]["jww_selection"] == VALID


async def test_batch_selection(client, async_db_session, test_organization, test_user, tmp_path):
    project, floor, drawing = await _make_project_with_drawing(
        async_db_session, test_organization, test_user, tmp_path, page_count=1)
    Path(drawing.path).write_bytes(RAW)
    drawing.content_sha256 = SHA
    drawing.content_validation_version = CONTENT_VALIDATION_VERSION
    await async_db_session.commit()

    async def start(selection, role):
        return await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch", cookies=_cookies(test_user),
            json={"drawing_id": str(drawing.id), "mode": "replace",
                  "pages": [{"page": 1, "role": role, "jww_selection": selection}]})

    with patch("src.tasks.calculation_tasks.import_ai_batch_task") as worker:
        assert (await start(STALE, "SCHEDULE")).status_code == 409
        assert (await start(VALID, "DETAIL")).status_code == 422
        worker.apply_async.assert_not_called()
        assert (await start(VALID, "SCHEDULE")).status_code == 202
        page, = worker.apply_async.call_args.kwargs["args"][4]
        assert page["jww_regions"] == [A, B] and page["jww_sha256"] == SHA


@pytest.mark.parametrize("role", ["FLOOR_PLAN", "SCHEDULE"])
async def test_selection_never_calls_whole_project_reader(monkeypatch, role):
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.import_pipeline_service import ImportPipelineService
    from src.services.reading import work_zone_figure

    calls = []
    BatchFixtures._patch_pipeline(monkeypatch, calls)
    zone = AsyncMock()
    monkeypatch.setattr(work_zone_figure, "read_for_import", zone)
    received = []

    def prepare(content, **kwargs):
        received.append(kwargs["jww_regions"])
        return b"png", "image/png", {"source": "jww", "jww_regions": kwargs["jww_regions"]}

    async def pipeline(**kwargs):
        received.append(kwargs["jww_regions"])
        return {"status": "SUCCESS", "extracted_count": 1, "warnings": []}

    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", prepare)
    monkeypatch.setattr(ImportPipelineService, "run_import_pipeline", pipeline)
    result = await BatchImportService.run(
        db=AsyncMock(), ai=BatchFixtures._make_ai(calls), content=RAW,
        project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(),
        mode="replace", pages_plan=[{"page": 1, "role": role, "jww_regions": [A, B]}],
        reporter=NullProgressReporter())
    zone.assert_not_called()
    assert received == [[A, B]]
    assert result["task_status"] == "COMPLETED"
    codes = [w["code"] for w in result["result"]["warnings"]]
    assert "W_JWW_WORK_ZONE_SKIPPED" in codes
    if role == "SCHEDULE":
        assert "W_JWW_REGION" in codes
