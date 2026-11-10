"""Opt-in PDF raster/route contracts. Synthetic PDF only, no model or live DB."""
import io
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from src.services.ai_vision_service import AIVisionService
from src.services.drawing_preprocess_service import DrawingPreprocessService, MAX_PDF_TILED_LONG_SIDE
from src.services.import_pipeline_service import ImportPipelineService, _safe_tiled_import
from src.services.tiled_extraction_service import TiledExtractionService


class _NoRow:
    def first(self):
        return None


class _ReadOnlyDb:
    async def execute(self, statement, params=None):
        assert "SELECT organization_id" in str(statement)
        return _NoRow()
    def add(self, *args):
        raise AssertionError("unexpected database mutation")
    async def flush(self):
        raise AssertionError("unexpected database mutation")


def pdf_bytes(rotation=0):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(144, 72))
    c.setFillColorRGB(1, 0, 0)
    c.rect(0, 0, 144, 72, fill=1, stroke=0)
    c.showPage()
    c.setPageRotation(rotation)
    c.setFillColorRGB(0, 0, 1)
    c.rect(0, 0, 144, 144, fill=1, stroke=0)
    c.showPage()
    c.save()
    return buf.getvalue()


@pytest.mark.parametrize("rotation", [0, 90])
def test_opt_in_keeps_requested_page_pixels_and_source_bytes(rotation):
    source = pdf_bytes(rotation)
    original = bytes(source)
    plain, plain_mime, plain_meta = DrawingPreprocessService.prepare_image(source, page=2)
    tiled, tile_mime, tile_meta = DrawingPreprocessService.prepare_image(source, page=2, enable_pdf_tiling=True)
    assert source == original
    assert tiled == plain
    assert plain_mime == tile_mime == "image/png"
    assert plain_meta == {"source": "pdf", "page": 2, "page_count": 2}
    assert tile_meta["use_tiled_extraction"] is True
    assert tile_meta["page"] == 2 and tile_meta["page_count"] == 2
    assert tile_meta["render_dpi"] == 200
    with Image.open(io.BytesIO(tiled)) as image:
        assert tile_meta["image_width"] == image.width
        assert tile_meta["image_height"] == image.height
        assert min(image.size) == 200 and max(image.size) == 400
        assert image.convert("RGB").getpixel((image.width // 2, image.height // 2)) == (0, 0, 255)


@pytest.mark.parametrize("enabled", [False, "true", 1, None])
def test_pdf_route_requires_literal_true_and_legacy_metadata_unchanged(enabled):
    _, _, meta = DrawingPreprocessService.prepare_image(pdf_bytes(), enable_pdf_tiling=enabled)
    assert "use_tiled_extraction" not in meta


def test_opt_in_retains_page_range_rejection():
    with pytest.raises(ValueError, match="ページ番号"):
        DrawingPreprocessService.prepare_image(pdf_bytes(), page=3, enable_pdf_tiling=True)


def test_non_pdf_images_do_not_change_when_option_enabled():
    out = io.BytesIO()
    Image.new("RGB", (20, 30), "white").save(out, format="PNG")
    source = out.getvalue()
    before = DrawingPreprocessService.prepare_image(source)
    after = DrawingPreprocessService.prepare_image(source, enable_pdf_tiling=True)
    assert before == after


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_pipeline_opt_in_connects_exact_requested_pdf_page_without_mutation(monkeypatch, enabled):
    calls = []
    original_prepare = DrawingPreprocessService.prepare_image
    def prepare(*args, **kwargs):
        result = original_prepare(*args, **kwargs)
        calls.append((kwargs, result[0]))
        return result
    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(prepare))
    monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence", staticmethod(lambda *args: []))
    single = AsyncMock(return_value={"success": False, "error": "synthetic stop", "error_code": "E_AI_PARSE"})
    tiled = AsyncMock(return_value={"success": False, "step": "AI_TILE", "error": "synthetic stop", "error_code": "E_TILE_INCOMPLETE"})
    monkeypatch.setattr(AIVisionService, "extract_anchor_layout", single)
    monkeypatch.setattr(TiledExtractionService, "extract", tiled)
    result = await ImportPipelineService.run_import_pipeline(
        db=_ReadOnlyDb(), project_id=uuid4(), floor_id=uuid4(), image_data=pdf_bytes(),
        page=2, validated_page_count=2, enable_pdf_tiling=enabled)
    assert result["data_committed"] is False
    assert calls[0][0]["page"] == 2
    assert calls[0][0]["validated_page_count"] == 2
    if enabled:
        tiled.assert_awaited_once()
        single.assert_not_awaited()
        assert tiled.await_args.args[0] == calls[0][1]
    else:
        single.assert_awaited_once()
        tiled.assert_not_awaited()
        assert "enable_pdf_tiling" not in calls[0][0]


@pytest.mark.asyncio
async def test_tile_budget_failure_never_calls_ai_or_shrinks_source():
    png, _, _ = DrawingPreprocessService.prepare_image(pdf_bytes(), enable_pdf_tiling=True)
    ai = type("FakeAI", (), {})()
    ai.extract_anchor_context = AsyncMock()
    ai.extract_anchor_tile = AsyncMock()
    service = TiledExtractionService(tile_size=64, overlap=8, max_tiles=1)
    result = await service.extract(png, ai, uuid4())
    assert result["success"] is False and result["step"] == "TILE_PLAN"
    ai.extract_anchor_context.assert_not_awaited()
    ai.extract_anchor_tile.assert_not_awaited()


def test_pdf_summary_preserves_large_page_without_relaxing_jww_bound():
    raw = {"tile_count": 12, "page_size": {"width_px": 9363, "height_px": 6622}}
    pdf = _safe_tiled_import(raw, {"source": "pdf", "render_long_side": 9363})
    assert pdf["page_size"] == raw["page_size"] and pdf["render_long_side"] == 9363
    jww = _safe_tiled_import(raw, {"source": "jww", "render_long_side": 9363})
    assert "page_size" not in jww and "render_long_side" not in jww
    assert "page_size" not in _safe_tiled_import({"page_size": {"width_px": MAX_PDF_TILED_LONG_SIDE+1, "height_px": 1}}, {"source": "pdf"})


@pytest.mark.asyncio
async def test_pdf_metadata_cannot_enable_route_without_explicit_option(monkeypatch):
    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(
        lambda *args, **kwargs: (b"synthetic-png", "image/png", {
            "source": "pdf", "use_tiled_extraction": True, "page": 1, "page_count": 1})))
    monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence", staticmethod(lambda *args: []))
    single = AsyncMock(return_value={"success": False, "error": "synthetic stop"})
    tiled = AsyncMock()
    monkeypatch.setattr(AIVisionService, "extract_anchor_layout", single)
    monkeypatch.setattr(TiledExtractionService, "extract", tiled)
    result = await ImportPipelineService.run_import_pipeline(
        db=_ReadOnlyDb(), project_id=uuid4(), floor_id=uuid4(), image_data=b"synthetic-source")
    assert result["data_committed"] is False
    single.assert_awaited_once()
    tiled.assert_not_awaited()


def test_unknown_preprocess_metadata_keeps_safe_legacy_bounds():
    assert _safe_tiled_import({}, None) == {"enabled": True}
