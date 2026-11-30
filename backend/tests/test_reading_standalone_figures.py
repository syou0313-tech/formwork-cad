"""断面図・詳細図・軸組図の頁へ広げる読み（reading/sections.py・figure_reading の図の種類・W5 の (6) の 1）の単体試験。
読取担当は代役（AI は使わない）。"""
import asyncio
from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from src.services.reading import figure_reading as fr
from src.services.reading import estimator_role as role
from src.services.reading import sections

PAGE = (595.0, 842.0)


def _word(text, cx, cy, size=PAGE):
    w, h = size
    return {"text": text, "bbox_2d": [(cx - 2) / w, (cy - 2) / h, (cx + 2) / w, (cy + 2) / h]}


def _elevation_words():
    """横に描いた軸組図: 通り芯の記号は図の下に横一列・その上に通りの間の寸法"""
    words = [_word(t, x, 300.0) for t, x in (("X1", 100.0), ("X2", 200.0), ("X3", 300.0))]
    words += [_word(t, x, 290.0) for t, x in (("6，000", 150.0), ("6，000", 250.0))]
    return words


ELEVATION = {"kind": "elevation", "title": "Y1通り軸組図", "bbox": (90.0, 150.0, 310.0, 295.0)}
DETAIL = {"kind": "detail", "title": "基礎詳細図", "bbox": (350.0, 150.0, 500.0, 295.0)}


def test_elevation_is_cut_per_span_between_grids_with_its_own_scale():
    plan, = sections.plan_page([ELEVATION], _elevation_words(), PAGE, kinds=sections.READ_KINDS)
    assert plan["kind"] == "elevation"
    assert list(plan["grid_crops"]) == ["X1-X2", "X2-X3"]
    # 通りの間 100pt の 5% の余白（柱の面を入れる）・図の高さは全部
    assert plan["grid_crops"]["X1-X2"] == pytest.approx((95.0, 150.0, 205.0, 295.0), abs=0.01)
    assert plan["mm_per_page_point"] == pytest.approx(60.0, abs=0.1)
    assert (plan["scale_basis"], plan["scale_confirmed"]) == ("figure_grid_dimensions", True)
    assert plan["rotation"] == 0


def test_detail_is_read_whole_and_does_not_borrow_another_figures_scale():
    plans = sections.plan_page([ELEVATION, DETAIL], _elevation_words(), PAGE, kinds=sections.READ_KINDS)
    detail, = [p for p in plans if p["kind"] == "detail"]
    assert detail["grid_crops"] == {None: DETAIL["bbox"]}
    # 詳細図は図ごとに縮尺が違う: 同じ頁の軸組図の縮尺を借りない（寸法は人に聞く）
    assert (detail["mm_per_page_point"], detail["scale_confirmed"]) == (None, False)


def test_import_default_reads_sections_only():
    """取込の伏図の頁（既定の種類）は、今まで通り断面だけを読む（詳細図・軸組図を送らない＝費用を変えない）"""
    assert sections.plan_page([ELEVATION, DETAIL], _elevation_words(), PAGE) == []


def _panel_pdf():
    stream = BytesIO()
    page = canvas.Canvas(stream, pagesize=(200, 300), bottomup=0)
    page.rect(40, 100, 30, 20)
    page.save()
    return stream.getvalue()


def _reader(kind):
    def reader(**request):
        if request["stage"] == "enumerate":
            return [{"id": "s1"}]
        return [{"id": "s1", "kind": kind, "pixel_bbox": (20, 20, 50, 40)}]
    return reader


def test_elevation_wall_keeps_its_width_as_length_not_thickness():
    result = fr.read_section(_panel_pdf(), page=1, figure_bbox=(20, 80, 100, 140),
                             grid_crops={"X1-X2": (20, 80, 100, 140)}, mm_per_page_point=10, render_scale=1,
                             figure_kind="elevation", visual_reader=_reader("wall"))
    wall, = result["candidates"]
    assert (wall["kind"], wall["length_mm"], wall["height_mm"]) == ("wall", 300, 200)
    assert "thickness_mm" not in wall
    assert result["figure_kind"] == "elevation"


def test_section_kinds_on_an_elevation_are_asked_not_adopted():
    result = fr.read_section(_panel_pdf(), page=1, figure_bbox=(20, 80, 100, 140),
                             grid_crops={"X1-X2": (20, 80, 100, 140)}, mm_per_page_point=10, render_scale=1,
                             figure_kind="elevation", visual_reader=_reader("low_wall"))
    assert result["candidates"] == []
    question, = result["questions"]
    assert (question["reason"], question["suggested_length_mm"]) == ("kind_unknown", 300)


def test_unknown_figure_kind_is_refused():
    with pytest.raises(ValueError):
        fr.read_section(_panel_pdf(), page=1, figure_bbox=(20, 80, 100, 140), grid_crops={None: (20, 80, 100, 140)},
                        mm_per_page_point=10, figure_kind="plan", visual_reader=_reader("wall"))


# ---- 独立した頁の全体で読む ----

def _title_block(title):
    return [_word("図名", 430.0, 800.0), _word(title, 480.0, 800.0)]


