"""壁の区間と部材の箱（段A の A-1・2026-11-19）。

独立期待値は手計算（部材の中心と寸法・階の高さから箱の面を足し引きする・柱の面の間と床の天端から梁の下端までを引き算する）。
DB を使わない純な関数の試験。
"""
import pytest

from src.services.wall_answer_build import Box, WallAnswer, WallSection
from src.services.wall_sections import (band_line, build_section, column_shifts, grid_position, grid_section,
                                        member_boxes, section_keys, story_boxes, wall_section)


def _m(id_, type_, floor, w, d, h, x, y, z, **extra):
    return {"id": id_, "type": type_, "floor_id": floor, "width": w, "depth": d, "height": h,
            "pos_x": x, "pos_y": y, "pos_z": z, "is_deleted": False, "properties": None, **extra}


def test_member_boxes_adds_floor_elevation_and_extends_columns_by_decided_bottom():
    members = [
        _m("c1", "COL", "f2", 0.6, 0.6, 3.0, 0.0, 0.0, 1.5),              # 2 階（4.0）: 4.0〜7.0
        _m("c2", "COL", "f1", 0.6, 0.6, 3.0, 6.0, 0.0, 1.5),              # 1 階（0.0）・決めで 0.5 下げる: −0.5〜3.0
        _m("u1", "FGB", "f1", 6.0, 0.4, 0.3, 3.0, 0.0, -0.15, properties={"watch_fill": {"part": "upstand"}}),
        _m("d1", "GIR", "f1", 6.0, 0.4, 0.7, 3.0, 0.0, 3.0, is_deleted=True),
        _m("z1", "SLB", "f1", 0.0, 6.0, 0.15, 3.0, 0.0, 0.0),             # 幅 0
        _m("n1", "BEM", "f1", 6.0, 0.3, 0.5, None, 0.0, 0.0),             # 位置が無い
        _m("e1", "GIR", "f9", 6.0, 0.4, 0.7, 3.0, 0.0, 3.0),              # 階の高さが分からない
    ]
    boxes, skipped = member_boxes(members, {"f1": 0.0, "f2": 4.0}, {"c2": 0.5, "u1": 9.0})
    assert boxes == [
        ("COL", Box(-0.3, 0.3, -0.3, 0.3, 4.0, 7.0)),
        ("COL", Box(5.7, 6.3, -0.3, 0.3, -0.5, 3.0)),
        ("UPS", Box(0.0, 6.0, -0.2, 0.2, -0.3, 0.0)),                     # 柱でない部材は決めで延ばさない
    ]
    assert skipped == {"SLB": 1, "BEM": 1, "GIR": 1}


def test_column_shifts_use_latest_reason_and_skip_unreadable():
    reasons = [
        {"member_id": "a", "created_at": "2026-11-01", "input_values": {"original_bottom": 0.0, "bottom": -1.0}},
        {"member_id": "a", "created_at": "2026-11-02", "input_values": {"original_bottom": 0.0, "bottom": -0.4}},
        {"member_id": "b", "created_at": "2026-11-02", "input_values": {"original_bottom": 1.0, "bottom": 1.0}},
        {"member_id": "c", "created_at": "2026-11-02", "input_values": {"bottom": -0.4}},
        {"member_id": "d", "created_at": "2026-11-02", "input_values": {"original_bottom": "x", "bottom": 0}},
        {"member_id": None, "created_at": "2026-11-02", "input_values": {"original_bottom": 1, "bottom": 0}},
    ]
    assert column_shifts(reasons) == pytest.approx({"a": 0.4})


# 階の高さ 0・4・8・12。8 の階の壁を探す（中ほどは 10.0・下の境は 4.0・上の境は 12.0）
FLOORS = [0.0, 4.0, 8.0, 12.0]


