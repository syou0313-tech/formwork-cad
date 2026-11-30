"""図ごとの読み（reading/figure_reading.py・W5 の (5)）の単体試験。読取担当は代役（AI は使わない）。"""
from io import BytesIO

import numpy as np
import pytest
from reportlab.pdfgen import canvas

from src.services.reading import figure_reading as fr
from src.services.reading import knowledge


def _pdf(rects, size=(400, 200), crop_box=None):
    stream = BytesIO()
    page = canvas.Canvas(stream, pagesize=size, bottomup=0)
    if crop_box:
        page.setCropBox(crop_box)
    for left, top, right, bottom in rects:
        page.rect(left, top, right - left, bottom - top)
    page.showPage()            # 何も描かない頁も 1 頁として書く
    page.save()
    return stream.getvalue()


# ---- 座標 ----

@pytest.mark.parametrize("scale", [1, 2, 16.6667])
def test_page_and_crop_coordinates_round_trip(scale):
    origin = (123.5, 40.25)
    for point in [(123.5, 40.25), (200.0, 99.0), (130.1, 41.7)]:
        local = fr.page_to_crop_pixel(point, origin, scale)
        assert fr.crop_pixel_to_page(local, origin, scale) == pytest.approx(point)


def test_crop_coordinates_reject_non_positive_scale():
    with pytest.raises(ValueError):
        fr.crop_pixel_to_page((1, 1), (0, 0), 0)


def test_fit_render_scale_stays_within_api_image_limits():
    for width, height in [(50, 40), (190, 110), (842, 595), (2384, 1684)]:
        scale = fr.fit_render_scale(width, height)
        w, h = round(width * scale), round(height * scale)
        assert max(w, h) <= fr.MAX_EDGE_PX
        assert fr.image_tokens(w, h) <= fr.MAX_IMAGE_TOKENS
        # 1dpi 上げると上限を超える（縮めない最大）か、上限の dpi に当たる
        dpi = round(scale * 72)
        if dpi < fr.MAX_RENDER_DPI:
            w2, h2 = round(width * (dpi + 1) / 72), round(height * (dpi + 1) / 72)
            assert max(w2, h2) > fr.MAX_EDGE_PX or fr.image_tokens(w2, h2) > fr.MAX_IMAGE_TOKENS


def test_fit_render_scale_rejects_empty_box():
    with pytest.raises(ValueError):
        fr.fit_render_scale(0, 10)


# ---- 線の裏付け ----

def test_line_support_reads_the_sent_pixels():
    gray = np.full((100, 100), 255, dtype=np.uint8)
    gray[10:60, 20] = 0       # 左の縦線
    gray[10:60, 40] = 0       # 右の縦線
    gray[10, 20:41] = 0       # 上の横線
    coverage = fr.line_support(gray, (20, 10, 40, 59), render_scale=1)
    assert coverage["left"] == pytest.approx(1.0) and coverage["right"] == pytest.approx(1.0)
    assert coverage["top"] == pytest.approx(1.0)
    assert coverage["bottom"] < fr.LINE_COVERAGE
    empty = fr.line_support(gray, (60, 10, 80, 59), render_scale=1)
    assert max(empty.values()) == 0.0


# ---- 読みの仕分け ----

def _read(reader, rects=((40, 20, 60, 80),), crops=None, **options):
    pdf = _pdf(rects)
    return fr.read_section(pdf, page=1, figure_bbox=(0, 0, 400, 200),
                           grid_crops=crops or {"X1": (0, 0, 200, 200)},
                           mm_per_page_point=5, render_scale=1, visual_reader=reader, **options)


