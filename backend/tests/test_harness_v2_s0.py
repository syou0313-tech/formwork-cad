"""読取のハーネス v2 の S0「受付と実寸化」（板 T-V2-S0・決定 30）。手ごと（0-1〜0-10）に、AI を呼ばずに確かめる。"""
import io
from pathlib import Path

import pytest

from src.services.harness_v2 import gates
from src.services.harness_v2 import s0_intake as s0

PT_MM = s0.PT_MM


def _pdf(draw, pages=1, size=(1191.0, 842.0)) -> bytes:
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=size)
    for page in range(1, pages + 1):
        draw(pdf, page, size)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


# ---------------------------------------------------------------- 0-1 受付
def test_receive_ledger_paper_and_duplicates():
    content = _pdf(lambda pdf, page, size: pdf.line(10, 10, 100, 10), pages=2)
    result = s0.receive([("a.pdf", content), ("copy.pdf", content)])
    assert len(result["files"]) == 1
    entry = result["files"][0]
    assert entry["pages"] == 2 and entry["paper_mm"][0]["paper"] == "A3"
    assert entry["paper_mm"][0]["width"] == pytest.approx(420.2, abs=0.5)
    assert result["duplicates"] == [{"file": "copy.pdf", "same_as": "a.pdf"}]
    assert not result["questions"]


def test_receive_broken_file_becomes_a_question():
    result = s0.receive([("broken.pdf", b"%PDF-1.4 this is not a pdf"), ("memo.txt", b"hello")])
    assert [f["broken"] for f in result["files"]] == [True, True]
    assert len(result["questions"]) == 2 and all(q["種類"] == "壊れたファイル" for q in result["questions"])
    assert all(r["状態"] == "不明" and r["問いの番号"] for r in result["records"])


def test_input_kind():
    assert s0.input_kind("x.pdf", b"%PDF-1.7\n") == "pdf"
    assert s0.input_kind("x.jww", b"\x00\x01") == "jww"
    assert s0.input_kind("x.bin", b"JwwData.rest") == "jww"
    assert s0.input_kind("x.png", b"\x89PNG") == "other"


# ---------------------------------------------------------------- 0-2 種類
def test_classify_page_kinds():
    assert s0.classify_page(500, 300, 0.0) == {"kind": "cad_pdf", "mixed": False, "reason": "線・文字のデータ入り"}
    assert s0.classify_page(0, 0, 0.95)["kind"] == "image_only"
    assert s0.classify_page(0, 0, 0.0)["kind"] == "image_only"
    # 読み取りの文字の層があるスキャン（線が無く画像が頁を覆う）も画像だけ
    assert s0.classify_page(0, 2000, 0.98)["kind"] == "image_only"
    # 線が 1 本でもあれば線を落とさない: 画像が頁の大半を覆っても混ざる頁（線は本線・画像の部分は 0-4・監査 T-V2-S0c-A 11）
    for lines, share in ((1, 0.5), (4, 0.98)):
        kind = s0.classify_page(lines, 2000, share)
        assert kind["kind"] == "cad_pdf" and kind["mixed"] is True, (lines, share)
    mixed = s0.classify_page(800, 100, 0.2)
    assert mixed["kind"] == "cad_pdf" and mixed["mixed"] is True


# ---------------------------------------------------------------- 0-3 取り出し
SVG = """<?xml version="1.0"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 200 100">
<defs><path id="glyph" d="M 0 0 L 5 5"/></defs>
<g transform="matrix(2,0,0,2,0,0)">
<path d="M 1 1 L 11 1" stroke="rgb(100%,0%,0%)" stroke-width="0.5" fill="none"/>
</g>
<path d="M 0 50 L 50 50 L 50 60" stroke="#000" stroke-dasharray="3,1" fill="none"/>
<path d="M 60 60 L 70 60 L 70 70 Z" fill="#000" stroke="none"/>
<image x="100" y="0" width="50" height="40" xlink:href="data:"/>
</svg>"""


def test_scan_page_svg_lines_fills_images(tmp_path):
    path = tmp_path / "p.svg"
    path.write_text(SVG, encoding="utf-8")
    raw = s0.scan_page_svg(path, 1)
    assert raw.size == (200.0, 100.0)
    first = raw.segments[0]
    assert first[:4] == (2.0, 2.0, 22.0, 2.0) and first[4] == 1.0 and first[5] is False and first[6] == "rgb(100%,0%,0%)"
    assert [s[5] for s in raw.segments[1:]] == [True, True]
    assert len(raw.segments) == 3                     # defs の中の形は線にしない
    assert raw.fills[0][0] == (60.0, 60.0, 70.0, 70.0)
    assert raw.images == [(100.0, 0.0, 150.0, 40.0)]
    assert raw.image_share() == pytest.approx(2000 / 20000)


def test_words_in_pt_direction_and_size():
    words = s0.words_in_pt([{"text": "3,600", "bbox_2d": [0.1, 0.1, 0.2, 0.12]},
                            {"text": "4500", "bbox_2d": [0.5, 0.2, 0.51, 0.3]}], (1000.0, 500.0))
    assert words[0]["dir"] == "h" and words[0]["size"] == pytest.approx(10.0)
    assert words[1]["dir"] == "v" and words[1]["size"] == pytest.approx(10.0)


# ---------------------------------------------------------------- 0-5 縮尺
def _dimension_chain(raw: s0.PageRaw, values, scale: int, x0=100.0, y=300.0, text_h=7.0, axis="h"):
    """寸法の連なり（線・両端の斜めの印・数字）を足す。scale は頁の上の 1/N"""
    k = scale * PT_MM
    x = x0
    marks = [x]
    for value in values:
        x += value / k
        marks.append(x)
    def put(a, b, c, d):
        raw.segments.append((a, b, c, d, 0.25, False, "#000") if axis == "h" else (b, a, d, c, 0.25, False, "#000"))
    put(x0, y, x, y)
    for m in marks:
        put(m - 2, y + 2, m + 2, y - 2)          # 斜めの印
        put(m, y - 15, m, y + 4)                 # 寸法の補助線
    for (a, b), value in zip(zip(marks, marks[1:]), values):
        text = f"{value:,}"
        width = len(text) * text_h * 0.55
        cx = (a + b) / 2
        box = [cx - width / 2, y - text_h - 1.5, cx + width / 2, y - 1.5]
        if axis == "v":
            box = [box[1], box[0], box[3], box[2]]
        raw.words.append({"text": text, "bbox": box, "dir": axis, "size": text_h})


def test_dimension_pairs_read_the_scale_both_directions():
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    _dimension_chain(raw, [3600, 3600, 4500], 100)
    _dimension_chain(raw, [6000, 2400], 100, x0=150, y=900, axis="v")
    pairs = s0.dimension_pairs(raw)
    assert sorted(p["value"] for p in pairs) == [2400, 3600, 3600, 4500, 6000]
    assert {p["axis"] for p in pairs} == {"h", "v"}
    for pair in pairs:
        assert pair["mm_per_pt"] == pytest.approx(100 * PT_MM, rel=0.002)


def test_dimension_stop_circles_take_precedence_over_interior_crossings():
    raw = s0.PageRaw(page=1, size=(60, 70))
    raw.words = [{"text": "1000", "bbox": [17, 18, 23, 20], "dir": "h", "size": 2}]
    raw.segments = [(10, 20, 30, 20, 0.06, False, "#000"),
                    (16, 17, 16, 23, 0.06, False, "#000"), (24, 17, 24, 23, 0.06, False, "#000")]
    for x in (10, 30):
        points = [(x - 0.2, 20), (x, 19.8), (x + 0.2, 20), (x, 20.2)]
        raw.curves.extend((p, p, q, q, 0.06, False, "#000") for p, q in zip(points, points[1:] + points[:1]))
    pairs = s0.dimension_pairs(raw)
    assert [pair["span_pt"] for pair in pairs] == [20]
    assert pairs[0]["端の出どころ"] == "寸法線の両端の丸"


def test_polygon_stop_centers_recover_trimmed_dimension_line_ends():
    raw = s0.PageRaw(page=1, size=(60, 70))
    raw.words = [{"text": "1000", "bbox": [17, 18, 23, 20], "dir": "h", "size": 2}]
    raw.segments = [(10.8, 20, 29.2, 20, 0.2, False, "#000"),
                    (16, 17, 16, 23, 0.2, False, "#000"), (24, 17, 24, 23, 0.2, False, "#000")]
    for x in (10, 30):
        ring = [(x + dx, 20 + dy) for dx, dy in
                ((-0.4, 0), (-0.3, -0.3), (0, -0.4), (0.3, -0.3),
                 (0.4, 0), (0.3, 0.3), (0, 0.4), (-0.3, 0.3))]
        raw.segments.extend((*a, *b, 0.2, False, "#000") for a, b in zip(ring, ring[1:] + ring[:1]))
    pairs = s0.dimension_pairs(raw)
    assert [pair["span_pt"] for pair in pairs] == [20]
    assert pairs[0]["端の出どころ"] == "寸法線の両端の丸"


def test_marked_dimension_number_is_not_attached_to_another_intervals_long_span():
    raw = s0.PageRaw(page=1, size=(115, 45))
    raw.words = [{"text": "1000", "bbox": [17, 18, 23, 20], "dir": "h", "size": 2}]
    for left, right, y in [(10, 100, 20), (10, 30, 21)]:
        raw.segments.append((left, y, right, y, 0.06, False, "#000"))
        for x in (left, right):
            points = [(x - 0.2, y), (x, y - 0.2), (x + 0.2, y), (x, y + 0.2)]
            raw.curves.extend((p, p, q, q, 0.06, False, "#000") for p, q in zip(points, points[1:] + points[:1]))
    pairs = s0.dimension_pairs(raw)
    assert [pair["span_pt"] for pair in pairs] == [20]


def test_tick_drawn_as_two_lines_is_one_mark():
    """1 つの印が 2 本の線で描かれ、寸法線と 2 か所で交わる形（岐阜の伏図）。間の中ほどを印にする"""
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    k = 400 * PT_MM
    xs = [100.0, 100.0 + 8400 / k, 100.0 + 2 * 8400 / k]
    raw.segments.append((xs[0] - 5, 300.0, xs[-1] + 5, 300.0, 0.2, False, "#000"))
    for x in xs:
        raw.segments.append((x - 0.42 - 1, 301.0, x - 0.42 + 1, 299.0, 0.2, False, "#000"))
        raw.segments.append((x + 0.42 - 1, 301.0, x + 0.42 + 1, 299.0, 0.2, False, "#000"))
    for a, b in zip(xs, xs[1:]):
        raw.words.append({"text": "8,400", "bbox": [(a + b) / 2 - 7, 294.0, (a + b) / 2 + 7, 298.5], "dir": "h", "size": 4.5})
    pairs = s0.dimension_pairs(raw)
    assert len(pairs) == 2
    assert all(p["mm_per_pt"] == pytest.approx(k, rel=0.002) for p in pairs)
    assert s0.merge_marks([1.0, 1.8, 5.0], 1.0) == [1.4, 5.0]


def _pairs(values_spans):
    return [{"value": v, "span_pt": s, "mm_per_pt": v / s, "line": [0, 0, s, 0]} for v, s in values_spans]


def test_decide_scale_needs_two_routes():
    k = 100 * PT_MM
    pairs = _pairs([(3600, 3600 / k), (4500, 4500 / k), (6000, 6000 / k), (900, 900 / k + 0.2)])
    note = [{"mm_per_pt": k, "text": "1/100"}]
    decided = s0.decide_scale(pairs, note)
    assert decided["state"] == "確定" and decided["basis"] == "寸法の対と表記"
    assert decided["mm_per_pt"] == pytest.approx(k, rel=0.002)
    # 表記と 3% より離れる → 不明（取り違えの恐れ・人に聞く）
    assert s0.decide_scale(pairs, [{"mm_per_pt": 2 * k, "text": "1/200"}])["state"] == "不明"
    # 表記が無い → 同じ頁のほかの図と照らす
    assert s0.decide_scale(pairs, [])["state"] == "不明"
    assert s0.decide_scale(pairs, [], [k * 1.01])["basis"] == "寸法の対と同じ頁のほかの図"
    # 表記だけでは決めない（D2）
    assert s0.decide_scale([], note)["state"] == "不明"


def test_decide_scale_few_pairs_with_notation_and_table_repeats():
    k = 50 * PT_MM
    one = _pairs([(1200, 1200 / k)])
    one[0]["grid"] = True                              # ① は通り芯間の寸法（監査 T-V2-S0c-A 15）
    assert s0.decide_scale(one, [{"mm_per_pt": k, "text": "1/50"}])["basis"] == "寸法の対（少ない）と表記"
    # 表の同じ数字の繰り返しは「多数」にしない（違う数字の数で数える）
    repeats = _pairs([(600, 30.0)] * 12)
    cluster = s0.scale_clusters(repeats)[0]
    assert cluster["pairs"] == 12 and cluster["values"] == 1
    assert s0.decide_scale(repeats, [])["state"] == "不明"


def test_fitted_ratio_trusts_long_lines():
    k = 250 * PT_MM
    # 短い線は印の太さぶん短く読める（長さによらない一定の誤り）
    pairs = _pairs([(9000, 9000 / k), (8500, 8500 / k), (800, 800 / k - 0.25), (450, 450 / k - 0.25),
                    (250, 250 / k - 0.25), (400, 400 / k - 0.25)])
    assert s0.fitted_ratio(pairs) == pytest.approx(k, rel=0.005)


def test_notation_values_paper_and_slope():
    words = [{"text": "A1：1/200"}, {"text": "S=1:50"}, {"text": "水勾配1/100"}]
    found = s0.notation_values(words, "A3", 420.0, "A1")
    values = sorted(round(v["mm_per_pt"] / PT_MM) for v in found)
    assert values == [100, 400]                        # A1 の 1/200 と 1/50 を A3 の頁へ（2 倍）。勾配は除く
    assert s0.original_paper_of([{"text": "A1：1/200"}, {"text": "A3：1/400"}], "A3") == "A1"
    # 通り芯の記号（YA2・XA4）を紙の名前に取らない
    assert s0.original_paper_of([{"text": "YA2"}, {"text": "XA4"}, {"text": "A1"}], "A3") == "A1"
    same = s0.notation_values([{"text": "A3：1/400"}], "A3", 420.0, "A1")
    assert round(same[0]["mm_per_pt"] / PT_MM) == 400


# ---------------------------------------------------------------- 0-7 実寸化
def test_check_actual_marks_and_back_to_question():
    k = 100 * PT_MM
    good = _pairs([(3600, 3600 / k), (4500, 4500 / k), (6000, 6000 / k)])
    bad = _pairs([(2000, 2000 / k + 3)])
    marked = s0.check_actual(good + bad, k)
    assert marked["mismatched"] == 1 and not marked["back_to_question"]
    assert marked["marks"][0]["value"] == 2000
    back = s0.check_actual(good[:1] + _pairs([(2000, 25.0), (1000, 40.0)]), k)
    assert back["back_to_question"]


@pytest.mark.parametrize(
    ("grid_count", "bad_count", "bad_grid", "result"),
    [(3, 3, False, "印"), (2, 3, False, "保留"), (3, 3, True, "保留"),
     (3, 4, False, "戻す"), (2, 2, False, "印")],
)
def test_actual_keeps_confirmed_grid_scale_only_when_minority_mismatches_are_off_grid(
    grid_count, bad_count, bad_grid, result,
):
    k = 100.0
    pairs = _pairs([(1000, 10.0)] * (8 - bad_count) + [(1300, 10.0)] * bad_count)
    axes = []
    for i, pair in enumerate(pairs):
        pair["axis"] = "h"
        pair["line"] = [i * 12, 0, i * 12 + 10, 0]
        if i < grid_count or (bad_grid and i == len(pairs) - 1):
            axes.extend([(i * 12, f"left-{i}"), (i * 12 + 10, f"right-{i}")])
    check = s0.check_actual(pairs, k, grid_axes={"h": axes})
    assert check["result"] == result
    assert check["mismatched"] == len(check["合わない線"]) == bad_count
    assert check["通り芯間の寸法"] == {"箇所": grid_count + int(bad_grid), "不一致": int(bad_grid)}
    if result == "印":
        assert len(check["marks"]) == bad_count
        assert all(mark["採る値_mm"] == 1300 and mark["検算の手"] == "9-1" for mark in check["marks"])
        assert all(mark["actual_mm"] == 1000 for mark in check["marks"])


def test_stacked_copies_of_a_grid_dimension_do_not_count_as_three_intervals():
    pairs = [
        {**p, "axis": "h", "line": [0, i, 10, i], "grid": True}
        for i, p in enumerate(_pairs([(1000, 10.0)] * 5))
    ]
    check = s0.check_actual(pairs + _pairs([(1300, 10.0)] * 3), 100,
                            grid_axes={"h": [(0, "X1"), (10, "X2")]})
    assert check["result"] == "保留"
    assert check["通り芯間の寸法"]["箇所"] == 1


