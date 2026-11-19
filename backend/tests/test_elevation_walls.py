"""軸組図の RC 壁の網掛けの読み（src/services/elevation_walls.py・2026-11-20）の試験。期待値は手計算。

小さな図（1000×800pt）:
- 凡例: 「[／の見本] 印は、RC壁を示す。」と「[×の見本] 印は、増打ちを示す。」（どちらも太さ 0.06pt）
- 軸組図「Y1通 軸組図」: 通り芯 X1・X2・X3・X4 が x=100・200・300・400、間の寸法「8,000」→ 縮尺 80 mm/pt
- 階の線: 1FL が y=500・2FL が y=450（一点鎖線＝27pt の線の連なり）→ 階の高さ 50pt × 80 ＝ 4,000mm
- 腰壁: X1-X2 の 1FL から 8.125pt（650mm）の ／ の網掛け（45°・x=110 から 3pt おき 24 本）
- 垂壁: X2-X3 の y=455〜460（床から 3,200〜3,600mm）の ／ の網掛け（x=210 から 3pt おき 24 本）
- 増打ち: X2-X3 の床の上の × の網掛け（壁でないので読まない）
"""
from src.services import elevation_walls as E
from src.services.wall_bands import Segment, lines_from_segments

SIZE = (1000.0, 800.0)
PEN = 0.06


def word(text, x0, y0, x1, y1, size=SIZE):
    return {"text": text, "bbox_2d": [x0 / size[0], y0 / size[1], x1 / size[0], y1 / size[1]]}


def legend_words():
    return [word("印は、RC壁を示す。", 720, 100, 780, 105), word("印は、増打ちを示す。", 720, 120, 780, 125)]


def legend_lines():
    wall = [Segment(702, 105, 706, 101, PEN), Segment(708, 105, 712, 101, PEN)]
    upstand = [Segment(702, 125, 706, 121, PEN), Segment(706, 125, 702, 121, PEN),
               Segment(708, 125, 712, 121, PEN), Segment(712, 125, 708, 121, PEN)]
    return wall + upstand


def elevation_words(title="Y1", x=60.0, grids=("X1", "X2", "X3", "X4"), x0=100.0):
    out = [word(f"{title}通", x, 520, x + 20, 525), word("軸組図", x + 25, 520, x + 45, 525),
           word("1FL", 60, 492, 75, 497), word("2FL", 60, 442, 75, 447)]
    for i, name in enumerate(grids):
        out.append(word(name, x0 + 100 * i - 5, 530, x0 + 100 * i + 5, 535))
    for i in range(len(grids) - 1):
        out.append(word("8,000", x0 + 100 * i + 45, 510, x0 + 100 * i + 55, 515))
    return out


def chain(y, x_from=50.0, x_to=450.0):
    """一点鎖線の階の線（27pt の線と 3pt のすき間）"""
    out, x = [], x_from
    while x < x_to:
        out.append(Segment(x, y, min(x + 27, x_to), y, 0.36))
        x += 30
    return out


def hatch(x_from, count, y_bottom, rise, step=3.0):
    """45° の ／ の網掛け（左下 (x, y_bottom) から右上へ rise pt）"""
    return [Segment(x_from + step * k, y_bottom, x_from + step * k + rise, y_bottom - rise, PEN) for k in range(count)]


def cross(x_from, count, y_bottom, rise, step=3.0):
    """× の網掛け（／ と ＼ が交わる）"""
    out = hatch(x_from, count, y_bottom, rise, step)
    out += [Segment(x_from + step * k + rise, y_bottom, x_from + step * k, y_bottom - rise, PEN) for k in range(count)]
    return out


def page(extra_lines=(), words=None):
    segments = legend_lines() + chain(500) + chain(450) + hatch(110, 24, 500, 8.125) + hatch(210, 24, 460, 5) \
        + cross(210, 10, 500, 3) + list(extra_lines)
    lines = lines_from_segments(SIZE, segments)
    return lines, (legend_words() + elevation_words()) if words is None else words


