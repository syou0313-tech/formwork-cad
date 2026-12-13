"""伏図の断面の題と文字位置を、合成の文字だけで確かめる。"""

from io import BytesIO

import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from src.services.watches import drawing_words as w


def _word(text, x, y, width=0.01, height=0.01):
    return {"text": text, "bbox_2d": [x, y, x + width, y + height]}


def test_section_markers_in_either_order_have_one_spelling():
    assert w.section_views([
        "Ａ − Ａ′ 断面図", "Ａ断面", "1-1断面", "断面図１－１′", "断面１２―１２", "Ｂ‐Ｂ’断面図",
        "断面　Ｃ〜Ｃ", "Ｄ断面", "3－3断面 S=1/30",
    ]) == ["A-A", "1-1", "12-12", "B-B", "C-C", "D-D", "3-3"]


@pytest.mark.parametrize("text", [
    "A-B断面", "1-2断面", "R1-1断面", "S-1-1断面図", "図番1-1断面", "A-A断面寸法",
    "A断面積", "S断面表", "1-1断面リスト", "1-1断面図一覧", "1-1断面図を参照",
    "断面図1-12", "断面1-1×300", "100-100断面", "A-A断面性能", "断面図1-1表", "1断面",
])
def test_symbols_and_numbers_outside_headings_are_not_evidence(text):
    assert w.section_views([text]) == []
    assert "section_views" not in w.page_record([_word(text, .1, .1, .12)])


def test_horizontal_fragments_pin_only_the_words_of_the_heading():
    words = [_word("断", .14, .1), _word("面図", .15, .1, .02), _word("１−１", .10, .1, .04),
             _word("縮尺", .17, .1, .03), _word("1/50", .20, .1, .04)]
    p = w.page_record(words)
    assert p["section_views"] == ["1-1"]
    assert p["section_view_boxes"] == [{"view": "1-1", "bbox_2d": [.1, .1, .17, .11]}]


def test_pdf_words_keep_the_title_between_sheet_id_and_scale_and_read_vertical_glyphs():
    font = "HeiseiMin-W3"
    pdfmetrics.registerFont(UnicodeCIDFont(font))
    buf = BytesIO()
    canvas = Canvas(buf, pagesize=(600, 800))
    canvas.setFont(font, 12)
    canvas.drawString(60, 700, "S-01 A-A断面図")
    canvas.drawString(60, 660, "断面図 1-1 S=1/50")
    canvas.drawString(60, 620, "３－３断面表")
    for i, glyph in enumerate("Ｂ―Ｂ′断面図"):
        canvas.drawString(430, 650 - i * 14, glyph)
    canvas.showPage()
    canvas.save()
    words = w.document_words(buf.getvalue(), 1)[1]
    p = w.page_record(words)
    assert set(p["section_views"]) == {"A-A", "B-B", "1-1"}
    markers = {item["view"]: item["bbox_2d"] for item in p["section_view_boxes"]}
    assert markers["A-A"][0] > .135   # 左にある図番は含めない
    assert markers["1-1"][2] < .196  # 右にある縮尺は含めない
    assert markers["B-B"][0] > .70 and markers["B-B"][3] - markers["B-B"][1] > .10


def test_scale_and_drawing_number_are_separate_from_the_title():
    assert w.section_views(["S-01 A-A断面図", "断面図 1-1 S=1/50", "断面 Ｂ’－Ｂ′ １：１００"]) == [
        "A-A", "1-1", "B-B",
    ]


def test_vertical_letters_keep_order_and_exclude_the_next_column():
    words = [_word(c, .3, .1 + .012 * i) for i, c in enumerate("Ａ−Ａ′断面")]
    words.extend([_word("２－２", .34, .1), _word("断面表", .34, .112), _word("１－１", .5, .5)])
    p = w.page_record(list(reversed(words)))
    assert p["section_views"] == ["A-A"]
    assert p["section_view_boxes"] == [{"view": "A-A", "bbox_2d": [.3, .1, .31, .17]}]


def test_do_not_join_far_apart_tokens_or_infer_from_a_number_alone():
    assert "section_views" not in w.page_record([
        _word("Ｂ", .25, .1), _word("断面", .25, .4), _word("１−１", .6, .6), _word("断面", .7, .6),
    ])


def test_two_occurrences_have_two_boxes_but_one_view():
    p = w.page_record([_word("A-A断面図", .2, .1, .1), _word("断面Ａ－Ａ", .2, .6, .08)])
    assert p["section_views"] == ["A-A"]
    assert p["section_view_boxes"] == [
        {"view": "A-A", "bbox_2d": [.2, .1, .3, .11]},
        {"view": "A-A", "bbox_2d": [.2, .6, .28, .61]},
    ]


def test_unusable_coordinates_keep_the_title_without_a_marker():
    p = w.page_record([_word("A-A断面図", .96, .1, .1), _word("B-B断面図", .4, .65, 0)])
    assert p["section_views"] == ["A-A", "B-B"]
    assert "section_view_boxes" not in p


def test_both_limits_report_omissions():
    p = w.page_record([_word("1-1断面", .3, .01 + .03 * i, .08) for i in range(30)])
    assert len(p["section_view_boxes"]) == 24
    assert p["section_view_boxes_omitted"] == 6
    many = w.page_record([_word(f"{n}-{n}断面", .3, .03 * n, .08) for n in range(1, 16)])
    assert len(many["section_views"]) == 12 and many["section_views_omitted"] == 3
    assert all(box["view"] in many["section_views"] for box in many["section_view_boxes"])


def test_reread_older_relevant_records_once_without_invalidating_the_old_views(monkeypatch):
    monkeypatch.setattr(w, "document_words", lambda *args: {1: [_word("Ａ―Ａ′断面図", .2, .3, .1)]})
    monkeypatch.setattr(w, "read_figures", lambda *args: {})
    current = w.read_drawing(b"", 1)
    assert current["section_views_reader"] == 1 and current["section_heading_reader"] == w.SECTION_HEADING_READER
    assert not w.section_views_stale(current)
    old = {k: v for k, v in current.items() if k != "section_heading_reader"}
    assert w.section_views_stale(old)
    plans = [{"page": 1, "role": "FLOOR_PLAN"}]
    assert w.section_views_stale({**old, "pages": {}}, plans)
    assert not w.section_views_stale(current, plans)
    assert w.section_views_stale({**old, "pages": {"1": {"title": "基礎伏図"}}})
    assert w.section_views_stale({**old, "pages": {}, "figures": {"1": {"rows": [["section", "1-1断面図", None]]}}})
    assert not w.section_views_stale({**old, "pages": {"1": {"title": "鉄筋表"}}})
    drawing = {"id": "d", "content_sha256": "current"}
    settings = {w.SETTING_WORDS: {"d": {**old, "version": w.WORDS_VERSION, "sha256": "current"}}}
    kept = w.current_records([drawing], settings)[0]
    assert kept["d"]["pages"]["1"]["section_views"] == ["A-A"]
    assert w.current_records([{**drawing, "content_sha256": "different"}], settings)[0] == {}