def test_wall_with_lines_becomes_derived_candidate_and_column_is_kept_as_excluded():
    def reader(**request):
        assert request["knowledge"] == knowledge.COMMON_KNOWLEDGE
        assert request["knowledge_version"] == knowledge.VERSION
        if request["stage"] == "enumerate":
            return [{"id": "w"}, {"id": "c"}]
        return [{"id": "w", "kind": "low_wall", "pixel_bbox": (40, 20, 60, 80), "symbol": "W12"},
                {"id": "c", "kind": "column", "pixel_bbox": (100, 20, 140, 80)}]

    result = _read(reader, rects=((40, 20, 60, 80), (100, 20, 140, 80)))
    wall, = result["candidates"]
    assert (wall["kind"], wall["state"], wall["thickness_mm"], wall["height_mm"]) == ("low_wall", "derived", 100, 300)
    assert wall["evidence"]["symbol"] == "W12"
    assert {line["edge"] for line in wall["evidence"]["supporting_lines"]} >= {"left", "right"}
    column, = result["excluded"]
    assert column["kind"] == "column" and column["reason"]
    assert result["questions"] == []
    assert result["knowledge"]["version"] == knowledge.VERSION
    assert result["grids"][0]["enumerated"] == 2 and result["grids"][0]["measured"] == 2


def test_unanswered_bad_box_and_failed_grid_become_questions_not_silence():
    def reader(**request):
        if request["grid"] == "X2":
            raise RuntimeError("AI の読取に失敗した")
        if request["stage"] == "enumerate":
            return [{"id": "a"}, {"id": "b"}, {"id": "lost", "seen": "細い縦の形"}]
        return [{"id": "a", "kind": "upstand", "pixel_bbox": (40, 20, 60, 80)},
                {"id": "b", "kind": "upstand", "pixel_bbox": (90, 30, 80, 10)},       # 右が左より小さい
                {"id": "extra", "kind": "unknown", "pixel_bbox": (40, 20, 60, 80)}]   # 挙げていない形

    result = _read(reader, crops={"X1": (0, 0, 200, 200), "X2": (200, 0, 400, 200)})
    reasons = sorted((q["grid"], q["shape_id"], q["reason"]) for q in result["questions"])
    assert reasons == [
        ("X1", "b", "invalid_bbox"), ("X1", "extra", "kind_unknown"), ("X1", "lost", "not_measured"),
        ("X2", None, "reader_failed"),
    ]
    extra = next(q for q in result["questions"] if q["shape_id"] == "extra")
    assert extra["enumerated"] is False and extra["suggested_thickness_mm"] == 100
    lost = next(q for q in result["questions"] if q["shape_id"] == "lost")
    assert lost["evidence"]["seen"] == "細い縦の形"
    assert [g["status"] for g in result["grids"]] == ["ok", "error"]
    assert len(result["candidates"]) == 1


def test_async_reader_and_page_words_in_crop_pixels():
    seen = []

    async def reader(**request):
        seen.append(request)
        return [] if request["stage"] == "enumerate" else pytest.fail("挙げた形が無いのに測りを頼んだ")

    words = [{"text": "X1", "bbox_2d": [0.1, 0.1, 0.15, 0.15]}, {"text": "外", "bbox_2d": [0.9, 0.9, 0.95, 0.95]}]
    result = _read(reader, crops={"X1": (20, 10, 120, 110)}, words=words)
    assert [r["stage"] for r in seen] == ["enumerate"]
    # 頁 400×200pt・割合 0.1 → (40, 20)pt → 切り出しの原点 (20, 10) から (20, 10) 画素
    assert seen[0]["words"] == [["X1", 20, 10, 40, 20]]
    assert result["candidates"] == [] and result["questions"] == []


def test_read_section_rejects_missing_scale():
    with pytest.raises(ValueError):
        fr.read_section(_pdf(()), 1, (0, 0, 10, 10), {}, visual_reader=lambda **r: [], mm_per_page_point=0)


# ---- 実際の AI の読取担当（代役の service） ----

class FakeService:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    async def analyze_with_prompt(self, **kwargs):
        self.calls.append(kwargs)
        return self.answers.pop(0)


