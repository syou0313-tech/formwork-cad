"""床板の天端の凡例（網掛け）の読み（2026-11-13・案 B）。reportlab で作った合成の PDF で確かめる（顧客の図面は使わない）。

守りたいこと:
- 凡例の見出し「スラブ天端は、下記による」の下の値（「2FL -10」のように語が分かれても）を読む。右の別の注記は拾わない
- 凡例の箱の柄（白・破線の斜線・実線の斜線）を線から読む。破線は短い線分の並びでも、破線の指定（dash）でも破線
- 網掛けの升目: 実線の範囲は 2・破線の範囲は 1・網掛けの無い所は 0。斜線の向き（45°・135°）・間隔が違っても読む
- 升目の柄は、その升目の中の線だけで決める（網掛けのすぐ外の升目は白。隣の網掛けを混ぜない）
- 拾わない物: 凡例の箱の線より太い斜線（壁や断面の柄）。画像の網掛け（線でない）は「取れない範囲」
- 取れない範囲: 凡例の値が無い・線が多すぎる・時間切れ・凡例の柄が横線／縦線／塗り（理由を残し、黙って飛ばさない）
- 凡例のほかの天端の書き方（定め・引出線の値・水上／水下）を、文と位置だけ残す（引出線の文の範囲は値の語まで）
- 図面の文字を読む仕事（read_drawing）が、凡例のある頁にだけ網掛けの記録を足す
"""
import io
import subprocess

from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from src.services import slab_legend as SL
from src.services.slab_legend import cell_codes, legend_rows, read_page_hatch

W, H = 1191.0, 842.0      # A3 横（pt）


def word(text, x0, y0, x1, y1):
    """語（頁に対する割合・左上が原点）"""
    return {"text": text, "bbox_2d": [x0 / W, y0 / H, x1 / W, y1 / H]}


def legend_words(values=("2FL -10", "2FL-100", "2FL-500"), x=944.0, y=711.0, heading=True):
    words = []
    if heading:
        words += [word("6.スラブ天端は、", 910.0, 702.4, 960.0, 707.9), word("下記による。", 961.0, 702.4, 988.0, 707.9)]
    for i, value in enumerate(values):
        top = y + i * 8.5
        parts = value.split(" ")
        left = x
        for part in parts:
            words.append(word(part, left, top, left + 4.0 * len(part), top + 5.5))
            left += 4.0 * len(part) + 2.0
    # 同じ高さの、凡例でない注記（拾わない）
    words.append(word("10.外周部の柱梁は、腰壁面まで増打ちとする。", 1023.8, y, 1142.5, y + 5.5))
    return words


