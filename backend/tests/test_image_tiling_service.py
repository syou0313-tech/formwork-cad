"""Large drawing tile geometry and pixel mapping contracts."""

import gc
import io
import weakref
from unittest.mock import Mock

import pytest
from PIL import Image, PngImagePlugin

from src.services.image_tiling_service import ImageTilingService, TileDescriptor


def _png(width: int, height: int) -> bytes:
    image = Image.new("RGB", (width, height))
    for y in range(height):
        for x in range(width):
            image.putpixel((x, y), (x % 256, y % 256, (x + y) % 256))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_exact_700_page_windows_are_stable_row_major():
    tiles = ImageTilingService(tile_size=400, overlap=100, max_tiles=12).plan(
        (700, 700)
    )

    assert [(tile.tile_id, tile.row, tile.col) for tile in tiles] == [
        (0, 0, 0),
        (1, 0, 1),
        (2, 1, 0),
        (3, 1, 1),
    ]
    assert [tile.window_px for tile in tiles] == [
        (0, 0, 400, 400),
        (300, 0, 700, 400),
        (0, 300, 400, 700),
        (300, 300, 700, 700),
    ]
    assert all(tile.page_size == (700, 700) for tile in tiles)


def test_default_8192_page_is_exactly_three_by_two_without_sliver_row():
    tiles = ImageTilingService().plan((8192, 5780))

    assert len(tiles) == 6
    assert {(tile.row, tile.col) for tile in tiles} == {
        (0, 0), (0, 1), (0, 2),
        (1, 0), (1, 1), (1, 2),
    }
    assert [tile.window_px for tile in tiles] == [
        (0, 0, 3072, 3072),
        (2752, 0, 5824, 3072),
        (5504, 0, 8192, 3072),
        (0, 2752, 3072, 5780),
        (2752, 2752, 5824, 5780),
        (5504, 2752, 8192, 5780),
    ]
    assert all(
        tile.window_px[0] < tile.window_px[2]
        and tile.window_px[1] < tile.window_px[3]
        for tile in tiles
    )


def test_ownership_cores_partition_every_page_point_exactly_once():
    tiles = ImageTilingService(tile_size=400, overlap=100, max_tiles=12).plan(
        (700, 700)
    )

    assert [tile.core_px for tile in tiles] == [
        (0, 0, 350, 350),
        (350, 0, 700, 350),
        (0, 350, 350, 700),
        (350, 350, 700, 700),
    ]
    for y in range(700):
        for x in range(700):
            owners = [
                tile
                for tile in tiles
                if tile.core_px[0] <= x < tile.core_px[2]
                and tile.core_px[1] <= y < tile.core_px[3]
            ]
            assert len(owners) == 1


def test_small_page_is_one_full_page_tile():
    tile = ImageTilingService(tile_size=400, overlap=100).plan((399, 250))[0]

    assert tile == TileDescriptor(
        tile_id=0,
        row=0,
        col=0,
        page_size=(399, 250),
        window_px=(0, 0, 399, 250),
        core_px=(0, 0, 399, 250),
    )


def test_edge_tiles_are_clipped_and_crops_preserve_exact_source_pixels():
    tiler = ImageTilingService(tile_size=4, overlap=1, max_tiles=12)
    raw = _png(8, 5)
    tiles = tiler.plan((8, 5))

    assert [tile.window_px for tile in tiles] == [
        (0, 0, 4, 4),
        (3, 0, 7, 4),
        (6, 0, 8, 4),
        (0, 3, 4, 5),
        (3, 3, 7, 5),
        (6, 3, 8, 5),
    ]
    crops = tiler.crop_png(raw, tiles)
    source = Image.open(io.BytesIO(raw))
    for cropped in crops:
        tile = cropped.tile
        image = Image.open(io.BytesIO(cropped.image_data))
        x0, y0, x1, y1 = tile.window_px
        assert image.size == (x1 - x0, y1 - y0)
        assert image.getpixel((0, 0)) == source.getpixel((x0, y0))
        assert image.getpixel((image.width - 1, image.height - 1)) == source.getpixel(
            (x1 - 1, y1 - 1)
        )


def test_png_size_reads_only_header_without_using_loaded_image_path(monkeypatch):
    raw = _png(8, 5)

    def fail_if_opened(_page_png):
        raise AssertionError("png_size must not fully decode the image")

    monkeypatch.setattr(
        ImageTilingService, "_open_png", staticmethod(fail_if_opened)
    )
    monkeypatch.setattr(
        PngImagePlugin.PngImageFile,
        "load",
        lambda _image: pytest.fail("png_size must not decode PNG pixel data"),
    )

    assert ImageTilingService.png_size(raw) == (8, 5)


def test_open_png_returns_loaded_owned_image_without_copy(monkeypatch):
    def fail_if_copied(_image):
        raise AssertionError("decoded page must not be doubled with Image.copy")

    monkeypatch.setattr(Image.Image, "copy", fail_if_copied)

    image = ImageTilingService._open_png(_png(8, 5))
    try:
        assert image.size == (8, 5)
        assert image.getpixel((7, 4)) == (7, 4, 11)
    finally:
        image.close()


