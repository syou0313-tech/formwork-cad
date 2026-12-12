"""JWWの表示範囲と座標変換の確認。実図面を使わない。"""

from io import BytesIO
from unittest.mock import patch

import pytest
from PIL import Image

from src.services.jww_preprocess_service import JWW_MAGIC, JwwPreprocessService
from src.services.jww_regions import remap_field_readings, to_full_bbox
from tests.test_jww_preprocess import FakeDrawing


def region(x1, y1, x2, y2):
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y2}


def line(x1, y1, x2, y2):
    return {"type": "LINE", **region(x1, y1, x2, y2)}


def box(x, y, w, h):
    return [
        line(x, y, x + w, y), line(x + w, y, x + w, y + h),
        line(x + w, y + h, x, y + h), line(x, y + h, x, y),
    ]


def render(entities, limits, selection=None):
    x1, y1, x2, y2 = limits
    drawing = FakeDrawing(entities=entities)
    drawing.bbox = lambda **_: {
        "min_x": x1, "min_y": y1, "max_x": x2, "max_y": y2,
        "width": x2 - x1, "height": y2 - y1,
    }
    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        png, meta = JwwPreprocessService.render_png(
            JWW_MAGIC + b"demo", long_side=512, jww_regions=selection,
        )
    assert drawing.to_dxf_calls == 1
    return Image.open(BytesIO(png)), meta


def pixel(image, meta, x, y):
    bbox = meta["bbox"]
    scale, margin = meta["scale_pixels_per_unit"], meta["margin_pixels"]
    return image.getpixel((
        round(margin + (x - bbox["min_x"]) * scale),
        round(margin + (bbox["max_y"] - y) * scale),
    ))


WHITE = (255, 255, 255)
INK = (24, 24, 24)


def test_no_suggestion_for_two_sheets_and_whole_drawing_keeps_the_same_coordinates():
    sheets = box(0, 0, 100, 100) + box(2000, 0, 100, 100)
    image, meta = render(sheets, (0, 0, 2100, 100), [])
    assert meta["jww_regions"] == []
    assert meta["suggested_region"] is None
    assert meta["bbox"] == meta["original_bbox"]
    assert pixel(image, meta, 0, 50) == pixel(image, meta, 2100, 50) == INK


@pytest.mark.parametrize("outlier,limits", [
    ({"type": "TEXT", "content": "A", "x": 1e6, "y": 1e6}, (-20, -15, 1e6, 1e6)),
    (line(-5e7, 0, 5e7, 0), (-5e7, -15, 5e7, 15)),
    (line(0, -5e7, 0, 5e7), (-20, -5e7, 20, 5e7)),
])
def test_far_geometry_is_only_a_suggestion_and_zoom_redraws_the_vectors(outlier, limits):
    drawing = box(-20, -15, 40, 30) + [outlier]
    whole, full_meta = render(drawing, limits)
    assert max(whole.size) == 512
    assert full_meta["original_bbox"] == full_meta["bbox"]
    assert full_meta["jww_region_warning"]
    suggestion = full_meta["suggested_region"]
    assert -100 < suggestion["x1"] <= -20 and 20 <= suggestion["x2"] < 100
    assert -100 < suggestion["y1"] <= -15 and 15 <= suggestion["y2"] < 100

    zoom, meta = render(drawing, limits, [suggestion])
    assert meta["scale_pixels_per_unit"] > full_meta["scale_pixels_per_unit"] * 100
    assert meta["original_bbox"] == full_meta["bbox"]
    assert meta["jww_regions"] == [suggestion]
    assert meta["jww_region_warning"] is None
    assert pixel(zoom, meta, -20, 6) == INK
    assert pixel(zoom, meta, 20, -6) == INK
    assert pixel(zoom, meta, 2, -15) == INK
    assert pixel(zoom, meta, 3, 7) == WHITE


def test_disjoint_regions_keep_original_positions_and_clip_crossing_lines_and_fills():
    drawing = [
        line(-5e7, 4, 5e7, 4),
        line(0, 0, 0, 8),
        {"type": "SOLID", **region(-5e7, 1, 5e7, 1), "x3": 5e7, "y3": 3, "x4": -5e7, "y4": 3},
        {"type": "CIRCLE", "center_x": 5e7, "center_y": 2, "radius": 100},
        {"type": "POINT", "x": -8, "y": 7},
    ]
    selection = [region(-5, 8, -10, 0), region(5, 1, 10, 7)]
    image, meta = render(drawing, (-5e7, -100, 5e7 + 100, 110), selection)
    assert meta["jww_regions"] == [region(-10, 0, -5, 8), region(5, 1, 10, 7)]
    assert meta["bbox"] == {
        "min_x": -10, "min_y": 0, "max_x": 10, "max_y": 8, "width": 20, "height": 8,
    }
    assert pixel(image, meta, -8, 7) == INK
    for x in (-7, 8):
        assert pixel(image, meta, x, 4) == INK
        assert pixel(image, meta, x, 2) == (170, 170, 170)
    for y in (1, 2, 4, 5):
        assert pixel(image, meta, 0, y) == WHITE
    assert pixel(image, meta, 10.5, 4) == WHITE


def test_overlapping_regions_form_a_union_and_are_clamped_to_the_source():
    image, meta = render(
        [line(0, 5, 10, 5)], (0, 0, 10, 10),
        [region(-3, 0, 6, 8), region(4, 2, 11, 10)],
    )
    assert meta["jww_regions"] == [region(0, 0, 6, 8), region(4, 2, 10, 10)]
    for x in (2, 5, 8):
        assert pixel(image, meta, x, 5) == INK