def test_story_boxes_split_by_middle_and_keep_story():
    boxes = [
        ("COL", Box(-0.3, 0.3, -0.3, 0.3, 8.0, 11.3)),     # 中ほどをまたぐ → 端の柱
        ("COL", Box(-0.3, 0.3, -0.3, 0.3, 4.0, 7.3)),      # 下の階の柱 → 数えない
        ("GIR", Box(0.3, 5.7, -0.2, 0.2, 7.3, 8.0)),       # 天端 8.0 → 下
        ("GIR", Box(0.3, 5.7, -0.2, 0.2, 11.3, 12.0)),     # 下端 11.3 → 上
        ("SLB", Box(-1.0, 7.0, -3.0, 3.0, 3.85, 4.0)),     # 天端 4.0（下の境）→ 下だが階の外で外す
        ("SLB", Box(-1.0, 7.0, -3.0, 3.0, 12.0, 12.15)),   # 下端 12.0（上の境）→ 上だが階の外で外す
        ("FGB", Box(0.3, 5.7, -0.2, 0.2, 9.0, 11.0)),      # 中ほどをまたぐ → どちらにも渡さない
        ("WAL", Box(0.3, 5.7, -0.1, 0.1, 8.0, 11.3)),
    ]
    story = story_boxes(boxes, FLOORS, 8.0)
    assert story.middle == pytest.approx(10.0)
    assert story.story_floor == pytest.approx(4.0)
    assert story.columns == [Box(-0.3, 0.3, -0.3, 0.3, 8.0, 11.3)]
    assert story.below == [("GIR", Box(0.3, 5.7, -0.2, 0.2, 7.3, 8.0))]
    assert story.above == [("GIR", Box(0.3, 5.7, -0.2, 0.2, 11.3, 12.0))]
    assert story.dropped == {"below": 1, "above": 1}
    assert story.straddle == 1
    assert len(story.walls) == 1
    assert len(story.all_below) == 2 and len(story.all_above) == 2
    every = story_boxes(boxes, FLOORS, 8.0, within=False)
    assert len(every.below) == 2 and every.dropped == {"below": 0, "above": 0}


def test_story_boxes_stand_columns_on_feet():
    # 柱の下端 8.0、足元の床板の天端 7.99（FL−10）→ 柱の箱を 7.99 まで下げる（探すためだけ）
    boxes = [("COL", Box(-0.3, 0.3, -0.3, 0.3, 8.0, 11.3)), ("SLB", Box(-1.0, 7.0, -3.0, 3.0, 7.84, 7.99))]
    story = story_boxes(boxes, FLOORS, 8.0)
    assert story.stood == 1
    assert story.columns[0].z0 == pytest.approx(7.99)
    assert story_boxes(boxes, FLOORS, 8.0, stand=False).columns[0].z0 == pytest.approx(8.0)


# 頁の割合 → 図の座標 m: x = 100 × 割合、y = 50 × 割合 − 5
FRAME = {"source": "import_grid", "fit_x": {"slope": 100.0, "intercept": 0.0},
         "fit_y": {"slope": 50.0, "intercept": -5.0},
         "model_x": {"X1": 0.0, "X2": 6.0}, "model_y": {"Y1": 0.0, "y2": 8.0}}
H_BAND = {"orient": "h", "box": [0.0, 0.098, 0.06, 0.102], "thickness_mm": 200, "width_mm": 180, "place": "on_line"}


def test_grid_position_and_band_line_from_import_frame():
    assert grid_position(FRAME, "x2") == ("x", 6.0)
    assert grid_position(FRAME, " Y2 ") == ("y", 8.0)
    assert grid_position(FRAME, "X9") == (None, None)
    assert band_line(H_BAND, FRAME) == pytest.approx(50.0 * 0.1 - 5.0)   # 0.0
    assert band_line({**H_BAND, "orient": "v", "box": [0.02, 0.0, 0.03, 0.5]}, FRAME) == pytest.approx(2.5)
    assert band_line(H_BAND, {**FRAME, "fit_y": None}) is None


def test_wall_section_uses_only_product_grid():
    got = wall_section(H_BAND, FRAME, line_name="Y1", start_name="X1", end_name="X2")
    assert got["code"] is None and got["grid_line"] == pytest.approx(0.0)
    assert got["thickness_source"] == "schedule"
    s = got["section"]
    assert (s.axis, s.start, s.end, s.thickness) == ("x", 0.0, 6.0, pytest.approx(0.2))
    assert s.line == pytest.approx(0.0)
    # 厚さの窓が無ければ帯の幅
    assert wall_section({**H_BAND, "thickness_mm": None}, FRAME, line_name="Y1", start_name="X1",
                        end_name="X2")["section"].thickness == pytest.approx(0.18)
    # 端の通りが製品の通りに無い → 人の測った通りで埋めずに聞く
    missing = wall_section(H_BAND, FRAME, line_name="Y1", start_name="X1", end_name="X3")
    assert missing["section"] is None and missing["code"] == "no_model_grid"
    # 端の通りが壁の向きと違う向きの通り
    assert wall_section(H_BAND, FRAME, line_name="Y1", start_name="X1", end_name="Y2")["code"] == "no_model_grid"
    # 壁の通りの名前が厚さの向きでない → 通り芯の位置は無い（増打ちしない）
    assert wall_section(H_BAND, FRAME, line_name="X1", start_name="X1", end_name="X2")["grid_line"] is None


