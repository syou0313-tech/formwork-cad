"""伏図の塗りの四角を画像から計る（板 T-D2 の (1)）。顧客の図面を使わない合成の画像で確かめる"""

from PIL import Image, ImageDraw

from src.services.pedestal_fills import measure_fill

MM_PER_PX = 50.0     # 1 画素 50mm（200dpi・1/100 前後の図）


def _page(size=(400, 400)):
    image = Image.new("L", size, 255)
    draw = ImageDraw.Draw(image)
    # 通り芯（交点 200,200）
    draw.line([(0, 200), (399, 200)], fill=0)
    draw.line([(200, 0), (200, 399)], fill=0)
    return image, draw


def _box(draw, x0, y0, x1, y1):
    draw.rectangle([x0, y0, x1, y1], fill=152, outline=0, width=2)


def test_measures_filled_square_on_grid_intersection():
    image, draw = _page()
    _box(draw, 192, 192, 208, 208)      # 縁の芯で約 16 画素＝約 0.8m
    draw.line([(0, 200), (399, 200)], fill=0)
    draw.line([(200, 0), (200, 399)], fill=0)
    found = measure_fill(image, (200, 200), MM_PER_PX)
    assert found is not None
    assert 0.75 <= found["width_m"] <= 0.85
    assert 0.75 <= found["depth_m"] <= 0.85
    assert found["fill_ratio"] >= 0.6
    assert abs(found["center_px"][0] - 200) <= 1 and abs(found["center_px"][1] - 200) <= 1


def test_off_centre_box_reports_its_own_centre():
    image, draw = _page()
    _box(draw, 190, 185, 220, 205)      # 通り芯から右・上へ片寄った四角
    found = measure_fill(image, (200, 200), MM_PER_PX)
    assert found is not None
    assert found["width_m"] > found["depth_m"]
    assert found["center_px"][0] > 200 and found["center_px"][1] < 200


def test_no_fill_at_bare_intersection():
    image, _ = _page()
    assert measure_fill(image, (200, 200), MM_PER_PX) is None


def test_outline_without_fill_is_not_a_pedestal():
    image, draw = _page()
    draw.rectangle([192, 192, 208, 208], fill=255, outline=0, width=2)
    assert measure_fill(image, (200, 200), MM_PER_PX) is None


def test_too_small_square_is_not_a_pedestal():
    image, draw = _page()
    _box(draw, 197, 197, 203, 203)      # 約 0.3m 未満（鉄骨の柱の絵の大きさ）
    assert measure_fill(image, (200, 200), MM_PER_PX) is None


def test_large_fill_without_edge_is_not_a_pedestal():
    image, draw = _page()
    draw.rectangle([100, 100, 300, 300], fill=152)      # 床・壁の塗り（縁が 2.0m の内に無い）
    draw.line([(0, 200), (399, 200)], fill=0)
    draw.line([(200, 0), (200, 399)], fill=0)
    assert measure_fill(image, (200, 200), MM_PER_PX) is None


def test_rgb_image_and_page_edge_are_safe():
    image, draw = _page((210, 210))
    _box(draw, 192, 192, 208, 208)
    assert measure_fill(image.convert("RGB"), (200, 200), MM_PER_PX) is not None
    assert measure_fill(image, (500, 500), MM_PER_PX) is None
    assert measure_fill(image, (200, 200), 0) is None