def test_remote_number_matched_by_the_fallback_is_not_grid_evidence():
    pairs = [
        {**p, "axis": "h", "line": [0, i, 10, i], "text_bbox": [2, i - 1, 8, i]}
        for i, p in enumerate(_pairs([(1000, 10.0), (1300, 10.0)]))
    ]
    pairs[1]["text_bbox"] = [2, -4, 8, -3]
    check = s0.check_actual(pairs, 100, grid_axes={"h": [(0, "X1"), (10, "X2")]})
    assert check["mismatched"] == 1
    assert check["通り芯間の寸法"] == {"箇所": 1, "不一致": 0}


@pytest.mark.parametrize(("box", "bad_grid"), [([8, 0, 9, 1], 0), ([4, 0, 6, 1], 1)])
def test_grid_marks_keep_uncentered_duplicate_as_a_local_mismatch(box, bad_grid):
    matching, other = _pairs([(1000, 10.0), (1300, 10.0)])
    matching.update({"axis": "h", "text_bbox": [4, -1, 6, 0]})
    other.update({"axis": "h", "line": [0, 1, 10, 1], "text_bbox": box})
    check = s0.check_actual([matching, other], 100, grid_axes={"h": [(0, "X1"), (10, "X2")]})
    assert check["mismatched"] == 1
    assert check["通り芯間の寸法"] == {"箇所": 1, "不一致": bad_grid}
    assert s0.check_actual([other], 100, grid_axes={"h": [(0, "X1"), (10, "X2")]})["通り芯間の寸法"]["不一致"] == 1


def test_to_actual_converts_inside_the_figure_only():
    raw = s0.PageRaw(page=1, size=(100.0, 100.0))
    raw.segments = [(10, 10, 20, 10, 0.5, False, "#000"), (90, 90, 95, 90, 0.5, False, "#000")]
    raw.words = [{"text": "X1", "bbox": [10, 12, 14, 16], "dir": "h", "size": 4}]
    data = s0.to_actual(raw, (0, 0, 50, 50), 10.0)
    assert data["lines"] == [[100.0, 100.0, 200.0, 100.0, round(0.5 * PT_MM, 3), False, "#000"]]
    assert data["texts"][0]["bbox_mm"] == [100.0, 120.0, 140.0, 160.0]


# ---------------------------------------------------------------- 0-9 唯一の正
def test_save_truth_retries_once_then_stops(tmp_path):
    truth = {"source_sha256": "ab" * 32, "pages": [{"page": 1}]}
    saved = s0.save_truth(truth, tmp_path)
    assert s0.load_truth(Path(saved["path"])) == truth
    calls = []

    def flaky(path, data):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("disk")
        path.write_bytes(data)

    assert s0.save_truth(truth, tmp_path / "again", writer=flaky)["bytes"] > 0 and len(calls) == 2

    def broken(path, data):
        raise OSError("disk full")

    with pytest.raises(s0.S0Stop):
        s0.save_truth(truth, tmp_path / "never", writer=broken)


def test_export_check_pdf_is_written_from_the_truth(tmp_path):
    truth = {"pages": [{"page": 1, "size_pt": [200.0, 100.0], "figures": [
        {"number": "f1", "mm_per_pt": 10.0, "scale_on_page": 28, "bbox_pt": [0, 0, 100, 100],
         "data": {"lines": [[100.0, 100.0, 500.0, 100.0, 0.1, False, "#000"]]}}]}]}
    out = s0.export_check_pdf(truth, 1, tmp_path / "check.pdf")
    assert out.read_bytes().startswith(b"%PDF")


# ---------------------------------------------------------------- 0-10 記録
def test_records_have_all_fields():
    record = s0.make_record("n1", "対象", None, "不明", "線", [], "")
    filled, missing = s0.complete_record(record)
    assert set(s0.RECORD_KEYS) <= set(filled)
    assert filled["値"] == "不明" and filled["決まり"] == ["不明"] and filled["理由"] == "不明"
    assert filled["根拠の位置"]["頁"] == "不明"
    assert {"値", "決まり", "理由", "根拠の位置"} <= set(missing)
    with pytest.raises(ValueError):
        s0.make_record("n2", "対象", 1, "たぶん", "線", ["D2"], "x")


def test_module_does_not_call_ai():
    source = Path(s0.__file__).read_text(encoding="utf-8")
    for word in ("anthropic", "gemini", "analyze_with_prompt", "generate_content"):
        assert word not in source


# ---------------------------------------------------------------- 全体（実際の PDF・pdftocairo・pdftotext・図の検出）
def _plan_page(pdf, page, size):
    """頁 1: 1/100 の伏図（通り芯の寸法の連なり 2 本・表記 S=1:100）。頁 2: 画像だけ（スキャン）"""
    width, height = size
    if page == 2:
        from reportlab.lib.utils import ImageReader
        from PIL import Image

        image = Image.new("L", (400, 280), 200)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        pdf.drawImage(ImageReader(io.BytesIO(buffer.getvalue())), 0, 0, width=width, height=height)
        return
    k = 100 * PT_MM
    spans = [3600, 3600, 4500, 6000]
    xs = [200.0]
    for value in spans:
        xs.append(xs[-1] + value / k)
    top, bottom = height - 250, height - 250 - 12000 / k
    pdf.setLineWidth(0.7)
    for x in xs:
        pdf.line(x, bottom - 10, x, top + 40)
    for y in (bottom, top - 6000 / k, top):
        pdf.line(xs[0] - 10, y, xs[-1] + 10, y)
    pdf.setLineWidth(0.25)
    line_y = top + 30
    pdf.line(xs[0], line_y, xs[-1], line_y)
    pdf.setFont("Helvetica", 7)
    for a, b, value in zip(xs, xs[1:], spans):
        pdf.line(a - 2, line_y - 2, a + 2, line_y + 2)
        pdf.drawCentredString((a + b) / 2, line_y + 2, f"{value:,}")
    pdf.line(xs[-1] - 2, line_y - 2, xs[-1] + 2, line_y + 2)
    ys = [bottom, top - 6000 / k, top]
    line_x = xs[0] - 30
    pdf.line(line_x, ys[0], line_x, ys[-1])
    for y in ys:
        pdf.line(line_x - 2, y - 2, line_x + 2, y + 2)
        pdf.line(line_x - 6, y, xs[0], y)
    for a, b, value in zip(ys, ys[1:], [6000, 6000]):
        pdf.saveState()
        pdf.translate(line_x - 2, (a + b) / 2)
        pdf.rotate(90)
        pdf.drawCentredString(0, 0, f"{value:,}")
        pdf.restoreState()
    pdf.setFont("Helvetica", 10)
    pdf.drawString(xs[0] + 10, bottom + 10, "S=1:100")      # 図の中の表記（図の外の表記は借りない・監査 T-V2-S0c-A 3）


def test_run_document_end_to_end_without_ai(tmp_path):
    content = _pdf(_plan_page, pages=2)
    received = s0.receive([("plan.pdf", content), ("old.jww", b"JwwData.x")])
    entry = received["files"][0]
    result = s0.run_document("plan.pdf", content, out_dir=tmp_path, entry=entry)
    summary = result["summary"]
    assert summary["ai_calls"] == 0 and summary["cad_pdf"] == 1 and summary["image_only"] == 1
    scales = [s["scale_on_page"] for s in summary["scales"]]
    assert 100 in scales, result["questions"]
    figure = next(f for p in result["truth"]["pages"] for f in p["figures"] if f.get("scale_on_page") == 100)
    assert figure["data"]["lines"] and figure["basis"].startswith("寸法の対")
    # 版 2: S1 の 1-3 が使う、図ごとの寸法の比の群・図の中の表記と、頁の図枠の表記
    assert figure["clusters"] and abs(figure["clusters"][0]["mm_per_pt"] - figure["mm_per_pt"]) < 0.05 * figure["mm_per_pt"]
    assert "own_notes" in figure
    page_truth = next(p for p in result["truth"]["pages"] if figure in p["figures"])
    assert "sheet_notes" in page_truth and "original_paper" in page_truth
    # 版 3（D56）: 線の図を持たない塊は図に数えず blocks へ。縮尺の問いは頁ごとにまとめ、閉じる図を持つ
    assert "blocks" in page_truth and "split" in page_truth
    assert all(q.get("図") for q in result["questions"] if q["種類"] == "縮尺")
    scan = [q for q in result["questions"] if q["種類"] == "画像だけの頁"]
    assert len(scan) == 1 and "#p2" in scan[0]["対象"]
    assert all(set(s0.RECORD_KEYS) <= set(r) for r in result["records"])
    assert all(r["状態"] in s0.STATES for r in result["records"])
    assert s0.load_truth(Path(result["saved"]["path"]))["source_sha256"] == entry["sha256"]
    jww = s0.run_document("old.jww", b"JwwData.x", entry=received["files"][1])
    assert jww["questions"][0]["種類"] == "JWW" and jww["truth"] is None


def test_answer_scale_closes_the_question_and_replaces_the_record():
    record = s0.make_record("S0-x-p1-f2-scale", "図 2 の縮尺", None, "不明", "線", ["D2"], "対が無い",
                            page="a.pdf#p1", question="Q-S0-x-p1-f2-scale")
    result = {"questions": [s0.question("Q-S0-x-p1-f2-scale", "縮尺", "図 2", "?", "対が無い")],
              "records": [record],
              "truth": {"pages": [{"page": 1, "figures": [{"number": "S0-x-p1-f2", "bbox_pt": [0, 0, 10, 10],
                                                          "state": "不明", "mm_per_pt": None}]}]}}
    raw = s0.PageRaw(page=1, size=(10.0, 10.0), segments=[(1, 1, 5, 1, 0.3, False, "#000")])
    s0.answer_scale(result, "Q-S0-x-p1-f2-scale", 50, raw)
    assert result["questions"][0]["状態"] == "閉じた"
    assert record["状態"] == "確定" and record["出どころ"] == "人" and record["差し替え"]["前の状態"] == "不明"
    figure = result["truth"]["pages"][0]["figures"][0]
    assert figure["scale_on_page"] == 50 and figure["data"]["lines"][0][2] == pytest.approx(5 * 50 * PT_MM, abs=0.1)
    with pytest.raises(KeyError):
        s0.answer_scale(result, "Q-none", 50)


# ---------------------------------------------------------------- 0-4c 図の分け方・0-5 の ②③・0-6 頁ごとの 1 問（D56）
def _word(text, x, y, size=7.0):
    return {"text": text, "bbox": [x, y, x + len(text) * size * 0.6, y + size], "dir": "h", "size": size}


def _ring(raw, box, n=16):
    """線の図（斜めの線を持つ・寸法の対は無い）。箱の中に多角形の輪"""
    import math

    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    r = min(box[2] - box[0], box[3] - box[1]) / 3
    points = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]
    for (a, b), (c, d) in zip(points, points[1:]):
        raw.segments.append((a, b, c, d, 0.25, False, "#000"))


def _mixed_page(oversplit=False):
    """図 A: 1/100 の寸法の連なりと表記（決まる）／B: 文字だけ（A の近く）／C: 表の罫線と文字（A から遠い）／
    D: 線の図・表記 1/100 だけ（② で A から）／E: 線の図・表記なし（③ 表題欄の 1/100 と A）／F・G: 線の図・表記 1/30（決まらない）。
    F・G は図名（断面図）つき（線の図 5・図名 3 で割りすぎでない）。oversplit=True は F・G の図名を外す（線の図 5 が図名 1 の
    2 倍を超える割りすぎの頁・監査 T-V2-S0c-A 13）"""
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    boxes = {"A": (100.0, 100.0, 400.0, 300.0), "B": (450.0, 100.0, 700.0, 300.0), "C": (100.0, 500.0, 400.0, 700.0),
             "D": (800.0, 100.0, 1000.0, 300.0), "E": (800.0, 500.0, 1000.0, 700.0), "F": (500.0, 500.0, 650.0, 650.0),
             "G": (500.0, 700.0, 650.0, 800.0)}
    _dimension_chain(raw, [1800, 2400, 3000], 100, x0=120.0, y=250.0)
    raw.words.append(_word("1/100", 150, 270, 9))
    raw.words += [_word("特記なき限り下記とする", 460, 120), _word("鉄筋は異形とする", 460, 140)]
    for y in (500.0, 550.0, 600.0, 650.0, 700.0):
        raw.segments.append((100.0, y, 400.0, y, 0.2, False, "#000"))
    for x in (100.0, 250.0, 400.0):
        raw.segments.append((x, 500.0, x, 700.0, 0.2, False, "#000"))
    raw.words += [_word("符号", 110, 520), _word("D13", 260, 520), _word("SD345", 260, 570)]
    for key in ("D", "E", "F", "G"):
        _ring(raw, boxes[key])
    raw.words.append(_word("1/100", 820, 280, 9))
    raw.words += [_word("1/30", 510, 630, 9), _word("1/30", 510, 785, 9)]
    # 表題欄（右下・見出し「図名」「縮尺」とその値。どの図の外）
    raw.words += [_word("図名", 1040, 800), _word("1階伏図", 1080, 800), _word("縮尺", 1040, 820)]
    raw.words.append(_word("S=1/100", 1080, 820, 9))
    titles = {"A": "1階伏図"} if oversplit else {"A": "1階伏図", "F": "A-A断面図", "G": "B-B断面図"}
    figures = [{"bbox": boxes[k], "kind": "plan" if k == "A" else ("section" if k in titles else "untitled"),
                "title": titles.get(k), "title_bbox": None} for k in "ABCDEFG"]
    return raw, figures


def test_split_page_keeps_line_figures_and_attaches_text_and_table_blocks():
    raw, figures = _mixed_page(oversplit=True)
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    by_index = {f["index"]: f for f in page["figures"]}
    assert sorted(by_index) == [1, 4, 5, 6, 7]                      # A・D・E・F・G だけが線の図
    blocks = {b["index"]: b for b in page["blocks"]}
    assert blocks[2]["block_kind"] == "文字だけ" and blocks[2]["attached_to"] == "S0-x-p1-f1"
    assert blocks[3]["block_kind"] == "表の罫線だけ" and blocks[3]["attached_to"] == "頁"
    assert all(b["number"].startswith("S0-x-p1-b") for b in blocks.values())
    # 頁の全部の線と文字が、どれかの図か塊に入る（図の外は頁の塊）
    outside = page["outside"]
    assert outside["words"] == 4 and outside["lines"] == 0                # 表題欄の 4 語
    # どの線と文字も 1 つの図か塊にだけ入る（監査 T-V2-S1-A 4）
    assert sum(page["owned"]["lines"].values()) + outside["lines"] == len(raw.segments)
    assert sum(page["owned"]["words"].values()) + outside["words"] == len(raw.words)
    assert page["overlaps"] == []
    # 線の図 5 が図名 1 の 2 倍を超える → 割りすぎの恐れ（記録だけ）
    assert page["titles"] == 1 and page["oversplit"] is True


def test_keyplan_is_a_block_not_a_figure_to_read():
    # 0-4c の ④（D25）: 一番大きい線の図の 25% 未満の小さな図で、図名か中の文字にキープランの語がある図は塊「キープラン」
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    boxes = {"A": (50.0, 50.0, 900.0, 700.0), "B": (950.0, 600.0, 1100.0, 700.0), "C": (950.0, 400.0, 1100.0, 500.0)}
    for box in boxes.values():
        _ring(raw, box)
    raw.words += [_word("KEY", 960, 610), _word("PLAN", 990, 610), _word("FG1", 960, 410)]
    figures = [{"bbox": boxes[k], "kind": "plan" if k == "A" else "untitled", "title": "1階伏図" if k == "A" else None,
                "title_bbox": None} for k in "ABC"]
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    assert sorted(f["index"] for f in page["figures"]) == [1, 3]      # 文字の無い小さな図（塔屋の伏図など）は読む
    block = next(b for b in page["blocks"] if b["index"] == 2)
    assert block["block_kind"] == "キープラン" and block["keyplan_word"] == "KEYPLAN" and block["attached_to"] == "S0-x-p1-f1"
    assert not any(q for q in s0.scale_question_groups(page["figures"]) if "S0-x-p1-f2" in [f["number"] for f in q["figures"]])
    assert all(f.get("keyplan_suspect") is None for f in page["figures"])
    # 大きな図に語がある・図が 1 枚の頁は外さないが、黙って読ませない: キープランの疑いを語の位置つきで渡す（監査 T-V2-S1-A 4）
    raw.words.append(_word("案内図", 100, 100))
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    big = next(f for f in page["figures"] if f["index"] == 1)
    assert big["keyplan_suspect"]["語"] == "案内図" and big["keyplan_suspect"]["位置_pt"][:2] == [100.0, 100.0]
    assert "25%" in big["keyplan_suspect"]["理由"]
    alone = s0.page_figures(raw, figures[1:2], "A3", "S0-x-p1")
    assert [f["index"] for f in alone["figures"]] == [1]
    assert alone["figures"][0]["keyplan_suspect"]["語"] == "KEYPLAN" and "1 枚" in alone["figures"][0]["keyplan_suspect"]["理由"]
    # 長い注記の文どうしをつないで「位置図」と読まない（「…の継手位置」＋「図５－２－３」）
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    _ring(raw, boxes["A"])
    raw.words += [_word("フランジ及びウェブの継手位置", 100, 100), _word("図５－２－３", 300, 100)]
    page = s0.page_figures(raw, figures[:1], "A3", "S0-x-p1")
    assert page["figures"][0]["keyplan_suspect"] is None


