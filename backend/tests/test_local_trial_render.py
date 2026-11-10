"""Synthetic original-pixel crop proofs; no customer source or provider calls."""
import hashlib
import io
import json
import math
from pathlib import Path
import subprocess
from types import SimpleNamespace

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, NumberObject, RectangleObject
import pytest
from reportlab.pdfgen import canvas

from src.services.drawing_service import DrawingService
from src.services.local_trial_render import (
    LocalTrialRenderError, _pixel_boxes, _worker, render_trial_regions,
)


def pdf_fixture(*, rotation=0, fractional=False, user_unit=1, encrypted=False):
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(180, 120))
    for index in range(2):
        pdf.setFillColorRGB(index, 0, 1 - index)
        pdf.rect(10, 10, 60, 40, fill=1, stroke=0)
        pdf.setStrokeColorRGB(0, 0, 0)
        pdf.line(0, 0, 180, 120)
        pdf.showPage()
    pdf.save()
    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(buffer.getvalue())).pages:
        if fractional:
            page.mediabox = RectangleObject([0.125, -0.375, 180.5625, 120.1875])
        page.cropbox = RectangleObject([20, 20, 160, 100])
        page[NameObject("/Rotate")] = NumberObject(rotation)
        page[NameObject("/UserUnit")] = NumberObject(user_unit)
        writer.add_page(page)
    if encrypted:
        writer.encrypt("synthetic-password")
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def full_pdf(data, page, directory, dpi=200):
    source = directory / "independent.pdf"
    source.write_bytes(data)
    result = subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
                             "-r", str(dpi), "-png", str(source), str(directory / "full")],
                            capture_output=True, timeout=20)
    assert result.returncode == 0
    with Image.open(directory / "full.png") as image:
        return image.copy()


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("fractional", [False, True])
def test_pdf_clips_match_independent_full_media_box_pixels(tmp_path, rotation, fractional):
    source = pdf_fixture(rotation=rotation, fractional=fractional)
    regions = [(0, 0, 0.45, 0.6), (0.73, 0.81, 1, 1)]
    result = render_trial_regions(source, 2, regions)
    expected = full_pdf(source, 2, tmp_path)
    assert result["page_extent_px"] == list(expected.size)
    assert result["page_count"] == 2 and result["page"] == 2
    assert result["rotation"] == rotation and result["dpi"] == 200
    assert result["coordinate_basis"] == "rotated_media_box"
    assert result["resampled"] is False
    for region, item in zip(regions, result["images"]):
        # Independent expected coordinates rather than reuse the product helper.
        box = [math.floor(region[0] * expected.width), math.floor(region[1] * expected.height),
               math.ceil(region[2] * expected.width), math.ceil(region[3] * expected.height)]
        actual = Image.open(io.BytesIO(item["png"]))
        assert item["pixel_bbox"] == box
        assert actual.tobytes() == expected.crop(box).tobytes()
        assert item["sha256"] == hashlib.sha256(item["png"]).hexdigest()
        assert item["size_bytes"] == len(item["png"])


def test_giant_pdf_renders_only_bounded_clip(tmp_path):
    writer = PdfWriter()
    writer.add_blank_page(width=50000, height=40000)
    output = io.BytesIO()
    writer.write(output)
    result = render_trial_regions(output.getvalue(), 1, [(0.999, 0.999, 1, 1)])
    assert result["page_extent_px"] == [138889, 111112]
    item = result["images"][0]
    assert item["width"] < 200 and item["height"] < 200
    assert Image.open(io.BytesIO(item["png"])).getpixel((0, 0)) == (255, 255, 255)


@pytest.mark.parametrize("box", [[0, 0, 36.72, 12.6], [0.01, 0.02, 36.73, 12.62],
                                  [0, 0, 50.4, 25.2], [0, 0, 0.36, 0.36]])
def test_fractional_pdf_extent_at_integer_pixel_boundaries(tmp_path, box):
    writer = PdfWriter()
    page = writer.add_blank_page(width=60, height=60)
    page.mediabox = RectangleObject(box)
    output = io.BytesIO()
    writer.write(output)
    source = output.getvalue()
    result = render_trial_regions(source, 1, [(0, 0, 1, 1)])
    full = full_pdf(source, 1, tmp_path)
    assert result["page_extent_px"] == list(full.size)
    assert Image.open(io.BytesIO(result["images"][0]["png"])).tobytes() == full.tobytes()


