"""Synthetic source freshness regressions; no real drawings or external AI."""
import hashlib
import importlib
import io
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from src.db.models import Drawing, Project
from src.services.drawing_service import CONTENT_VALIDATION_VERSION, DrawingService

review = importlib.import_module("src.api.reading_review")


def pdf_bytes(label):
    stream = io.BytesIO()
    pdf = canvas.Canvas(stream)
    pdf.drawString(50, 700, label)
    pdf.save()
    return stream.getvalue()


def source(tmp_path, content):
    path = tmp_path / "synthetic.pdf"
    path.write_bytes(content)
    return Drawing(id=uuid4(), path=str(path), filename=path.name,
                   mime="application/pdf", size_bytes=len(content), page_count=1,
                   content_sha256=hashlib.sha256(content).hexdigest(),
                   content_validation_version=CONTENT_VALIDATION_VERSION)


@pytest.fixture(autouse=True)
def clear_word_cache():
    review._word_cache.clear()
    yield
    review._word_cache.clear()


async def test_pdf_cache_revalidates_bytes_before_hit_and_reextracts_replacement(tmp_path, monkeypatch):
    first, second = pdf_bytes("C1 600"), pdf_bytes("C2 900")
    drawing = source(tmp_path, first)
    db = AsyncMock()
    extractor = Mock(wraps=review.ImportPipelineService._extract_pdf_text_evidence)
    monkeypatch.setattr(review.ImportPipelineService, "_extract_pdf_text_evidence", extractor)
    original = await review._page_words(db, drawing, 1)
    assert any("C1" in word["text"] for word in original)
    assert await review._page_words(db, drawing, 1) == original
    assert extractor.call_count == 1
    Path(drawing.path).write_bytes(second)
    changed = await review._page_words(db, drawing, 1)
    assert any("C2" in word["text"] for word in changed)
    assert not any("C1" in word["text"] for word in changed)
    assert extractor.call_count == 2
    assert drawing.content_sha256 == hashlib.sha256(second).hexdigest()
    db.commit.assert_awaited_once()  # Existing GET metadata refresh is intentional.


@pytest.mark.parametrize("failure", ["missing", "corrupt"])
async def test_warm_pdf_cache_does_not_mask_unavailable_original(tmp_path, failure):
    drawing = source(tmp_path, pdf_bytes("C1 600"))
    db = AsyncMock()
    assert await review._page_words(db, drawing, 1)
    if failure == "missing":
        Path(drawing.path).unlink()
    else:
        Path(drawing.path).write_bytes(b"not a drawing")
    assert await review._page_words(db, drawing, 1) == []


@pytest.mark.parametrize("page", [0, 2])
async def test_invalid_page_never_returns_cached_text(tmp_path, page):
    drawing = source(tmp_path, pdf_bytes("C1"))
    review._word_cache[(str(drawing.id), page, drawing.content_sha256)] = [{"text": "stale"}]
    assert await review._page_words(AsyncMock(), drawing, page) == []


async def test_word_cache_remains_bounded_and_separates_drawings(tmp_path):
    for index in range(review._WORD_CACHE_SIZE + 2):
        drawing = source(tmp_path, pdf_bytes(f"C{index}"))
        assert await review._page_words(AsyncMock(), drawing, 1)
    assert len(review._word_cache) == review._WORD_CACHE_SIZE


@pytest.mark.parametrize("endpoint", ["image", "thumbnail"])
async def test_image_get_rechecks_changed_and_missing_bytes_on_every_request(
    client, async_db_session, test_organization, test_user, auth_cookies,
    monkeypatch, tmp_path, endpoint,
):
    monkeypatch.setattr("src.services.drawing_service._upload_root", lambda: str(tmp_path))
    project = Project(id=uuid4(), organization_id=test_organization.id,
                      name="Synthetic cache regression", created_by=test_user.id)
    async_db_session.add(project)
    await async_db_session.commit()
    def png(color):
        buf = io.BytesIO()
        Image.new("RGB", (40, 30), color).save(buf, format="PNG")
        return buf.getvalue()
    drawing = await DrawingService.save_upload(async_db_session, project.id, "synthetic.png", png("white"))
    path = Path(drawing.path)
    # 図面の画像は、画面が持っていてよいが毎回サーバーに確かめる（2026-11-24。サムネイルは持たない）
    cache_control = "private, no-cache" if endpoint == "image" else "private, no-store"
    url = f"/api/projects/{project.id}/drawings/{drawing.id}/pages/1/{endpoint}"
    first = await client.get(url, cookies=auth_cookies)
    assert first.status_code == 200
    assert first.headers["cache-control"] == cache_control
    assert Image.open(io.BytesIO(first.content)).getpixel((0, 0)) == (255, 255, 255)
    first_digest = drawing.content_sha256
    if endpoint == "image":
        bound = await client.get(url + "?source_sha256=" + first_digest, cookies=auth_cookies)
        assert bound.status_code == 200
    path.write_bytes(png("black"))
    if endpoint == "image":
        stale = await client.get(url + "?source_sha256=" + first_digest, cookies=auth_cookies)
        assert stale.status_code == 409
    second = await client.get(url, cookies=auth_cookies)
    assert second.status_code == 200
    assert second.headers["cache-control"] == cache_control
    assert Image.open(io.BytesIO(second.content)).getpixel((0, 0)) == (0, 0, 0)
    path.unlink()
    missing = await client.get(url, cookies=auth_cookies)
    assert missing.status_code == 410


async def test_review_image_url_tracks_validated_bytes_and_hides_missing_source(tmp_path, monkeypatch):
    drawing = source(tmp_path, pdf_bytes("C1 600"))
    floor = SimpleNamespace(project_id=uuid4(), name="1F",
                            project=SimpleNamespace(quantity_basis="design", settings=None))
    member = SimpleNamespace(id=uuid4(), source_drawing_id=drawing.id, source_page=1)
    monkeypatch.setattr(review, "verify_floor_access", AsyncMock(return_value=floor))
    monkeypatch.setattr(review, "_as_dict", lambda row: {"id": row.id})
    monkeypatch.setattr(review, "overlay_from_grid_labels", lambda *args: None)
    monkeypatch.setattr(review, "overlay_from_members", lambda *args: None)
    monkeypatch.setattr(review, "run_checks", lambda *args: {"flags": {}, "missing_symbols": []})
    db = AsyncMock()
    async def get_review():
        rows, source_row, others, schedule = Mock(), Mock(), Mock(), Mock()
        rows.scalars.return_value.all.return_value = [member]
        source_row.scalar_one_or_none.return_value = drawing
        others.scalars.return_value.all.return_value = []
        schedule.all.return_value = []          # 符号表の無い案件（部材になっていない符号は、これまでの候補のまま）
        db.execute.side_effect = [rows, source_row, others, schedule]
        return await review.reading_review(uuid4(), db, SimpleNamespace(), uuid4())
    first = await get_review()
    assert first["drawing"]["image_url"].endswith("?source_sha256=" + drawing.content_sha256)
    changed = pdf_bytes("C2 900")
    Path(drawing.path).write_bytes(changed)
    second = await get_review()
    assert second["drawing"]["image_url"].endswith("?source_sha256=" + hashlib.sha256(changed).hexdigest())
    assert first["drawing"]["image_url"] != second["drawing"]["image_url"]
    Path(drawing.path).unlink()
    assert (await get_review())["drawing"] is None