def test_standalone_page_without_a_figure_range_is_read_whole_above_the_title_block():
    figures = [{"kind": "section", "title": "A-A断面図", "bbox": None, "reason": "題の近くに図の塊が無い"},
               {"kind": "untitled", "title": None, "bbox": (50.0, 50.0, 300.0, 300.0)}]
    whole = sections.whole_page_figure(figures, _title_block("A-A断面図"), PAGE)
    assert (whole["kind"], whole["title"], whole["bbox_source"]) == ("section", "A-A断面図", "whole_page")
    x0, y0, x1, y1 = whole["bbox"]
    assert (x0, y0, x1) == (0.0, 0.0, PAGE[0])
    assert 700 < y1 < 800                      # 表題欄の帯を除く


def test_plan_page_is_never_read_whole_as_a_section():
    figures = [{"kind": "section", "title": "A断面", "bbox": None}]
    assert sections.whole_page_figure(figures, _title_block("基礎伏図"), PAGE) is None
    # 題の欄の無い頁: 題の無い塊（伏図かもしれない）があれば決めない
    figures.append({"kind": "untitled", "title": None, "bbox": (50.0, 50.0, 300.0, 300.0)})
    assert sections.whole_page_figure(figures, [_word("A断面", 60, 40)], PAGE) is None


def test_import_reading_keeps_rangeless_figures_as_questions(tmp_path):
    path = tmp_path / "s.pdf"
    path.write_bytes(_panel_pdf())
    figures = [{"kind": "section", "title": "A-A断面図", "bbox": None, "reason": "題の近くに図の塊が無い"}]

    def reader(**request):
        raise AssertionError("取込の既定で頁の全体を送った")

    read = asyncio.run(sections.read_page_sections(path, 1, [_word("A-A断面図", 30, 20, (200, 300))],
                                                   visual_reader=reader, figures=figures))
    assert [q["reason"] for q in read["questions"]] == ["figure_not_read"]


def test_whole_page_reading_sends_the_page_with_its_kind(tmp_path):
    path = tmp_path / "s.pdf"
    path.write_bytes(_panel_pdf())
    figures = [{"kind": "detail", "title": "基礎詳細図", "bbox": None, "reason": "題の近くに図の塊が無い"}]
    seen = []

    def reader(**request):
        seen.append(request)
        return []

    read = asyncio.run(sections.read_page_sections(path, 1, [_word("基礎詳細図", 30, 20, (200, 300))],
                                                   visual_reader=reader, figures=figures,
                                                   kinds=sections.READ_KINDS, whole_page=True))
    assert read["questions"] == []
    figure, = read["figures"]
    assert (figure["kind"], figure["status"], figure["figure_bbox"]) == ("detail", "read", (0.0, 0.0, 200.0, 300.0))
    assert any("頁の全体" in note for note in figure["notes"])
    assert {r["figure_kind"] for r in seen} == {"detail"}


# ---- 実際の AI の読取担当の問い方（代役の service） ----

class _Service:
    def __init__(self):
        self.calls = []

    async def analyze_with_prompt(self, **call):
        self.calls.append(call)
        return {"shapes": []}


@pytest.mark.parametrize("kind,system,expected", [
    ("section", fr.SECTION_SYSTEM, {"low_wall", "upstand", "parapet"}),
    ("detail", fr.DETAIL_SYSTEM, {"low_wall", "upstand", "parapet"}),
    ("elevation", fr.ELEVATION_SYSTEM, {"wall", "opening"}),
])
def test_reader_asks_in_the_figures_own_terms(kind, system, expected):
    service = _Service()
    reader = fr.SectionReader(service)
    base = {"figure_kind": kind, "image": b"png", "image_size": (10, 10), "grid": "X1-X2", "page": 1}
    asyncio.run(reader(stage="enumerate", **base))
    asyncio.run(reader(stage="measure", shapes=[{"id": "s1", "seen": "x"}], **base))
    assert all(call["system_prompt"].startswith(role.head(kind) + system) for call in service.calls)
    enum = set(service.calls[1]["response_schema"]["properties"]["shapes"]["items"]["properties"]["kind"]["enum"])
    assert expected <= enum and {"column", "other", "unknown"} <= enum
    assert not (enum - expected - {"column", "other", "unknown"})
    assert reader.requests[0]["figure_kind"] == kind


def test_elevation_candidate_reads_as_length_in_the_watch_lines():
    entry = {"status": "ok", "figures": [{"status": "read"}],
             "candidates": [{"grid": "X1-X2", "kind": "wall", "length_mm": 6000, "height_mm": 3000,
                             "figure_title": "Y1通り軸組図"}],
             "questions": [{"grid": "X2-X3", "kind": "wall", "reason": "missing_line_support",
                            "suggested_length_mm": 5000, "suggested_height_mm": 2800,
                            "figure_title": "Y1通り軸組図"}]}
    lines = sections.reading_lines(entry)["details"]
    assert lines[0] == "候補（確定前）: Y1通り軸組図の通り X1-X2 に壁 高さ 3000・長さ 6000mm"
    assert lines[1].endswith("（推奨 高さ 2800・長さ 5000mm）")