@pytest.mark.parametrize("kwargs,code", [
    ({"encrypted": True}, "encrypted_pdf_not_supported"),
    ({"user_unit": 2}, "pdf_user_unit_not_supported"),
    ({"rotation": 45}, "pdf_rotation_not_supported"),
])
def test_unsupported_pdf_geometry_is_explicit(kwargs, code):
    with pytest.raises(LocalTrialRenderError) as caught:
        render_trial_regions(pdf_fixture(**kwargs), 1, [(0, 0, 1, 1)])
    assert caught.value.code == code


def encoded_image(image, format="PNG", **options):
    output = io.BytesIO()
    image.save(output, format=format, **options)
    return output.getvalue()


def test_renderer_subprocess_does_not_inherit_credentials(monkeypatch):
    original = subprocess.Popen
    environments = []
    def observe(*args, **kwargs):
        environments.append(kwargs["env"])
        return original(*args, **kwargs)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-not-a-credential")
    monkeypatch.setenv("DATABASE_URL", "synthetic-do-not-forward")
    monkeypatch.setattr(subprocess, "Popen", observe)
    source = encoded_image(Image.new("RGB", (20, 12), "white"))
    result = render_trial_regions(source, 1, [(0, 0, 1, 1)])
    assert result["page_extent_px"] == [20, 12]
    assert len(environments) == 1
    assert set(environments[0]) <= {"PATH", "PYTHONPATH", "LC_ALL", "PYTHONDONTWRITEBYTECODE"}
    assert "ANTHROPIC_API_KEY" not in environments[0] and "DATABASE_URL" not in environments[0]