def test_section_reader_asks_two_stages_with_shared_knowledge_and_schema():
    service = FakeService([
        {"shapes": [{"id": "s1", "seen": "縦の形"}]},
        {"shapes": [{"id": "s1", "left": 40, "top": 20, "right": 60, "bottom": 80, "kind": "unknown",
                     "symbol": "", "seen": "上が閉じている"}]},
    ])
    reader = fr.SectionReader(service)
    result = _read(reader)
    assert [c["response_schema"] for c in service.calls] == [fr.ENUMERATE_SCHEMA, fr.MEASURE_SCHEMA]
    for call in service.calls:
        assert call["image_data"] and call["use_pro"] is False
        assert f"版 {knowledge.VERSION}" in call["system_prompt"]
    assert '"s1"' in service.calls[1]["user_prompt"]
    question, = result["questions"]
    assert question["reason"] == "kind_unknown" and question["kind"] is None
    assert (question["suggested_thickness_mm"], question["suggested_height_mm"]) == (100, 300)


def test_section_reader_failure_is_a_grid_question():
    reader = fr.SectionReader(FakeService([{"success": False, "error_code": "E_AI_RATE_LIMIT"}]))
    result = _read(reader)
    question, = result["questions"]
    assert question["reason"] == "reader_failed"
    assert "RuntimeError" in result["grids"][0]["reason"]


def test_measure_schema_stays_within_api_grammar_limits():
    from src.services.anthropic_service import normalize_schema, schema_within_api_limits

    for schema in (fr.ENUMERATE_SCHEMA, fr.MEASURE_SCHEMA):
        assert schema_within_api_limits(normalize_schema(schema))



# ---- レビューの指摘（2026-11-28）: 黙って消える・二重に数える・ずれる形 ----

def test_page_size_uses_media_box_like_words_and_render(tmp_path):
    path = tmp_path / "crop.pdf"
    path.write_bytes(_pdf((), size=(400, 200), crop_box=(0, 0, 300, 180)))
    assert fr.page_size_pt(path, 1) == (400, 200)


def test_duplicate_ids_are_never_lost_or_counted_twice():
    def reader(**request):
        if request["stage"] == "enumerate":
            return [{"id": "s1"}, {"id": "s1", "seen": "右の形"}, {"id": ""}]
        assert [s["id"] for s in request["shapes"]] == ["s1", "s1#2", "shape-3"]
        box = (40, 20, 60, 80)
        return [{"id": "s1", "kind": "low_wall", "pixel_bbox": box},
                {"id": "s1#2", "kind": "low_wall", "pixel_bbox": box},
                {"id": "s1#2", "kind": "low_wall", "pixel_bbox": box},
                {"id": "", "kind": "low_wall", "pixel_bbox": box}]

    result = _read(reader)
    assert [c["shape_id"] for c in result["candidates"]] == ["s1"]
    reasons = sorted((q["shape_id"] or "", q["reason"]) for q in result["questions"])
    assert reasons == [("", "missing_id"), ("s1#2", "duplicate_answer"), ("s1#2", "duplicate_answer"),
                       ("shape-3", "not_measured")]
    assert result["grids"][0]["renamed_ids"] == {"s1#2": "s1", "shape-3": ""}


def test_failed_measure_keeps_each_listed_shape():
    def reader(**request):
        if request["stage"] == "enumerate":
            return [{"id": "a", "seen": "腰壁らしい形"}, {"id": "b"}]
        raise RuntimeError("測りの要求に失敗")

    result = _read(reader)
    reasons = sorted((q["shape_id"] or "", q["reason"]) for q in result["questions"])
    assert reasons == [("", "reader_failed"), ("a", "not_measured"), ("b", "not_measured")]
    assert next(q for q in result["questions"] if q["shape_id"] == "a")["evidence"]["seen"] == "腰壁らしい形"


def test_one_line_cannot_support_both_edges_of_a_thin_box():
    def reader(**request):
        if request["stage"] == "enumerate":
            return [{"id": "thin"}, {"id": "zero"}]
        return [{"id": "thin", "kind": "low_wall", "pixel_bbox": (98, 20, 102, 80)},
                {"id": "zero", "kind": "low_wall", "pixel_bbox": (100.4, 20, 100.5, 80)}]

    result = _read(reader, rects=((100, 20, 100, 80),))      # 縦の線 1 本だけ
    assert result["candidates"] == []
    reasons = sorted((q["shape_id"], q["reason"]) for q in result["questions"])
    assert reasons == [("thin", "too_narrow_to_verify"), ("zero", "invalid_bbox")]


