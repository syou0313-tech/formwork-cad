"""頁の中の断面の図を通りごとの読みへ渡す規則（reading/sections.py・W5 の (5) の 2）と、回した図の読み
（figure_reading の rotation）の単体試験。読取担当は代役（AI は使わない）。"""
from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from src.services.reading import figure_reading as fr
from src.services.reading import sections

PAGE = (595.0, 842.0)


def _word(text, cx, cy, size=PAGE):
    w, h = size
    return {"text": text, "bbox_2d": [(cx - 2) / w, (cy - 2) / h, (cx + 2) / w, (cy + 2) / h]}


def _vertical_section_words():
    """イエローハットの基礎伏図の A 断面と同じ並び（第 149 回に文字の層から写した位置）: 縦に描いた図・記号は左"""
    words = [_word(t, 23.7, y) for t, y in (("X1", 166.0), ("X2", 262.3), ("X3", 358.7), ("X4", 460.6))]
    words += [_word(t, 28.9, y) for t, y in (("8，500", 214.2), ("8，500", 310.6), ("9，000", 409.7))]
    # 部材の符号も通りごとに縦に並ぶ（番号が順に進まないので通り芯にしない）
    words += [_word(t, 52.4, y) for t, y in (("C1", 166.0), ("C1", 262.4), ("C1", 358.7), ("C1", 462.7))]
    words += [_word(t, 32.3, y) for t, y in (("1，600", 262.4), ("1，600", 358.7), ("1，600", 462.7))]
    return words


def test_vertical_section_reads_grid_labels_scale_and_turns_upright():
    figure = {"kind": "section", "title": "A断面", "bbox": (22.0, 145.0, 57.0, 496.0)}
    plan, = sections.plan_page([figure], _vertical_section_words(), PAGE)
    assert plan["labels"] == [("X1", 166.0), ("X2", 262.3), ("X3", 358.7), ("X4", 460.6)]
    # 8,500 ÷ 96.3pt・8,500 ÷ 96.4pt・9,000 ÷ 101.9pt（段 0 が線の座標で確かめた 88.27mm/pt と同じ）
    assert plan["mm_per_page_point"] == pytest.approx(88.3, abs=0.1)
    assert (plan["scale_basis"], plan["scale_confirmed"]) == ("figure_grid_dimensions", True)
    assert plan["rotation"] == 90               # 記号が左 → 反時計回りに回すと記号が下・X1 が左
    half = 1250 / plan["mm_per_page_point"]      # 実物で ±1,250mm（段 0 の手で決めた枠 ±14pt と同じ）
    assert half == pytest.approx(14.2, abs=0.1)
    assert plan["grid_crops"]["X2"] == pytest.approx((22.0, 262.3 - half, 57.0, 262.3 + half), abs=0.01)


def test_horizontal_section_without_dimensions_borrows_scale_and_marks_it():
    words = _vertical_section_words()
    # B-B 断面と同じ: 記号は図の枠の 12pt 下・通りの間の寸法の文字は図の外
    words += [_word("Y1", 111.5, 148.3), _word("Y2", 207.8, 148.3), _word("C1", 113.6, 114.7),
              _word("C1", 205.8, 114.7), _word("F2", 117.3, 128.2), _word("F2", 202.3, 127.0)]
    figures = [{"kind": "section", "title": "A断面", "bbox": (22.0, 145.0, 57.0, 496.0)},
               {"kind": "section", "title": "B-B断面", "bbox": (94.0, 113.0, 322.0, 136.0)},
               {"kind": "plan", "title": "基礎伏図", "bbox": (74.0, 148.0, 480.0, 721.0)}]
    plans = sections.plan_page(figures, words, PAGE)
    assert [p["title"] for p in plans] == ["A断面", "B-B断面"]       # 断面の図だけ
    b = plans[1]
    assert b["labels"] == [("Y1", 111.5), ("Y2", 207.8)]
    assert b["rotation"] == 0
    assert (b["scale_basis"], b["scale_confirmed"]) == ("other_figures_on_page", False)
    assert b["mm_per_page_point"] == plans[0]["mm_per_page_point"]
    assert b["grid_crops"]["Y1"][1:4:2] == (113.0, 136.0)          # 厚みの向きは図の枠の全部