def test_reads_wall_hatch_by_story_and_bay():
    lines, words = page()
    result = E.elevation_walls_from_lines(lines, words)
    assert result["status"] == "ok", result
    assert result["measures"]["dimension_mm_per_pt"] == 80.0
    [elevation] = result["elevations"]
    assert elevation["name"] == "Y1"
    assert [g[0] for g in elevation["grids"]] == ["X1", "X2", "X3", "X4"]
    assert elevation["floors"] == {"1FL": 0, "2FL": 4000}
    [story] = elevation["stories"]
    assert (story["floor"], story["upper"], story["height_mm"]) == ("1FL", "2FL", 4000)
    pieces = {p["bay"]: p for p in story["pieces"]}
    assert set(pieces) == {"X1-X2", "X2-X3"}          # 増打ち（× の網掛け）は壁でない
    koshi = pieces["X1-X2"]
    # x: 110〜(110 + 3×23 + 8.125)＝187.125 → 通り X1（100）から 800〜6,970mm。高さ 0〜8.125pt＝0〜650mm
    assert (koshi["lines"], koshi["from_mm"], koshi["to_mm"], koshi["bottom_mm"], koshi["top_mm"]) == (24, 800, 6970, 0, 650)
    tare = pieces["X2-X3"]
    # x: 210〜(210 + 69 + 5)＝284 → 800〜6,720mm。高さ y=460〜455 → (500−460)×80＝3,200〜3,600mm
    assert (tare["lines"], tare["from_mm"], tare["to_mm"], tare["bottom_mm"], tare["top_mm"]) == (24, 800, 6720, 3200, 3600)
    assert result["hatch_outside"] == 0


def test_legend_sample_angle_may_differ_from_drawing():
    """見本の角度が図の中と数度違っても読む（見本 41°・図の中 45°）。6° を超えて違う線は網掛けにしない"""
    lines, words = page()
    lines.slanted_lines = [s for s in lines.slanted_lines if not (700 <= s.x0 <= 715 and s.y0 == 105)]
    # 見本を 41° の 2 本に差し替える（dx 5.64・dy 4.92）
    lines.slanted_lines += [Segment(702, 105, 707.64, 100.08, PEN), Segment(708, 105, 713.64, 100.08, PEN)]
    result = E.elevation_walls_from_lines(lines, words)
    assert result["status"] == "ok"
    [family] = next(item for item in result["legend"] if item["meaning"] == "RC壁")["families"]
    assert abs(family["angle"] - 41.1) < 0.05
    assert {p["bay"] for p in result["elevations"][0]["stories"][0]["pieces"]} == {"X1-X2", "X2-X3"}
    # 30° の線（見本から 11° 違う）は網掛けにしない
    steep = lines_from_segments(SIZE, [Segment(310 + 3 * k, 480, 310 + 3 * k + 8.66, 475, PEN) for k in range(10)])
    assert E.pattern_lines(steep.slanted_lines, E.wall_pattern(E.legend_patterns(E._words_pt(words, SIZE), lines.slanted_lines))[0]) == []


def test_crossing_hatch_is_not_wall():
    """片方向の見本の壁は、反対の側の線と交わる線（× の網掛け）を除く"""
    lines = lines_from_segments(SIZE, legend_lines() + cross(210, 10, 500, 3) + hatch(400, 5, 300, 6))
    pattern, why = E.wall_pattern(E.legend_patterns(E._words_pt(legend_words(), SIZE), lines.slanted_lines))
    assert why is None
    found = E.pattern_lines(lines.slanted_lines, pattern)
    assert len(found) == 5 + 2       # 片方向の 5 本と、見本の 2 本（見本は呼ぶ側で除く）
    assert all(s.x0 >= 400 or s.x0 < 720 and s.y0 == 105 for s in found)


def test_no_wall_legend_reads_nothing():
    lines, words = page(words=[word("印は、増打ちを示す。", 720, 120, 780, 125)] + elevation_words())
    result = E.elevation_walls_from_lines(lines, words)
    assert (result["status"], result["reason"]) == ("no_legend", "凡例に「壁を示す」行が無い")
    assert result["elevations"] == []