def test_block_kind_rules():
    plain = {"lines": 0, "drawing_lines": 0, "words": 5}
    assert s0.block_kind(plain, [], [], "untitled") == "文字だけ"
    assert s0.block_kind({"lines": 0, "drawing_lines": 0, "words": 1}, [], [{"mm_per_pt": 1.0}], "untitled") == "表記だけ"
    table = {"lines": 40, "drawing_lines": 0, "words": 30}
    assert s0.block_kind(table, [], [], "schedule") == "表の罫線だけ"
    # 寸法の対がある・斜めの線が多い・題か表記のある図は線の図
    assert s0.block_kind(table, [{"value": 600}], [], "untitled") is None
    assert s0.block_kind({"lines": 40, "drawing_lines": 12, "words": 3}, [], [], "untitled") is None
    assert s0.block_kind(table, [], [], "plan") is None
    assert s0.block_kind(table, [], [{"mm_per_pt": 1.0}], "untitled") is None
    # 縦横の線ばかりでも、升に入る文字が無い（罫線の 4 分の 1 未満）塊は表でなく線の図（鉄骨の断面の記号など）
    assert s0.block_kind({"lines": 88, "drawing_lines": 0, "words": 1}, [], [], "untitled") is None
    # 題が図でも線の無い塊は文字だけ
    assert s0.block_kind(plain, [], [], "plan") == "文字だけ"


def test_scale_routes_two_and_three_then_group_questions():
    raw, figures = _mixed_page()
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    by_index = {f["index"]: f for f in page["figures"]}
    k = 100 * PT_MM
    assert by_index[1]["decision"]["state"] == "確定" and by_index[1]["decision"]["route"] == "寸法の対"
    assert by_index[4]["decision"]["state"] == "確定" and by_index[4]["decision"]["route"] == "②"
    assert by_index[4]["decision"]["mm_per_pt"] == pytest.approx(k, rel=0.03)
    assert by_index[5]["decision"]["state"] == "確定" and by_index[5]["decision"]["route"] == "③"
    assert by_index[6]["decision"]["state"] == "不明" and by_index[7]["decision"]["state"] == "不明"
    groups = s0.scale_question_groups(page["figures"])
    assert len(groups) == 1 and [f["index"] for f in groups[0]["figures"]] == [6, 7]
    assert groups[0]["denominator"] == 30


def test_scale_route_two_refused_when_the_figure_pairs_disagree():
    raw, figures = _mixed_page()
    # D の中に、1/100 と合わない寸法の対（1/250 の連なり 1 つ）を足す → ② で決めない
    _dimension_chain(raw, [1500], 250, x0=820.0, y=150.0)
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    d = next(f for f in page["figures"] if f["index"] == 4)
    assert d["decision"]["state"] == "不明"


def test_answer_scale_closes_every_figure_of_a_group_question():
    records = [s0.make_record(f"S0-x-p1-f{i}-scale", f"図 {i} の縮尺", None, "不明", "線", ["D2"], "対が無い",
                              page="a.pdf#p1", question="Q-S0-x-p1-scale-g1") for i in (6, 7)]
    q = s0.question("Q-S0-x-p1-scale-g1", "縮尺", "a.pdf#p1 の図 2 枚", "1/30 でよいですか", "対が無い",
                    figures=["S0-x-p1-f6", "S0-x-p1-f7"])
    result = {"questions": [q], "records": records,
              "truth": {"pages": [{"page": 1, "figures": [{"number": f"S0-x-p1-f{i}", "bbox_pt": [0, 0, 10, 10],
                                                          "state": "不明", "mm_per_pt": None} for i in (6, 7)]}]}}
    raw = s0.PageRaw(page=1, size=(10.0, 10.0), segments=[(1, 1, 5, 1, 0.3, False, "#000")])
    s0.answer_scale(result, "Q-S0-x-p1-scale-g1", 30, raw)
    assert q["状態"] == "閉じた" and all(r["状態"] == "確定" and r["出どころ"] == "人" for r in records)
    assert all(f["scale_on_page"] == 30 for f in result["truth"]["pages"][0]["figures"])


def test_answer_scale_needs_the_page_data_before_closing():
    # 監査 T-V2-S1-A 5: 生のデータを省くと、紙の上の mm の線のまま「確定」になった。実寸化できない答えは閉じない
    record = s0.make_record("S0-x-p1-f2-scale", "図 2 の縮尺", None, "不明", "線", ["D2"], "対が無い",
                            page="a.pdf#p1", question="Q-S0-x-p1-f2-scale")
    figure = {"number": "S0-x-p1-f2", "bbox_pt": [0, 0, 10, 10], "state": "不明", "mm_per_pt": None,
              "data": {"lines": [[0.4, 0.4, 1.8, 0.4, 0.1, False, "#000"]], "fills": [], "texts": []},
              "data_unit": "紙の上の mm（縮尺が決まるまで）"}
    result = {"questions": [s0.question("Q-S0-x-p1-f2-scale", "縮尺", "図 2", "?", "対が無い", figures=["S0-x-p1-f2"])],
              "records": [record], "truth": {"pages": [{"page": 1, "figures": [figure]}]}}
    with pytest.raises(ValueError):
        s0.answer_scale(result, "Q-S0-x-p1-f2-scale", 50)
    assert result["questions"][0]["状態"] != "閉じた" and record["状態"] == "不明" and figure["state"] == "不明"
    with pytest.raises(ValueError):                                   # 別の頁の生のデータでは閉じない
        s0.answer_scale(result, "Q-S0-x-p1-f2-scale", 50, s0.PageRaw(page=2, size=(10.0, 10.0)))
    raw = s0.PageRaw(page=1, size=(10.0, 10.0), segments=[(1, 1, 5, 1, 0.3, False, "#000")])
    s0.answer_scale(result, "Q-S0-x-p1-f2-scale", 50, raw)
    assert figure["state"] == "確定" and "data_unit" not in figure
    assert figure["data"]["lines"][0][2] == pytest.approx(5 * 50 * PT_MM, abs=0.1)
    actual = next(r for r in result["records"] if r["番号"] == "S0-x-p1-f2-actual")
    assert actual["状態"] == "確定" and actual["頼った値"] == ["S0-x-p1-f2-scale"] and actual["値"]["線"] == 1


def test_route_three_uses_only_the_title_block_scale():
    # 監査 T-V2-S1-A 5: ③ は実際の表題欄の縮尺だけ。図の外の別の表記（頁の真ん中の「1/50」）は ③ に使わない
    raw, figures = _mixed_page()
    raw.words.append(_word("1/50", 700, 420, 9))                     # 図の外・表題欄の外
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    e = next(f for f in page["figures"] if f["index"] == 5)
    assert e["decision"]["route"] == "③" and e["decision"]["mm_per_pt"] == pytest.approx(100 * PT_MM, rel=0.03)
    assert page["title_block"]["状態"] == "一つ" and page["title_block"]["範囲_pt"]
    # 表題欄の無い頁（見出しの無い「S=1/100」だけ）は ③ を通さない
    raw, figures = _mixed_page()
    raw.words = [w for w in raw.words if w["text"] not in ("図名", "縮尺", "1階伏図")]
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    e = next(f for f in page["figures"] if f["index"] == 5)
    assert e["decision"]["state"] == "不明" and "表題欄" in e["decision"]["reason"]
    assert page["title_block"]["状態"] == "表題欄が無い"
    # 表題欄の縮尺が 2 つ（1/100 と 1/50）で食い違えば、先頭で決めずに保留
    raw, figures = _mixed_page()
    raw.words.append(_word("1/50", 1130, 820, 9))
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    e = next(f for f in page["figures"] if f["index"] == 5)
    assert page["title_block"]["状態"] == "競合" and e["decision"]["state"] == "不明"
    assert "競合" in e["decision"]["reason"]
    # 紙の名前が別の語の「A1 1/200 A3 1/400」は、A3 の頁では同じ 1 つの比（1/400）。競合にしない
    raw, figures = _mixed_page()
    raw.words = [w for w in raw.words if w["text"] != "S=1/100"]
    raw.words += [_word("A1", 1080, 820), _word("1/50", 1095, 820), _word("A3", 1120, 820), _word("1/100", 1135, 820)]
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    assert page["title_block"]["状態"] == "一つ" and page["title_block"]["縮尺"][0]["mm_per_pt"] == pytest.approx(100 * PT_MM, rel=0.03)


def test_overlapping_regions_give_each_line_and_word_to_one_region():
    # 監査 T-V2-S1-A 4: 重なる箱では同じ線と文字が両方に入っていた。小さい方の図に 1 つだけ入れ、重なりを位置つきで残す
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    outer, inner = (50.0, 50.0, 700.0, 600.0), (400.0, 300.0, 650.0, 550.0)
    _ring(raw, outer)
    _ring(raw, inner)
    raw.words += [_word("X", 500, 400), _word("Y", 100, 80)]
    figures = [{"bbox": outer, "kind": "plan", "title": "1階伏図", "title_bbox": None},
               {"bbox": inner, "kind": "untitled", "title": None, "title_bbox": None}]
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    owned = page["owned"]
    assert sum(owned["lines"].values()) + page["outside"]["lines"] == len(raw.segments)
    assert sum(owned["words"].values()) + page["outside"]["words"] == len(raw.words)
    assert owned["words"]["S0-x-p1-f2"] == 1 and owned["words"]["S0-x-p1-f1"] == 1
    (overlap,) = page["overlaps"]
    assert overlap["図"] == ["S0-x-p1-f2", "S0-x-p1-f1"] and overlap["入れた先"] == "S0-x-p1-f2"
    both = sum(1 for x0, y0, x1, y1, *_ in raw.segments
               if all(b[0] <= (x0 + x1) / 2 <= b[2] and b[1] <= (y0 + y1) / 2 <= b[3] for b in (outer, inner)))
    assert both >= 16                                                 # 内側の輪 16 本と、外側の輪の内側の箱に入る線
    assert overlap["重なる範囲_pt"] == [400.0, 300.0, 650.0, 550.0] and overlap["線"] == both and overlap["文字"] == 1
    # 実寸のデータも 1 つの図にだけ入る
    data = {f["number"]: s0.to_actual(raw, tuple(f["bbox_pt"]), PT_MM, owners=page["owners"], owner=f["number"])
            for f in page["figures"]}
    assert len(data["S0-x-p1-f1"]["lines"]) + len(data["S0-x-p1-f2"]["lines"]) == len(raw.segments)


def test_exit_gate_counts_overlapping_and_keyplan_pages_as_provisional():
    figure = {"number": "S0-x-p1-f1", "state": "確定"}
    pages = [{"page": 1, "kind": "cad_pdf", "split": {"重なる箱": 1}, "figures": [figure]},
             {"page": 2, "kind": "cad_pdf", "split": {"キープランの疑い": 1}, "figures": [dict(figure, number="S0-x-p2-f1")]},
             {"page": 3, "kind": "cad_pdf", "split": {}, "figures": [dict(figure, number="S0-x-p3-f1")]}]
    gate = s0.exit_gate(pages)
    assert gate["仮"] == 2 and dict(gate["原因の候補"])["図の分け方が仮（割りすぎの恐れ・頁全体・重なる箱・キープランの疑い）の頁"] == 2


# ---------------------------------------------------------------- 0-4c 図の分け方（版 5・図の検出 figures.py に頼らない・D25）
from src.services.harness_v2 import s0_split  # noqa: E402


def _rect(raw, box, width=0.3):
    x0, y0, x1, y1 = box
    raw.segments += [(x0, y0, x1, y0, width, False, "#000"), (x1, y0, x1, y1, width, False, "#000"),
                     (x1, y1, x0, y1, width, False, "#000"), (x0, y1, x0, y0, width, False, "#000")]


def _sheet(raw):
    """用紙の枠（頁の 9 割を超える線）と表題欄の下の帯（頁の幅いっぱいの線）"""
    w, h = raw.size
    _rect(raw, (10.0, 10.0, w - 10.0, h - 10.0), 0.8)
    raw.segments.append((10.0, h - 60.0, w - 10.0, h - 60.0, 0.5, False, "#000"))


def test_split_regions_by_gaps_and_titles_without_the_figure_finder():
    # ② 枠線が無い頁: 線の無いすき間で切り、図名を一番近い線のかたまりに付ける。小さな記号は近い図の一部
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    _sheet(raw)
    _ring(raw, (100.0, 100.0, 500.0, 500.0))
    _ring(raw, (700.0, 100.0, 1000.0, 400.0))
    _ring(raw, (440.0, 300.0, 450.0, 310.0), n=8)                    # A のすぐ横の小さな記号
    raw.words += [_word("1階伏図", 250, 445, 9), _word("A-A断面図", 800, 362, 9)]
    raw.words += [_word("特記なき限り", 700, 650), _word("鉄筋は異形とする", 700, 665)]   # 線の無い文字の塊
    split = s0_split.split_page(raw)
    regions = split["regions"]
    titled = {r["title"]: r for r in regions if r.get("title")}
    assert set(titled) == {"1階伏図", "A-A断面図"} and titled["1階伏図"]["kind"] == "plan"
    assert titled["A-A断面図"]["kind"] == "section" and split["how"] == "すき間と図名"
    a = titled["1階伏図"]["bbox"]
    assert a[2] >= 448 and a[0] < 200 and a[3] < 600             # 記号は A に入り、用紙の枠で頁全体にならない
    assert any(r["title"] is None and r["bbox"][1] >= 640 for r in regions)   # 文字の塊（S0 の ③ が塊にする）
    page = s0.page_figures(raw, regions, "A3", "S0-x-p1")
    assert len(page["figures"]) == 2 and any(b["block_kind"] == "文字だけ" for b in page["blocks"])


def test_split_regions_by_frames_and_not_by_table_rows():
    # ① 枠線がある頁: 枠の中を、枠の端から端まで通る線で分けた升ごとに 1 枚。表（細い行）は行で割らない
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    _sheet(raw)
    _rect(raw, (50.0, 50.0, 850.0, 700.0))
    raw.segments.append((450.0, 50.0, 450.0, 700.0, 0.3, False, "#000"))   # 枠を左右に分ける線
    _ring(raw, (100.0, 100.0, 400.0, 400.0))
    _ring(raw, (500.0, 100.0, 800.0, 400.0))
    raw.words += [_word("A部詳細図", 150, 650, 9), _word("B部詳細図", 550, 650, 9)]
    _rect(raw, (900.0, 50.0, 1150.0, 300.0))                       # 表: 行の高さ 25pt の罫線
    for y in range(75, 300, 25):
        raw.segments.append((900.0, float(y), 1150.0, float(y), 0.2, False, "#000"))
    split = s0_split.split_page(raw)
    framed = [r for r in split["regions"] if r["how"] == "枠"]
    titles = sorted(r["title"] for r in framed if r["title"])
    assert titles == ["A部詳細図", "B部詳細図"]
    assert all(r["bbox"][2] <= 451 or r["bbox"][0] >= 449 for r in framed if r["title"])
    table = [r for r in framed if r["bbox"][0] >= 899]
    assert len(table) == 1                                          # 表は 1 つの升のまま（行で割らない）


def test_split_whole_page_when_nothing_but_the_sheet():
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    _sheet(raw)
    split = s0_split.split_page(raw)
    assert split["how"] == "頁全体（仮）" and len(split["regions"]) == 1 and split["reason"]


def test_run_document_does_not_call_the_figure_finder(tmp_path, monkeypatch):
    from src.services.reading import figures as old

    def boom(*args, **kwargs):
        raise AssertionError("図の検出（figures.py）を呼んだ")

    monkeypatch.setattr(old, "figures_on_page", boom)
    content = _pdf(_plan_page, pages=1)
    result = s0.run_document("plan.pdf", content, out_dir=tmp_path, splitter="0-4c")
    page = result["truth"]["pages"][0]
    assert page["split"]["図の範囲"] in ("すき間と図名", "枠", "枠とすき間", "頁全体（仮）")
    assert result["summary"]["figures"] >= 1


# ---------------------------------------------------------------- 0-門 出口の門（D55・D66・D67・D69: 数量に使う線の図だけを数える）
_REASONS = {"寸法の対": "対が無い", "①": "対が無い", "②": "表記が無い", "③": "表題欄に縮尺が無い"}


def _figure_truth(number, state, pairs=0, own=False, sheet=False, question=None, deferred=None, quantity=True):
    return {"number": number, "state": state, "route": "寸法の対" if state == "確定" else None,
            "basis": "寸法の対と表記" if state == "確定" else None, "mm_per_pt": 35.3 if state == "確定" else None,
            "縮尺の比較": {"番号": f"{number}-scale", "図": number, "比_mm_per_紙pt": 35.3,
                      "比較した比_mm_per_紙pt": 35.3, "根拠": {"表記": "1/100"}} if state == "確定" else None,
            "clusters": [{"mm_per_pt": 35.3, "values": pairs, "pairs": pairs}] if pairs else [],
            "own_notes": [{"text": "1/100", "mm_per_pt": 35.3}] if own else [], "question": question,
            "sheet_note": sheet, "deferred": deferred, "数量に使う": quantity}


def _deferred(reasons=_REASONS):
    return {"決め直す手": s0.DEFER_STEP, "道ごとの理由": dict(reasons)}


def _scale_q(number, figures):
    return {"番号": number, "種類": "縮尺", "状態": "開いている", "図": list(figures)}


