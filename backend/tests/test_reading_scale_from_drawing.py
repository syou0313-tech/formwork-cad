"""縮尺を図面から決める（板 T-S0・判断表 ER-DRW-41・reading/sections.py の plan_page）。

(a) 図の題の右の縮尺の文字（表題欄の用紙つきの縮尺でこの頁の用紙に直す）・表題欄のこの頁の用紙の縮尺と、
(b) 通り芯の間の寸法の文字 ÷ 記号の間の距離 を照らす。AI は使わない。"""
import asyncio
from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from src.services.reading import figure_reading as fr
from src.services.reading import sections

A4 = (595.0, 842.0)
A3 = (1191.0, 842.0)
PT = 25.4 / 72


def _word(text, cx, cy, size=A4, half=2.0):
    w, h = size
    return {"text": text, "bbox_2d": [(cx - half) / w, (cy - half) / h, (cx + half) / w, (cy + half) / h]}


def _grid_words(size=A4):
    """縦に描いた断面（イエローハットの A 断面の並び）: 通りの間 3 つが 1/250 前後でそろう"""
    words = [_word(t, 23.7, y, size) for t, y in (("X1", 166.0), ("X2", 262.3), ("X3", 358.7), ("X4", 460.6))]
    words += [_word(t, 28.9, y, size) for t, y in (("8，500", 214.2), ("8，500", 310.6), ("9，000", 409.7))]
    return words


GRID_FIGURE = {"kind": "section", "title": "A断面", "bbox": (22.0, 145.0, 57.0, 496.0),
               "title_bbox": (60.0, 500.0, 80.0, 504.0)}


def _title_scale(text, size=A4):
    """GRID_FIGURE の題の右（同じ行）に縮尺の文字"""
    return _word(text, 90.0, 502.0, size)


def _plan(figure, words, size=A4):
    plan, = sections.plan_page([figure], words, size, sections.READ_KINDS)
    return plan


def test_title_text_and_grid_dimensions_agree_and_confirm():
    plan = _plan(GRID_FIGURE, _grid_words() + [_title_scale("S=1/250")])
    assert plan["scale_confirmed"] is True
    assert plan["scale_basis"] == "figure_title_text_and_grid_dimensions"
    assert plan["mm_per_page_point"] == pytest.approx(88.27, abs=0.05)
    assert plan["written_scale"]["text"] == "S=1/250"


def test_grid_dimensions_alone_still_confirm():
    figure = {key: value for key, value in GRID_FIGURE.items() if key != "title_bbox"}
    plan = _plan(figure, _grid_words())
    assert (plan["scale_basis"], plan["scale_confirmed"]) == ("figure_grid_dimensions", True)
    assert "written_scale" not in plan


def test_printed_smaller_title_scale_keeps_grid_dimensions_with_the_reason():
    # 題は元の A1 の縮尺（1/125）、頁は半分に縮めた物（実際は 1/250）: 比が 2 なので通りの寸法を正とする
    plan = _plan(GRID_FIGURE, _grid_words() + [_title_scale("1/125")])
    assert plan["scale_confirmed"] is True
    assert plan["scale_basis"] == "grid_dimensions_over_printed_title"
    assert plan["mm_per_page_point"] == pytest.approx(88.27, abs=0.05)
    assert "印刷の大きさ違い" in plan["notes"][-1]


def test_disagreeing_title_and_grid_become_a_drawing_query():
    plan = _plan(GRID_FIGURE, _grid_words() + [_title_scale("S=1/100")])
    assert plan["scale_confirmed"] is False
    assert plan["unconfirmed_reason"] == "scale_conflict"
    assert plan["mm_per_page_point"] == pytest.approx(88.27, abs=0.05)     # 2 つ以上そろう通りの寸法を仮にする
    query = plan["scale_query"]
    assert query["title_mm_per_page_point"] == pytest.approx(100 * PT, abs=0.01)


def test_title_text_alone_is_provisional():
    figure = {"kind": "detail", "title": "手摺詳細図", "bbox": (100.0, 100.0, 300.0, 300.0),
              "title_bbox": (100.0, 310.0, 140.0, 314.0)}
    plan = _plan(figure, [_word("S=1/20", 150.0, 312.0)])
    assert plan["mm_per_page_point"] == pytest.approx(20 * PT, abs=0.01)
    assert (plan["scale_basis"], plan["scale_confirmed"], plan["unconfirmed_reason"]) == \
        ("figure_title_text", False, "scale_from_title")


def test_slope_ratio_next_to_the_title_is_not_a_scale():
    figure = {"kind": "detail", "title": "庇詳細図", "bbox": (100.0, 100.0, 300.0, 300.0),
              "title_bbox": (100.0, 310.0, 140.0, 314.0)}
    plan = _plan(figure, [_word("（勾配1/100）", 160.0, 312.0, half=8.0)])
    assert plan["mm_per_page_point"] is None