def test_grid_section_puts_the_answered_thickness_on_the_grid_line():
    """伏図に帯が無い区間（2026-11-22 C5）: 製品の通りだけで区間を作る。厚さの中心は通り芯、厚さは答え"""
    got = grid_section(FRAME, line_name="Y1", start_name="X2", end_name="X1", thickness_m=0.18)
    s = got["section"]
    assert got["code"] is None and got["thickness_source"] == "answer" and got["grid_line"] == pytest.approx(0.0)
    assert (s.axis, s.line, s.start, s.end, s.thickness) == ("x", 0.0, 6.0, 0.0, pytest.approx(0.18))
    assert s.band_from is None and s.band_to is None          # 帯の範囲を持たない＝袖壁として作らない
    across = grid_section(FRAME, line_name="X2", start_name="Y1", end_name="Y2", thickness_m=0.2)["section"]
    assert (across.axis, across.line, across.start, across.end) == ("y", 6.0, 0.0, 8.0)
    for bad in ({"line_name": "Y9", "start_name": "X1", "end_name": "X2"},      # 壁の通りが製品の通りに無い
                {"line_name": "Y1", "start_name": "X1", "end_name": "X3"},      # 端の通りが無い
                {"line_name": "Y1", "start_name": "X1", "end_name": "Y2"}):     # 端の通りの向きが違う
        assert grid_section(FRAME, thickness_m=0.18, **bad)["code"] == "no_model_grid"
    assert grid_section(FRAME, line_name="Y1", start_name="X1", end_name="X2", thickness_m=0.0)["section"] is None


def test_wall_section_takes_the_answered_thickness_over_the_band():
    got = wall_section(H_BAND, FRAME, line_name="Y1", start_name="X1", end_name="X2", thickness_m=0.25)
    assert got["thickness_source"] == "answer" and got["section"].thickness == pytest.approx(0.25)
    torn = wall_section({**H_BAND, "thickness_mm": None, "thickness_choices": [180.0, 200.0]}, FRAME,
                        line_name="Y1", start_name="X1", end_name="X2", thickness_m=0.18)
    assert torn["code"] is None and torn["section"].thickness == pytest.approx(0.18)


# 手計算の形: 通り X1(0)・X2(6) に 0.6 角の柱（面 0.3 と 5.7 → 内法 5.4）、4.0 の階。下は基礎梁の天端 4.0、上は大梁の下端 7.3
# （内法の高さ 3.3）。腰壁 0.65（FL 4.0 から）→ 開口の下端 0.65・高さ 2.65
COLS = [("COL", Box(-0.3, 0.3, -0.3, 0.3, 4.0, 8.0)), ("COL", Box(5.7, 6.3, -0.3, 0.3, 4.0, 8.0))]
FGB = ("FGB", Box(0.3, 5.7, -0.2, 0.2, 3.4, 4.0))
GIR = ("GIR", Box(0.3, 5.7, -0.2, 0.2, 7.3, 8.0))


def test_build_section_on_line_matches_hand_calculation():
    story = story_boxes(COLS + [FGB, GIR], FLOORS, 4.0)
    got = build_section(story, WallSection("x", 0.0, 0.0, 6.0, 0.2), WallAnswer("koshi", koshi=0.65),
                        place="on_line", grid_line=0.0, face_mm=730)
    assert got["status"] == "build"
    assert got["inner"]["length"] == pytest.approx(5.4)
    assert got["inner"]["height"] == pytest.approx(3.3)
    assert got["opening"] == {"offset_x": 0.0, "offset_z": pytest.approx(0.65), "width": pytest.approx(5.4),
                              "height": pytest.approx(2.65)}
    assert got["used"]["thickened"] is None            # 通りの上の壁は増打ちしない