def test_exit_gate_counts_quantity_figures_and_stops_only_on_figures_with_nowhere_to_go():
    pages = [{"page": 1, "kind": "cad_pdf", "sheet_notes": [], "figures":
              [_figure_truth(f"S0-x-p1-f{i}", "確定", pairs=5) for i in range(1, 20)]
              + [_figure_truth("S0-x-p1-f20", "不明", deferred=_deferred())],
              "blocks": [{"block_kind": "文字だけ"}] * 5}]
    gate = s0.exit_gate(pages)
    assert gate["全部"] == 20 and gate["決まった"] == 19 and gate["割合"] == 0.95
    # D71: 割合が 95% にとどき、件数も上限の中。後回しは S2 で決め直すので「後で詰める」に残し、仮で進める
    assert gate["門"] == "仮で進める" and gate["進める"] is True and gate["上流がずれる原因"] == []
    assert dict(gate["後で詰める"]) == {"後回しの図（S2 の 2-4b で決め直す）": 1}
    assert gate["条件を満たす"] == 20 and gate["後回し"] == 1 and gate["後回しの道ごとの理由"] == "全部に道ごとの理由つき"
    pages_all = [dict(pages[0], figures=pages[0]["figures"][:19])]
    assert s0.exit_gate(pages_all)["門"] == "進める"
    # D67 ③・D71: 割合が低くても、全部が 決まった／後回し（道ごとの理由つき）／人に聞く なら仮で進める（割合は数えて出す）
    pages[0]["figures"] += [_figure_truth("S0-x-p1-f21", "不明", deferred=_deferred()),
                            _figure_truth("S0-x-p1-f22", "不明", pairs=1, deferred=_deferred()),
                            _figure_truth("S0-x-p1-f23", "不明", own=True, question="Q-1")]
    asked = [_scale_q("Q-1", ["S0-x-p1-f23"])]
    gate = s0.exit_gate(pages, questions=asked)
    assert gate["門"] == "仮で進める" and gate["全部"] == 23 and gate["割合"] < 0.95 and gate["原因の候補"]
    assert gate["後回し"] == 3 and gate["人に聞く"] == 1 and gate["行き先の無い図"] == []
    assert any("決まった割合" in k and v == 4 for k, v in gate["後で詰める"])
    causes = dict(gate["原因の候補"])
    assert causes["寸法の対も図の中の表記も無い"] == 2 and causes["図の中の表記はあるが寸法の対で照らせない"] == 1
    # D66: 縮尺不要の図は、決まらなくても分母に入れない（決まった縮尺は数えて出す）
    pages[0]["figures"] += [_figure_truth("S0-x-p1-f30", "不明", quantity=False),
                            _figure_truth("S0-x-p1-f31", "確定", pairs=5, quantity=False)]
    gate = s0.exit_gate(pages, questions=asked)
    assert gate["全部"] == 23 and gate["縮尺不要"] == 2 and gate["縮尺不要で決まった"] == 1 and gate["門"] == "仮で進める"
    # D69 ①: 道ごとの理由の無い後回しは、行き先の無い図（全部を後回しにして門を通せない）＝上流がずれるので進めない
    pages[0]["figures"].append(_figure_truth("S0-x-p1-f24", "不明", deferred=_deferred({**_REASONS, "③": ""})))
    gate = s0.exit_gate(pages, questions=asked)
    assert gate["門"] == "進めない" and gate["進める"] is False
    assert gate["行き先の無い図"] == ["S0-x-p1-f24"] and gate["条件を満たす"] == 23
    assert gate["後回しの道ごとの理由"] == "1 図に理由か決め直す手が無い"
    # 後回しの印も問いも無い決まらない図は、行き先の無い図（黙って落とした）
    pages[0]["figures"][-1] = _figure_truth("S0-x-p1-f24", "不明")
    gate = s0.exit_gate(pages, questions=asked)
    assert gate["門"] == "進めない" and gate["印の無い図"] == ["S0-x-p1-f24"]
    # 画像だけの頁は 差し替え待ち（問いが実在）か 手拾い（証明の 4 欄）で数える。真偽だけの印・問いの無い差し替え待ちは
    # 印の無い画像の頁で進めない（監査 T-V2-S0c-A 10）
    pages[0]["figures"].pop()
    scan_q = {"番号": "Q-x-p2-scan", "種類": "画像だけの頁", "状態": "開いている"}
    scan = {"page": 2, "kind": "image_only", "figures": [], "unread": {"状態": s0.WAITING, "問い": scan_q["番号"]}}
    gate = s0.exit_gate([pages[0], scan], questions=asked + [scan_q])
    assert gate["差し替え待ち"] == 1 and gate["手拾い"] == 0 and gate["門"] == "仮で進める"
    gate = s0.exit_gate([pages[0], scan], questions=asked)
    assert gate["印の無い画像の頁"] == [2] and gate["門"] == "進めない"
    proof = {"場所": "a.pdf#p2", "手": "0-4", "試した道": ["…"], "問いと答え": "Q-x-p2-scan: 手拾いにする"}
    picked = dict(scan, unread={"状態": "手拾い", "問い": scan_q["番号"], "手拾いの証明": proof})
    gate = s0.exit_gate([pages[0], picked], questions=asked)
    assert gate["手拾い"] == 1 and gate["門"] == "仮で進める"
    gate = s0.exit_gate([pages[0], dict(picked, unread={**picked["unread"], "手拾いの証明": {**proof, "試した道": []}})],
                        questions=asked)
    assert gate["印の無い画像の頁"] == [2] and gate["門"] == "進めない"
    for old in (True, False):
        gate = s0.exit_gate([pages[0], dict(scan, unread=old)], questions=asked + [scan_q])
        assert gate["印の無い画像の頁"] == [2] and gate["門"] == "進めない"


def test_exit_gate_checks_the_step_the_question_and_the_comparison_behind_each_bucket():
    """監査 T-V2-S0c-A 18: 理由の 4 欄があっても決め直す手が無い後回し・実在しない問いの番号は行き先の無い図。
    確定でも比べの記録（決めた道と照らした物）が無ければ上流がずれる。取り出しの全部の失敗は分母 0 でも通さない"""
    no_step = _figure_truth("S0-x-p1-f1", "不明", deferred={"決め直す手": "", "道ごとの理由": dict(_REASONS)})
    gate = s0.exit_gate([{"page": 1, "kind": "cad_pdf", "figures": [no_step]}])
    assert gate["条件を満たす"] == 0 and gate["行き先の無い図"] == ["S0-x-p1-f1"] and gate["門"] == "進めない"
    # 問いの番号だけで、その番号の開いた問いが無い図
    ghost = _figure_truth("S0-x-p1-f1", "不明", question="Q-ghost")
    gate = s0.exit_gate([{"page": 1, "kind": "cad_pdf", "figures": [ghost]}], questions=[_scale_q("Q-other", [])])
    assert gate["行き先の無い図"] == ["S0-x-p1-f1"] and gate["門"] == "進めない"
    closed = dict(_scale_q("Q-ghost", ["S0-x-p1-f1"]), 状態="閉じた")
    assert s0.exit_gate([{"page": 1, "kind": "cad_pdf", "figures": [ghost]}], questions=[closed])["門"] == "進めない"
    assert s0.exit_gate([{"page": 1, "kind": "cad_pdf", "figures": [ghost]}],
                        questions=[_scale_q("Q-ghost", ["S0-x-p1-f1"])])["行き先の無い図"] == []
    # 確定でも比べの記録が無い
    for basis in s0.COMPARED_BASES - {"人の答え"}:       # ② の「同じ頁で同じ表記の決まった図」も比べの記録（第 244 回の岐阜で 4 図）
        ok = dict(_figure_truth("S0-x-p1-f1", "確定", pairs=5), basis=basis, route="②")
        assert s0.exit_gate([{"page": 1, "kind": "cad_pdf", "figures": [ok]}])["比べの記録の無い確定"] == []
    bare = dict(_figure_truth("S0-x-p1-f1", "確定", pairs=5), basis="表記だけ")
    gate = s0.exit_gate([{"page": 1, "kind": "cad_pdf", "figures": [bare]}])
    assert gate["比べの記録の無い確定"] == ["S0-x-p1-f1"] and gate["決まった"] == 0 and gate["門"] == "進めない"
    # 全部の頁が取り出せない（問いはある）: 分母 0 でも割合 100% にせず進めない
    errors = [{"page": i, "kind": None, "error": "取り出せない", "figures": [], "question": f"Q-e{i}"} for i in (1, 2)]
    gate = s0.exit_gate(errors, questions=[{"番号": f"Q-e{i}", "種類": "取り出せない頁", "状態": "開いている"} for i in (1, 2)])
    assert gate["割合"] == 0.0 and gate["門"] == "進めない" and gate["取り出せない頁"] == [1, 2]
    assert any("取り出せた頁が 0" in k for k, _ in gate["上流がずれる原因"])
    # 取り出せた頁に数量に使う図が無いだけ（塊だけ）なら仮で進める
    gate = s0.exit_gate([{"page": 1, "kind": "cad_pdf", "figures": [], "blocks": [{"block_kind": "表"}]}])
    assert gate["門"] == "仮で進める" and gate["割合"] == 0.0
    # 審査役には Q12 の型で、門の数と結果の表とプログラムの検算を見せる（監査 T-V2-S0c-A 18）
    seen = {}
    s0.exit_gate([{"page": 1, "kind": "cad_pdf", "figures": [_figure_truth("S0-x-p1-f1", "確定", pairs=5)]}],
                 reviewer=lambda shown: seen.update(shown) or {"ありえない": []})
    assert seen["型"] == "Q12" and seen["役"] == "審査役" and seen["問い"].startswith("あなたは型枠の積算士です。")
    assert "受付と実寸化" in seen["問い"] and seen["門の数"]["門"] == "進める" and seen["表"][0]["番号"] == "S0-x-p1-f1"
    assert seen["検算"] == []


# ---------------------------------------------------------------- 0-門 ③ 審査役（Q12）の指摘の検算と I6（監査 T-V2-S0c-A 18）
def _review_pages():
    bare = dict(_figure_truth("S0-x-p1-f2", "確定", pairs=5), basis="表記だけ", scale_on_page=100)
    return [{"page": 1, "kind": "cad_pdf", "figures": [_figure_truth("S0-x-p1-f1", "確定", pairs=5), bare]}]


def test_s0_review_facts_are_the_gate_counts_row_by_row():
    gate = s0.exit_gate(_review_pages() + [{"page": 2, "kind": "image_only", "figures": []}])
    facts = s0.review_facts(gate)
    kinds = {(f["何"], f["行"]) for f in facts}
    assert ("比べの記録の無い確定", "S0-x-p1-f2") in kinds and ("印の無い画像の頁", "頁 2") in kinds
    assert all(f["数字"] and f["理由"] and f["止める範囲"] for f in facts)
    assert set(f["何"] for f in facts) <= set(s0.REVIEW_KINDS)
    clean = [{"page": 1, "kind": "cad_pdf", "figures": [_figure_truth("S0-x-p1-f1", "確定", pairs=5)]}]
    assert s0.review_facts(s0.exit_gate(clean)) == []


def test_s0_reviewer_points_are_checked_by_the_program_and_unchecked_ones_go_to_i6():
    shown = {}

    def reviewer(request):
        shown.update(request)
        return {"ありえない": [
            {"行": "S0-x-p1-f2", "数字": "比べの記録 0", "合わない相手": "比べの記録の無い確定", "理由": "道が 1 つだけ"},  # 通った
            {"行": "S0-x-p1-f1", "数字": "比べの記録 0", "合わない相手": "比べの記録の無い確定", "理由": "数え直すと違う"},  # 通らない
            {"行": "S0-x-p1-f1", "数字": "1/100 と 1/50", "合わない相手": "同じ頁の図で縮尺が割れる", "理由": "数えない種類"},  # 未
            {"行": "全体", "数字": "", "合わない相手": "行き先の無い図", "理由": "数字が無い"}]}                    # 未

    gate = s0.exit_gate(_review_pages(), reviewer=reviewer, tag="abc", target="a.pdf")
    assert [f["行"] for f in shown["検算"]] == ["S0-x-p1-f2"] and shown["番号"] == "Q12-S0-abc"
    review = gate["審査"]
    assert [p["確かめ"] for p in review["指摘"]] == ["通った", "通らない", "未", "未"]
    assert review["数で通った"] == 1 and review["数え直して違う"] == 1 and review["人へ"] == 2 and review["呼んだ"] is True
    # 計算で確かめた「ありえない」だけで止める（上流がずれる）。数で確かめられない指摘は人へ（I6）で、仮で進める側
    assert gate["門"] == "進めない" and any("審査役の指摘を計算で確かめた" in k for k, _ in gate["上流がずれる原因"])
    asked = gate["審査の問い"]
    assert len(asked) == 2 and all(q["種類"] == "審査" and q["入力の型"] == "I6" for q in asked)
    assert all(q["受ける形"]["選んだ"] == ["直す", "このままでよい"] and q["状態"] == "開いている" for q in asked)
    assert review["指摘"][2]["問いの番号"] == asked[0]["番号"] and review["指摘"][0]["当たった検算"] == "S0-x-p1-f2"
    # 記録（D16）: 審査役の答えをそのまま残し、指摘ごとの確かめを値に
    rec = next(r for r in gate["審査の記録"] if r["番号"] == "S0-abc-review-ai")
    assert rec["出どころ"] == "AI:Q12" and rec["AI の答え"]["ありえない"][0]["行"] == "S0-x-p1-f2" and rec["確かめ"] == "未"
    assert [p["確かめ"] for p in rec["値"]] == ["通った", "通らない", "未", "未"]
    # 計算で確かめた指摘が無く、人へだけなら 仮で進める（後で詰める に数）
    clean = [{"page": 1, "kind": "cad_pdf", "figures": [_figure_truth("S0-x-p1-f1", "確定", pairs=5)]}]
    gate = s0.exit_gate(clean, reviewer=lambda r: {"ありえない": [
        {"行": "S0-x-p1-f1", "数字": "1/100", "合わない相手": "同じ頁の図で縮尺が割れる", "理由": "x"}]}, tag="abc")
    assert gate["門"] == "仮で進める" and any("審査役の指摘（数で確かめられない" in k for k, _ in gate["後で詰める"])


def test_s0_reviewer_failure_is_recorded_and_does_not_pass_silently():
    def broken(request):
        raise RuntimeError("切れた")

    clean = [{"page": 1, "kind": "cad_pdf", "figures": [_figure_truth("S0-x-p1-f1", "確定", pairs=5)]}]
    gate = s0.exit_gate(clean, reviewer=broken, tag="abc")
    assert "切れた" in gate["審査"]["失敗"] and gate["門"] == "仮で進める"
    [question] = gate["審査の問い"]
    assert question["入力の型"] == "I6" and question["状態"] == "開いている"
    assert gate["審査"]["指摘"] == []
    rec = next(r for r in gate["審査の記録"] if r["番号"] == "S0-abc-review-ai")
    assert rec["状態"] == "不明" and rec["確かめ"] == "通らない"
    assert s0.exit_gate(clean, reviewer=lambda r: "ok", tag="abc")["審査"]["失敗"]
    # 呼ばなかった時は呼んでいないと書く（数えない）
    assert s0.exit_gate(clean)["審査"] == {"呼んだ": False} and s0.exit_gate(clean)["門"] == "進める"


def _reviewed_result():
    clean = [{"page": 1, "kind": "cad_pdf", "figures": [_figure_truth("S0-x-p1-f1", "確定", pairs=5)]}]
    gate = s0.exit_gate(clean, reviewer=lambda r: {"ありえない": [
        {"行": "S0-x-p1-f1", "数字": "1/100", "合わない相手": "同じ頁の図で縮尺が割れる", "理由": "x"}]},
        tag="abcdef123456", target="a.pdf")
    truth = {"pages": clean, "gate": dict(gate), "審査": gate["審査"], "source_sha256": "abcdef123456" + "0" * 52}
    records = list(gate["審査の記録"]) + [{"番号": "S0-abcdef123456-gate", "段": "S0", "値": dict(gate), "状態": "仮",
                                           "理由": gate["理由"], "確かめ": "通った"}]
    return {"truth": truth, "questions": list(gate["審査の問い"]), "records": records, "summary": {"gate": dict(gate)}}


