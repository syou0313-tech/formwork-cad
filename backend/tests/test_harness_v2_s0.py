"""読取のハーネス v2 の S0「受付と実寸化」（板 T-V2-S0・決定 30）。手ごと（0-1〜0-10）に、AI を呼ばずに確かめる。"""
import io
from pathlib import Path

import pytest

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
    assert s0.classify_page(4, 2000, 0.98)["kind"] == "image_only"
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
    pdf.drawString(xs[0], bottom - 40, "S=1:100")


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
