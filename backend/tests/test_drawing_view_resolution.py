"""照合表示用の頁画像の解像度と、画面の持ち越し（2026-11-24 見た目の改善の段 4）。合成の図面だけを使う。"""
import hashlib
import io
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from src.db.models import Project
from src.services import drawing_service
from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.drawing_service import DrawingService
from src.services.jww_preprocess_service import JWW_MAGIC
from tests.test_jww_preprocess import FakeDrawing

MM = 72 / 25.4
A4, A3, A0 = (210 * MM, 297 * MM), (420 * MM, 297 * MM), (1189 * MM, 841 * MM)
LIMIT = 33_000_000


def pdf(size, draw=None, *, rotation=0, crop=None):
    stream = io.BytesIO()
    page = canvas.Canvas(stream, pagesize=size)
    page.drawString(20, 20, "C1 600")
    if draw:
        draw(page)
    page.save()
    if not rotation and not crop:
        return stream.getvalue()
    writer = PdfWriter()
    added = writer.add_page(PdfReader(stream).pages[0])
    if rotation:
        added.rotate(rotation)
    if crop:
        added.cropbox = RectangleObject(crop)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def png(image):
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def drawing_for(tmp_path, content, name="synthetic.pdf"):
    path = tmp_path / name
    path.write_bytes(content)
    return SimpleNamespace(path=str(path), page_count=1)


def view(tmp_path, content, name="synthetic.pdf", level=3):
    data = DrawingService.page_png(drawing_for(tmp_path, content, name), 1, content, 1, level)
    image = Image.open(io.BytesIO(data))
    assert image.format == "PNG" and image.mode == "RGB"
    return image


def test_a4_page_is_rendered_at_450_dpi(tmp_path):
    width, height = view(tmp_path, pdf(A4)).size
    assert height == int(297 / 25.4 * 450)          # 5,261 画素（前の版は 1,754）
    assert abs(width / height - 210 / 297) < 0.001


@pytest.mark.parametrize("size", [A3, A0, (4526, 4833), (600, 600)])
def test_larger_pages_use_the_pixel_budget_and_keep_the_aspect(tmp_path, size):
    width, height = view(tmp_path, pdf(size)).size
    assert width * height <= LIMIT * 1.001
    assert width * height >= LIMIT * 0.99 or max(width, height) == int(max(size) / 72 * 450)
    assert abs(width / height - size[0] / size[1]) < 0.002


def test_rotated_page_keeps_the_displayed_orientation(tmp_path):
    width, height = view(tmp_path, pdf(A3, rotation=90)).size
    assert height > width and width * height <= LIMIT * 1.001


def test_crop_box_does_not_let_the_rendered_page_exceed_the_budget(tmp_path):
    # pdftoppm は MediaBox を描く。切り抜きの枠（CropBox）の大きさで解像度を決めると桁違いに大きくなる
    width, height = view(tmp_path, pdf(A0, crop=[0, 0, 60, 60])).size
    assert width * height <= LIMIT * 1.001
    assert abs(width / height - A0[0] / A0[1]) < 0.002


def test_extremely_long_page_has_a_bounded_side(tmp_path):
    assert max(view(tmp_path, pdf((14000, 100))).size) <= 10_000


def test_unreadable_page_size_falls_back_to_a_bounded_image(tmp_path, monkeypatch):
    monkeypatch.setattr(DrawingPreprocessService, "pdf_page_box", staticmethod(lambda *_args: None))
    assert max(view(tmp_path, pdf(A3)).size) == 4000


def test_small_dimension_text_stays_separable(tmp_path):
    """A4 の図面の 0.25mm おきの細い線が、つぶれずに 1 本ずつ見える（前の版の 150dpi では 1.5 画素でつぶれる）。"""
    def lines(page):
        page.setLineWidth(0.1 * MM)
        for index in range(40):
            x = 50 * MM + index * 0.25 * MM
            page.line(x, 100 * MM, x, 120 * MM)
    image = view(tmp_path, pdf(A4, lines)).convert("L")
    y = image.height - round(110 / 25.4 * 450)
    row = [image.getpixel((x, y)) for x in range(round(49 / 25.4 * 450), round(61 / 25.4 * 450))]
    dark = [value < 110 for value in row]
    assert sum(1 for left, right in zip(dark, dark[1:]) if right and not left) == 40


def test_large_image_is_shrunk_with_lanczos_to_the_pixel_budget(tmp_path):
    source = Image.new("RGB", (8000, 6000), "white")
    ImageDraw.Draw(source).line((0, 0, 8000, 6000), fill="black", width=3)
    original, seen = Image.Image.resize, []
    def spy(self, size, resample=None, *args, **kwargs):
        seen.append(resample)
        return original(self, size, resample, *args, **kwargs)
    with patch.object(Image.Image, "resize", spy):
        width, height = view(tmp_path, png(source), "big.png").size
    assert LIMIT * 0.99 <= width * height <= LIMIT and abs(width / height - 8 / 6) < 0.001
    assert seen == [Image.Resampling.LANCZOS]