def test_section_without_grid_labels_is_read_whole_and_scale_left_to_people():
    plan, = sections.plan_page([{"kind": "section", "title": "A-A断面図", "bbox": (280, 15, 470, 125)}],
                               [_word("A-A断面図", 300, 30)], PAGE)
    assert plan["grid_crops"] == {None: (280.0, 15.0, 470.0, 125.0)}
    assert (plan["mm_per_page_point"], plan["scale_confirmed"]) == (None, False)
    assert len(plan["notes"]) == 2


def test_disagreeing_span_dimensions_leave_scale_undecided():
    words = [_word("X1", 10, 50), _word("X2", 110, 50), _word("X3", 210, 50),
             _word("5，000", 60, 45), _word("9，000", 160, 45)]
    plan, = sections.plan_page([{"kind": "section", "title": "断面", "bbox": (0, 20, 220, 60)}], words, PAGE)
    assert plan["mm_per_page_point"] is None
    assert plan["scale"]["reason"]


# ---- 回した図の読み ----

@pytest.mark.parametrize("rotation", [90, 270])
def test_rotated_words_and_boxes_round_trip(rotation):
    flat = (80, 60)
    word = ["X1", 20, 10, 50, 40]
    turned = fr.rotate_word(word, rotation, flat)
    assert fr.unrotate_box(turned[1:], rotation, flat) == tuple(word[1:])


def _sideways_wall_pdf():
    """縦に描いた断面の、寝かせた腰壁（頁で横 30pt＝高さ・縦 20pt＝厚さ）"""
    stream = BytesIO()
    page = canvas.Canvas(stream, pagesize=(200, 300), bottomup=0)
    page.rect(40, 100, 30, 20)
    page.save()
    return stream.getvalue()


def test_rotated_crop_is_sent_upright_and_returns_to_page():
    seen = []

    def reader(**request):
        seen.append(request)
        if request["stage"] == "enumerate":
            return [{"id": "s1"}]
        # 回す前 80×60 画素 → 反時計回り 90 度で 60×80。壁は (20,30)-(40,60)＝厚さ 20・高さ 30 画素の立った形
        assert request["image_size"] == (60, 80)
        return [{"id": "s1", "kind": "low_wall", "pixel_bbox": (20, 30, 40, 60)}]

    result = fr.read_section(_sideways_wall_pdf(), page=1, figure_bbox=(20, 80, 100, 140),
                             grid_crops={"X1": (20, 80, 100, 140)}, mm_per_page_point=5, render_scale=1,
                             rotation=90, visual_reader=reader)
    assert all(r["rotation"] == 90 for r in seen)
    wall, = result["candidates"]           # 1 画素 5mm（2 画素 10mm）は図から計って言い切れる細かさ（ER-DRW-43）
    assert (wall["thickness_mm"], wall["height_mm"]) == (100, 150)
    assert wall["evidence"]["page_bbox"] == (40, 100, 70, 120)
    # 送った画像の左右の縁は、頁では上下の横の線（回し戻した縁で残す）
    lines = {line["edge"]: line for line in wall["evidence"]["supporting_lines"]}
    assert (lines["left"]["page_edge"], lines["right"]["page_edge"]) == ("top", "bottom")
    assert lines["left"]["page_line"] == (40, 100, 70, 100)


def _one_shape_reader(**request):
    if request["stage"] == "enumerate":
        return [{"id": "s1"}]
    return [{"id": "s1", "kind": "low_wall", "pixel_bbox": (20, 30, 40, 60)}]


def test_unknown_scale_keeps_shape_as_question_without_dimensions():
    result = fr.read_section(_sideways_wall_pdf(), page=1, figure_bbox=(20, 80, 100, 140),
                             grid_crops={None: (20, 80, 100, 140)}, mm_per_page_point=None, render_scale=1,
                             rotation=90, visual_reader=_one_shape_reader)
    assert result["candidates"] == []
    question, = result["questions"]
    assert (question["reason"], question["suggested_thickness_mm"]) == ("scale_unknown", None)
    assert question["evidence"]["page_bbox"] == (40, 100, 70, 120)