def test_bad_crop_and_oversized_image_become_questions_and_other_grids_continue():
    def reader(**request):
        return [] if request["stage"] == "enumerate" else []

    pdf = _pdf(())
    result = fr.read_section(pdf, 1, (0, 0, 400, 200),
                             {"X1": (0, 0, 100), "X2": (0, 0, 200, 200), "X3": (0, 0, 50, 50)},
                             mm_per_page_point=5, render_scale=20, visual_reader=reader)
    statuses = {g["grid"]: g["status"] for g in result["grids"]}
    assert statuses == {"X1": "error", "X2": "error", "X3": "ok"}
    reasons = {q["grid"]: q["reason"] for q in result["questions"]}
    assert reasons == {"X1": "invalid_crop", "X2": "reader_failed"}
    assert "上限" in result["grids"][1]["reason"]


def test_origin_follows_the_rounded_render_offset():
    seen = []

    def reader(**request):
        seen.append(request)
        if request["stage"] == "enumerate":
            return [{"id": "w"}]
        return [{"id": "w", "kind": "low_wall", "pixel_bbox": (0, 0, 40, 120)}]

    pdf = _pdf(((40, 20, 60, 80),))
    result = fr.read_section(pdf, 1, (0, 0, 400, 200), {"X1": (40.3, 20.3, 140, 100)},
                             mm_per_page_point=5, render_scale=2, visual_reader=reader)
    item = (result["candidates"] + result["questions"])[0]
    # pdftoppm は round(40.3×2)=81・round(20.3×2)=41 の画素から切るので、原点は 40.5・20.5pt
    assert item["evidence"]["page_bbox"][:2] == (40.5, 20.5)


# ---- 図から計った寸法を言い切る細かさ（ER-DRW-43・板 T-M0） ----

def test_drawn_precision_boundary_is_two_pixels_within_ten_mm():
    assert fr.drawn_precise(5.0) is True          # 2 画素 = 10mm（上限ちょうど）は言い切る
    assert fr.drawn_precise(5.01) is False
    assert fr.drawn_precise(13.9) is False        # 1/400 の断面図を 10 倍で送った細かさ（岐阜の A-A' 断面図）
    assert fr.drawn_precise(None) is False


def test_confirmed_scale_but_coarse_drawing_gives_provisional_question_not_candidate():
    def reader(**request):
        if request["stage"] == "enumerate":
            return [{"id": "w"}]
        return [{"id": "w", "kind": "low_wall", "pixel_bbox": (40, 20, 60, 80)}]

    pdf = _pdf(((40, 20, 60, 80),))
    result = fr.read_section(pdf, page=1, figure_bbox=(0, 0, 400, 200), grid_crops={"X1": (0, 0, 200, 200)},
                             mm_per_page_point=6, render_scale=1, visual_reader=reader)
    assert result["candidates"] == []
    question, = result["questions"]
    assert question["reason"] == "drawn_too_coarse"
    # 寸法は捨てず、仮の推奨として残す（決定 22）。根拠の枠と線の裏付けもそのまま
    assert (question["suggested_thickness_mm"], question["suggested_height_mm"]) == (120, 360)
    assert question["mm_per_pixel"] == 6.0
    assert {line["edge"] for line in question["evidence"]["supporting_lines"]} >= {"left", "right"}


def test_section_reader_failure_keeps_the_failure_wording_for_diagnosis():
    reader = fr.SectionReader(FakeService([{"success": False, "error_code": "E_AI_PARSE",
                                            "error": "AI応答が図面データの形式に一致しません。再試行してください"}]))
    result = _read(reader)
    grid, = result["grids"]
    assert grid["status"] == "error" and grid["reason"] == "読めなかった（RuntimeError）"
    assert "E_AI_PARSE" in grid["error"] and "形式に一致しません" in grid["error"]
