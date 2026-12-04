"""断面の両寸法と四辺の線片で、交点の周りの外周を絞る。"""

import math

import pytest

from src.services.harness_v2.support_tags import find_section_rectangles


def _line(n, x1, y1, x2, y2, dashed=False):
    return n, (x1, y1, x2, y2, 0.1, dashed, "black")


def _open_edges(x=0, y=0, w=420, h=760, start=0):
    return [
        _line(start, x, y, x + w, y),
        _line(start + 1, x + w, y + h, x, y + h),
        _line(start + 2, x, y + 22, x, y + h / 3),
        _line(start + 3, x + w, y + h * 0.7, x + w, y + h - 40),
    ]


def _search(lines, hidden=None, center=(270, 270), section=(780, 400), **kwargs):
    job = {"線": lines, "破線の根拠": hidden or {}}
    return find_section_rectangles(job, {"位置_mm": center}, section, **kwargs)


def test_cut_edges_keep_four_witnesses_and_both_inclusive_dimension_limits():
    lines = _open_edges() + [_line(9, -40, 260, 590, 260)]
    [shape], _ = _search(lines)
    assert shape["芯_mm"] == pytest.approx((210, 380))
    assert set(map(tuple, shape["外周_mm"])) == {(0, 0), (420, 0), (420, 760), (0, 760)}
    assert sorted(shape["四辺の原線"]) == [[0], [1], [2], [3]]
    assert shape["寸法の差_mm"] == pytest.approx((20, -20))


@pytest.mark.parametrize("w,h", [(420.1, 760), (420, 759.9)])
def test_each_side_must_match(w, h):
    shapes, diagnosis = _search(_open_edges(w=w, h=h))
    assert not shapes
    assert diagnosis["理由"]


def test_dashes_reference_only_original_pieces_overlapping_the_actual_edge():
    lines = _open_edges()
    lines[0] = _line(0, 0, 0, 420, 0, True)
    hidden = {0: {"種類": "破線", "原線": [0, 10, 13], "出どころ": "等間隔の線片",
                  "線片ごとの端_mm": [[(0, 0), (90, 0)], [(160, 0), (270, 0)], [(360, 0), (420, 0)]]}}
    [shape], _ = _search(lines, hidden)
    assert sorted(shape["四辺の原線"]) == [[0, 10, 13], [1], [2], [3]]


def test_run_spanning_a_gap_cannot_supply_a_fragment_inside_the_gap():
    lines = _open_edges()
    lines[2] = _line(2, 0, -100, 0, 860, True)
    hidden = {2: {"種類": "破線", "原線": [2, 12], "出どころ": "等間隔の線片",
                  "線片ごとの端_mm": [[(0, -100), (0, -30)], [(0, 790), (0, 860)]]}}
    assert _search(lines, hidden)[0] == []


def test_unclassified_chain_or_center_line_cannot_supply_fourth_side():
    lines = _open_edges()
    lines[-1] = _line(3, 420, 200, 420, 450, True)
    assert _search(lines)[0] == []
    hidden = {3: {"種類": "破線", "出どころ": "原図の線種", "原線": [3]}}
    assert len(_search(lines, hidden)[0]) == 1


def test_two_different_rectangles_around_one_crossing_remain_ambiguous():
    lines = _open_edges() + _open_edges(x=520, y=80, start=10)
    matches, diagnostic = _search(lines)
    assert sorted(tuple(r["芯_mm"]) for r in matches) == [(210, 380), (730, 460)]
    assert "複数" in diagnostic["理由"]


def test_four_tiny_middle_strokes_do_not_form_two_supported_opposite_sides():
    lines = [_line(0, 160, 0, 200, 0), _line(1, 160, 760, 200, 760), *_open_edges()[2:]]
    assert not _search(lines)[0]


def test_unrelated_through_lines_do_not_form_four_footprint_edges():
    lines = [_line(0, -2000, 0, 3000, 0), _line(1, -2000, 760, 3000, 760),
             _line(2, 0, -2000, 0, 3000), _line(3, 420, -2000, 420, 3000)]
    assert not _search(lines)[0]


def test_rotated_duplicate_and_split_strokes_form_one_rectangle():
    angle = math.radians(22)

    def rotate(x, y):
        return x * math.cos(angle) - y * math.sin(angle), y * math.cos(angle) + x * math.sin(angle)

    lines = [_line(0, 0, 0, 180, 0), _line(4, 230, 0, 420, 0),
             _line(5, 420, 0, 230, 0), *_open_edges()[1:]]
    rotated = [_line(n, *rotate(*s[:2]), *rotate(*s[2:4])) for n, s in lines]
    [shape], _ = _search(rotated, center=rotate(250, 350))
    assert shape["芯_mm"] == pytest.approx(rotate(210, 380))
    assert sorted(shape["四辺の原線"]) == [[0, 4, 5], [1], [2], [3]]


def test_distant_rectangle_does_not_move_support_to_grid_point():
    shapes, diagnosis = _search(_open_edges(x=6000))
    assert shapes == []
    assert diagnosis["理由"]


@pytest.mark.parametrize("width", [420.00003, 420.0001])
def test_coordinate_grouping_does_not_expand_the_twenty_mm_limit(width):
    assert not _search(_open_edges(w=width))[0]


def test_nearly_parallel_long_stroke_is_not_proof_if_its_ends_leave_the_side():
    # 角度の差は 0.5 度以内でも、長い辺では中点を合わせただけでは足りない。
    lines = [_line(0, 0, 0, 9000, 0), _line(1, 0, 730, 9000, 790),
             _line(2, 0, 100, 0, 250), _line(3, 9000, 400, 9000, 580)]
    assert not _search(lines, center=(4500, 380), section=(9000, 760))[0]


@pytest.mark.parametrize("degrees", [0.25, 1.5])
def test_rotated_outline_retains_measured_angle_and_witness_corners(degrees):
    a = math.radians(degrees)

    def rot(x, y):
        return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)

    lines = [_line(n, *rot(*s[:2]), *rot(*s[2:4])) for n, s in _open_edges()]
    [shape], _ = _search(lines, center=rot(250, 350))
    for pt in (rot(0, 0), rot(420, 0), rot(420, 760), rot(0, 760)):
        assert min(math.dist(pt, observed) for observed in shape["外周_mm"]) < 1e-6


def test_near_identical_double_outlines_merge_into_one_and_keep_the_other_outline():
    lines = _open_edges() + _open_edges(h=768, start=10)
    matches, diagnostic = _search(lines)
    assert len(matches) == 1
    assert len(matches[0]["統合した四角"]) == 1
    assert diagnostic["ほぼ同じ四角の統合"] and "一つ" in diagnostic["理由"]


def test_two_distant_rectangles_are_not_merged():
    lines = _open_edges() + _open_edges(x=520, y=80, start=10)
    matches, diagnostic = _search(lines)
    assert len(matches) == 2 and "ほぼ同じ四角の統合" not in diagnostic