@pytest.mark.parametrize("orientation", [1, 3, 6, 8])
def test_jpeg_exif_coordinates_match_normalized_viewer(tmp_path, orientation):
    source_image = Image.new("RGB", (80, 40), "blue")
    source_image.paste("red", (0, 0, 40, 20))
    exif = source_image.getexif()
    exif[274] = orientation
    source = encoded_image(source_image, "JPEG", exif=exif)
    expected = ImageOps.exif_transpose(Image.open(io.BytesIO(source))).convert("RGB")
    result = render_trial_regions(source, 1, [(0, 0, 0.5, 0.5)])
    item = result["images"][0]
    assert result["page_extent_px"] == list(expected.size) and result["dpi"] is None
    assert Image.open(io.BytesIO(item["png"])).tobytes() == expected.crop((0, 0, expected.width // 2, expected.height // 2)).tobytes()
    drawing = SimpleNamespace(path=str(tmp_path / "synthetic.jpg"), page_count=1)
    # An old incorrect cached viewer must not be reused after coordinate normalization.
    old = Path(f"{drawing.path}.p1.{hashlib.sha256(source).hexdigest()[:12]}.view.png")
    old.write_bytes(encoded_image(Image.new("RGB", (5, 5), "black")))
    viewed = Image.open(io.BytesIO(DrawingService.page_png(drawing, 1, source, 1)))
    assert viewed.size == expected.size and viewed.tobytes() == expected.tobytes()


@pytest.mark.parametrize("palette", [False, True])
def test_transparency_composites_white_in_crops_and_viewer(tmp_path, palette):
    source_image = Image.new("RGBA", (40, 30), (0, 0, 0, 0))
    source_image.paste((255, 0, 0, 128), (10, 10, 20, 20))
    if palette:
        source_image = source_image.convert("P")
    source = encoded_image(source_image)
    result = render_trial_regions(source, 1, [(0, 0, 1, 1)])
    crop = Image.open(io.BytesIO(result["images"][0]["png"]))
    drawing = SimpleNamespace(path=str(tmp_path / "synthetic.png"), page_count=1)
    viewed = Image.open(io.BytesIO(DrawingService.page_png(drawing, 1, source, 1)))
    assert crop.getpixel((0, 0)) == (255, 255, 255)
    assert crop.tobytes() == viewed.tobytes()


def test_multiframe_image_uses_requested_page():
    first = Image.new("RGB", (32, 20), "red")
    second = Image.new("RGB", (20, 32), "blue")
    source = encoded_image(first, "TIFF", save_all=True, append_images=[second])
    result = render_trial_regions(source, 2, [(0, 0, 1, 1)])
    assert result["page_extent_px"] == [20, 32] and result["page_count"] == 2
    assert Image.open(io.BytesIO(result["images"][0]["png"])).tobytes() == second.tobytes()


@pytest.mark.parametrize("format", ["PNG", "JPEG"])
def test_truncated_image_end_is_rejected_even_if_decoder_accepts_pixels(format):
    source = encoded_image(Image.new("RGB", (32, 24), "white"), format)
    with pytest.raises(LocalTrialRenderError) as caught:
        render_trial_regions(source[:-2], 1, [(0, 0, 1, 1)])
    assert caught.value.code == "source_image_incomplete"


@pytest.mark.parametrize("regions", [[], [(0, 0, 1, 1)] * 2, [(True, 0, 1, 1)],
    [(float("nan"), 0, 1, 1)], [(10**400, 0, 1, 1)], [(0.5, 0, 0.4, 1)], [(0, 0, 2, 1)]])
def test_invalid_selections_are_rejected_before_decode(regions):
    with pytest.raises(LocalTrialRenderError):
        render_trial_regions(b"not-a-drawing", 1, regions)


def test_exact_edge_and_one_pixel_bounds_without_resize():
    assert _pixel_boxes([(0, 0, 1, 1)], [1792, 1792]) == [[0, 0, 1792, 1792]]
    assert _pixel_boxes([(0.999, 0.999, 1, 1)], [100, 100]) == [[99, 99, 100, 100]]
    with pytest.raises(LocalTrialRenderError) as caught:
        _pixel_boxes([(0, 0, 1, 1)], [1793, 1792])
    assert caught.value.code == "region_too_large"
    assert caught.value.details["width"] == 1793
    assert "狭めて" in caught.value.details["reason"]


def test_near_duplicate_normalized_regions_cannot_repeat_same_pixels():
    with pytest.raises(LocalTrialRenderError, match="duplicate_pixel_region"):
        _pixel_boxes([(0, 0, 0.5, 0.5), (0.001, 0.001, 0.499, 0.499)], [10, 10])


@pytest.mark.parametrize("page", [True, 0, "1", 3])
def test_invalid_or_missing_page(page):
    with pytest.raises(LocalTrialRenderError):
        render_trial_regions(pdf_fixture(), page, [(0, 0, 0.1, 0.1)])


def test_oversize_source_region_is_not_resized():
    source = encoded_image(Image.new("RGB", (2000, 1000), "white"))
    with pytest.raises(LocalTrialRenderError) as caught:
        render_trial_regions(source, 1, [(0, 0, 1, 1)])
    assert caught.value.code == "region_too_large"
    assert caught.value.details["width"] == 2000


def test_jww_worker_uses_exact_viewer_raster_frame(tmp_path, monkeypatch):
    # Synthetic parser boundary only; this does not prove a real JWW file decodes.
    from src.services.jww_preprocess_service import JWW_MAGIC, JwwPreprocessService
    raster = Image.new("RGB", (3072, 1536), "white")
    raster.paste("blue", (30, 30, 500, 500))
    requested = []
    def render(data, *, long_side):
        requested.append(long_side)
        return encoded_image(raster), {}
    monkeypatch.setattr(JwwPreprocessService, "render_png", render)
    (tmp_path / "source").write_bytes(JWW_MAGIC + b"synthetic")
    (tmp_path / "request.json").write_text(json.dumps({"page": 1, "regions": [[0, 0, 0.5, 0.5]]}))
    result = _worker(tmp_path)
    assert requested == [3072]
    assert result["coordinate_basis"] == "jww_view_raster_3072"
    assert Image.open(tmp_path / "crop-0.png").tobytes() == raster.crop((0, 0, 1536, 768)).tobytes()