def test_s0_review_question_takes_an_i6_answer_and_recounts_the_gate():
    result = _reviewed_result()
    number = result["questions"][0]["番号"]
    assert result["truth"]["gate"]["門"] == "仮で進める"
    with pytest.raises(ValueError):
        s0.answer_review(result, number, "このままでよい", "  ", who="積算士")      # 理由の空は受けない（I6）
    with pytest.raises(ValueError):
        s0.answer_review(result, number, "たぶん", "x", who="積算士")
    with pytest.raises(KeyError):
        s0.answer_review(result, "Q-none", "このままでよい", "x", who="積算士")
    # 既に保存した審査を渡せば、審査役を呼ばずに同じ数え方（答えの後・ほかの問いの答えの後の数え直し）
    again = s0.exit_gate(result["truth"]["pages"], result["questions"], review=result["truth"]["審査"])
    assert again["審査"]["人へ"] == 1 and again["門"] == "仮で進める" and again["審査の問い"] == []
    s0.answer_review(result, number, "このままでよい", "1/100 と 1/50 は別の図の表記", who="積算士")
    q = result["questions"][0]
    assert q["状態"] == "閉じた" and q["答え"] == {"選んだ": "このままでよい", "理由": "1/100 と 1/50 は別の図の表記",
                                                  "答えた人": "積算士"}
    assert result["truth"]["gate"]["門"] == "進める" and result["summary"]["gate"]["門"] == "進める"
    gate_rec = next(r for r in result["records"] if r["番号"] == "S0-abcdef123456-gate")
    assert gate_rec["値"]["門"] == "進める" and gate_rec["差し替え"]["前の状態"] == "仮"
    assert any(r["番号"] == f"{number}-answer" for r in result["records"])
    # 直す: 人が S0 の値の誤りを認めた＝上流がずれる。直すまで「直す待ち」で門は進めない
    result = _reviewed_result()
    s0.answer_review(result, number, "直す", "f1 の縮尺を 1/50 に", who="積算士")
    assert result["questions"][0]["状態"] == "直す待ち" and result["truth"]["gate"]["門"] == "進めない"
    assert any("直すと答えた" in k for k, _ in result["truth"]["gate"]["上流がずれる原因"])


def test_s0_gate_question_takes_an_i6_answer():
    stop = s0.exit_gate([{"page": 1, "kind": "cad_pdf", "figures": [_figure_truth("S0-x-p1-f1", "不明")]}])
    q = gates.management_question("Q-S0-abc-gate", "S0", "ファイル a.pdf の S0", stop)
    result = {"truth": {"pages": [], "gate": stop}, "questions": [q], "records": [], "summary": {"gate": stop}}
    s0.answer_review(result, "Q-S0-abc-gate", "直す", "f1 の縮尺を読み直す", who="管理")
    assert q["状態"] == "直す待ち" and q["答え"]["答えた人"] == "管理"


def test_management_question_only_when_the_gate_stops():
    stop = gates.outcome({"行き先の無い図": 2}, {"後回し": 3})
    assert stop["門"] == "進めない" and stop["後で詰める"] == [("後回し", 3)]
    q = gates.management_question("Q-S0-x-gate", "S0", "ファイル a.pdf の S0", stop)
    assert q["入力の型"] == "I6" and q["宛て"] == "管理" and q["候補"] == ["直す", "このままでよい"] and "行き先の無い図 2" in q["問い"]
    assert gates.management_question("Q", "S0", "a", gates.outcome({}, {"後回し": 1})) is None
    assert gates.outcome({}, {})["門"] == "進める" and gates.later_line(gates.outcome({}, {"後回し": 1})) == "後回し 1"


# ---------------------------------------------------------------- 0-4d 縮尺の要らない図（D66・D41）
_DB = [{"言い回し": "標準図", "照らし方": "含む", "役目": "縮尺不要", "種類": "縮尺不要", "状態": "確定"},
       {"言い回し": "N.S.", "照らし方": "含む", "役目": "縮尺不要", "種類": "縮尺不要", "状態": "確定"},
       {"言い回し": "模式図", "照らし方": "含む", "役目": "縮尺不要", "種類": "縮尺不要", "状態": "候補"}]


def _no_scale_page(page_title="1階伏図", first_title="配筋標準図", first_note=None):
    raw, figures = _mixed_page()
    for w in raw.words:
        if w["text"] == "1階伏図" and w["bbox"][0] > 1000:
            w["text"] = page_title
    figures[4] = {**figures[4], "title": first_title}                  # E（図 5・図の中に表記が無い）
    figures[5] = {**figures[5], "title": "参考 模式図"}                 # F（図 6）: 候補の行は使わない
    if first_note:
        raw.words.append(_word(first_note, 850, 600, 9))
    return raw, figures


def test_no_scale_figures_are_marked_by_the_phrase_database_and_keep_their_scale():
    raw, figures = _no_scale_page()
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1", no_scale_db=_DB)
    by_index = {f["index"]: f for f in page["figures"]}
    e = by_index[5]
    assert e["no_scale"]["縮尺不要"] is True and e["no_scale"]["言い回し"] == "標準図" and e["no_scale"]["当たった所"] == "図名"
    # 0-5 は流す: 縮尺不要でも決まった縮尺は捨てない（③ で 1/100）。後回しにしない
    assert e["decision"]["state"] == "確定" and e["deferred"] is None
    assert by_index[6]["no_scale"] is None                             # 候補の言い回し（模式図）では印を付けない
    assert by_index[1]["no_scale"] is None                             # 伏図は外さない
    # 言い回しはコードに書かない: 辞書に無ければ印は付かない
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1", no_scale_db=[])
    assert all(f["no_scale"] is None for f in page["figures"])
    # 既定の辞書（s1_synonyms.json）に 0-4d の言い回しがある
    assert {"標準図", "参考図", "特記仕様", "凡例", "N.S.", "NTS"} <= {r["言い回し"] for r in s0.no_scale_rows()}


def test_no_scale_is_not_given_to_figures_with_their_own_scale_and_reads_the_page_title():
    raw, figures = _no_scale_page(first_note="1/30")
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1", no_scale_db=_DB)
    e = next(f for f in page["figures"] if f["index"] == 5)
    assert e["own_notes"] and e["no_scale"]["縮尺不要"] is False and "0-5 に回す" in e["no_scale"]["理由"]
    # 頁の表題（表題欄の図名）に言い回しがあれば、図の中に表記の無い図に印。表記のある図（図 4・6・7）には付けない
    raw, figures = _no_scale_page(page_title="鉄骨構造標準図(2)", first_title=None)
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1", no_scale_db=_DB)
    marked = {f["index"]: f["no_scale"] for f in page["figures"] if f["no_scale"]}
    assert marked[5]["縮尺不要"] is True and marked[5]["当たった所"] == "頁の表題" and marked[1]["縮尺不要"] is False
    assert all(m["縮尺不要"] is (not next(f for f in page["figures"] if f["index"] == i)["own_notes"])
               for i, m in marked.items())


def test_deferred_figures_carry_a_reason_for_every_route():
    raw, figures = _mixed_page()
    raw.words = [w for w in raw.words if w["text"] not in ("図名", "縮尺", "1階伏図")]   # 表題欄を無くし ③ を通さない
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1", no_scale_db=_DB)
    e = next(f for f in page["figures"] if f["index"] == 5)
    assert e["decision"]["state"] == "不明" and e["deferred"]["決め直す手"] == s0.DEFER_STEP
    reasons = e["deferred"]["道ごとの理由"]
    assert set(reasons) == set(s0.ROUTES) and all(reasons.values())
    assert "表題欄" in reasons["③"] and "表記" in reasons["②"]
    assert all(f["deferred"] is None for f in page["figures"] if f["decision"]["state"] == "確定")



def test_no_scale_figure_that_is_not_decided_keeps_the_route_reasons_for_1_3b():
    # 1-3b（D66）: 縮尺不要の図は後回しにしないが、数量に使う図に戻った時のために道ごとの理由を残す（D69）
    raw, figures = _no_scale_page()
    raw.words = [w for w in raw.words if w["text"] not in ("図名", "縮尺", "1階伏図")]   # 表題欄を無くし ③ を通さない
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1", no_scale_db=_DB)
    e = next(f for f in page["figures"] if f["index"] == 5)
    assert e["no_scale"]["縮尺不要"] is True and e["decision"]["state"] == "不明" and e["deferred"] is None
    back = e["no_scale"]["戻した時の後回し"]
    assert back["決め直す手"] == s0.DEFER_STEP and set(back["道ごとの理由"]) == set(s0.ROUTES)
    assert all(back["道ごとの理由"].values())
    # 決まった縮尺不要の図には後回しの案を付けない
    raw, figures = _no_scale_page()
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1", no_scale_db=_DB)
    assert "戻した時の後回し" not in next(f for f in page["figures"] if f["index"] == 5)["no_scale"]

def test_restored_no_scale_figures_get_their_own_question_group():
    """監査 T-V2-S0c-A 19: 縮尺不要で決まらない図にも、戻した時の後回しの組（-r）を作る。印の無い後回しの組（-g）とは別で、
    S2 が聞くのは S1 の 1-3b で戻った時だけ"""
    raw, figures = _no_scale_page()
    raw.words = [w for w in raw.words if w["text"] not in ("図名", "縮尺", "1階伏図")]   # 表題欄を無くし ③ を通さない
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1", no_scale_db=_DB)
    plans = s0.defer_groups(page["figures"], "S0-x-p1", "x.pdf#p1")
    restored = [p for p in plans if p["縮尺不要から戻した時だけ"]]
    normal = [p for p in plans if not p["縮尺不要から戻した時だけ"]]
    e = next(f for f in page["figures"] if f["index"] == 5)
    assert [p["組"] for p in restored] == ["Q-S0-x-p1-scale-r1"] and restored[0]["図"] == [e["number"]]
    assert e["no_scale"]["戻した時の後回し"]["組"] == "Q-S0-x-p1-scale-r1" and "1-3b" in restored[0]["聞く時"]
    assert all(p["組"].startswith("Q-S0-x-p1-scale-g") for p in normal)
    assert all(f["deferred"]["組"].startswith("Q-S0-x-p1-scale-g") for f in page["figures"] if f.get("deferred"))
    assert e["number"] not in [n for p in normal for n in p["図"]]


def test_run_document_defers_instead_of_asking_and_shelves_what_it_did_not_use(tmp_path):
    def page(pdf, number, size):
        _plan_page(pdf, number, size)
        pdf.drawString(900, 760, "NOTE 40 50")                          # 図の外の文字と数（棚へ）
        pdf.rect(700, 300, 120, 80)                                     # 寸法も表記も無い小さな図
        pdf.line(700, 300, 820, 380)
    content = _pdf(page, pages=1)
    result = s0.run_document("plan.pdf", content, out_dir=tmp_path)
    summary = result["summary"]
    assert not [q for q in result["questions"] if q["種類"] == "縮尺"]  # D67: 縮尺はすぐ聞かない
    figures = [f for p in result["truth"]["pages"] for f in p["figures"]]
    for f in figures:
        if f["state"] != "確定" and f["数量に使う"]:
            assert f["deferred"] and all(f["deferred"]["道ごとの理由"][r] for r in s0.ROUTES)
    shelf = [r for r in result["records"] if r.get("仮置き")]
    assert summary["shelf"] == len(shelf) and shelf
    assert all(r["状態"] == "仮" and {"読んだ段と手", "最初の読み", "使う段の手", "後の読み", "行き先", "出どころが別か",
                                      "置いた訳"} <= set(r["仮置き"]) for r in shelf)
    assert all(r["仮置き"]["最初の読み"] == r["値"] for r in shelf)
    # D71: 行き先の初めは全部「未定（使う段で決める）」。「参考として残した」は 8-2b・8-2d が決める
    assert {r["仮置き"]["行き先"] for r in shelf} == {s0.SHELF_UNDECIDED}
    assert not any("参考として残した" in str(r["仮置き"]) for r in shelf)
    # 後回しの経緯は行き先と別の欄（決め直す手と道ごとの理由）
    later = [r for r in shelf if "後回しの経緯" in r["仮置き"]]
    assert len(later) == summary["deferred"] and all(r["仮置き"]["後回しの経緯"]["決め直す手"] == s0.DEFER_STEP for r in later)
    check = summary["shelf_check"]
    assert check["どちらでもない"] == [] and check["文字がどちらでもない図"] == []
    assert check["使った"] + check["棚"] == check["図と塊"]
    assert check["文字を使った"] + check["文字を棚に置いた"] == check["確定の図の文字"]
    gate = summary["gate"]
    assert gate["行き先の無い図"] == [] and gate["門"] in ("進める", "仮で進める") and gate["後回し"] == summary["deferred"]
    assert not [q for q in result["questions"] if q["種類"] == "門"]     # 止まらない門は管理宛ての問いを出さない


def test_shelf_keeps_the_unused_note_of_a_decided_figure_with_its_position():
    """監査 T-V2-S0c-A 17: 縮尺が決まった図でも、縮尺の表記と寸法の数字でない文字（注記）は棚に置き、棚から引ける"""
    figure = {"number": "S0-x-p1-f1", "bbox_pt": [0, 0, 100, 100], "state": "確定", "数量に使う": True,
              "own_notes": [{"text": "1/100", "mm_per_pt": 35.3}], "mm_per_pt": 10,
              "data": {"texts": [{"text": "1/100", "bbox_mm": [1, 1, 2, 2]}, {"text": "3,600", "bbox_mm": [3, 3, 4, 4]},
                                 {"text": "スラブ厚さ150", "bbox_mm": [10, 20, 30, 25]}]}}
    page = {"page": 1, "figures": [figure], "blocks": []}
    items = s0.shelf_items(page, "a.pdf#p1")
    assert len(items) == 1 and items[0]["番号"] == "S0-x-p1-f1-shelf-texts" and figure["棚"] == items[0]["番号"]
    assert items[0]["仮置き"]["最初の読み"]["文字"] == [
        {"文字": "スラブ厚さ150", "bbox_mm": [10, 20, 30, 25], "bbox_紙pt": [1, 2, 3, 2.5], "並び": 2},
    ]
    assert items[0]["仮置き"]["行き先"] == s0.SHELF_UNDECIDED
    check = s0.shelf_check([page])
    assert (check["使った"], check["棚"], check["確定の図の文字"], check["文字を使った"], check["文字を棚に置いた"]) == (1, 0, 3, 2, 1)
    # 使わなかった文字の無い確定の図は棚に置かない（網羅は 使った で満ちる）
    figure2 = dict(figure, number="S0-x-p1-f2", data={"texts": figure["data"]["texts"][:2]})
    assert s0.shelf_items({"page": 1, "figures": [figure2], "blocks": []}, "a.pdf#p1") == []
    assert s0.shelf_check([{"page": 1, "figures": [figure2]}])["文字がどちらでもない図"] == []



# ---------------------------------------------------------------- 監査 T-V2-S0c-A 15・16（0-5 の道・0-7 の 20mm）
def test_route_one_needs_a_dimension_between_grid_lines():
    k = 50 * PT_MM
    note = [{"mm_per_pt": k, "text": "1/50"}]
    loose = _pairs([(1200, 1200 / k)])                 # 通り芯に載らない寸法（部材の幅など）
    refused = s0.decide_scale(loose, note)
    assert refused["state"] == "不明" and "① を通さない" in refused["reason"]
    grid = _pairs([(1200, 1200 / k)])
    grid[0]["grid"] = True
    decided = s0.decide_scale(grid, note)
    assert decided["state"] == "確定" and decided["根拠"] == {"通り芯間の寸法": [1200], "表記": "1/50"}
    assert "0-5 の ①" in decided["reason"]


def test_mark_grid_pairs_needs_long_lines_at_both_ends():
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    _dimension_chain(raw, [6000], 100, x0=200.0, y=150.0)
    a, b = 200.0, 200.0 + 6000 / (100 * PT_MM)
    box = (150.0, 100.0, 500.0, 500.0)
    pairs = s0.dimension_pairs(raw)
    assert s0.mark_grid_pairs(s0.grid_index(raw), pairs, box) == 0      # 補助線（19pt）だけでは通り芯でない
    for x in (a, b):                                                  # 一点鎖線の通り芯（線分の和で箱の高さの 4 割以上）
        for y in range(160, 480, 20):
            raw.segments.append((x, float(y), x, float(y) + 14, 0.2, False, "#000"))
    pairs = s0.dimension_pairs(raw)
    assert s0.mark_grid_pairs(s0.grid_index(raw), pairs, box) == 1 and pairs[0]["grid"] is True
    # 片方の端だけ通り芯なら通り芯間とみない
    raw.segments = [seg for seg in raw.segments if not (seg[0] == b and seg[2] == b and seg[3] - seg[1] == 14)]
    pairs = s0.dimension_pairs(raw)
    assert s0.mark_grid_pairs(s0.grid_index(raw), pairs, box) == 0


def test_two_undecided_figures_do_not_confirm_each_other():
    # 監査 T-V2-S0c-A 15 の反例: 表記・表題欄なしの 2 図に同じ比の寸法を各 3 種 → 確定 0・後回し 2
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    boxes = [(100.0, 100.0, 500.0, 400.0), (600.0, 100.0, 1000.0, 400.0)]
    for box in boxes:
        _dimension_chain(raw, [1800, 2400, 3000], 100, x0=box[0] + 20, y=box[1] + 150)
        _ring(raw, box)
    figures = [{"bbox": box, "kind": "plan", "title": None, "title_bbox": None} for box in boxes]
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    assert [f["decision"]["state"] for f in page["figures"]] == ["不明", "不明"]
    assert all(f["deferred"] and f["deferred"]["決め直す手"] == s0.DEFER_STEP for f in page["figures"])


def test_neighbour_route_uses_only_a_decided_figure():
    # 表記の無い図は、寸法の対と表記で決まった図とだけ照らす（照らした図と根拠を残す）
    raw, figures = _mixed_page()
    raw.words = [w for w in raw.words if w["text"] != "S=1/100"]       # 図枠の表記も無い頁
    box = (450.0, 350.0, 750.0, 480.0)
    _dimension_chain(raw, [1500, 2100, 2700], 100, x0=470.0, y=420.0)
    figures.append({"bbox": box, "kind": "untitled", "title": None, "title_bbox": None})
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    h = next(f for f in page["figures"] if f["index"] == 8)
    assert h["decision"]["state"] == "確定" and h["decision"]["route"] == "同じ頁の決まった図"
    assert h["decision"]["source_figure"] == "S0-x-p1-f1" and h["decision"]["根拠"]["照らした図"] == "S0-x-p1-f1"
    assert h["decision"]["優先順"] == list(s0.ROUTE_ORDER)