def _title_block_a1_a3(rows):
    """表題欄の「A1：1/50 1/30」「A3：1/100 1/60」の形（用紙の名前と縮尺を別の語で並べる）"""
    words = []
    for y, paper, values in rows:
        words.append(_word(paper, 900.0, y, A3))
        words += [_word(value, 915.0 + 12 * i, y, A3) for i, value in enumerate(values)]
    return words


def test_unnamed_title_scale_on_a3_page_is_read_as_the_a1_scale():
    block = _title_block_a1_a3([(800.0, "A1：", ["1/50", "1/30"]), (807.0, "A3：", ["1/100", "1/60"])])
    assert sections.paper_scales(block, A3) == {"A1": [50, 30], "A3": [100, 60]}
    figure = {"kind": "detail", "title": "階段詳細図", "bbox": (100.0, 100.0, 300.0, 300.0),
              "title_bbox": (100.0, 310.0, 140.0, 314.0)}
    listed = _plan(figure, block + [_word("S=1/50", 150.0, 312.0, A3)], A3)
    assert listed["mm_per_page_point"] == pytest.approx(100 * PT, abs=0.01)       # 表題欄で A1 の 1/50 → A3 で 1/100
    unlisted = _plan(figure, block + [_word("S=1/20", 150.0, 312.0, A3)], A3)
    assert unlisted["mm_per_page_point"] == pytest.approx(40 * PT, abs=0.01)      # A1 と A3 を並べる図面の題は A1 の物
    assert unlisted["scale_confirmed"] is False


def test_title_block_scale_is_a_provisional_default_without_other_clues():
    block = [_word("A1：1/200", 900.0, 800.0, A3, half=6.0), _word("A3：1/400", 900.0, 807.0, A3, half=6.0)]
    figure = {"kind": "elevation", "title": "Y1通軸組図", "bbox": (100.0, 100.0, 500.0, 300.0),
              "title_bbox": (100.0, 310.0, 140.0, 314.0)}
    plan = _plan(figure, block, A3)
    assert plan["mm_per_page_point"] == pytest.approx(400 * PT, abs=0.01)
    assert (plan["scale_basis"], plan["scale_confirmed"], plan["unconfirmed_reason"]) == \
        ("title_block", False, "scale_from_title_block")


def test_title_block_scale_confirms_grid_dimensions_on_the_same_page():
    words = [_word(t, x, 290.0, A3) for t, x in (("X1", 100.0), ("X2", 200.0), ("X3", 300.0))]
    words += [_word("7,200", 150.0, 280.0, A3), _word("7,200", 250.0, 280.0, A3)]     # 7,200 ÷ 100pt ≒ 1/204
    words += [_word("A3：1/200", 900.0, 807.0, A3, half=6.0)]
    figure = {"kind": "elevation", "title": "Y1通軸組図", "bbox": (90.0, 100.0, 310.0, 300.0),
              "title_bbox": (100.0, 310.0, 140.0, 314.0)}
    plan = _plan(figure, words, A3)
    assert (plan["scale_basis"], plan["scale_confirmed"]) == ("title_block_and_grid_dimensions", True)


def _one_shape_reader(**request):
    if request["stage"] == "enumerate":
        return [{"id": "s1"}]
    return [{"id": "s1", "kind": "low_wall", "pixel_bbox": (20, 30, 40, 60)}]


def _pdf(size=A4):
    stream = BytesIO()
    page = canvas.Canvas(stream, pagesize=size, bottomup=0)
    page.rect(40, 100, 30, 20)
    page.save()
    return stream.getvalue()


def test_provisional_title_scale_gives_suggested_dimensions_with_its_reason():
    result = fr.read_section(_pdf((200, 300)), page=1, figure_bbox=(20, 80, 100, 140),
                             grid_crops={"X1": (20, 80, 100, 140)}, mm_per_page_point=10, render_scale=1,
                             rotation=90, scale_confirmed=False, unconfirmed_reason="scale_from_title",
                             visual_reader=_one_shape_reader)
    assert result["candidates"] == []
    question, = result["questions"]
    assert question["reason"] == "scale_from_title"
    assert (question["suggested_thickness_mm"], question["suggested_height_mm"]) == (200, 300)


def test_page_reading_puts_the_scale_conflict_in_the_drawing_queries(tmp_path):
    path = tmp_path / "s.pdf"
    path.write_bytes(_pdf())
    read = asyncio.run(sections.read_page_sections(path, 1, _grid_words() + [_title_scale("S=1/100")],
                                                   visual_reader=lambda **request: [], figures=[GRID_FIGURE]))
    query, = [q for q in read["questions"] if q["reason"] == "scale_conflict"]
    assert query["query"] == "drawing"
    assert "1/100" in query["detail"] and "1/250" in query["detail"]
    assert query["evidence"]["page_bbox"] == GRID_FIGURE["title_bbox"]
    figure, = read["figures"]
    assert figure["written_scale"]["text"] == "S=1/100"
    assert sections.QUESTION_REASONS["scale_conflict"]
