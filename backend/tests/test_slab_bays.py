"""梁で囲まれた区画（床板の候補）を梁の位置から求める処理の試験（2026-11-11）。手計算できる骨組みで固定する。

- 四方を梁で閉じられた区画だけが候補になる（外へつながる区画・片持ちの先は候補にしない）
- 区画の面積の合計は、梁の芯で囲まれた面積と一致する（梁が 1 本無くても合計は変わらない）
- 図から読んだ端の位置の誤差（数 cm〜30cm）で、細い区画ができたり、梁が届かなくなったりしない
"""
import pytest

from src.services.slab_bays import Bay, Segment, find_bays, find_open_regions

X, Y = [0.0, 8.4, 16.8], [0.0, 6.0, 12.0]


def frame():
    """2×2 スパン（8.4m × 6.0m）。外周と中の大梁"""
    return [Segment("X", y, 0.0, 16.8) for y in Y] + [Segment("Y", x, 0.0, 12.0) for x in X]


def boxes(bays):
    return sorted((round(b.x0, 2), round(b.y0, 2), round(b.x1, 2), round(b.y1, 2)) for b in bays)


class TestFindBays:
    def test_each_span_of_a_closed_frame_is_a_bay(self):
        bays = find_bays(frame())
        assert boxes(bays) == [(0.0, 0.0, 8.4, 6.0), (0.0, 6.0, 8.4, 12.0), (8.4, 0.0, 16.8, 6.0), (8.4, 6.0, 16.8, 12.0)]
        assert sum(b.area for b in bays) == pytest.approx(16.8 * 12.0)
        assert len({b.region for b in bays}) == 4

    def test_small_beam_splits_a_bay_and_reading_error_at_its_ends_does_not_matter(self):
        """小梁の端の位置は図から読むので数 cm ずれる。大梁の芯に届いているものとして扱う"""
        bays = find_bays(frame() + [Segment("Y", 4.2, 0.03, 5.96), Segment("X", 9.1, 8.52, 16.71)])
        assert boxes(bays) == [(0.0, 0.0, 4.2, 6.0), (0.0, 6.0, 8.4, 12.0), (4.2, 0.0, 8.4, 6.0),
                               (8.4, 0.0, 16.8, 6.0), (8.4, 6.0, 16.8, 9.1), (8.4, 9.1, 16.8, 12.0)]
        assert sum(b.area for b in bays) == pytest.approx(16.8 * 12.0)

    def test_cantilever_beams_do_not_make_a_bay(self):
        bays = find_bays(frame() + [Segment("X", 12.0, 16.8, 18.3), Segment("X", 6.0, 16.8, 18.3)])
        assert sum(b.area for b in bays) == pytest.approx(16.8 * 12.0), "片持ち梁の先（外へ開いた所）は区画にしない"

    def test_missing_inner_beam_merges_two_bays_without_changing_the_total(self):
        """中の梁が 1 本読めていないと、隣とつながって 1 つの区画になる（面積の合計は変わらない）"""
        segments = [s for s in frame() if not (s.direction == "Y" and s.across == 8.4)] + [Segment("Y", 8.4, 0.0, 6.0)]
        bays = find_bays(segments)
        assert boxes(bays) == [(0.0, 0.0, 8.4, 6.0), (0.0, 6.0, 16.8, 12.0), (8.4, 0.0, 16.8, 6.0)]
        assert sum(b.area for b in bays) == pytest.approx(16.8 * 12.0)

    def test_missing_perimeter_beam_opens_the_bays_next_to_it(self):
        """外周の梁が読めていないと、その区画は外へつながり候補から外れる（＝拾い漏れ。呼び出し側が件数で示す）"""
        segments = [s for s in frame() if not (s.direction == "X" and s.across == 0.0)]
        assert boxes(find_bays(segments)) == [(0.0, 6.0, 8.4, 12.0), (8.4, 6.0, 16.8, 12.0)]

    def test_l_shaped_bay_becomes_rectangles_of_one_region(self):
        """L 字の区画: 中の梁が途中までしか無い。長方形に分け、同じ区画の番号を付ける"""
        segments = [Segment("X", 0.0, 0.0, 16.8), Segment("X", 12.0, 0.0, 16.8),
                    Segment("Y", 0.0, 0.0, 12.0), Segment("Y", 16.8, 0.0, 12.0),
                    Segment("X", 6.0, 0.0, 8.4), Segment("Y", 8.4, 0.0, 6.0)]     # 左下だけ仕切る
        bays = find_bays(segments)
        assert boxes(bays) == [(0.0, 0.0, 8.4, 6.0), (0.0, 6.0, 16.8, 12.0), (8.4, 0.0, 16.8, 6.0)]
        by_box = {box: bay.region for box, bay in zip(boxes(bays), sorted(bays, key=lambda b: (b.x0, b.y0, b.x1, b.y1)))}
        assert by_box[(0.0, 6.0, 16.8, 12.0)] == by_box[(8.4, 0.0, 16.8, 6.0)] != by_box[(0.0, 0.0, 8.4, 6.0)]
        assert sum(b.area for b in bays) == pytest.approx(16.8 * 12.0)

    def test_two_beams_side_by_side_do_not_make_a_sliver_bay(self):
        """30cm 以内に並ぶ 2 本は同じ位置として扱う。それより離れた細い所も、50cm 未満なら区画にしない"""
        close = find_bays(frame() + [Segment("Y", 8.6, 0.0, 12.0)])
        assert len(close) == 4 and sum(b.area for b in close) == pytest.approx(16.8 * 12.0, rel=0.02)
        narrow = find_bays(frame() + [Segment("Y", 8.8, 0.0, 12.0)])
        assert all(b.width >= 0.5 for b in narrow) and len(narrow) == 4

    def test_reversed_ends_and_unknown_directions_are_handled(self):
        segments = [Segment(s.direction, s.across, s.end, s.start) for s in frame()] + [Segment("Z", 1.0, 0.0, 5.0)]
        assert len(find_bays(segments)) == 4

    @pytest.mark.parametrize("segments", [
        [], [Segment("X", 0.0, 0.0, 8.4)], [Segment("X", 0.0, 0.0, 8.4), Segment("X", 6.0, 0.0, 8.4)],
        [Segment("X", 0.0, 0.0, 0.1), Segment("Y", 0.0, 0.0, 0.2)],
    ])
    def test_no_closed_frame_gives_no_bays(self, segments):
        assert find_bays(segments) == []

    def test_bay_contains(self):
        bay = Bay(0.0, 0.0, 8.4, 6.0, region=0)
        assert bay.contains(4.2, 3.0) and bay.contains(8.4, 6.0) and not bay.contains(8.5, 3.0)
        assert bay.contains(8.5, 3.0, margin=0.2) and (bay.width, bay.depth, bay.area) == (8.4, 6.0, pytest.approx(50.4))


class TestOpenRegions:
    """黙って捨てない（2026-11-12）: 床板の候補にしない閉じない区画の数と面積"""

    def test_closed_frame_has_no_open_region(self):
        assert find_open_regions(frame()) == {"regions": 0, "area_m2": 0.0, "grid_too_small": False}

    def test_missing_outer_beam_opens_the_bay_and_reports_its_area(self):
        segments = [s for s in frame() if not (s.direction == "Y" and s.across == 16.8)]
        # 右の列の 2 区画（中の Y=6 の梁で仕切られている）が、どちらも外へつながる
        assert find_open_regions(segments) == {"regions": 2, "area_m2": pytest.approx(8.4 * 12.0),
                                               "grid_too_small": False}
        assert len(find_bays(segments)) == 2, "閉じた左の 2 区画は今までどおり"

    def test_too_few_beams_is_said_so(self):
        assert find_open_regions([Segment("X", 0.0, 0.0, 10.0)])["grid_too_small"] is True