def test_route_two_refuses_competing_sources():
    # 図の中に 1/100 と 1/50 の 2 つの表記があり、同じ頁に 1/100 と 1/50 の決まった図がある → 最初の一致を採らない
    raw, figures = _mixed_page()
    raw.words.append(_word("1/50", 820, 120, 9))                       # 図 D の中にもう 1 つの表記
    box = (450.0, 330.0, 780.0, 480.0)
    _dimension_chain(raw, [1200, 1500, 1800], 50, x0=470.0, y=420.0)
    raw.words.append(_word("1/50", 470, 440, 9))
    figures.append({"bbox": box, "kind": "untitled", "title": None, "title_bbox": None})
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    by_index = {f["index"]: f for f in page["figures"]}
    assert by_index[8]["decision"]["state"] == "確定"
    d = by_index[4]
    assert d["decision"]["state"] == "不明" and "競合" in d["decision"]["reason"]
    assert "競合" in d["deferred"]["道ごとの理由"]["②"]


def test_actual_check_is_exactly_20mm_on_every_dimension_line():
    # 監査 T-V2-S0c-A 16 の手計算: 100mm/pt・10pt・数字 1,030mm は差 30mm → 不一致 1／1 → 0-6 へ戻す
    one = s0.check_actual(_pairs([(1030, 10.0)]), 100.0)
    assert one["checked"] == 1 and one["mismatched"] == 1 and one["back_to_question"] and one["result"] == "戻す"
    assert s0.check_actual(_pairs([(1015, 10.0)]), 100.0)["mismatched"] == 0
    k = 100 * PT_MM
    good = _pairs([(v, v / k) for v in (1800, 2400, 3000, 3600, 4500, 6000, 7200)])
    bad = _pairs([(v, v / k + 1.0) for v in (1000, 1100, 1200)])      # 1pt ≒ 35mm 長い
    held = s0.check_actual(good + bad, k)
    assert held["result"] == "保留" and held["held"] and not held["back_to_question"]
    assert [m["value"] for m in held["保留"]] == [1000, 1100, 1200] and held["marks"] == []
    marked = s0.check_actual(good + bad[:2], k)
    assert marked["result"] == "印" and len(marked["marks"]) == 2 and marked["保留"] == []
    # 0-5 で選んだ比の群の外の寸法線も照らす（図の全部の寸法線）
    raw, figures = _mixed_page()
    raw.words.append({"text": "5,000", "bbox": [300.0, 180.0, 318.0, 187.0], "dir": "h", "size": 7.0})
    raw.segments.append((290.0, 189.0, 330.0, 189.0, 0.25, False, "#000"))
    raw.segments += [(288.0, 191.0, 292.0, 187.0, 0.25, False, "#000"), (328.0, 191.0, 332.0, 187.0, 0.25, False, "#000")]
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    a = next(f for f in page["figures"] if f["index"] == 1)
    assert a["decision"]["state"] == "確定" and a["check"]["checked"] == 4 and a["check"]["mismatched"] == 1
    assert a["check"]["marks"][0]["value"] == 5000


def test_route_one_refusal_survives_a_later_route_refusal():
    # ③ が断っても ① を通さなかった理由を消さない（後回しの道ごとの理由に残る・D69）
    figure = {"pairs": _pairs([(1200, 1200 / (50 * PT_MM))]), "notes": [{"mm_per_pt": 50 * PT_MM, "text": "1/50"}],
              "own_notes": [], "decision": {"reason": "① を通さない: 通り芯間と確かめられない（③ の比 1/200 と図の中の寸法線の 1／1 が合わない（③ で決めない））"}}
    reasons = s0.defer_reasons(figure, {"状態": "一つ"}, [{"number": "x"}])
    assert "① を通さない" in reasons["①"] and "③ で決めない" in reasons["③"]


# ---------------------------------------------------------------- 監査 T-V2-S0c-A 2・3（一意の所属を先に・図の外の表記・答えの後）
def test_overlapping_boxes_do_not_share_dimensions_for_the_scale():
    # 監査 T-V2-S0c-A 2: 重なる箱の両方に同じ寸法の対を入れていた。外側の図は内側の図の寸法で確定しない
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    outer, inner = (50.0, 50.0, 900.0, 700.0), (300.0, 200.0, 700.0, 500.0)
    _ring(raw, outer)
    _ring(raw, inner)
    _dimension_chain(raw, [1800, 2400, 3000], 100, x0=320.0, y=490.0)    # 内側の図の中の寸法（1/100・輪と交わらない）
    raw.words.append(_word("1/100", 100, 650, 9))                         # 外側の図だけにある表記
    figures = [{"bbox": outer, "kind": "plan", "title": None, "title_bbox": None},
               {"bbox": inner, "kind": "untitled", "title": None, "title_bbox": None}]
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    by_index = {f["index"]: f for f in page["figures"]}
    assert by_index[1]["pairs"] == [] and len(by_index[2]["pairs"]) == 3
    assert by_index[1]["decision"]["state"] == "不明"                     # 前は内側の寸法と外側の表記で「確定」になった
    assert [n["text"] for n in by_index[1]["own_notes"]] == ["1/100"] and by_index[2]["own_notes"] == []
    # 同じ広さの箱が重なる（持ち主が決まらない）数字は、どちらの図の根拠にもせず、触れた図を保留にする
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    a, b = (100.0, 100.0, 500.0, 400.0), (300.0, 100.0, 700.0, 400.0)
    _ring(raw, a)
    _ring(raw, b)
    _dimension_chain(raw, [1800, 2400, 3000], 100, x0=320.0, y=385.0)    # 2 つの箱の重なり（輪と交わらない）
    raw.words.append(_word("1/100", 120, 380, 9))
    figures = [{"bbox": box, "kind": "plan", "title": None, "title_bbox": None} for box in (a, b)]
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    first = next(f for f in page["figures"] if f["index"] == 1)
    assert first["所属の保留"] > 0 and first["decision"]["state"] == "不明" and "持ち主" in first["decision"]["reason"]
    assert first["deferred"] and "持ち主" in first["deferred"]["道ごとの理由"]["①"]
    assert any(o["決まらない"] for o in page["overlaps"])


def test_stray_notation_outside_the_figures_is_not_borrowed():
    # 監査 T-V2-S0c-A 3: 図の外の表記（表題欄でない文字）を寸法の対と照らして、③ の検査の前に確定していた
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    box = (100.0, 100.0, 500.0, 400.0)
    _dimension_chain(raw, [1800, 2400, 3000], 100, x0=120.0, y=250.0)
    raw.words.append(_word("1/100", 700, 420, 9))                         # どの図にも表題欄にも入らない表記
    figures = [{"bbox": box, "kind": "plan", "title": None, "title_bbox": None}]
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    figure = page["figures"][0]
    assert page["title_block"]["状態"] == "表題欄が無い"
    assert figure["decision"]["state"] == "不明" and figure["notes"] == [] and figure["notes_from"] is None
    assert figure["sheet_notes"] and "表題欄" in figure["deferred"]["道ごとの理由"]["①"]
    # 表題欄（見出し「縮尺」の 1 つの比）があれば、③ と同じ検査を通った表記として借りて決める
    raw.words += [_word("図名", 1040, 800), _word("1階伏図", 1080, 800), _word("縮尺", 1040, 820), _word("S=1/100", 1080, 820, 9)]
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    figure = page["figures"][0]
    assert figure["notes_from"] == "表題欄" and [n["text"] for n in figure["notes"]] == ["S=1/100"]
    assert figure["decision"]["state"] == "確定" and figure["decision"]["basis"] == "寸法の対と表記"


def test_answer_scale_uses_the_owner_rule_and_saves_the_gate_before_closing(tmp_path):
    # 監査 T-V2-S0c-A 3: 答えの後の実寸化が持ち主を当て直さず（重なる箱の内側の線まで入れた）、保存した唯一の正・門・
    # 後回しも古いままだった。答えは、持ち主どおりの実寸・後回しの置き換え・門・保存がそろってから閉じる
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    outer, inner = (50.0, 50.0, 900.0, 700.0), (60.0, 60.0, 250.0, 200.0)   # 内側の箱は外側の輪から離す
    _ring(raw, outer)
    _ring(raw, inner)
    sha = "ab" * 32
    plan = {"決め直す手": s0.DEFER_STEP, "道ごとの理由": {r: "足りない" for r in s0.ROUTES}, "組": "Q-S0-x-p1-scale-g1"}
    figs = [{"number": "S0-x-p1-f1", "bbox_pt": list(outer), "state": "不明", "mm_per_pt": None, "数量に使う": True,
             "deferred": plan, "question": None, "data": {"lines": [], "fills": [], "texts": []}, "data_unit": "紙の上の mm"},
            {"number": "S0-x-p1-f2", "bbox_pt": list(inner), "state": "確定", "mm_per_pt": 100 * PT_MM, "数量に使う": True,
             "route": "寸法の対", "basis": "寸法の対と表記",
             "縮尺の比較": {"番号": "S0-x-p1-f2-scale", "図": "S0-x-p1-f2", "比_mm_per_紙pt": 100 * PT_MM,
                      "比較した比_mm_per_紙pt": 100 * PT_MM, "根拠": {"表記": "1/100"}}}]
    truth = {"version": s0.VERSION, "source_sha256": sha, "pages": [{"page": 1, "kind": "cad_pdf", "figures": figs, "blocks": []}]}
    truth["gate"] = s0.exit_gate(truth["pages"])
    assert truth["gate"]["後回し"] == 1 and truth["gate"]["決まった"] == 1
    saved = s0.save_truth(truth, tmp_path)
    q = s0.question("Q-S0-x-p1-scale-g1", "縮尺", "図 1", "1/200 でよいですか", "後回し", figures=["S0-x-p1-f1"])
    records = [s0.make_record("S0-x-p1-f1-scale", "図 1 の縮尺", None, "仮", "線", ["D2"], "後回し", page="a.pdf#p1"),
               s0.make_record(f"S0-{sha[:12]}-gate", "門", truth["gate"], "仮", "線", ["D55"], "門", page="ファイル全体")]
    summary = {"decided": 1, "undecided": 1, "deferred": 1, "gate": truth["gate"]}
    result = {"questions": [q], "records": records, "truth": truth, "saved": saved, "summary": summary}
    s0.answer_scale(result, "Q-S0-x-p1-scale-g1", 200, raw)
    figure = truth["pages"][0]["figures"][0]
    assert len(figure["data"]["lines"]) == 16                             # 外側の輪だけ（内側の輪 16 本は小さい図の物）
    assert figure["deferred"] is None and figure["答え"]["前の後回し"] == s0.DEFER_STEP
    assert truth["gate"]["後回し"] == 0 and truth["gate"]["決まった"] == 2 and summary["deferred"] == 0
    gate_record = next(r for r in result["records"] if r["番号"] == f"S0-{sha[:12]}-gate")
    assert gate_record["値"]["決まった"] == 2 and gate_record["差し替え"]["前の値"]["決まった"] == 1
    reloaded = s0.load_truth(Path(result["saved"]["path"]))                # 読み直しても答えの後の正
    again = reloaded["pages"][0]["figures"][0]
    assert again["state"] == "確定" and again["scale_on_page"] == 200 and len(again["data"]["lines"]) == 16
    assert reloaded["gate"]["決まった"] == 2 and q["状態"] == "閉じた"


def test_answer_scale_does_not_close_when_the_truth_cannot_be_saved(tmp_path):
    raw = s0.PageRaw(page=1, size=(10.0, 10.0), segments=[(1, 1, 5, 1, 0.3, False, "#000")])
    figure = {"number": "S0-x-p1-f2", "bbox_pt": [0, 0, 10, 10], "state": "不明", "mm_per_pt": None}
    truth = {"source_sha256": "cd" * 32, "pages": [{"page": 1, "figures": [figure]}]}
    blocked = tmp_path / "file"
    blocked.write_text("x")                                               # 置き場がファイル（保存できない）
    q = s0.question("Q-S0-x-p1-f2-scale", "縮尺", "図 2", "?", "対が無い", figures=["S0-x-p1-f2"])
    result = {"questions": [q], "records": [], "truth": truth}
    with pytest.raises((s0.S0Stop, OSError)):
        s0.answer_scale(result, "Q-S0-x-p1-f2-scale", 50, raw, out_dir=blocked / "sub")
    assert q["状態"] != "閉じた" and figure["state"] == "不明" and "data" not in figure


# ---------------------------------------------------------------- 監査 T-V2-S0c-A 10・11（受付の一式・差し替え・手拾い・混ざる頁）
def _image(pdf, x, y, w, h):
    from reportlab.lib.utils import ImageReader
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("L", (200, 140), 200).save(buffer, format="PNG")
    pdf.drawImage(ImageReader(io.BytesIO(buffer.getvalue())), x, y, width=w, height=h)


def _scan_page(pdf, page, size):
    _image(pdf, 0, 0, *size)


def _mixed_scan_page(pdf, page, size):
    """線 1 本と、頁の 6 割を覆う画像。画像の上の文字（読み取りの文字か CAD の文字か分からない）と画像の外の文字"""
    width, height = size
    _image(pdf, 0, height * 0.4, width, height * 0.6)
    pdf.setLineWidth(0.5)
    pdf.line(50, 50, 500, 50)
    pdf.setFont("Helvetica", 10)
    pdf.drawString(100, height * 0.8, "OVERIMAGE")
    pdf.drawString(100, 100, "OUTSIDE")


def test_run_inputs_receives_the_whole_set_once_and_survives_broken_and_jww(tmp_path):
    content = _pdf(_plan_page, pages=1)
    files = [("plan.pdf", content), ("copy.pdf", content), ("broken.pdf", b"%PDF-1.4 broken"), ("old.jww", b"JwwData.x")]
    ran = s0.run_inputs(files, out_dirs=[tmp_path / str(i) for i in range(4)])
    assert [i["file"] for i in ran["items"]] == ["plan.pdf", "copy.pdf", "broken.pdf", "old.jww"]
    plan, copy_, broken, jww = ran["items"]
    assert copy_["result"] is None and copy_["same_as"] == "plan.pdf"          # 同じ指紋は 1 つ（一式で受け付けた）
    assert len(ran["received"]["files"]) == 3 and ran["received"]["duplicates"] == [{"file": "copy.pdf", "same_as": "plan.pdf"}]
    assert plan["result"]["truth"] is not None
    for item, kind in ((broken, "壊れたファイル"), (jww, "JWW")):
        assert item["result"]["truth"] is None                                    # 入口が添字で落ちない
        q = next(q for q in item["questions"] if q["種類"] == kind)
        assert q["打ち込む型"] == "I5" and q["差し替える物"]["頁"] is None and q["手"] == s0.REPLACE_KINDS[kind]
        waiting = [r for r in item["records"] if r["問いの番号"] == q["番号"]]
        assert waiting and all(r["状態"] == "不明" and r["値"] == s0.WAITING for r in waiting)


def test_scan_page_waits_for_a_replacement_then_becomes_a_proven_hand_pick(tmp_path):
    content = _pdf(lambda pdf, page, size: (_plan_page if page == 1 else _scan_page)(pdf, page, size), pages=2)
    result = s0.run_document("a.pdf", content, out_dir=tmp_path)
    q = next(q for q in result["questions"] if q["種類"] == "画像だけの頁")
    assert q["打ち込む型"] == "I5" and q["差し替える物"]["頁"] == 2 and q["差し替える物"]["部分"] == "頁全体"
    record = next(r for r in result["records"] if r["問いの番号"] == q["番号"])
    assert record["状態"] == "不明" and record["値"] == s0.WAITING                # 開いている間は手拾いの確定にしない
    page = next(p for p in result["truth"]["pages"] if p["page"] == 2)
    assert page["unread"]["状態"] == s0.WAITING and result["summary"]["gate"]["差し替え待ち"] == 1
    answer = s0.answer_hand_pick(result, q["番号"])
    assert q["状態"] == "閉じた" and answer["答え"] == "手拾い"
    record = next(r for r in result["records"] if r["問いの番号"] == q["番号"])
    assert record["状態"] == "手拾い" and record["差し替え"]["前の値"] == s0.WAITING
    assert all(record["手拾いの証明"][k] for k in s0.HAND_PICK_PROOF) and len(record["手拾いの証明"]["試した道"]) == 3
    assert page["unread"]["状態"] == "手拾い" and result["summary"]["gate"]["手拾い"] == 1
    assert result["summary"]["gate"]["門"] != "進めない"
    saved = s0.load_truth(Path(result["saved"]["path"]))
    assert next(p for p in saved["pages"] if p["page"] == 2)["unread"]["状態"] == "手拾い"
    with pytest.raises(ValueError):
        s0.answer_hand_pick(result, q["番号"])                                    # 閉じた問いに 2 度答えない
    again = s0.run_document("a.pdf", content, page_answers=[answer])              # 流し直しで同じ問いを出し直さない（D19）
    assert not [x for x in again["questions"] if x["種類"] == "画像だけの頁"]
    assert next(p for p in again["truth"]["pages"] if p["page"] == 2)["unread"]["状態"] == "手拾い"
    assert any(r["状態"] == "手拾い" and r.get("手拾いの証明") for r in again["records"])