def test_image_within_the_budget_is_not_resampled(tmp_path):
    source = Image.effect_noise((4000, 3000), 80).convert("RGB")   # 前の版は幅 1800 に縮めていた
    with patch.object(drawing_service, "VIEW_MAX_BYTES", 64 * 1024 * 1024):
        assert view(tmp_path, png(source), "noise.png").tobytes() == source.tobytes()


def test_photo_like_page_is_shrunk_to_the_byte_budget(tmp_path):
    noise = Image.effect_noise((4800, 3400), 120).convert("RGB")
    scan = pdf(A3, lambda page: page.drawImage(ImageReader(noise), 0, 0, *A3))
    drawing = drawing_for(tmp_path, scan)
    data = DrawingService.page_png(drawing, 1, scan, 1, 3)
    size = Image.open(io.BytesIO(data)).size
    assert len(data) <= 12 * 1024 * 1024 and 2600 <= max(size) < 6800


def test_byte_budget_never_goes_below_the_previous_resolution(tmp_path, monkeypatch):
    monkeypatch.setattr(drawing_service, "VIEW_MAX_BYTES", 1000)
    assert max(view(tmp_path, pdf(A3)).size) in (2599, 2600)
    tiny = Image.effect_noise((300, 200), 80).convert("RGB")      # もとから小さい画像は触らない
    assert view(tmp_path, png(tiny), "tiny.png").size == (300, 200)


@pytest.mark.parametrize("size,expected", [(A4, [1800, 3077, 5261]), (A3, [1800, 3507, 6833])])
def test_levels_are_evenly_spaced_from_the_whole_page_size(tmp_path, size, expected):
    widest = [max(view(tmp_path, pdf(size), level=level).size) for level in (1, 2, 3)]
    assert all(abs(got - want) <= 2 for got, want in zip(widest, expected))
    # 隣の段との比は 2 倍まで（画面の選び方の試験 drawingImageLevel.test.ts と同じ値）
    assert all(fine / coarse < 2 for coarse, fine in zip(widest, widest[1:]))


@pytest.mark.parametrize("level", [1, 2, 3])
def test_hairlines_stay_dark_at_every_level(tmp_path, level):
    """幅 0 の線は、どの段でも 1 画素の濃い線（細かい 1 枚を縮めると薄い灰色になる）。"""
    def hairline(page):
        page.setLineWidth(0)
        page.line(50 * MM, 100 * MM, 150 * MM, 100 * MM)
    image = view(tmp_path, pdf(A4, hairline), level=level).convert("L")
    x = image.width // 2
    assert min(image.getpixel((x, y)) for y in range(image.height)) < 90


def test_default_level_is_the_coarsest_and_unknown_level_is_rejected(tmp_path):
    content = pdf(A4)
    drawing = drawing_for(tmp_path, content)
    default = DrawingService.page_png(drawing, 1, content, 1)
    assert default == DrawingService.page_png(drawing, 1, content, 1, 1)
    assert default != DrawingService.page_png(drawing, 1, content, 1, 2)
    for level in (0, 4):
        with pytest.raises(ValueError, match="段"):
            DrawingService.page_png(drawing, 1, content, 1, level)


def test_small_image_is_the_same_at_every_level(tmp_path):
    source = Image.effect_noise((1700, 900), 80).convert("RGB")
    for level in (1, 2, 3):
        assert view(tmp_path, png(source), "small.png", level).tobytes() == source.tobytes()


def test_jww_levels(tmp_path):
    content = JWW_MAGIC + b"fixture"
    with patch("src.services.jww_preprocess_service._read_jww", side_effect=lambda *_a, **_k: FakeDrawing()):
        assert [max(view(tmp_path, content, "plan.jww", level).size) for level in (1, 2, 3)] == [1800, 3203, 5700]


def test_old_cache_is_not_returned_and_the_new_one_is_reused(tmp_path):
    content = pdf(A4)
    drawing = drawing_for(tmp_path, content)
    digest = hashlib.sha256(content).hexdigest()[:12]
    old = Path(f"{drawing.path}.p1.{digest}.view-v2.png")
    old.write_bytes(png(Image.new("RGB", (1241, 1754), "black")))
    first = DrawingService.page_png(drawing, 1, content, 1)
    assert Image.open(io.BytesIO(first)).height == 1800
    with patch.object(DrawingService, "_render_view", side_effect=AssertionError("作り直した")):
        assert DrawingService.page_png(drawing, 1, content, 1) == first
    assert not [name for name in os.listdir(tmp_path) if name.endswith(".tmp")]
    DrawingService.delete_files(drawing)
    assert os.listdir(tmp_path) == []