def test_build_section_wall_face_thickens_columns_and_along_beams_but_not_upstands():
    # 腰壁面 730: 壁は通り芯 0 から 0.63 の所（厚さ 0.2 → 0.53〜0.73）。柱（〜0.3）と梁（〜0.2）は壁に届かない
    section = WallSection("x", 0.63, 0.0, 6.0, 0.2)
    across_beam = ("GIR", Box(5.8, 6.2, -3.0, 3.0, 7.3, 8.0))   # 壁に直交する梁は延ばさない
    upstand = ("UPS", Box(0.3, 5.7, -0.2, 0.2, 3.4, 4.0))
    story = story_boxes(COLS + [FGB, GIR, across_beam], FLOORS, 4.0)
    plain = build_section(story, section, WallAnswer("koshi", koshi=0.65), place="on_line", grid_line=0.0,
                          face_mm=730)
    assert plain["status"] == "ask" and plain["code"] == "no_column_face"
    got = build_section(story, section, WallAnswer("koshi", koshi=0.65), place="wall_face", grid_line=0.0,
                        face_mm=730)
    assert got["status"] == "build"
    assert got["used"]["thickened"] == {"columns": 2, "below": 1, "above": 1, "below_off_line": 0, "above_off_line": 0}
    assert got["inner"]["length"] == pytest.approx(5.4) and got["inner"]["height"] == pytest.approx(3.3)
    # 立上りは延ばさない（延ばす選び方の時だけ延ばす）
    story_u = story_boxes(COLS + [upstand, GIR], FLOORS, 4.0)
    kept = build_section(story_u, section, WallAnswer("koshi", koshi=0.65), place="wall_face", grid_line=0.0,
                         face_mm=730)
    assert kept["used"]["thickened"]["below"] == 0 and kept["code"] == "no_bottom"
    thick = build_section(story_u, section, WallAnswer("koshi", koshi=0.65), place="wall_face", grid_line=0.0,
                          face_mm=730, thicken_upstand=True)
    assert thick["used"]["thickened"]["below"] == 1 and thick["status"] == "build"


def test_build_section_wall_face_finds_perimeter_beams_read_off_the_grid_line():
    # 外周の基礎梁・大梁の芯が通り芯 0 から内へ 0.3 寄って読まれた（-0.5〜-0.1・通り芯をまたがない）。端の柱（-0.3〜0.3）に
    # 重なるので、その通りの梁として腰壁面まで延ばして上下の面にする（計画 §26・2026-11-23 第 86 回）
    section = WallSection("x", 0.63, 0.0, 6.0, 0.2)
    fgb = ("FGB", Box(0.3, 5.7, -0.5, -0.1, 3.4, 4.0))
    gir = ("GIR", Box(0.3, 5.7, -0.5, -0.1, 7.3, 8.0))
    story = story_boxes(COLS + [fgb, gir], FLOORS, 4.0)
    got = build_section(story, section, WallAnswer("koshi", koshi=0.65), place="wall_face", grid_line=0.0,
                        face_mm=730)
    assert got["status"] == "build", got
    assert got["used"]["thickened"] == {"columns": 2, "below": 1, "above": 1, "below_off_line": 1, "above_off_line": 1}
    # 手計算: 柱の面 0.3〜5.7（5.4）・基礎梁の天端 4.0〜大梁の下端 7.3（3.3）。梁が通り芯の上の時と同じ
    assert got["inner"]["length"] == pytest.approx(5.4) and got["inner"]["height"] == pytest.approx(3.3)
    # 腰壁面の帯でない（通り芯の上の壁）時は延ばさない（寄った梁の位置を推測で動かさない）
    on_line = build_section(story, WallSection("x", 0.0, 0.0, 6.0, 0.2), WallAnswer("koshi", koshi=0.65),
                            place="on_line", grid_line=0.0, face_mm=730)
    assert on_line["status"] == "ask" and on_line["code"] == "no_bottom"


# 区間の鍵（段A の A-2 の前段・2026-11-19）。頁の割合 → 図の座標: x = 100 × 割合、y = 10 − 100 × 割合
_KEY_FRAME = {"model_x": {"X1": 0.0, "X2": 6.0, "X3": 12.0}, "model_y": {"Y1": 0.0, "Y2": 8.0},
              "fit_x": {"slope": 100.0, "intercept": 0.0}, "fit_y": {"slope": -100.0, "intercept": 10.0}}


def _hband(x0_m, x1_m, y_m):
    """横の帯（図の座標 m）を頁の割合の箱にする。厚さは 0.2m"""
    fy0, fy1 = (10.0 - (y_m + 0.1)) / 100.0, (10.0 - (y_m - 0.1)) / 100.0
    return {"orient": "h", "box": [x0_m / 100.0, fy0, x1_m / 100.0, fy1]}


def _vband(x_m, y0_m, y1_m):
    return {"orient": "v", "box": [(x_m - 0.1) / 100.0, (10.0 - y1_m) / 100.0, (x_m + 0.1) / 100.0,
                                   (10.0 - y0_m) / 100.0]}