def test_replacement_goes_back_through_intake_and_a_broken_replacement_keeps_the_question_open(tmp_path):
    content = _pdf(lambda pdf, page, size: (_plan_page if page == 1 else _scan_page)(pdf, page, size), pages=2)
    inputs = [("a.pdf", content)]
    result = s0.run_document("a.pdf", content, out_dir=tmp_path)
    q = next(q for q in result["questions"] if q["種類"] == "画像だけの頁")
    with pytest.raises(ValueError):
        s0.answer_replacement(inputs, result, q["番号"], ("bad.pdf", b"%PDF-1.4 broken"))
    assert q["状態"] == "開いている"
    new = _pdf(_plan_page, pages=1, size=(1191.0, 842.0)) + b"\n%p2"
    done = s0.answer_replacement(inputs, result, q["番号"], ("a-p2.pdf", new))
    assert [n for n, _c in done["inputs"]] == ["a.pdf", "a-p2.pdf"] and len(done["received"]["files"]) == 2
    assert q["状態"] == "閉じた" and done["answer"]["答え"] == "差し替えた"
    page = next(p for p in result["truth"]["pages"] if p["page"] == 2)
    assert page["unread"]["状態"] == "差し替えた" and page["unread"]["差し替え"] == "a-p2.pdf"
    record = next(r for r in result["records"] if r["問いの番号"] == q["番号"])
    assert record["状態"] == "確定" and record["出どころ"] == "人"
    # ファイルの問い（壊れた）は、そのファイルと入れ替えて 0-1 を通り直す
    received = s0.receive([("a.pdf", content), ("broken.pdf", b"%PDF-1.4 broken")])
    bq = received["questions"][0]
    done = s0.answer_replacement([("a.pdf", content), ("broken.pdf", b"%PDF-1.4 broken")], received, bq["番号"],
                                 ("fixed.pdf", new))
    assert [n for n, _c in done["inputs"]] == ["a.pdf", "fixed.pdf"] and not done["received"]["questions"]
    assert bq["状態"] == "閉じた"
    # JWW を手拾いにすると、ファイルの記録が証明つきの手拾いになる
    jww = s0.run_document("old.jww", b"JwwData.x")
    answer = s0.answer_hand_pick(jww, jww["questions"][0]["番号"])
    record = next(r for r in jww["records"] if r["問いの番号"] == answer["問い"])
    assert record["状態"] == "手拾い" and record["手拾いの証明"]["手"] == "0-4b"


def test_mixed_page_keeps_the_lines_asks_for_the_image_part_and_holds_words_over_the_image(tmp_path):
    content = _pdf(_mixed_scan_page, pages=1)
    result = s0.run_document("m.pdf", content, out_dir=tmp_path)
    page = result["truth"]["pages"][0]
    assert page["kind"] == "cad_pdf" and page["mixed"] is True and page["counts"]["lines"] >= 1   # 線を落とさない
    part = page["image_parts"]
    assert part["状態"] == s0.WAITING and len(part["位置_pt"]) == 1 and part["手"] == "0-4"
    assert [w["text"] for w in part["保留の文字"]] == ["OVERIMAGE"]
    texts = [t.get("text") for f in page["figures"] for t in f["data"]["texts"]] + \
            [t.get("text") for b in page["blocks"] for t in (b.get("data") or {}).get("texts", [])]
    assert "OVERIMAGE" not in texts and "OUTSIDE" in texts                     # 画像の上の文字は図の読みに使わない
    q = next(q for q in result["questions"] if q["種類"] == "画像の部分")
    assert q["打ち込む型"] == "I5" and q["差し替える物"]["位置_pt"] == part["位置_pt"]
    record = next(r for r in result["records"] if r["番号"].endswith("-image"))
    assert record["状態"] == "不明" and record["根拠の位置"]["紙の上の位置"] is not None
    assert any(r["番号"].endswith("-heldtext") for r in result["records"])
    gate = s0.exit_gate(result["truth"]["pages"], result["questions"])
    assert gate["印の無い画像の部分"] == [] and gate["差し替え待ち"] == 1
    gate = s0.exit_gate(result["truth"]["pages"], [x for x in result["questions"] if x is not q])
    assert gate["印の無い画像の部分"] == [1] and gate["門"] == "進めない"
    answer = s0.answer_hand_pick(result, q["番号"])
    assert page["image_parts"]["状態"] == "手拾い" and answer["手拾いの証明"]["場所"]["位置_pt"] == part["位置_pt"]
    # 何度呼んでも同じ文字を外す（答えの後の実寸化でも同じ）
    raw = s0.PageRaw(page=1, size=(100.0, 100.0), images=[(0.0, 0.0, 50.0, 50.0)],
                     words=[_word("IN", 10, 10), _word("OUT", 70, 70)])
    assert [w["text"] for w in s0.hold_image_words(raw)] == ["IN"] and s0.hold_image_words(raw) == []


def test_scan_page_svg_finds_images_placed_with_use_from_defs(tmp_path):
    """pdftocairo は画像を defs に置き <use> で貼る。貼った位置で画像の範囲を数える（監査 T-V2-S0c-A 11）"""
    svg = tmp_path / "p.svg"
    svg.write_text("""<?xml version="1.0"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 200 100">
<defs><image id="source-5" x="0" y="0" width="20" height="10" xlink:href="data:"/></defs>
<g transform="matrix(1,0,0,1,10,5)"><use xlink:href="#source-5" transform="matrix(2,0,0,3,0,0)"/></g>
</svg>""", encoding="utf-8")
    raw = s0.scan_page_svg(svg, 1)
    assert raw.images == [(10.0, 5.0, 50.0, 35.0)]


# ---------------------------------------------------------------- 0-3 取り出しの欠け（監査 T-V2-S0c-A 12）
SVG_RAW = """<?xml version="1.0"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 200 100">
<defs><g id="glyph-0-1"><path d="M 0 0 L 1 1"/></g></defs>
<path d="M 10 10 C 10 20 20 30 30 30" stroke="#000" stroke-width="0.5" fill="none"/>
<path d="M 40 40 L 60 40 L 60 60 Z" fill="rgb(100%, 100%, 100%)" stroke="none"/>
<path d="M 70 70 A 5 5 0 0 1 80 80" stroke="#000" fill="none"/>
<use xlink:href="#glyph-0-1" x="100" y="20"/>
<use xlink:href="#glyph-0-1" x="105" y="20"/>
<use xlink:href="#other" x="150" y="50"/>
</svg>"""


def test_scan_keeps_curve_control_points_white_fills_glyphs_and_what_it_cannot_read(tmp_path):
    path = tmp_path / "p.svg"
    path.write_text(SVG_RAW, encoding="utf-8")
    raw = s0.scan_page_svg(path, 1)
    # 曲線は弦（10,10→30,30 の直線）にせず、制御点のまま残す
    assert raw.curves == [((10.0, 10.0), (10.0, 20.0), (20.0, 30.0), (30.0, 30.0), 0.5, False, "#000")]
    assert not any(s[:4] == (10.0, 10.0, 30.0, 30.0) for s in raw.segments)
    # 白の塗りは捨てずに分ける（塗りの図形には入れない）
    assert raw.masks and raw.masks[0][0] == (40.0, 40.0, 60.0, 60.0) and not raw.fills
    # 字形の置き場（文字の向きを字の並びで決める）
    assert raw.glyphs == [(100.0, 20.0), (105.0, 20.0)]
    # 読めない命令（A）と、貼る先が分からない use は、位置と理由つきで残す
    kinds = [x["要素"] for x in raw.skipped]
    assert any("A" in k for k in kinds) and any(k.startswith("use") for k in kinds)
    assert all(x["理由"] for x in raw.skipped)
    arc = next(x for x in raw.skipped if "A" in x["要素"])
    assert arc["位置_pt"] is not None


def test_word_direction_comes_from_the_glyph_order_not_the_box():
    # 「11」は細い 2 字で、箱は縦長（幅 7・高さ 10）。箱の縦横では縦書きと取り違えるが、字は横に並ぶ
    words = [{"text": "11", "bbox_2d": [0.1, 0.1, 0.107, 0.12]}]
    size = (1000.0, 500.0)
    glyphs = [(100.5, 59.0), (104.0, 59.0)]
    out = s0.words_in_pt(words, size, glyphs)
    assert out[0]["dir"] == "h" and out[0]["dir_source"] == s0.DIR_FROM_GLYPHS
    rotated = s0.words_in_pt([{"text": "1,800", "bbox_2d": [0.3, 0.1, 0.38, 0.12]}], size,
                             [(310.0, 60.0), (310.0, 56.0), (310.0, 52.0)])
    assert rotated[0]["dir"] == "v" and rotated[0]["dir_source"] == s0.DIR_FROM_GLYPHS
    alone = s0.words_in_pt(words, size)              # 字の並びが無い時だけ箱で推し、出どころを残す
    assert alone[0]["dir_source"] == s0.DIR_FROM_BOX


def _lines_only_page(pdf, page, size):
    pdf.setLineWidth(0.5)
    for i in range(6):
        pdf.line(100, 100 + 60 * i, 900, 100 + 60 * i)
        pdf.line(100 + 160 * i, 100, 100 + 160 * i, 400)
    pdf.circle(500, 600, 30)


def test_page_without_text_data_goes_to_a_typed_query_then_an_i4_question(tmp_path):
    content = _pdf(_lines_only_page)
    result = s0.run_document("lines.pdf", content, out_dir=tmp_path)
    page = result["truth"]["pages"][0]
    assert page["counts"]["words"] == 0 and page["counts"]["curves"] > 0
    query = result["ai_queries"][0]
    assert query["型"] == "Q5" and query["手"] == "0-3" and query["状態"] == "送っていない"
    assert set(query["答えの形"]) == {"見えた文字", "根拠"}
    q = next(q for q in result["questions"] if q["種類"] == s0.TEXT_KIND)
    assert q["打ち込む型"] == "I4" and q["手"] == "0-3" and q["状態"] == "開いている"
    assert page["text_route"] == {"状態": "人に聞く", "照会": query["番号"], "問い": q["番号"], "打ち込む型": "I4"}
    record = next(r for r in result["records"] if r["問いの番号"] == q["番号"])
    assert record["状態"] == "不明" and record["値"] == "不明"          # 空の値は 0-10 の ② で「不明」
    assert result["summary"]["ai_calls"] == 0
    with pytest.raises(ValueError):
        s0.answer_text(result, q["番号"], "  ")              # 空の答えは受けない（問いは開いたまま）
    assert q["状態"] == "開いている"
    answer = s0.answer_text(result, q["番号"], "基礎伏図 S=1:100")
    assert q["状態"] == "閉じた"
    record = next(r for r in result["records"] if r["問いの番号"] == q["番号"])
    assert record["状態"] == "確定" and record["出どころ"] == "人" and record["値"] == "基礎伏図 S=1:100"
    saved = s0.load_truth(Path(result["saved"]["path"]))
    assert saved["pages"][0]["text_route"]["状態"] == "人が打ち込んだ"
    again = s0.run_document("lines.pdf", content, out_dir=tmp_path / "again", page_answers=[answer])
    assert not [q for q in again["questions"] if q["種類"] == s0.TEXT_KIND]
    assert any(r["状態"] == "確定" and r["出どころ"] == "人" for r in again["records"] if r["番号"].endswith("-text"))


def test_page_without_text_data_uses_the_reader_when_given_and_falls_back_to_i4(tmp_path):
    def stroke_letter(pdf, page, size):
        pdf.line(101, 100, 105, 109)
        pdf.line(105, 109, 110, 100)
        pdf.line(103, 104, 108, 104)

    content = _pdf(stroke_letter)
    seen = []

    def reader(query):
        seen.append(query)
        return {"見えた文字": "1階伏図", "根拠": "左下の題"}
    result = s0.run_document("lines.pdf", content, out_dir=tmp_path, text_reader=reader)
    assert len(seen) == 1 and seen[0]["型"] == "Q5" and result["summary"]["ai_calls"] == 1
    check, = [q for q in result["questions"] if q["種類"] == s0.TEXT_KIND]
    assert check["候補"] == ["1階伏図"] and check["状態"] == "開いている"
    record = next(r for r in result["records"] if r["番号"].endswith("-text"))
    assert record["問いの番号"] == check["番号"]
    assert record["状態"] == "仮" and record["出どころ"] == "AI:Q5" and record["値"] == "1階伏図"
    assert record["AI の答え"]["根拠"] == "左下の題"
    broken = s0.run_document("lines.pdf", content, out_dir=tmp_path / "b",
                             text_reader=lambda query: {"見えた文字": "", "根拠": ""})
    q = next(q for q in broken["questions"] if q["種類"] == s0.TEXT_KIND)
    assert q["打ち込む型"] == "I4" and broken["ai_queries"][0]["状態"] == "答えが使えない"

    def failing(query):
        raise RuntimeError("down")
    failed = s0.run_document("lines.pdf", content, out_dir=tmp_path / "c", text_reader=failing)
    assert [q for q in failed["questions"] if q["種類"] == s0.TEXT_KIND]
    assert "down" in failed["ai_queries"][0]["失敗"]


# ---------------------------------------------------------------- 0-4c・0-8 分け方の結果を形で・割りすぎは保留・仮原点（監査 T-V2-S0c-A 13）
def test_oversplit_page_holds_only_figures_without_independent_boundary_evidence():
    raw, figures = _mixed_page(oversplit=True)
    # F has a title, but without its own corroborating dimensions it still needs a boundary answer.
    figures[5]["title"] = "A-A断面図"
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1")
    assert page["oversplit"] is True
    by_index = {f["index"]: f for f in page["figures"]}
    verified = by_index.pop(1)
    assert verified["decision"]["state"] == "確定" and verified["分け方の保留"] is None
    assert verified["check"]["result"] == "合う"
    assert all(f["decision"]["state"] == "不明" and "割りすぎ" in f["分け方の保留"] for f in by_index.values())
    assert all(set(f["deferred"]["道ごとの理由"]) == set(s0.ROUTES) for f in by_index.values())
    assert all("割りすぎ" in r for f in by_index.values() for r in f["deferred"]["道ごとの理由"].values())


def test_run_document_tries_the_design_order_by_default_and_keeps_the_split_as_data(tmp_path, monkeypatch):
    # 既定で設計の順（① 枠 → ② 図名とすき間）を試す。図の検出（figures.py）は呼ばない。結果と試した道を形で残す
    from src.services.reading import figures as old

    def boom(*args, **kwargs):
        raise AssertionError("図の検出（figures.py）を呼んだ")

    monkeypatch.setattr(old, "figures_on_page", boom)
    content = _pdf(_plan_page, pages=1)
    result = s0.run_document("plan.pdf", content, out_dir=tmp_path)
    page = result["truth"]["pages"][0]
    split = page["split"]
    assert split["分け方"] == "0-4c" and split["結果"] in ("成功", "仮", "割りすぎ")
    assert [t["道"] for t in split["試した道"]][:2] == ["① 枠", "② 図名とすき間"]
    assert result["summary"]["split_results"] == {split["結果"]: 1}
    record = next(r for r in result["records"] if r["番号"].endswith("-p1-split"))
    assert record["状態"] == ("確定" if split["結果"] == "成功" else "仮")
    assert page["figures"]
    for figure in page["figures"]:
        assert figure["分け方"]["道"] in ("枠", "すき間", "頁全体") and figure["分け方"]["結果"] == split["結果"]
        assert figure["figure_range"] != "図の検出"               # 分け方の道を偽って「図の検出」と書かない
        # 0-8（D23）: 図ごとの座標は仮原点のまま S2 へ（2-5 で置き直す）
        assert figure["原点"]["状態"] == "仮" and figure["原点"]["手"] == "0-8" and figure["原点"]["決める手"] == "2-5"
    origin = [r for r in result["records"] if r["番号"].endswith("-origin")]
    assert len(origin) == 1 and origin[0]["状態"] == "仮" and "D23" in origin[0]["決まり"]
    assert origin[0]["値"]["仮原点の図"] == len(page["figures"]) == result["summary"]["provisional_origin_figures"]


def test_run_document_whole_page_split_is_provisional(tmp_path, monkeypatch):
    # 枠もすき間も無く分けられない頁は、頁全体を 1 枚の図として「仮」（分け方の記録を確定にしない・fb）
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    _sheet(raw)
    whole = s0_split.split_page(raw)
    monkeypatch.setattr(s0_split, "split_page", lambda _raw: whole)
    content = _pdf(_plan_page, pages=1)
    result = s0.run_document("plan.pdf", content, out_dir=tmp_path)
    page = result["truth"]["pages"][0]
    assert page["split"]["結果"] == "仮" and page["split"]["試した道"][-1]["道"] == "頁全体（仮）"
    (figure,) = page["figures"]
    assert figure["分け方"]["道"] == "頁全体" and figure["分け方"]["分けられた"] is False
    record = next(r for r in result["records"] if r["番号"].endswith("-p1-split"))
    assert record["状態"] == "仮" and record["確かめ"] == "通らない" and "頁全体" in record["理由"]