def test_two_requests_for_one_page_render_once_and_never_see_a_partial_file(tmp_path):
    content = pdf(A4)
    drawing = drawing_for(tmp_path, content)
    calls, results, finished = [], [], png(Image.new("RGB", (30, 20), "white"))
    def slow(*_args):
        calls.append(1)
        time.sleep(0.3)
        return finished
    with patch.object(DrawingService, "_render_view", side_effect=slow):
        threads = [threading.Thread(target=lambda: results.append(
            DrawingService.page_png(drawing, 1, content, 1))) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert len(calls) == 1 and results == [finished] * 4


def test_interrupted_cache_write_leaves_no_usable_file(tmp_path, monkeypatch):
    content = pdf(A4)
    drawing = drawing_for(tmp_path, content)
    def broken(*_args):
        raise OSError("disk full")
    monkeypatch.setattr(drawing_service.os, "replace", broken)
    with patch.object(DrawingService, "_render_view", return_value=b"png"), pytest.raises(OSError):
        DrawingService.page_png(drawing, 1, content, 1)
    assert os.listdir(tmp_path) == ["synthetic.pdf"]


def test_render_timeout_is_a_readable_error(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.drawing_preprocess_service.RENDER_TIMEOUT_SECONDS", 0.0001)
    monkeypatch.setattr(DrawingPreprocessService, "pdf_page_box", staticmethod(lambda *_args: A4))
    with pytest.raises(ValueError, match="画像化できません"):
        view(tmp_path, pdf(A4))


@pytest.fixture
async def stored(async_db_session, test_organization, test_user, monkeypatch, tmp_path):
    monkeypatch.setattr("src.services.drawing_service._upload_root", lambda: str(tmp_path))
    project = Project(id=uuid4(), organization_id=test_organization.id, name="合成", created_by=test_user.id)
    async_db_session.add(project)
    await async_db_session.commit()
    drawing = await DrawingService.save_upload(
        async_db_session, project.id, "synthetic.png", png(Image.new("RGB", (40, 30), "white")))
    return drawing, f"/api/projects/{project.id}/drawings/{drawing.id}/pages/1/image"


async def test_browser_revalidates_and_is_not_sent_the_same_image_again(client, auth_cookies, stored):
    drawing, url = stored
    first = await client.get(url, cookies=auth_cookies)
    assert first.status_code == 200 and first.headers["cache-control"] == "private, no-cache"
    etag = first.headers["etag"]
    with patch.object(DrawingService, "page_png", side_effect=AssertionError("作り直した")):
        for value in (etag, f"W/{etag}", f'"other", {etag}'):
            again = await client.get(url, cookies=auth_cookies, headers={"If-None-Match": value})
            assert again.status_code == 304 and again.content == b"" and again.headers["etag"] == etag
            assert again.headers["cache-control"] == "private, no-cache"
        # 段が違えば別の画像。粗い段の印で、細かい段を「同じ」と言わない
        with pytest.raises(AssertionError, match="作り直した"):
            await client.get(f"{url}?level=3", cookies=auth_cookies, headers={"If-None-Match": etag})
    other = await client.get(url, cookies=auth_cookies, headers={"If-None-Match": '"other"'})
    assert other.status_code == 200 and other.content == first.content


async def test_changed_or_missing_original_is_never_hidden_by_the_browser_copy(client, auth_cookies, stored):
    drawing, url = stored
    first = await client.get(url, cookies=auth_cookies)
    etag, digest = first.headers["etag"], drawing.content_sha256
    Path(drawing.path).write_bytes(png(Image.new("RGB", (40, 30), "black")))
    stale = await client.get(f"{url}?source_sha256={digest}", cookies=auth_cookies, headers={"If-None-Match": etag})
    assert stale.status_code == 409
    changed = await client.get(url, cookies=auth_cookies, headers={"If-None-Match": etag})
    assert changed.status_code == 200 and changed.headers["etag"] != etag
    assert Image.open(io.BytesIO(changed.content)).getpixel((0, 0)) == (0, 0, 0)
    Path(drawing.path).unlink()
    missing = await client.get(url, cookies=auth_cookies, headers={"If-None-Match": changed.headers["etag"]})
    assert missing.status_code == 410


async def test_browser_copy_does_not_bypass_login_or_page_range(client, auth_cookies, stored):
    drawing, url = stored
    etag = (await client.get(url, cookies=auth_cookies)).headers["etag"]
    client.cookies.clear()
    assert (await client.get(url, headers={"If-None-Match": etag})).status_code == 401
    forged = DrawingService.view_etag(drawing.content_sha256, 2)
    for level in (0, 4, "x"):
        assert (await client.get(f"{url}?level={level}", cookies=auth_cookies)).status_code == 422
    beyond = await client.get(url.replace("/pages/1/", "/pages/2/"), cookies=auth_cookies,
                              headers={"If-None-Match": forged})
    assert beyond.status_code == 400