def test_far_circle_edge_and_infinitely_long_diagonal_are_clipped_before_drawing():
    drawing = [
        line(-5e7, -5e7, 5e7, 5e7),
        {"type": "CIRCLE", "center_x": 1e8, "center_y": 0, "radius": 1e8 - 3},
    ]
    image, meta = render(drawing, (-5e7, -1e8, 2e8, 1e8), [region(-5, -5, 5, 5)])
    assert pixel(image, meta, -3, -3) == INK
    assert pixel(image, meta, 3, 0) == INK
    assert pixel(image, meta, 0, 3) == WHITE


def test_selection_bbox_uses_the_full_view_scale_and_y_direction():
    # 原図は1800×900、余白18、縮尺8.64。選択画像は512四方、余白16、縮尺12。
    # 図面上の左上(30, 20)から右下(50, 0)を、選択画像内の枠にして渡す。
    drawing = box(30, 0, 20, 20)
    _, meta = render(drawing, (-100, -50, 100, 50), [region(20, -10, 60, 30)])
    box_in_image = [136 / 512, 136 / 512, 376 / 512, 376 / 512]
    assert to_full_bbox(box_in_image, meta) == pytest.approx([
        (18 + 130 * 8.64) / 1800, (18 + 30 * 8.64) / 900,
        (18 + 150 * 8.64) / 1800, (18 + 50 * 8.64) / 900,
    ])
    assert to_full_bbox(box_in_image, {}) == box_in_image
    assert to_full_bbox(box_in_image, {"jww_regions": meta["jww_regions"]}) is None


def test_selection_keeps_local_evidence_and_maps_dimension_text_and_missing_locations():
    from src.services.reading_contract import reading_observation

    _, meta = render(box(30, 0, 20, 20), (-100, -50, 100, 50), [region(20, -10, 60, 30)])
    local = [136 / 512, 136 / 512, 376 / 512, 376 / 512]
    reading = {"field": "width", "axis": "X", "unit": "mm", "numeric_value": 600, "source_text": "600",
               "source_scope": "current_view", "bbox_2d": local, "bbox_coordinate_space": "page",
               "tile_sources": [{"local_bbox_2d": [0.1, 0.2, 0.3, 0.4]}]}
    original = {"field_readings": [reading, {**reading, "source_scope": "referenced_view"},
                                   {**reading, "bbox_2d": [0, 0, 0.01, 0.01]}]}
    mapped = remap_field_readings(original, meta)
    assert reading["bbox_2d"] == local
    assert mapped["field_readings"][0]["tile_sources"] == reading["tile_sources"]
    result = reading_observation(
        {"type": "COL", "width": 0.6, "input_evidence": mapped}, drawing_id=None, page=1,
        content_sha256="b" * 64, source_format="jww", extraction_mode="tiled")
    first, other, outside = result["fields"]["width"]["candidates"]
    assert first["source"]["bbox_2d"] == pytest.approx(to_full_bbox(local, meta))
    assert other["bbox_2d"] is None and outside["bbox_2d"] is None
    assert "field_readings.width.bbox" in result["field_evidence_issues"]


def test_invalid_labels_and_labels_in_the_gap_or_margin_have_no_source_bbox():
    _, meta = render(
        [line(-10, 0, 10, 0)], (-10, -5, 10, 5),
        [region(-10, -5, -5, 5), region(5, -5, 10, 5)],
    )
    assert to_full_bbox([0.46, 0.4, 0.54, 0.6], meta) is None
    assert to_full_bbox([0, 0, 0.01, 0.01], meta) is None
    assert to_full_bbox([0.15, 0.4, 0.2, 0.6], meta) is not None
    assert to_full_bbox([0, 0, float("nan"), 1], meta) is None
    assert to_full_bbox([0.25, 0.5, 0.25, 1], meta) is None
    assert to_full_bbox(None, meta) is None


@pytest.mark.parametrize("selection", [
    [region(1, 1, 1, 2)], [region(0, 2, 1, 2)], [region(-1, -1, 0, 0)],
    [region(0, 0, float("nan"), 1)], [region(False, 0, 1, 1)],
    [region(0, 0, 1, float("inf"))], [{"x1": 0}], [None],
    [region(0, 0, 4, 3)] * 17, "invalid",
])
def test_bad_region_never_falls_back_to_the_whole_drawing(selection):
    with pytest.raises(ValueError, match="範囲"):
        render(box(0, 0, 10, 5), (0, 0, 10, 5), selection)


def test_no_geometry_in_union_even_if_gap_has_geometry():
    with pytest.raises(ValueError, match="選択範囲に表示できる図形"):
        render([line(4, 1, 6, 4)], (0, 0, 10, 5), [region(0, 0, 2, 5), region(8, 0, 10, 5)])


def test_one_empty_region_is_identified_even_when_the_first_one_is_occupied():
    with pytest.raises(ValueError, match="2番目の選択範囲に表示できる図形"):
        render([line(0, 1, 6, 4)], (0, 0, 10, 5), [region(0, 0, 2, 5), region(8, 0, 10, 5)])


@pytest.mark.parametrize("method", [JwwPreprocessService.validate, JwwPreprocessService.render_png])
def test_empty_version_420_drawing_advises_resaving_instead_of_silent_repair(method):
    drawing = FakeDrawing()
    drawing._entities = []
    data = JWW_MAGIC + (420).to_bytes(4, "little") + b"demo"
    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing) as loader:
        with pytest.raises(ValueError, match=r"4\.20.*表示できる図形要素.*別名.*PDF"):
            method(data)
    loader.assert_called_once()