def hatch_lines(c, x0, y0, x1, y1, kind, angle=135, spacing=4.0, width=0.06, dash_by_segments=True):
    """長方形（左上が原点の pt）を斜線で埋める。kind: solid・dashed・dash_attr（破線の指定）"""
    c.setLineWidth(width)
    c.setDash() if kind != "dash_attr" else c.setDash(1.2, 1.2)
    span = (x1 - x0) + (y1 - y0)
    k = -span
    while k <= span:
        points = []
        for t in (x0, x1):
            y = (y0 + (t - x0) + k) if angle == 45 else (y1 - (t - x0) - k)
            if y0 <= y <= y1:
                points.append((t, y))
        for t in (y0, y1):
            x = (x0 + (t - y0) - k) if angle == 45 else (x0 + (y1 - t) - k)
            if x0 <= x <= x1:
                points.append((x, t))
        points = sorted(set((round(px, 4), round(py, 4)) for px, py in points))
        if len(points) >= 2:
            (ax, ay), (bx, by) = points[0], points[-1]
            if kind == "dashed" and dash_by_segments:
                length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
                steps = int(length // 2.4)
                for i in range(steps):
                    f0, f1 = i * 2.4 / length, min((i * 2.4 + 1.2) / length, 1.0)
                    c.line(ax + (bx - ax) * f0, H - (ay + (by - ay) * f0), ax + (bx - ax) * f1, H - (ay + (by - ay) * f1))
            else:
                c.line(ax, H - ay, bx, H - by)
        k += spacing
    c.setDash()


def box(c, x0, y0, x1, y1):
    c.setLineWidth(0.06)
    c.rect(x0, H - y1, x1 - x0, y1 - y0)


def make_pdf(tmp_path, *, angle=135, dashed="dashed", legend_as_image=False, thick_region=True):
    """凡例の 3 つの箱（白・破線・実線）と、平面の 3 つの範囲（実線・破線・無し）と太い斜線の範囲"""
    path = tmp_path / "plan.pdf"
    c = canvas.Canvas(str(path), pagesize=(W, H))
    boxes = [(917.6, 709.4, 942.1, 717.9), (917.6, 717.9, 942.1, 726.4), (917.6, 726.4, 942.1, 734.9)]
    for b in boxes:
        box(c, *b)
    if legend_as_image:
        from PIL import Image, ImageDraw
        for b, kind in zip(boxes[1:], ("dashed", "solid")):
            image = Image.new("RGB", (100, 40), "white")
            draw = ImageDraw.Draw(image)
            for k in range(-40, 100, 8):
                draw.line((k, 40, k + 40, 0), fill="black", width=1)
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            buffer.seek(0)
            c.drawImage(ImageReader(buffer), b[0], H - b[3], b[2] - b[0], b[3] - b[1])
    else:
        hatch_lines(c, *boxes[1], dashed, angle=angle)
        hatch_lines(c, *boxes[2], "solid", angle=angle)
    hatch_lines(c, 300, 300, 400, 400, "solid", angle=angle, spacing=6.0)
    hatch_lines(c, 500, 300, 600, 400, dashed, angle=angle)
    if thick_region:
        hatch_lines(c, 700, 300, 800, 400, "solid", angle=angle, width=1.0)      # 壁や断面の柄（太い斜線）
    c.showPage()
    c.save()
    return path


def code_at(result, x, y):
    grid = cell_codes(result["grid"])
    cell = result["cell_pt"]
    return grid[int(y // cell)][int(x // cell)]


def test_legend_rows_read_the_heading_and_split_values_but_not_other_notes():
    legend = legend_rows(legend_words())
    assert legend is not None and legend["heading"].startswith("6.スラブ天端は、下記による")
    assert [(r["text"], r["datum"], r["offset_m"]) for r in legend["rows"]] == [
        ("2FL-10", "2FL", -0.01), ("2FL-100", "2FL", -0.1), ("2FL-500", "2FL", -0.5)]
    assert all(r["datum"] == "2FL" for r in legend["rows"])
    assert legend_rows(legend_words(heading=False)) is None
    assert legend_rows([]) is None and legend_rows(None) is None


def test_patterns_and_grid_are_read_from_lines(tmp_path):
    pdf = make_pdf(tmp_path)
    result = read_page_hatch(pdf, 1, legend_rows(legend_words()))
    assert "error" not in result, result
    assert [(r["text"], r["pattern"]) for r in result["rows"]] == [
        ("2FL-10", "blank"), ("2FL-100", "135-dashed"), ("2FL-500", "135-solid")]
    assert code_at(result, 350, 350) == SL.CODES["135-solid"] and code_at(result, 550, 350) == SL.CODES["135-dashed"]
    assert code_at(result, 650, 350) == 0             # 網掛けの無い所
    assert code_at(result, 750, 350) == 0             # 太い斜線（壁や断面の柄）は拾わない
    assert "box" not in result["rows"][0]             # 箱の範囲は記録に残さない
    # 網掛けのすぐ外の升目は白（まわりの升目の線を混ぜない。小さな床板に隣の網掛けが入らない）
    assert code_at(result, 404, 350) == 0 and code_at(result, 296, 350) == 0
    assert code_at(result, 397, 350) == SL.CODES["135-solid"]


def _legend_pdf(tmp_path, middle):
    """凡例の 3 つの箱。middle(c, box) が 2 つ目の箱の柄を描く。3 つ目は実線の斜線"""
    path = tmp_path / "legend.pdf"
    c = canvas.Canvas(str(path), pagesize=(W, H))
    boxes = [(917.6, 709.4, 942.1, 717.9), (917.6, 717.9, 942.1, 726.4), (917.6, 726.4, 942.1, 734.9)]
    for b in boxes:
        box(c, *b)
    middle(c, boxes[1])
    hatch_lines(c, *boxes[2], "solid")
    hatch_lines(c, 300, 300, 400, 400, "solid")
    c.showPage()
    c.save()
    return path


def test_horizontal_line_and_filled_legend_boxes_are_unreadable_ranges(tmp_path):
    """凡例の柄が横線の並び・塗り（斜線でない網掛け）: 斜線だけでは白と見分けられないので、取れない範囲（理由に柄の種類）"""
    def horizontal(c, b):
        c.setLineWidth(0.06)
        for k in range(1, 4):
            y = b[1] + k * (b[3] - b[1]) / 4
            c.line(b[0], H - y, b[2], H - y)

    def filled(c, b):
        c.setFillGray(0.5)
        c.rect(b[0], H - b[3], b[2] - b[0], b[3] - b[1], stroke=0, fill=1)
        c.setFillGray(0)

    for middle, name in ((horizontal, "横線"), (filled, "塗り")):
        result = read_page_hatch(_legend_pdf(tmp_path, middle), 1, legend_rows(legend_words()))
        assert "grid" not in result and "斜線でない柄" in result["error"] and f"2FL-100 の{name}" in result["error"], result
    # 白の箱の縁（4 辺）は柄に数えない（ほかの試験の凡例が読めることでも確かめている）
    plain = read_page_hatch(_legend_pdf(tmp_path, lambda c, b: hatch_lines(c, *b, "dashed")), 1, legend_rows(legend_words()))
    assert "error" not in plain, plain


def test_other_slab_top_notes_are_kept_with_narrow_boxes():
    """凡例のほかの天端の書き方: 定め（「( )内の値は…スラブ天端を示す」）と、引出線の値（「(スラブ天端 2FL-1780)」）・
    水上／水下。引出線の文の範囲は「天端」の語と値の語だけ（同じ高さの梁の符号を含めない）"""
    words = legend_words() + [
        word("4.(", 799.0, 745.0, 806.0, 750.5), word(")内の値は、1FLからのスラブ天端を示す。", 810.0, 745.0, 900.0, 750.5),
        word("G1", 400.0, 499.0, 406.0, 504.0), word("(スラブ天端", 410.0, 499.2, 436.0, 503.9),
        word("2FL-1780)", 438.0, 499.2, 459.0, 503.9), word("b80", 470.0, 499.0, 478.0, 504.0),
        word("水下スラブ天端", 600.0, 405.0, 626.0, 409.0)]
    legend = legend_rows(words)
    assert legend["heading_box"][0] == round(910.0 / W, 5)
    notes = {n["text"]: n for n in legend["notes"]}
    assert notes["4.()内の値は、1FLからのスラブ天端を示す。"]["kind"] == "definition"
    leader = notes["(スラブ天端 2FL-1780)"]
    assert leader["kind"] == "local" and leader["box"] == [round(410.0 / W, 5), round(499.2 / H, 5), round(459.0 / W, 5),
                                                           round(503.9 / H, 5)]
    assert notes["水下スラブ天端"]["kind"] == "local"
    # 見出し（スラブ天端は、下記による）と、天端の語の無い文は残さない
    assert not any("下記" in text for text in notes)


def test_other_directions_spacing_and_dash_attributes_are_read(tmp_path):
    """45° の斜線・破線の指定（dash）で書かれた破線でも同じに読む"""
    pdf = make_pdf(tmp_path, angle=45, dashed="dash_attr", thick_region=False)
    result = read_page_hatch(pdf, 1, legend_rows(legend_words()))
    assert "error" not in result, result
    assert [r["pattern"] for r in result["rows"]] == ["blank", "45-dashed", "45-solid"]
    assert code_at(result, 350, 350) == SL.CODES["45-solid"] and code_at(result, 550, 350) == SL.CODES["45-dashed"]


def test_image_hatch_is_an_unreadable_range(tmp_path):
    """凡例の柄が画像（線でない網掛け）: 柄を見分けられないので取れない範囲（理由に画像があると書く）"""
    pdf = make_pdf(tmp_path, legend_as_image=True)
    result = read_page_hatch(pdf, 1, legend_rows(legend_words()))
    assert "grid" not in result and "見分けられない" in result["error"] and "画像" in result["error"]


def test_missing_values_too_many_lines_and_timeouts_are_unreadable_ranges(tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path)
    no_values = legend_rows([w for w in legend_words() if "FL" not in w["text"]])
    assert read_page_hatch(pdf, 1, no_values)["error"].startswith("凡例の値が読めない")
    monkeypatch.setattr(SL, "MAX_SEGMENTS", 10)
    assert "線が多すぎる" in read_page_hatch(pdf, 1, legend_rows(legend_words()))["error"]
    monkeypatch.setattr(SL, "MAX_SEGMENTS", 300_000)

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 60)
    monkeypatch.setattr(SL.subprocess, "run", slow)
    assert "秒で読み終えられない" in read_page_hatch(pdf, 1, legend_rows(legend_words()))["error"]


def test_read_drawing_adds_the_legend_only_on_legend_pages(tmp_path, monkeypatch):
    """図面の文字を読む仕事: 凡例のある頁にだけ slab_legend（升目つき）と時間が付く。凡例の無い頁には付かない"""
    from src.services.watches import drawing_words as DW

    pdf = make_pdf(tmp_path)
    monkeypatch.setattr(DW, "document_words", lambda content, page_count: {
        1: legend_words() + [word("2階伏図", 100, 50, 140, 58)], 2: [word("1階伏図", 100, 50, 140, 58)]})
    record = DW.read_drawing(pdf.read_bytes(), 2)
    legend = record["pages"]["1"]["slab_legend"]
    assert legend["grid"] and legend["seconds"] >= 0 and [r["pattern"] for r in legend["rows"]] == [
        "blank", "135-dashed", "135-solid"]
    assert "slab_legend" not in (record["pages"].get("2") or {})


def test_five_patterns_with_a_non_numeric_row_are_told_apart(tmp_path):
    """1 階の形（岐阜と同じ並び・別の図面）: 白・右下がりの実線・右上がりの破線・右上がりの実線と破線が交互・
    右上がりの実線（「水勾配による」＝値の無い行）。向きと実線・破線・まじりで 5 つとも見分け、値の無い行は値なし"""
    path = tmp_path / "first.pdf"
    c = canvas.Canvas(str(path), pagesize=(W, H))
    rows = [(917.6, 709.4 + i * 8.5, 942.1, 717.9 + i * 8.5) for i in range(5)]
    for b in rows:
        box(c, *b)
    hatch_lines(c, *rows[1], "solid", angle=45, spacing=6.0)
    hatch_lines(c, *rows[2], "dashed", angle=135, spacing=6.0)
    hatch_lines(c, *rows[3], "solid", angle=135, spacing=6.0)
    x0, y0, x1, y1 = rows[3]
    hatch_lines(c, x0, y0, x1, y1, "dashed", angle=135, spacing=6.0)       # 実線と破線が交互（まじり）
    hatch_lines(c, *rows[4], "solid", angle=135, spacing=6.0)
    hatch_lines(c, 300, 300, 400, 400, "solid", angle=135, spacing=6.0)
    hatch_lines(c, 300, 300, 400, 400, "dashed", angle=135, spacing=6.0)
    c.showPage()
    c.save()
    words = legend_words(values=("1FL -10", "1FL -50", "1FL -100", "1FL -250"))
    words.append(word("水勾配による", 944.0, 711.0 + 4 * 8.5, 980.0, 716.5 + 4 * 8.5))
    legend = legend_rows(words)
    assert [r["text"] for r in legend["rows"]] == ["1FL-10", "1FL-50", "1FL-100", "1FL-250", "水勾配による"]
    assert legend["rows"][-1]["datum"] is None and legend["rows"][-1]["offset_m"] is None
    result = read_page_hatch(path, 1, legend)
    assert "error" not in result, result
    assert [r["pattern"] for r in result["rows"]] == ["blank", "45-solid", "135-dashed", "135-mixed", "135-solid"]
    assert code_at(result, 350, 350) == SL.CODES["135-mixed"]


def test_unexpected_failure_keeps_the_same_record_shape(tmp_path, monkeypatch):
    """思わぬ失敗（例: 壊れた数字で ValueError）でも、その頁は取れない範囲にし、記録の形はほかの失敗と同じ
    （箱の範囲を残さない・見出しの位置と注記を持つ。レビューの指摘 2026-11-13）"""
    from src.services.watches import drawing_words

    def broken(*_args, **_kwargs):
        raise ValueError("could not convert string to float")

    monkeypatch.setattr(SL, "read_page_hatch", broken)
    legend = legend_rows(legend_words())
    assert any("box" in row for row in legend["rows"])
    out = drawing_words.read_hatches(b"%PDF-1.4", {1: legend})
    hatch = out[1]
    assert "ValueError" in hatch["error"] and "heading_box" in hatch and "notes" in hatch
    assert hatch["rows"] and not any("box" in row for row in hatch["rows"])