def test_run_document_records_the_oversplit_hold_and_its_gate_cause(tmp_path, monkeypatch):
    # 頁に警報を残し、図の検算が成立した図だけを保留の数から外す。
    raw, figures = _mixed_page(oversplit=True)
    regions = [{**f, "how": "すき間"} for f in figures]
    monkeypatch.setattr(s0_split, "split_page", lambda _raw: {"regions": regions, "how": "すき間と図名", "reason": None,
                                                               "titles": 1, "試した道": [{"道": "① 枠", "領域": 0},
                                                                                       {"道": "② 図名とすき間", "領域": 7}]})
    monkeypatch.setattr(s0, "extract_pages", lambda _content, pages, _words: {p: raw for p in pages})
    content = _pdf(_plan_page, pages=1)
    result = s0.run_document("plan.pdf", content, out_dir=tmp_path)
    page = result["truth"]["pages"][0]
    assert page["split"]["結果"] == "割りすぎ" and page["split"]["保留した図"] == 4
    assert len(page["figures"]) == 5
    assert result["summary"]["decided"] == 1 and result["summary"]["split_held_figures"] == 4
    assert all(bool(f["分け方"]["保留"]) == (f["state"] != "確定") for f in page["figures"])
    record = next(r for r in result["records"] if r["番号"].endswith("-p1-split"))
    assert record["状態"] == "仮" and "割りすぎ" in record["理由"] and "保留" in record["理由"]
    causes = dict(result["summary"]["gate"]["原因の候補"])
    assert causes.get("割りすぎの頁で縮尺を保留した（S1 の 1-3 で分け方を確かめる）") == 4


def test_figure_detection_is_used_only_when_chosen(tmp_path):
    # 図の検出（figures.py）は選んだ時だけ。道は「図の検出」と形で残す
    def finder(_path, _page, _words):
        return {"status": "ok", "figures": [{"bbox": [100.0, 100.0, 900.0, 700.0], "kind": "plan", "title": "1階伏図"}]}

    content = _pdf(_plan_page, pages=1)
    result = s0.run_document("plan.pdf", content, out_dir=tmp_path, figure_finder=finder, splitter="図の検出")
    page = result["truth"]["pages"][0]
    assert page["split"]["分け方"] == "図の検出" and page["split"]["試した道"] == [{"道": "図の検出", "領域": 1}]
    assert page["figures"][0]["分け方"]["道"] == "図の検出" and page["figures"][0]["分け方"]["分けられた"] is True


# ---------------------------------------------------------------- 監査 T-V2-S0c-A 14（0-4d・D41・D66）
@pytest.mark.parametrize("note", ["1/5", "S=1/5", "(1/5)", "S=1/", "縮尺1/?", "SCALE1:2"])
def test_no_scale_is_not_given_when_the_figure_has_a_scale_mark_even_if_its_value_is_not_read(note):
    # 0-4d の ②: 言い回しが当たっても、図の中に縮尺の表記があれば（分母が 1 桁・値が読めない形でも）縮尺不要にしない
    raw, figures = _no_scale_page(first_note=note)
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1", no_scale_db=_DB)
    e = next(f for f in page["figures"] if f["index"] == 5)
    assert e["scale_marks"] and e["no_scale"]["縮尺不要"] is False and "0-5 に回す" in e["no_scale"]["理由"]


@pytest.mark.parametrize("text", ["スパンの1/4", "L/5", "D13@200", "S=なし"])
def test_words_that_are_not_scale_marks_do_not_keep_the_figure(text):
    raw, figures = _no_scale_page(first_note=text)
    page = s0.page_figures(raw, figures, "A3", "S0-x-p1", no_scale_db=_DB)
    e = next(f for f in page["figures"] if f["index"] == 5)
    assert not e["scale_marks"] and e["no_scale"]["縮尺不要"] is True


def test_scale_marks_tell_whether_the_value_was_read():
    marks = s0.scale_marks([{"text": "S=1/50"}, {"text": "1/5"}, {"text": "S=1/"}, {"text": "勾配1/100"}])
    by_text = {m["text"]: m for m in marks}
    assert by_text["S=1/50"]["値を読めた"] is True and by_text["S=1/50"]["分母"] == 50
    assert by_text["1/5"]["値を読めた"] is False and by_text["1/5"]["分母"] == 5
    assert by_text["S=1/"]["値を読めた"] is False and by_text["S=1/"]["分母"] is None
    assert not any("100" in t for t in by_text)                          # 勾配は縮尺の表記にしない


def _undecided_no_phrase_result(tmp_path):
    """言い回しが辞書に無い模式図（後回し・0-6）の 1 図の結果"""
    sha = "cd" * 32
    plan = {"決め直す手": s0.DEFER_STEP, "道ごとの理由": {r: "足りない" for r in s0.ROUTES}, "組": "Q-S0-x-p1-scale-g1"}
    fig = {"number": "S0-x-p1-f1", "bbox_pt": [0, 0, 10, 10], "title": "配筋要領図(1)", "state": "不明", "mm_per_pt": None,
           "数量に使う": True, "deferred": plan, "no_scale": None, "question": None, "own_notes": [], "scale_marks": [],
           "data": {"lines": [], "fills": [], "texts": [{"text": "40"}, {"text": "かぶり"}]}, "data_unit": "紙の上の mm"}
    truth = {"version": s0.VERSION, "source_sha256": sha,
             "pages": [{"page": 1, "kind": "cad_pdf", "figures": [fig], "blocks": [], "title_block": {"図名の語": []}}]}
    truth["gate"] = s0.exit_gate(truth["pages"])
    saved = s0.save_truth(truth, tmp_path)
    q = s0.question("Q-S0-x-p1-scale-g1", "縮尺", "図 1", "縮尺を教えてください", "後回し", figures=["S0-x-p1-f1"])
    records = [s0.make_record("S0-x-p1-f1-scale", "図 1 の縮尺", None, "不明", "線", ["D2"], "後回し", page="a.pdf#p1"),
               s0.make_record(f"S0-{sha[:12]}-gate", "門", truth["gate"], "仮", "線", ["D55"], "門", page="ファイル全体")]
    summary = {"deferred": 1, "no_scale": 0, "no_scale_phrases": {}, "gate": truth["gate"]}
    return {"questions": [q], "records": records, "truth": truth, "saved": saved, "summary": summary}


def test_answer_no_scale_marks_the_figure_and_writes_the_phrase_to_the_grown_dictionary(tmp_path):
    # 0-4d の ②: 辞書に無い言い回しの模式図は 0-5〜0-6 に回り、人の答え（縮尺の要らない図）がその言い回しを辞書の確定の行にする
    result = _undecided_no_phrase_result(tmp_path)
    assert result["truth"]["gate"]["後回し"] == 1
    grown = tmp_path / "grown.json"
    s0.answer_no_scale(result, "Q-S0-x-p1-scale-g1", "配筋要領図", "積算者A", synonyms_path=grown, day="2026-12-01")
    figure = result["truth"]["pages"][0]["figures"][0]
    assert figure["no_scale"]["縮尺不要"] is True and figure["no_scale"]["当たった所"] == "人の答え"
    assert figure["数量に使う"] is False and figure["deferred"] is None
    assert figure["測る契約"]["測る"] == "止める"
    assert result["truth"]["gate"]["後回し"] == 0 and result["truth"]["gate"]["縮尺不要"] == 1
    assert result["questions"][0]["状態"] == "閉じた" and "縮尺の要らない図" in result["questions"][0]["答え"]
    scale = next(r for r in result["records"] if r["番号"] == "S0-x-p1-f1-scale")
    assert scale["出どころ"] == "人" and scale["差し替え"]["前の状態"] == "不明"
    assert s0.load_truth(Path(result["saved"]["path"]))["pages"][0]["figures"][0]["数量に使う"] is False
    # 次の流し: 育った辞書を置き場の辞書に重ねると、同じ言い回しの図に 0-4d で印が付く
    from src.services.harness_v2 import s1_page_roles as s1

    rows = s0.no_scale_rows(s1.merge_synonyms(s1.load_synonyms(), s1.load_synonyms(grown)))
    row = next(r for r in rows if r["言い回し"] == "配筋要領図")
    assert row["状態"] == "確定" and row["確かめた人"] == "積算者A" and "Q-S0-x-p1-scale-g1" in row["出どころの案件"]
    mark = s0.no_scale_mark({"title": "配筋要領図(2)", "own_notes": [], "scale_marks": []}, {}, rows)
    assert mark and mark["縮尺不要"] is True


def test_answer_no_scale_refuses_a_phrase_that_would_not_match_next_time(tmp_path):
    result = _undecided_no_phrase_result(tmp_path)
    with pytest.raises(ValueError):
        s0.answer_no_scale(result, "Q-S0-x-p1-scale-g1", "梁伏図", "積算者A", synonyms_path=tmp_path / "g.json")
    with pytest.raises(ValueError):
        s0.answer_no_scale(result, "Q-S0-x-p1-scale-g1", " ", "積算者A", synonyms_path=tmp_path / "g.json")
    assert result["questions"][0]["状態"] == "開いている" and not (tmp_path / "g.json").exists()


def test_measure_guard_stops_on_a_no_scale_figure_and_asks_with_i1():
    # 0-4d: 後の段が縮尺不要の図から長さを測ろうとしたら、測らずに止めて人に聞く（I1）
    figure = {"number": "S0-x-p1-f5", "title": "配筋標準図", "state": "確定",
              "no_scale": {"縮尺不要": True, "言い回し": "標準図"},
              "data": {"texts": [{"text": "40"}, {"text": "かぶり"}, {"text": "1,500"}]}}
    q = s0.measure_guard(figure, "2-4b", "通り芯間の長さ")
    assert q["打ち込む型"] == "I1" and q["手"] == "2-4b" and q["状態"] == "開いている"
    assert "標準図" in q["問い"] and q["候補"] == ["40", "1,500"]
    assert s0.measure_guard({"number": "f", "state": "確定", "no_scale": None}, "2-4b", "長さ") is None
    assert s0.measure_guard({"number": "f", "state": "確定", "no_scale": {"縮尺不要": False}}, "2-4b", "長さ") is None


def test_run_document_connects_the_review_questions_records_and_truth(tmp_path):
    def reviewer(request):
        return {"ありえない": [{"行": request["表"][0]["番号"], "数字": "1/100", "合わない相手": "同じ頁の図で縮尺が割れる",
                               "理由": "数えない種類"}]}

    content = _pdf(_plan_page, pages=1)
    result = s0.run_document("plan.pdf", content, out_dir=tmp_path, reviewer=reviewer)
    review_q = [q for q in result["questions"] if q["種類"] == "審査"]
    assert len(review_q) == 1 and review_q[0]["入力の型"] == "I6" and review_q[0]["手"] == "0-門"
    assert any(r["番号"].endswith("-review-ai") and r["出どころ"] == "AI:Q12" for r in result["records"])
    assert result["truth"]["審査"]["人へ"] == 1 and result["summary"]["gate"]["審査"]["人へ"] == 1
    assert "審査の問い" not in result["truth"]["gate"] and result["summary"]["gate"]["門"] in ("仮で進める", "進めない")
    gate_rec = next(r for r in result["records"] if r["番号"].endswith("-gate"))
    assert gate_rec["値"]["審査"]["指摘"][0]["問いの番号"] == review_q[0]["番号"]
    # 答えると保存した審査で数え直し、唯一の正を保存し直してから閉じる
    s0.answer_review(result, review_q[0]["番号"], "このままでよい", "表記は別の図", who="積算士")
    assert result["truth"]["gate"]["審査"]["人へ"] == 0 and review_q[0]["状態"] == "閉じた"
    assert s0.load_truth(Path(result["saved"]["path"]))["gate"]["審査"]["人へ"] == 0


def test_scale_answer_must_pass_dimension_check_before_replacing_data():
    raw = s0.PageRaw(page=1, size=(1191., 842.))
    _dimension_chain(raw, [1030], 292, text_h=2)
    figure = _figure_truth("S0-x-p1-f1", "不明", deferred=_deferred())
    figure["bbox_pt"] = [0, 0, 1191, 842]
    q = _scale_q("Q-scale", [figure["number"]])
    result = {"truth": {"pages": [{"page": 1, "figures": [figure]}]}, "questions": [q], "records": []}
    s0.answer_scale(result, q["番号"], 283, raw)
    assert figure["state"] == "不明"
    assert q["状態"] == "開いている"
    assert q["受けなかった答え"]["検算"][figure["number"]]["mismatched"] == 1


def test_scale_comparison_cannot_use_first_of_conflicting_nearby_ratios():
    result = s0.decide_scale(_pairs([(1000, 10), (2000, 10)]), [], [100, 200])
    assert result["state"] == "不明" and "競合" in result["reason"]


def test_scale_gate_rejects_three_fields_without_a_comparison_record():
    figure = {"number": "f1", "state": "確定", "mm_per_pt": 100,
              "route": "寸法の対", "basis": "寸法の対と表記"}
    gate = s0.exit_gate([{"page": 1, "kind": "cad_pdf", "figures": [figure]}])
    assert gate["比べの記録の無い確定"] == ["f1"]


def test_svg_dash_style_and_pattern_survive_real_size_conversion(tmp_path):
    svg = tmp_path / "drawing.svg"
    svg.write_text(
        '<svg viewBox="0 0 100 100"><g style="stroke-dasharray: 2,1">'
        '<path stroke="#000" d="M 10 10 L 30 10"/>'
        '<path stroke="#000" style="stroke-dasharray:none" d="M 10 20 L 30 20"/>'
        '</g></svg>', encoding="utf-8",
    )
    raw = s0.scan_page_svg(svg, 1)
    actual = s0.to_actual(raw, None, 20)
    assert [line[5] for line in actual["lines"]] == [True, False]
    assert actual["line_styles"] == [{"線の番号": 0, "種類": "破線", "模様_紙pt": [2.0, 1.0]}]


def test_repeated_short_strokes_preserve_visible_dash_evidence_without_joining():
    raw = s0.PageRaw(page=1, size=(120, 100))
    for y, starts in ((20, [10, 13, 16, 19, 22]), (40, [10, 13, 19, 28, 39])):
        raw.segments.extend((x, y, x + 2, y, 0.2, False, "#000") for x in starts)
    actual = s0.to_actual(raw, None, 20)
    assert len(actual["lines"]) == 10
    assert [line[5] for line in actual["lines"]] == [True] * 5 + [False] * 5
    assert [style["線の番号"] for style in actual["line_styles"]] == list(range(5))
    assert all(style["出どころ"] == "等間隔の線片" for style in actual["line_styles"])


def _outline_letters(pdf, page, size):
    # 字を線分で描く。文字の層も、プログラムが正解として扱える字面も含めない。
    for x in (100, 450):
        for shift in (0, 9):
            pdf.line(x + shift, 100, x + shift + 3, 108)
            pdf.line(x + shift + 3, 108, x + shift + 6, 100)
            pdf.line(x + shift + 1, 103, x + shift + 5, 103)


def test_transcription_uses_separate_stroke_regions_and_compares_human_literal(tmp_path):
    from src.services.harness_v2 import pipeline

    path = tmp_path / "stroke.pdf"
    path.write_bytes(_pdf(_outline_letters))
    calls = []
    default = pipeline.MockAnswers("normal")

    async def respond(question, *args, **kwargs):
        if question.qid == "Q5":
            calls.append(question)
            return {"success": True, "幅": None, "せい": None, "見えた文字": "AB", "根拠": "線の形"}
        return await default(question, *args, **kwargs)

    out = tmp_path / "out"
    out.mkdir()
    pipeline.run_stage("S0", path, None, out, transport=respond)
    first = pipeline.read_json(out / "S0.json")
    assert len(calls) == 2
    boxes = [q.crops[0].box_pt for q in calls]
    assert all(0 < b[2] - b[0] < 60 and 0 < b[3] - b[1] < 60 for b in boxes)
    human = [q for q in first["questions"] if q["種類"] == s0.TEXT_KIND]
    assert len(human) == 2
    q, other = human
    assert q["候補"] == ["AB"] and q["差し替える物"]["bbox_pt"] == list(boxes[0])
    pipeline.run_stage("S0", path, None, out, transport=respond, answers={q["番号"]: {"文字": "AA"}})
    second = pipeline.read_json(out / "S0.json")
    corrected = next(r for r in second["records"] if r["問いの番号"] == q["番号"])
    assert corrected["字面の照合"] == {"転記": "AB", "原図を見た人の文字": "AA", "一致": False}
    assert (corrected["値"], corrected["出どころ"], corrected["状態"]) == ("AA", "人", "確定")
    assert next(h for h in second["questions"] if h["番号"] == other["番号"])["状態"] == "開いている"
    assert len(calls) == 2


def test_unlocated_text_opens_input_without_sending_the_page():
    calls = []
    result = s0.run_document("no-text.pdf", _pdf(_lines_only_page), text_reader=calls.append)
    assert not calls
    query, = result["ai_queries"]
    assert query["状態"] == "送っていない" and query["見せる物"]["切り出し_pt"] is None
    assert next(q for q in result["questions"] if q["種類"] == s0.TEXT_KIND)["状態"] == "開いている"