def test_ambiguous_legend_reads_nothing():
    """壁の見本と同じ形（同じ太さ・片方向で同じ側）の網掛けが別の凡例にもあれば読まない"""
    extra = [Segment(702, 145, 706, 141, PEN), Segment(708, 145, 712, 141, PEN)]
    lines, words = page(extra, legend_words() + [word("印は、ALC版を示す。", 720, 140, 780, 145)] + elevation_words())
    result = E.elevation_walls_from_lines(lines, words)
    assert result["status"] == "no_legend"
    assert "ALC版" in result["reason"]


def test_floor_name_without_line_is_kept_and_not_guessed():
    """階の名前の下に階の線が無い階は推測で埋めず、名前を残す（その階を挟む階を読まない）"""
    segments = legend_lines() + chain(500) + hatch(110, 24, 500, 8.125)
    result = E.elevation_walls_from_lines(lines_from_segments(SIZE, segments), legend_words() + elevation_words())
    [elevation] = result["elevations"]
    assert elevation["floors_without_line"] == ["2FL"]
    assert elevation["stories"] == []
    assert elevation["reason"] == "階の名前とその下の階の線が 2 つ以上無い"
    assert result["hatch_outside"] == 24       # 階の外の網掛けは数だけ残す


def test_scale_from_dimension_group_and_paper_named_title():
    """縮尺: 寸法の比の一番大きな群（高さの寸法「650」が通り芯の間の中央にあっても外す）。
    図枠の用紙の名前つきの縮尺（併記「1/200,400」は全部）と 4% の中で合う時だけ採る"""
    a3 = (1191.0, 842.0)
    found = [{"grids": [("X1", 100.0), ("X2", 200.0), ("X3", 300.0), ("X4", 400.0)], "y_range": [0.0, 520.0]}]
    dims = [("7,056", 150), ("7,056", 250), ("7,056", 350), ("650", 150)]
    words = [word(t, x - 5, 510, x + 5, 515, a3) for t, x in dims]
    words_pt = E._words_pt(words, a3)
    value, measures = E.page_scale(words_pt, found, words, a3)
    assert round(value, 2) == 70.56 and measures["dimension_outliers"] == 1
    agree = words + [word("A3：1/200,400", 900, 800, 990, 810, a3)]
    assert round(E.page_scale(E._words_pt(agree, a3), found, agree, a3)[0], 2) == 70.56
    assert E.paper_scales(agree, a3) == [70.5556, 141.1111]
    disagree = words + [word("A3：1/100", 900, 800, 960, 810, a3)]
    value, measures = E.page_scale(E._words_pt(disagree, a3), found, disagree, a3)
    assert value is None and measures["reason"] == "寸法の文字の縮尺と図枠の縮尺が合わない"
    # 名前の無い縮尺（同じ頁の詳細図の「1/50」）では外さない
    detail = words + [word("1/50", 900, 800, 930, 810, a3)]
    assert round(E.page_scale(E._words_pt(detail, a3), found, detail, a3)[0], 2) == 70.56
    # 寸法の文字が 3 つ未満なら決めない
    few = words[:2]
    assert E.page_scale(E._words_pt(few, a3), found, few, a3)[0] is None


def test_side_by_side_elevations_take_their_own_grid_names():
    """同じ行に軸組図が 2 つ並ぶ頁: 通り芯の名前は、左にある一番近い題の軸組図の物"""
    left = elevation_words("Y1", 60, ("X1", "X2"), 100)
    right = [w for w in elevation_words("Y2", 360, ("X3", "X4", "X5"), 400) if w["text"] not in ("1FL", "2FL")]
    found, skipped = E.elevations(E._words_pt(left + right, SIZE))
    assert skipped == []
    assert {e["name"]: [g[0] for g in e["grids"]] for e in found} == {"Y1": ["X1", "X2"], "Y2": ["X3", "X4", "X5"]}


def test_title_without_grid_row_is_kept():
    words = [word("Y9+1500通", 60, 520, 90, 525), word("軸組図", 95, 520, 115, 525)]
    found, skipped = E.elevations(E._words_pt(words, SIZE))
    assert found == []
    assert skipped == [{"name": "Y9+1500", "reason": "題の下に通り芯の名前が 2 つ以上無い"}]