def test_iter_crop_png_encodes_only_when_each_crop_is_requested(monkeypatch):
    tiler = ImageTilingService(tile_size=4, overlap=1, max_tiles=12)
    raw = _png(8, 5)
    tiles = tiler.plan((8, 5))
    encoded_sizes = []
    original_encode = tiler._encode_crop_png

    def encode_spy(image):
        encoded_sizes.append(image.size)
        return original_encode(image)

    monkeypatch.setattr(tiler, "_encode_crop_png", encode_spy)

    with tiler.iter_crop_png(raw, tiles) as crops:
        assert encoded_sizes == []
        first = next(crops)
        assert first.tile.tile_id == 0
        assert encoded_sizes == [(4, 4)]
        second = next(crops)
        assert second.tile.tile_id == 1
        assert encoded_sizes == [(4, 4), (4, 4)]


def test_iter_crop_png_does_not_retain_consumed_payload(monkeypatch):
    class Payload:
        pass

    tiler = ImageTilingService(tile_size=4, overlap=1, max_tiles=12)
    payload_refs = []

    def encode_payload(_image):
        payload = Payload()
        payload_refs.append(weakref.ref(payload))
        return payload

    monkeypatch.setattr(tiler, "_encode_crop_png", encode_payload)

    with tiler.iter_crop_png(_png(8, 5), tiler.plan((8, 5))) as crops:
        first = next(crops)
        assert payload_refs[0]() is first.image_data
        del first
        gc.collect()
        assert payload_refs[0]() is None


def test_iter_crop_png_closes_page_when_consumer_exits_early(monkeypatch):
    tiler = ImageTilingService(tile_size=4, overlap=1, max_tiles=12)
    raw = _png(8, 5)
    page = Image.open(io.BytesIO(raw))
    page.load()
    close_spy = Mock(wraps=page.close)
    monkeypatch.setattr(page, "close", close_spy)
    monkeypatch.setattr(tiler, "_open_png", lambda _page_png: page)

    with tiler.iter_crop_png(raw, tiler.plan((8, 5))) as crops:
        assert next(crops).tile.tile_id == 0
        assert close_spy.call_count == 0

    close_spy.assert_called_once_with()


def test_iter_crop_png_closes_crop_and_page_when_encoding_fails(monkeypatch):
    tiler = ImageTilingService(tile_size=4, overlap=1, max_tiles=12)
    raw = _png(8, 5)
    page = Image.open(io.BytesIO(raw))
    page.load()
    page_close_spy = Mock(wraps=page.close)
    crop = Mock()
    monkeypatch.setattr(page, "close", page_close_spy)
    monkeypatch.setattr(page, "crop", lambda _window: crop)
    monkeypatch.setattr(tiler, "_open_png", lambda _page_png: page)
    monkeypatch.setattr(
        tiler,
        "_encode_crop_png",
        lambda _crop: (_ for _ in ()).throw(RuntimeError("encode failed")),
    )

    with pytest.raises(RuntimeError, match="encode failed"):
        with tiler.iter_crop_png(raw, tiler.plan((8, 5))) as crops:
            next(crops)

    crop.close.assert_called_once_with()
    page_close_spy.assert_called_once_with()


@pytest.mark.parametrize(
    ("tile_size", "overlap"),
    [(0, 0), (400, -1), (400, 400), (400, 401)],
)
def test_invalid_tile_geometry_is_rejected(tile_size, overlap):
    with pytest.raises(ValueError):
        ImageTilingService(tile_size=tile_size, overlap=overlap)


def test_nonpositive_page_and_exceeded_budget_are_rejected():
    tiler = ImageTilingService(tile_size=400, overlap=100, max_tiles=3)

    with pytest.raises(ValueError, match="page"):
        tiler.plan((0, 700))
    with pytest.raises(ValueError, match="3"):
        tiler.plan((700, 700))


def test_bbox_mapping_uses_actual_window_dimensions_including_edge_tile():
    tile = TileDescriptor(
        tile_id=7,
        row=1,
        col=2,
        page_size=(1000, 800),
        window_px=(300, 200, 700, 500),
        core_px=(300, 200, 700, 500),
    )
    assert ImageTilingService.map_bbox_to_page(
        [0.25, 0.2, 0.75, 0.8], tile
    ) == pytest.approx((0.4, 0.325, 0.6, 0.55))

    edge = TileDescriptor(
        tile_id=8,
        row=0,
        col=2,
        page_size=(800, 500),
        window_px=(600, 0, 800, 400),
        core_px=(650, 0, 800, 400),
    )
    assert ImageTilingService.map_bbox_to_page(
        [0.5, 0.0, 1.0, 1.0], edge
    ) == pytest.approx((0.875, 0.0, 1.0, 0.8))


@pytest.mark.parametrize(
    "bbox",
    [
        None,
        [0, 0, 1],
        [-0.1, 0, 1, 1],
        [0, 0, 1.1, 1],
        [0.5, 0, 0.5, 1],
        [0, 0.7, 1, 0.2],
        [0, float("nan"), 1, 1],
        [0, True, 1, 1],
        [0, 0, 10**400, 1],
    ],
)
def test_invalid_local_bbox_fails_explicitly(bbox):
    tile = ImageTilingService(tile_size=400, overlap=100).plan((700, 700))[0]
    with pytest.raises(ValueError, match="bbox"):
        ImageTilingService.map_bbox_to_page(bbox, tile)


def test_overview_long_side_never_exceeds_4096():
    overview = ImageTilingService.overview_png(_png(5000, 100), max_side=4096)
    image = Image.open(io.BytesIO(overview))

    assert image.width == 4096
    assert image.height < 100