def test_section_keys_split_long_band_by_product_grid_bays():
    # Y1 の上（0.1m ずれ）を X1〜X3 の 12m 通しで走る帯 → X1-X2・X2-X3 の 2 区間（どちらも全部覆う）
    # X2 の上を Y1〜Y2 の 8m 走る縦の帯 → X2 の Y1-Y2
    got = section_keys([_hband(0.0, 12.0, 0.1), _vband(6.0, 0.0, 8.0)], _KEY_FRAME)
    assert got["code"] is None and got["off_grid"] == []
    assert [(k["line"], k["start"], k["end"], k["share"], k["band"]) for k in got["keys"]] == [
        ("X2", "Y1", "Y2", 1.0, 1), ("Y1", "X1", "X2", 1.0, 0), ("Y1", "X2", "X3", 1.0, 0)]


def test_section_keys_need_half_of_bay_and_sum_bands_split_at_columns():
    bands = [
        _hband(0.3, 2.7, 0.0), _hband(3.3, 5.7, 0.0),   # 柱で切れた 2 本: (2.4 + 2.4) / 6 = 0.8 → X1-X2。主は先の帯（同じ長さ）
        _hband(6.0, 8.5, 0.0),                          # 2.5 / 6 = 0.417 < 0.5 → X2-X3 は鍵にしない
        _hband(0.0, 2.0, 8.0), _hband(0.0, 2.0, 8.05),  # 同じ所の 2 本は重ねて数えない: 2 / 6 = 0.333 → 鍵にしない
    ]
    got = section_keys(bands, _KEY_FRAME)
    assert [(k["line"], k["start"], k["end"], k["share"], k["band"]) for k in got["keys"]] == [("Y1", "X1", "X2", 0.8, 0)]
    assert got["short"] == [{"line": "Y1", "start": "X2", "end": "X3", "share": 0.417},
                            {"line": "Y2", "start": "X1", "end": "X2", "share": 0.333}]


def test_section_keys_leave_off_grid_bands_and_missing_frame():
    # Y1（0）と Y2（8）の間の 3.0m の帯は、近い通りまで 1.1m より遠い → 鍵にせず帯の番号を残す
    got = section_keys([_hband(0.0, 6.0, 3.0), _hband(0.0, 6.0, 1.0)], _KEY_FRAME)
    assert got["off_grid"] == [0]
    assert [(k["line"], k["start"], k["end"]) for k in got["keys"]] == [("Y1", "X1", "X2")]
    assert section_keys([_hband(0.0, 6.0, 0.0)], {**_KEY_FRAME, "fit_y": None})["code"] == "no_fit"
    assert section_keys([_hband(0.0, 6.0, 0.0)], {**_KEY_FRAME, "model_x": {"X1": 0.0}})["keys"] == []


def test_section_keys_carry_the_band_extent_and_the_widest_gap_for_sleeve_walls():
    # 段A の 6（袖壁）: 区間の中で帯が覆う範囲（区間で切る）と、帯の間の一番広い途切れ（重なりは 1 回だけ）
    bands = [_hband(0.3, 4.0, 0.0),                      # X1-X2: 0.3〜4.0（途切れ無し）
             _hband(6.3, 8.7, 8.0), _hband(9.3, 12.0, 8.0),  # Y2 の X2-X3: 6.3〜12.0・柱の所で 0.6 途切れる
             _hband(0.0, 7.0, 8.0)]                      # Y2 の X1-X2: 区間で切って 0.0〜6.0
    got = section_keys(bands, _KEY_FRAME)
    assert [(k["line"], k["start"], k["end"], k["extent"], k["gap"]) for k in got["keys"]] == [
        ("Y1", "X1", "X2", [0.3, 4.0], 0.0), ("Y2", "X1", "X2", [0.0, 6.0], 0.0), ("Y2", "X2", "X3", [6.0, 12.0], 0.6)]


def test_wall_section_passes_the_band_extent_to_the_section():
    got = wall_section(_hband(0.3, 4.0, 0.0) | {"thickness_mm": 200}, _KEY_FRAME, line_name="Y1", start_name="X1",
                       end_name="X2", extent=[0.3, 4.0], gap=0.0)
    section = got["section"]
    assert (section.band_from, section.band_to, section.band_gap) == (0.3, 4.0, 0.0)
    plain = wall_section(_hband(0.3, 4.0, 0.0) | {"thickness_mm": 200}, _KEY_FRAME, line_name="Y1", start_name="X1",
                         end_name="X2")["section"]
    assert (plain.band_from, plain.band_to, plain.band_gap) == (None, None, None)