def test_borrowed_scale_suggests_dimensions_but_does_not_adopt():
    result = fr.read_section(_sideways_wall_pdf(), page=1, figure_bbox=(20, 80, 100, 140),
                             grid_crops={"X1": (20, 80, 100, 140)}, mm_per_page_point=10, render_scale=1,
                             rotation=90, scale_confirmed=False, visual_reader=_one_shape_reader)
    assert result["candidates"] == []
    question, = result["questions"]
    assert question["reason"] == "scale_from_other_figure"
    assert (question["suggested_thickness_mm"], question["suggested_height_mm"]) == (200, 300)


def test_rotation_must_be_a_quarter_turn():
    with pytest.raises(ValueError):
        fr.read_section(_sideways_wall_pdf(), page=1, figure_bbox=(20, 80, 100, 140),
                        grid_crops={"X1": (20, 80, 100, 140)}, mm_per_page_point=10, rotation=45,
                        visual_reader=_one_shape_reader)


# ---- 頁の読み ----

def test_page_reading_stops_at_crop_limit_and_says_so(tmp_path):
    path = tmp_path / "s.pdf"
    path.write_bytes(_sideways_wall_pdf())
    figures = [{"kind": "section", "title": "A断面", "bbox": (20, 80, 100, 140)},
               {"kind": "section", "title": "B断面", "bbox": (20, 150, 100, 200)},
               {"kind": "legend", "title": "凡例", "bbox": (120, 10, 190, 60)}]
    calls = []

    def reader(**request):
        calls.append((request["figure_bbox"], request["stage"]))
        return []

    import asyncio
    read = asyncio.run(sections.read_page_sections(path, 1, [_word("A断面", 30, 85, (200, 300))],
                                                   visual_reader=reader, figures=figures, max_crops=1))
    assert [f["status"] for f in read["figures"]] == ["read", "skipped"]
    assert {bbox for bbox, _ in calls} == {(20.0, 80.0, 100.0, 140.0)}
    skipped, = [q for q in read["questions"] if q["reason"] == "figure_not_read"]
    assert skipped["figure_title"] == "B断面"


def test_dimension_numbers_are_not_taken_for_numeric_grid_labels():
    words = [_word(t, x, 50) for t, x in (("150", 40), ("200", 80), ("250", 120), ("300", 160))]
    plan, = sections.plan_page([{"kind": "section", "title": "断面", "bbox": (0, 20, 220, 60)}], words, PAGE)
    assert plan["grid_crops"] == {None: (0.0, 20.0, 220.0, 60.0)}


def test_single_span_scale_is_only_suggested_unless_another_figure_agrees():
    one = [_word("Y1", 111.5, 148.3), _word("Y2", 207.8, 148.3), _word("8，500", 160, 100)]
    alone, = sections.plan_page([{"kind": "section", "title": "B-B断面", "bbox": (94.0, 113.0, 322.0, 136.0)}],
                                one, PAGE)
    assert alone["mm_per_page_point"] == pytest.approx(88.27, abs=0.01)
    assert alone["scale_confirmed"] is False
    plans = sections.plan_page([{"kind": "section", "title": "A断面", "bbox": (22.0, 145.0, 57.0, 496.0)},
                                {"kind": "section", "title": "B-B断面", "bbox": (94.0, 113.0, 322.0, 136.0)}],
                               _vertical_section_words() + one, PAGE)
    assert [p["scale_confirmed"] for p in plans] == [True, True]


def test_sections_without_a_range_become_questions(tmp_path):
    path = tmp_path / "s.pdf"
    path.write_bytes(_sideways_wall_pdf())
    figures = [{"kind": "section", "title": "D-D断面", "bbox": None, "reason": "題の近くに図の塊が無い"},
               {"kind": "mixed", "title": None, "titles": ["E-E断面", "凡例"], "bbox": (20, 80, 100, 140)},
               {"kind": "mixed", "title": None, "titles": ["基礎伏図", "凡例"], "bbox": (20, 150, 100, 200)}]

    def reader(**request):
        raise AssertionError("範囲の分からない図を送った")

    import asyncio
    read = asyncio.run(sections.read_page_sections(path, 1, [_word("D-D断面", 30, 85, (200, 300))],
                                                   visual_reader=reader, figures=figures))
    asked = [q for q in read["questions"] if q["reason"] == "figure_not_read"]
    assert [q["figure_title"] for q in asked] == ["D-D断面", "E-E断面・凡例"]
    assert [f["status"] for f in read["figures"]] == ["skipped", "skipped"]
