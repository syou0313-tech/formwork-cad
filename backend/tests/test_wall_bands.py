"""伏図の線から壁の候補の帯を読む部品（wall_bands.py・2026-11-15・W1 の読み）の合成の試験。顧客の図面は使わない。

守りたいこと（壁打ちの指示 2026-11-14 の 6）:
- 白抜きの 2 本線・塗りの細長い形を帯にする。種類（腰壁・全高・垂壁）と高さは決めない（表し方だけ残す）
- 物差しの出どころ: 縮尺は通り芯の寸法の文字（図枠の縮尺の文字と合う時だけ）・幅の窓は壁リストの厚さ ± 躯体の線 1 本分・
  通りからの距離は注記の数・躯体の線は図の範囲の中の相対
- 作らずに聞く側へ倒れる: 線の太さが 1 種類の頁・文字の層の無い頁・壁リストの無い頁・縮尺の食い違う頁は帯を作らず理由
- 見分け: 図の外の詳細・同じ幅の梁の符号の脇・鉄骨の符号が接する帯・階段の段（等間隔の並び）・短い四角を外して数える。
  通りからずれた線の帯は外さない（通りの外の候補）。床の穴の縁の梁（梁の符号と同じ幅）は外す
- 回転した頁（/Rotate 90）でも同じに読む。斜めの図（通り芯の記号が一列に並ばない）は帯を作らない
各試験は、守りを外す（決まりを消す）と落ちる形にしてある。
"""
from __future__ import annotations

import io

import pytest

from src.services import wall_bands as WB
from src.services.wall_bands import Segment, WallSchedule, lines_from_segments, wall_bands_from_lines

W, H = 1191.0, 842.0                       # A3 横（pt）
MM_PER_PT = 400 * 25.4 / 72                # A3 で 1/400
STRUCT, THIN, HAIR = 0.48, 0.24, 0.12      # 躯体・見え掛かり・通り芯の線の太さ


def pt(mm: float) -> float:
    return mm / MM_PER_PT


X0, Y0 = 200.0, 150.0
XS = {f"X{i + 1}": X0 + pt(8400) * i for i in range(4)}
YS = {f"Y{i + 1}": Y0 + pt(8400) * i for i in range(3)}


def word(text: str, x: float, y: float, w: float = 6.0, h: float = 3.0) -> dict:
    return {"text": text, "bbox_2d": [(x - w) / W, (y - h) / H, (x + w) / W, (y + h) / H]}


def page_words(scale_text: str | None = "A3：1/400", note: str | None = None, extra: tuple = ()) -> list[dict]:
    words = [word(name, x, 720.0) for name, x in XS.items()]                 # X の記号（下の行）
    words += [word(name, 120.0, y) for name, y in YS.items()]                # Y の記号（左の列）
    xs, ys = list(XS.values()), list(YS.values())
    words += [word("8,400", (a + b) / 2, 700.0, 9.0) for a, b in zip(xs, xs[1:])]
    words += [word("8,400", 140.0, (a + b) / 2, 9.0) for a, b in zip(ys, ys[1:])]
    if scale_text:
        words.append(word(scale_text, 1000.0, 800.0, 20.0))
    words.append(word("壁は、W18とする。", 1000.0, 760.0, 30.0))
    if note:
        words.append(word(note, 1000.0, 740.0, 40.0))
    return words + list(extra)


def grid_lines() -> list[Segment]:
    """通り芯（一点鎖線の切れ端・細い線）。図の範囲は線の端と記号の位置の両方の内側"""
    out = []
    for x in XS.values():
        y = 130.0
        while y < 712.0:
            out.append(Segment(x, y, x, min(y + 20.0, 712.0), HAIR))
            y += 25.0
    for y in YS.values():
        x = 128.0
        while x < 455.0:
            out.append(Segment(x, y, min(x + 20.0, 455.0), y, HAIR))
            x += 25.0
    return out


def columns() -> list[Segment]:
    """通り芯の交点の柱（800 角・躯体の線）。躯体の線を図の中で少数（5〜50%）にする"""
    out = []
    half = pt(400)
    for x in XS.values():
        for y in YS.values():
            out += [Segment(x - half, y - half, x + half, y - half, STRUCT), Segment(x - half, y + half, x + half, y + half, STRUCT),
                    Segment(x - half, y - half, x - half, y + half, STRUCT), Segment(x + half, y - half, x + half, y + half, STRUCT)]
    return out


def filler(total_pt: float = 600.0) -> list[Segment]:
    """見え掛かりの細い線（躯体の線を少数にする）。帯にならない太さ"""
    out, y, length = [], 400.0, 0.0
    while length < total_pt:
        out.append(Segment(210.0, y, 410.0, y, THIN))
        length += 200.0
        y += 3.0
    return out


def h_band(y: float, x0: float, x1: float, width_mm: float = 180.0, weight: float = STRUCT) -> list[Segment]:
    half = pt(width_mm) / 2
    return [Segment(x0, y - half, x1, y - half, weight), Segment(x0, y + half, x1, y + half, weight)]


def v_band(x: float, y0: float, y1: float, width_mm: float = 180.0, weight: float = STRUCT) -> list[Segment]:
    half = pt(width_mm) / 2
    return [Segment(x - half, y0, x - half, y1, weight), Segment(x + half, y0, x + half, y1, weight)]


SCHEDULE = WallSchedule(thicknesses={"W18": 180.0}, types={"W18": {"WAL"}, "G1": {"GIR"}, "G2": {"GIR"}, "SB1": {"STL"}},
                        widths={"G1": 200.0, "G2": 450.0})


def read(segments, words=None, fills=(), schedule=SCHEDULE, hint=None):
    page = lines_from_segments((W, H), list(segments) + grid_lines() + columns() + filler(), fills)
    return wall_bands_from_lines(page, page_words() if words is None else words, schedule, hint)


# ---------------------------------------------------------------------------------------------
# 帯と物差し
# ---------------------------------------------------------------------------------------------
def test_outline_band_is_read_with_its_position_width_and_sources():
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]))
    assert result["status"] == "ok", result.get("reason")
    (band,) = result["bands"]
    assert band["orient"] == "h" and band["line"] == "Y2" and abs(band["offset_mm"]) <= 1
    assert band["from"][0] == "X1" and band["to"][0] == "X2"
    assert abs(band["length_mm"] - 8400) <= 2 and abs(band["width_mm"] - 180) <= 1
    assert band["kind"] == "outline" and band["edges"] == "solid" and band["place"] == "on_line"
    assert band["thickness_mm"] == 180.0 and band["symbols"] == ["W18"]
    measures = result["measures"]
    assert measures["scale"]["agrees_with_title"] is True and abs(measures["scale"]["mm_per_pt"] - MM_PER_PT) < 0.5
    assert measures["weight"]["weight"] == STRUCT
    (window,) = measures["windows"]
    assert window["low_mm"] == pytest.approx(180 - STRUCT * MM_PER_PT, abs=0.2)     # ± 躯体の線 1 本分
    assert measures["default_wall"]["symbol"] == "W18" and measures["default_wall"]["thickness_mm"] == 180.0


def test_filled_band_is_a_candidate_too_and_its_kind_is_only_the_drawing_style():
    """塗り（切り口）も白抜き（見え掛かり）も「壁の候補」。全高・腰壁・高さは決めない（描き方は図面ごとに違う）"""
    y = YS["Y2"]
    fill = (XS["X2"], y - pt(90), XS["X3"], y + pt(90))
    result = read(h_band(y, XS["X1"], XS["X2"]), fills=[fill])
    kinds = sorted(band["kind"] for band in result["bands"])
    assert kinds == ["fill", "outline"]
    for band in result["bands"]:
        assert not {"wall_kind", "height_mm", "type"} & set(band)


def test_the_same_wall_drawn_as_fill_and_outline_is_one_band():
    y = YS["Y2"]
    fill = (XS["X1"], y - pt(90), XS["X2"], y + pt(90))
    result = read(h_band(y, XS["X1"], XS["X2"]), fills=[fill, fill])
    (band,) = result["bands"]
    assert band["kind"] == "fill" and band["edges_also"] == "solid"


def test_wall_face_note_names_the_perimeter_bands_and_off_grid_bands_are_kept():
    """注記「腰壁面は、柱芯より730」の距離の帯は wall_face、通りから離れた帯は off_line（外さない・区間の名前を付けずに聞く）"""
    face = YS["Y1"] - pt(730 - 90)
    middle = YS["Y2"] + pt(3000)
    segments = h_band(face, XS["X1"], XS["X2"]) + h_band(middle, XS["X2"], XS["X3"])
    with_note = read(segments, page_words(note="9.腰壁面は、柱芯より730とする。"))
    places = {band["line"]: band["place"] for band in with_note["bands"]}
    assert places == {"Y1": "wall_face", "Y2": "off_line"}
    assert with_note["measures"]["wall_face"]["mm"] == 730.0
    without = read(segments)
    assert {band["line"]: band["place"] for band in without["bands"]} == {"Y1": "off_line", "Y2": "off_line"}


# ---------------------------------------------------------------------------------------------
# 作らずに聞く側へ倒れる
# ---------------------------------------------------------------------------------------------
def test_page_with_one_line_weight_makes_no_bands():
    """線の太さが 1 種類（どの線も躯体の太さ）の頁は、線の太さで躯体を見分けられないので帯を作らない（INDISTINCT_SHARE）"""
    segments = h_band(YS["Y2"], XS["X1"], XS["X2"]) + [Segment(210.0, 400.0 + i * 3, 410.0, 400.0 + i * 3, STRUCT)
                                                       for i in range(12)]
    page = lines_from_segments((W, H), segments + [Segment(s.x0, s.y0, s.x1, s.y1, STRUCT) for s in grid_lines()])
    result = wall_bands_from_lines(page, page_words(), SCHEDULE)
    assert result["status"] == "weights_indistinct" and result["bands"] == []
    assert "見分けられない" in result["reason"]


def test_constants_from_two_sites_are_marked_and_exist():
    assert set(WB.REVIEW_AT_THIRD_SITE) == {"MAJOR_SHARE", "INDISTINCT_SHARE", "SERIES_MIN_LINES", "SERIES_OVERLAP"}
    assert all(hasattr(WB, name) for name in WB.REVIEW_AT_THIRD_SITE)


def test_page_without_text_layer_says_so():
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler())
    result = wall_bands_from_lines(page, None, SCHEDULE)
    assert result["status"] == "no_text" and "文字の層が無い" in result["reason"] and result["bands"] == []


def test_a_grid_from_another_source_is_used_only_when_the_page_has_no_text():
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler())
    hint = {"x": dict(XS), "y": dict(YS), "box": [125.0, 130.0, 455.0, 715.0], "mm_per_pt": MM_PER_PT, "source": "試験"}
    result = wall_bands_from_lines(page, None, SCHEDULE, hint)
    assert result["status"] == "ok" and len(result["bands"]) == 1
    assert result["measures"]["grid_source"] == "試験"


def test_no_wall_list_means_no_bands():
    """壁リストの厚さが無い時は帯を作らない（符号の数字「W18」から厚さを決めない）"""
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), schedule=WallSchedule(thicknesses={}))
    assert result["status"] == "no_thickness" and result["bands"] == []


def test_dimension_scale_that_disagrees_with_the_title_scale_makes_no_bands():
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=page_words(scale_text="A3：1/100"))
    assert result["status"] == "scale_conflict" and result["bands"] == []
    assert "1/100" in result["reason"]


def test_title_scale_for_another_paper_size_is_not_used():
    """「A1：1/200」は A3 の頁では使わない（岐阜の図枠は A1 と A3 の縮尺を並べて書く）"""
    words = page_words(scale_text="A1：1/200") + [word("A3：1/400", 1000.0, 820.0, 20.0)]
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=words)
    assert result["status"] == "ok" and result["measures"]["scale"]["title_scales"] == ["A3:1/400"]


def test_angled_figure_without_aligned_grid_labels_makes_no_bands():
    """斜めの図（通り芯の記号が一列に並ばない）は通り芯を決めないので帯を作らない"""
    tilted = [word(name, x, 720.0 - i * 40.0) for i, (name, x) in enumerate(XS.items())]
    tilted += [word(name, 120.0 + i * 40.0, y) for i, (name, y) in enumerate(YS.items())]
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=tilted)
    assert result["status"] == "no_grid" and result["bands"] == []


# ---------------------------------------------------------------------------------------------
# 見分け（外した数を残す）
# ---------------------------------------------------------------------------------------------
def test_detail_outside_the_figure_is_excluded_and_counted():
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]) + h_band(600.0, 700.0, 800.0))
    assert len(result["bands"]) == 1
    assert result["excluded"]["out_of_figure"]["count"] == 1
    assert result["excluded"]["out_of_figure"]["length_mm"] == pytest.approx(100 * MM_PER_PT, rel=0.01)


def test_band_with_the_width_of_the_beam_labelled_beside_it_is_a_beam():
    """床の穴の縁の梁のように実線で描かれた梁: 脇の符号 G1 の幅（符号表 200）と帯の幅が合えば梁として外す。
    同じ幅でも、脇に梁の符号が無い帯は壁の候補のまま"""
    y = YS["Y2"]
    labelled = h_band(y, XS["X1"], XS["X2"], width_mm=200.0)
    plain = h_band(YS["Y3"], XS["X1"], XS["X2"], width_mm=200.0)
    label = word("G1", (XS["X1"] + XS["X2"]) / 2, y - pt(100) - 2.0, 4.0, 1.5)
    result = read(labelled + plain, words=page_words(extra=(label,)))
    assert [band["line"] for band in result["bands"]] == ["Y3"]
    assert result["excluded"]["beam"]["count"] == 1 and result["excluded"]["beam"]["samples"][0]["note"] == "G1"


def test_wall_beside_a_beam_label_of_another_width_is_kept():
    """梁の幅（G2 450）と壁の帯の幅（180）の差が躯体の線 1 本分（1/400 で 68mm）を超えれば、梁の符号が脇にあっても壁の候補。
    差が線 1 本分より小さい梁（G1 200 と壁 180）は、線の幅では見分けられないので梁として外す側（外した数と符号は残る）"""
    label = word("G2", (XS["X1"] + XS["X2"]) / 2, YS["Y2"] - pt(90) - 2.0, 4.0, 1.5)
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"], width_mm=180.0), words=page_words(extra=(label,)))
    assert len(result["bands"]) == 1 and "beam" not in result["excluded"]
    assert result["bands"][0]["labels_near"] == ["G2"]


def test_steel_member_with_its_label_between_the_lines_is_excluded_but_a_far_steel_label_is_not():
    y2, y3 = YS["Y2"], YS["Y3"]
    touching = word("SB1", (XS["X1"] + XS["X2"]) / 2, y2, 4.0, 0.5)              # 2 本線の間に書いた鉄骨の符号
    far = word("SB1", (XS["X1"] + XS["X2"]) / 2, y3 - pt(640), 4.0, 1.5)        # 帯から 0.64m 離れた鉄骨の符号（岐阜の SB35）
    # 帯の縁から文字の高さの 0.75 つ分の所に書いた鉄骨の符号（接してはいない・脇を通る鉄骨梁の符号）。接する時だけ外す
    beside = word("SB1", (XS["X2"] + XS["X3"]) / 2, y3 + pt(90) + 0.75 * 3.0, 4.0, 1.5)
    result = read(h_band(y2, XS["X1"], XS["X2"]) + h_band(y3, XS["X1"], XS["X3"]),
                  words=page_words(extra=(touching, far, beside)))
    assert [band["line"] for band in result["bands"]] == ["Y3"]
    assert result["excluded"]["steel"]["count"] == 1


def test_stair_steps_are_a_series_and_not_walls():
    """等間隔に並ぶ同じ長さの線（階段の段）は並びとして外す。同じ間隔でも 2 本だけなら壁の候補"""
    x0, x1 = XS["X2"] + 5.0, XS["X2"] + 15.0
    steps = [Segment(x0, YS["Y2"] + 2.0 + i * pt(180), x1, YS["Y2"] + 2.0 + i * pt(180), STRUCT) for i in range(6)]
    wall = h_band(YS["Y3"], XS["X1"], XS["X2"])
    result = read(steps + wall)
    assert [band["line"] for band in result["bands"]] == ["Y3"]
    assert result["excluded"]["series"]["count"] == 5


def test_a_short_piece_beside_a_long_wall_does_not_make_the_wall_a_series():
    """腰壁の面の線に、全高の壁の小片の縁が付く所（岐阜 2 階 XA11+3,880）は並びにしない（SERIES_OVERLAP）"""
    y = YS["Y2"]
    long_wall = h_band(y, XS["X1"], XS["X3"])
    piece = [Segment(XS["X2"], y + pt(90) + pt(180), XS["X2"] + pt(1200), y + pt(90) + pt(180), STRUCT)]
    result = read(long_wall + piece)
    lengths = sorted(round(band["length_mm"]) for band in result["bands"])
    assert lengths[-1] == pytest.approx(16800, abs=3)
    assert "series" not in result["excluded"]


def test_short_square_is_not_a_band():
    result = read(h_band(YS["Y2"], XS["X1"], XS["X1"] + pt(200)))
    assert result["bands"] == [] and result["excluded"]["short"]["count"] == 1


def test_dashed_hidden_lines_are_not_wall_faces():
    """破線の帯（床の下の梁・見え隠れ）は、その階の壁の候補にしない（外した数を残す）"""
    segments = [Segment(s.x0, s.y0, s.x1, s.y1, s.width, dashed=True) for s in h_band(YS["Y2"], XS["X1"], XS["X2"])]
    result = read(segments)
    assert result["bands"] == [] and result["excluded"]["dashed"]["count"] == 1


def test_grid_labels_are_not_taken_from_a_column_of_beam_symbols():
    """梁の符号（b1・b7・b3 …）が縦に並んでも、番号が順に並ばないので Y の通り芯にしない（基準の 157 部材の図・2026-11-15）"""
    beams = [word(text, 160.0, y) for text, y in (("b1", 160.0), ("b7", 180.0), ("b3", 200.0), ("b9", 220.0), ("b2", 240.0))]
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=page_words(extra=tuple(beams)))
    assert result["status"] == "ok" and set(result["grid"]["y"]) == set(YS)


# ---------------------------------------------------------------------------------------------
# 頁の向き（実際の PDF を作り、pdftocairo と pdftotext の両方を通す）
# ---------------------------------------------------------------------------------------------
def _pdf(rotate: int) -> bytes:
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=(W, H))
    if rotate:
        c.setPageRotation(rotate)
    for segment in h_band(YS["Y2"], XS["X1"], XS["X2"]) + v_band(XS["X3"], YS["Y1"], YS["Y2"]) + grid_lines() + columns() + filler():
        c.setLineWidth(segment.width)
        c.line(segment.x0, H - segment.y0, segment.x1, H - segment.y1)
    c.setFont("Helvetica", 5)
    for item in page_words(scale_text="A3:1/400"):
        x0, y0, x1, y1 = item["bbox_2d"]
        if all(ord(ch) < 128 for ch in item["text"]):
            c.drawCentredString((x0 + x1) / 2 * W, H - (y0 + y1) / 2 * H - 1.5, item["text"])
    c.showPage()
    c.save()
    return buffer.getvalue()


@pytest.mark.parametrize("rotate", [0, 90])
def test_rotated_page_reads_the_same_walls(tmp_path, rotate):
    """/Rotate 90 の頁でも、文字（pdftotext）と線（pdftocairo）の向きがそろい、同じ壁を読む（回転した図）"""
    from src.services.watches.drawing_words import document_words

    content = _pdf(rotate)
    path = tmp_path / "plan.pdf"
    path.write_bytes(content)
    words = document_words(content, 1)[1]
    result = WB.read_page_wall_bands(path, 1, words, SCHEDULE)
    assert result["status"] == "ok", result.get("reason")
    lengths = sorted(round(band["length_mm"], -2) for band in result["bands"])
    assert lengths == [8400.0, 8400.0]
    assert {(band["line"]) for band in result["bands"]} == {"Y2", "X3"}


# ---------------------------------------------------------------------------------------------
# 図面の文字を読む処理（read_drawing）の中で動く
# ---------------------------------------------------------------------------------------------
def _title(text: str) -> list[dict]:
    """図枠の図名の欄（「図名」の右の文字。頁の右下の帯）"""
    return [word("図名", 950.0, 822.0, 10.0, 3.0), word(text, 1010.0, 822.0, 30.0, 3.0)]


def _two_page_pdf(tmp_path) -> bytes:
    from reportlab.pdfgen import canvas

    path = tmp_path / "set.pdf"
    c = canvas.Canvas(str(path), pagesize=(W, H))
    for _page in range(2):
        for segment in h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler():
            c.setLineWidth(segment.width)
            c.line(segment.x0, H - segment.y0, segment.x1, H - segment.y1)
        c.showPage()
    c.save()
    return path.read_bytes()


def test_read_drawing_reads_wall_bands_on_plan_pages_only(tmp_path, monkeypatch):
    from src.services.watches import drawing_words as DW

    content = _two_page_pdf(tmp_path)
    monkeypatch.setattr(DW, "document_words", lambda content, page_count: {
        1: page_words() + _title("2階伏図"), 2: page_words() + _title("柱リスト")})
    record = DW.read_drawing(content, 2, SCHEDULE)
    walls = record["pages"]["1"]["wall_bands"]
    assert walls["status"] == "ok" and walls["seconds"] >= 0
    rows = [dict(zip(walls["band_columns"], row)) for row in walls["bands"]]
    assert [(row["line"], row["kind"]) for row in rows] == [("Y2", "outline")]
    assert walls["measures"]["scale"]["agrees_with_title"] is True
    assert "wall_bands" not in record["pages"].get("2", {})           # 伏図でない頁は読まない


def test_read_drawing_without_a_wall_list_does_not_read_the_lines(tmp_path, monkeypatch):
    from src.services.watches import drawing_words as DW

    def must_not_run(*_args, **_kwargs):
        raise AssertionError("壁リストが無いのに線を読んだ")

    monkeypatch.setattr(DW, "document_words", lambda content, page_count: {1: page_words() + _title("2階伏図"), 2: []})
    monkeypatch.setattr(WB, "read_page_wall_bands", must_not_run)
    record = DW.read_drawing(_two_page_pdf(tmp_path), 2, WallSchedule(thicknesses={}))
    assert record["pages"]["1"]["wall_bands"]["status"] == "no_thickness"
    assert record["unreadable"] == [2]


def test_one_page_failure_keeps_the_other_plan_pages(tmp_path, monkeypatch):
    from src.services.watches import drawing_words as DW

    original = WB.read_page_wall_bands

    def fail_on_first(pdf_path, page, words, schedule, grid_hint=None, frame=None):
        if page == 1:
            raise RuntimeError("試験: 1 頁目で失敗")
        return original(pdf_path, page, words, schedule, grid_hint, frame)

    monkeypatch.setattr(DW, "document_words", lambda content, page_count: {
        1: page_words() + _title("2階伏図"), 2: page_words() + _title("3階伏図")})
    monkeypatch.setattr(WB, "read_page_wall_bands", fail_on_first)
    record = DW.read_drawing(_two_page_pdf(tmp_path), 2, SCHEDULE)
    first, second = record["pages"]["1"]["wall_bands"], record["pages"]["2"]["wall_bands"]
    assert first["status"] == "error" and "RuntimeError" in first["reason"]
    assert second["status"] == "ok" and len(second["bands"]) == 1


# ---------------------------------------------------------------------------------------------
# code-review の直し（2026-11-15）
# ---------------------------------------------------------------------------------------------
def test_dates_times_and_slopes_are_not_scales():
    """日付「2025/11/20」・時刻「11:30」・勾配「水勾配 1/100」を図枠の縮尺と読まない（読むと縮尺の食い違いで帯を作らない）"""
    noise = (word("2025/11/20", 900.0, 790.0, 25.0), word("11:30", 900.0, 800.0, 12.0), word("水勾配 1/100", 300.0, 500.0, 25.0))
    assert WB.title_scales(list(noise), (W, H)) == []
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=page_words(extra=noise))
    assert result["status"] == "ok" and result["measures"]["scale"]["title_scales"] == ["A3:1/400"]


def test_wall_list_with_different_thickness_per_floor_keeps_every_thickness():
    rows = [{"symbol": "W18", "member_type": "WAL", "width": 0.20, "floor_scope": "2F"},
            {"symbol": "W18", "member_type": "WAL", "width": 0.18, "floor_scope": "1F"},
            {"symbol": "G1", "member_type": "GIR", "width": 0.40, "floor_scope": "共通"}]
    for ordered in (rows, list(reversed(rows))):
        schedule = WB.schedule_from_rows(ordered)
        windows = WB.thickness_windows(schedule, 68.0)
        assert [w["thickness_mm"] for w in windows] == [180.0, 200.0]
        assert schedule.key() == [["W18", [180.0, 200.0]]]
        assert schedule.widths == {"G1": 400.0}


THREE = WallSchedule(thicknesses={"W15": 150.0, "W18": 180.0, "W20": 200.0},
                     types={"W15": {"WAL"}, "W18": {"WAL"}, "W20": {"WAL"}, "G1": {"GIR"}}, widths={"G1": 200.0})


def test_band_takes_the_thickness_nearest_to_its_width_not_the_first_window():
    """壁 150・180・200 は窓（厚さ ± 躯体の線 1 本分）が重なる。幅 180 の帯は 150 の窓にも入るが、厚さは一番近い 180
    （2026-11-21 C1 (1)。前は最初に入った窓の 150 を取り、壁の体積と端の面が小さくなっていた）"""
    for width, thickness, symbols in ((180.0, 180.0, ["W18"]), (150.0, 150.0, ["W15"]), (203.0, 200.0, ["W20"])):
        result = read(h_band(YS["Y2"], XS["X1"], XS["X2"], width_mm=width), schedule=THREE)
        assert result["status"] == "ok", result.get("reason")
        (band,) = result["bands"]
        assert band["thickness_mm"] == thickness and band["symbols"] == symbols, (width, band)
        assert "thickness_choices" not in band and "thickness_ambiguous" not in result


def test_band_as_near_to_two_thicknesses_keeps_both_and_is_recorded_without_a_thickness():
    """幅が 2 つの厚さのちょうど中ほど（読みの丸めの幅の中）の帯は、どちらとも決めない。厚さを空にして候補を残し、
    頁の記録に数と長さを残す（推測で片方に寄せない）。区間を作る側は、厚さを聞く符号で返す"""
    from src.services.wall_sections import wall_section

    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"], width_mm=190.0), schedule=THREE)
    (band,) = result["bands"]
    assert band["thickness_mm"] is None and band["symbols"] is None
    assert band["thickness_choices"] == [180.0, 200.0]
    assert band["place"] == "on_line"
    assert result["thickness_ambiguous"]["count"] == 1
    assert result["thickness_ambiguous"]["length_mm"] == pytest.approx(8400, abs=3)
    record = WB.compact_record(result)
    row = dict(zip(record["band_columns"], record["bands"][0]))
    assert row["thickness_mm"] is None and row["thickness_choices"] == [180.0, 200.0]
    assert record["thickness_ambiguous"] == [1, result["thickness_ambiguous"]["length_mm"]]
    frame = {"model_x": {"X1": 0.0, "X2": 8.4}, "fit_y": {"slope": 1.0, "intercept": 0.0}}
    got = wall_section(row, frame, line_name="Y2", start_name="X1", end_name="X2")
    assert got["section"] is None and got["code"] == "thickness_ambiguous"


def test_band_between_the_thickness_windows_is_counted_with_its_length():
    """壁リストが 150 と 400 の時、幅 280 の帯はどの窓にも入らない。壁の候補にしないが、図の中の実線の帯は数と長さを
    残す（壁リストに無い厚さの壁の見落としの手がかり。黙って捨てない）"""
    schedule = WallSchedule(thicknesses={"W15": 150.0, "W40": 400.0}, types={"W15": {"WAL"}, "W40": {"WAL"}})
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"], width_mm=150.0) + h_band(YS["Y3"], XS["X1"], XS["X3"], width_mm=280.0),
                  schedule=schedule)
    assert [band["thickness_mm"] for band in result["bands"]] == [150.0]
    outside = result["excluded"]["outside_windows"]
    assert outside["count"] == 1 and outside["length_mm"] == pytest.approx(16800, abs=5)
    assert outside["samples"][0]["width_mm"] == 280 and outside["samples"][0]["thickness_mm"] is None
    assert WB.compact_record(result)["excluded"]["outside_windows"][0] == 1


def test_total_length_counts_only_the_listed_bands(monkeypatch):
    monkeypatch.setattr(WB, "MAX_BANDS", 1)
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]) + h_band(YS["Y3"], XS["X1"], XS["X3"]))
    assert len(result["bands"]) == 1 and result["bands_omitted"] == 1
    assert result["total_length_mm"] == result["bands"][0]["length_mm"]
    assert result["omitted_length_mm"] == pytest.approx(8400, abs=3)


def test_one_fill_path_with_many_wall_shapes_gives_a_box_per_shape(tmp_path):
    """階の壁の切り口を 1 つの塗りの path（M…Z の並び）に描く書き出しでも、形ごとに帯の候補になる"""
    svg = tmp_path / "page.svg"
    svg.write_text(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}">
      <path fill="rgb(50%, 50%, 50%)" d="M 200 209 L 259 209 L 259 210.3 L 200 210.3 Z M 300 300 L 301.3 300 L 301.3 360 L 300 360 Z"/>
    </svg>''', encoding="utf-8")
    page = WB.scan_svg(svg)
    assert sorted((round(x1 - x0, 1), round(y1 - y0, 1)) for x0, y0, x1, y1 in page.fills) == [(1.3, 60.0), (59.0, 1.3)]


def test_reading_time_budget_leaves_a_reason_and_records_carry_version_and_wall_list(tmp_path, monkeypatch):
    from src.services.watches import drawing_words as DW

    monkeypatch.setattr(DW, "document_words", lambda content, page_count: {
        1: page_words() + _title("2階伏図"), 2: page_words() + _title("3階伏図")})
    monkeypatch.setattr(DW, "WALL_BANDS_BUDGET_SECONDS", -1)
    record = DW.read_drawing(_two_page_pdf(tmp_path), 2, SCHEDULE)
    for page in ("1", "2"):
        walls = record["pages"][page]["wall_bands"]
        assert walls["status"] == "time_budget" and "時間の上限" in walls["reason"] and walls["version"] == WB.READER_VERSION
    assert record["wall_list"] == [["W18", [180.0]]]
    empty = DW.read_drawing(_two_page_pdf(tmp_path), 2, WallSchedule(thicknesses={}))
    assert empty["pages"]["1"]["wall_bands"]["version"] == WB.READER_VERSION and empty["wall_list"] == []


# ---------------------------------------------------------------------------------------------
# 取込の対応を通り芯と縮尺の主にする（2026-11-15 壁打ちの直し 1）と、読む頁（直し 3）
# ---------------------------------------------------------------------------------------------
def import_frame(spacing_mm: float = 8400.0, names: bool = True, jitter_m: float = 0.0) -> dict:
    """合成の頁の通り芯の交点に柱を取り込んだ時の対応（page_frames の 1 頁分）"""
    from src.services.page_frames import page_frames

    rows = []
    for i, (gx, x) in enumerate(XS.items()):
        for j, (gy, y) in enumerate(YS.items()):
            cx, cy = x / W, y / H
            rows.append({"type": "COL", "source_drawing_id": "d", "source_page": 1,
                         "source_bbox": [cx - 0.006, cy - 0.006, cx + 0.006, cy + 0.006],
                         "ai_extracted": {"input_evidence": {"placement": {"grid_x": gx, "grid_y": gy} if names else {}}},
                         "pos_x": i * spacing_mm / 1000.0 + (jitter_m if (i + j) % 2 else 0.0),
                         "pos_y": -j * spacing_mm / 1000.0, "floor_id": "f", "is_deleted": False})
    return page_frames(rows)["d"][1]


def wrong_dimensions() -> list[dict]:
    """寸法の文字が通り芯の間の長さの 4 分の 1（寸法の文字の多数決が外れる頁）"""
    return [w if w["text"] != "8,400" else {**w, "text": "2,100"} for w in page_words()]


def test_import_scale_is_used_when_the_title_agrees_even_if_the_dimension_text_does_not():
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler())
    result = wall_bands_from_lines(page, wrong_dimensions(), SCHEDULE, frame=import_frame())
    assert result["status"] == "ok" and len(result["bands"]) == 1
    scale = result["measures"]["scale"]
    assert scale["source"] == "import" and scale["mm_per_pt"] == pytest.approx(MM_PER_PT, rel=0.001)
    assert "A3:1/400" in scale["agrees"] and scale["checks"]["text"] == pytest.approx(MM_PER_PT / 4, rel=0.01)
    assert result["measures"]["grid_source"] == "import_grid"
    # 守り: 取込の対応が無いと、寸法の文字と図枠が食い違って帯を作らない
    assert wall_bands_from_lines(page, wrong_dimensions(), SCHEDULE)["status"] == "scale_conflict"


def test_three_disagreeing_scales_make_no_bands_and_keep_all_values():
    """取込・寸法の文字・図枠の縮尺が 3 つとも違う時は、取込を黙って信じない（則武の形）"""
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler())
    result = wall_bands_from_lines(page, wrong_dimensions(), SCHEDULE, frame=import_frame(spacing_mm=4200.0))
    assert result["status"] == "scale_conflict" and result["bands"] == []
    for part in ("取込の部材の位置", "寸法の文字", "図枠の縮尺 A3:1/400"):
        assert part in result["reason"]
    checks = result["measures"]["scale"]["checks"]
    assert checks["import"] == pytest.approx(MM_PER_PT / 2, rel=0.01) and checks["text"] == pytest.approx(MM_PER_PT / 4, rel=0.01)


def test_rough_import_frame_only_breaks_a_tie_between_text_and_title():
    """外れが躯体の線より大きい取込（AI の古い取込の大まかな箱）は、主にしない。文字と図枠の食い違いを決める 3 つ目の値"""
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler())
    rough = import_frame(names=False, jitter_m=0.5)
    assert rough["source"] == "import_points" and rough["fit_x"]["residual_m"] > 0.2
    result = wall_bands_from_lines(page, wrong_dimensions(), SCHEDULE, frame=rough)
    assert result["status"] == "ok" and result["measures"]["scale"]["source"] == "title"
    assert "import_approx" in result["measures"]["scale"]["checks"]
    # 図枠の縮尺が無ければ、文字と大まかな取込の 2 つが食い違うので帯を作らない
    no_title = [w for w in wrong_dimensions() if "1/400" not in w["text"]]
    assert wall_bands_from_lines(page, no_title, SCHEDULE, frame=rough)["status"] == "scale_conflict"


def test_import_grid_reads_a_page_without_text_layer():
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler())
    result = wall_bands_from_lines(page, None, SCHEDULE, frame=import_frame())
    assert result["status"] == "ok" and len(result["bands"]) == 1
    assert result["measures"]["grid"]["box_source"] == "grid_lines" and result["measures"]["scale"]["source"] == "import"
    assert result["bands"][0]["line"] == "Y2"


def test_without_import_and_text_the_reason_is_in_the_users_words():
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler())
    result = wall_bands_from_lines(page, None, SCHEDULE)
    assert result["status"] == "no_text"
    assert result["reason"].startswith("この図面からは部材を取り込んでいないので、図面と建物の位置の対応が分かりません")
    unusable = {"source": None, "members": 3, "points": 0}
    result = wall_bands_from_lines(page, None, SCHEDULE, frame=unusable)
    assert result["status"] == "no_text" and "取り戻せません" in result["reason"]


def test_frame_with_different_x_and_y_scales_is_not_used():
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler())
    frame = import_frame()
    frame["fit_y"] = {**frame["fit_y"], "slope": frame["fit_y"]["slope"] * 1.2}
    result = wall_bands_from_lines(page, page_words(), SCHEDULE, frame=frame)
    assert result["measures"]["frame"]["usable"] is False and "横と縦の縮尺が合わない" in result["measures"]["frame"]["reason"]
    assert result["status"] == "ok" and result["measures"]["scale"]["source"] == "text"


def test_text_grid_and_import_grid_positions_are_compared():
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler())
    result = wall_bands_from_lines(page, page_words(), SCHEDULE, frame=import_frame())
    check = result["measures"]["grid_check"]
    assert check["common"] == 7 and check["max_diff_pt"] == pytest.approx(0.0, abs=0.01)
    assert WB.compact_record(result)["measures"]["frame"]["source"] == "import_grid"


def test_pages_to_read_follow_the_import_and_otherwise_the_page_class_and_title():
    from src.services.watches.drawing_words import wall_band_pages

    plans = {1: [], 2: [], 3: [], 4: []}
    records = {"1": {"title": "1階伏図"}, "2": {"title": "根伐図"}, "3": {"title": "2階伏図"}, "4": {"title": "鉄骨梁伏図"}}
    frames = {1: {"members": 5, "source": "import_grid"}, 3: {"members": 0, "source": None}}
    read, skipped = wall_band_pages(plans, records, frames, None)
    assert set(read) == {1} and set(skipped) == {2, 3, 4} and "取込で部材を作っていない" in skipped[3]
    # 取込の部材の無い図面: 判定できた頁の仕分け（伏図でない）・図名（根伐・鉄骨）で外す。判定できなかった仕分けは使わない
    roles = [{"ok": True, "page": 3, "role": "SECTION"}, {"ok": False, "page": 1, "role": "OTHER"}]
    read, skipped = wall_band_pages(plans, records, {}, roles)
    assert set(read) == {1} and read[1] is None
    assert "SECTION" in skipped[3] and "根伐" in skipped[2] and "鉄骨" in skipped[4]
    # 文字の図名が無い頁は、頁の仕分けの図名（AI が読んだ図名）で見る（排水処理棟の文字のある版の根伐図の形）
    untitled = {"1": {"sub_plans": [{"title": "1階床伏図"}]}, "2": {"sub_plans": [{"title": "1階床伏図"}]}}
    roles = [{"ok": True, "page": 1, "role": "FLOOR_PLAN", "title": "ピット・1階床伏図"},
             {"ok": True, "page": 2, "role": "FLOOR_PLAN", "title": "ピット 根切図"}]
    read, skipped = wall_band_pages({1: [], 2: []}, untitled, {}, roles)
    assert set(read) == {1} and "根切" in skipped[2]
    # 文字の層の無い頁（読めない頁）は、頁の仕分けが伏図なら読む（読めない理由を頁ごとに残すため）
    roles = [{"ok": True, "page": 1, "role": "FLOOR_PLAN", "title": "伏図"}, {"ok": True, "page": 2, "role": "SECTION"}]
    read, skipped = wall_band_pages({}, {}, {}, roles, unreadable=[1, 2, 3])
    assert set(read) == {1} and skipped == {}            # 伏図でない読めない頁は、伏図の候補にもしない


def test_read_drawing_reads_only_imported_pages_and_passes_their_frames(tmp_path, monkeypatch):
    from src.services.watches import drawing_words as DW

    seen = {}

    def fake(pdf_path, page, words, schedule, grid_hint=None, frame=None):
        seen[page] = frame
        return {"version": 1, "status": "ok", "bands": [], "excluded": {}, "measures": {}}

    monkeypatch.setattr(DW, "document_words", lambda content, page_count: {
        1: page_words() + _title("2階伏図"), 2: page_words() + _title("3階伏図")})
    monkeypatch.setattr(WB, "read_page_wall_bands", fake)
    frame = {"members": 4, "source": "import_grid"}
    record = DW.read_drawing(_two_page_pdf(tmp_path), 2, SCHEDULE, {2: frame}, None)
    assert seen == {2: frame}
    assert "1" in record["wall_pages_skipped"] and "wall_bands" not in record["pages"]["1"]


def test_lines_without_columns_come_from_the_text_when_the_two_grids_agree():
    """取込の通り芯に柱の無い通り（X4）が無くても、頁の文字の通り芯が取込と合う時は、その通りの名前を帯に使う"""
    frame = import_frame()
    frame["x"] = {k: v for k, v in frame["x"].items() if k != "X4"}
    page = lines_from_segments((W, H), v_band(XS["X4"], YS["Y1"], YS["Y2"]) + grid_lines() + columns() + filler())
    result = wall_bands_from_lines(page, page_words(), SCHEDULE, frame=frame)
    assert result["status"] == "ok" and [band["line"] for band in result["bands"]] == ["X4"]
    assert result["measures"]["grid_check"]["added_from_text"] == ["X4"]
    # 頁の文字の通り芯が取込と合わない時は足さない（帯は近くの取込の通りからの距離で残る）
    shifted = [w if w["text"] not in XS else word(w["text"], XS[w["text"]] + 5.0, 720.0) for w in page_words()]
    result = wall_bands_from_lines(page, shifted, SCHEDULE, frame=frame)
    assert "added_from_text" not in result["measures"]["grid_check"]
    assert all(band["line"] != "X4" for band in result["bands"])


def test_plan_page_without_text_keeps_the_reason_in_the_record(tmp_path, monkeypatch):
    """文字の層の無い伏図の頁（排水処理棟の形）は、壁の帯の記録に読めない理由（利用者の言葉）を残す"""
    from src.services.watches import drawing_words as DW

    monkeypatch.setattr(DW, "document_words", lambda content, page_count: {1: [], 2: []})
    roles = [{"ok": True, "page": 1, "role": "FLOOR_PLAN", "title": "伏図"}, {"ok": True, "page": 2, "role": "SECTION"}]
    record = DW.read_drawing(_two_page_pdf(tmp_path), 2, SCHEDULE, {}, roles)
    assert record["unreadable"] == [1, 2] and set(record["pages"]) == {"1"}
    bands = record["pages"]["1"]["wall_bands"]
    assert bands["status"] == "no_text"
    assert bands["reason"].startswith("この図面からは部材を取り込んでいないので、図面と建物の位置の対応が分かりません")


# ---------------------------------------------------------------------------------------------
# 直し 2（通り芯の記号の書き方）・5（斜めの線）・6（厚さを外から渡す）と、図枠の「A1=1:50」
# ---------------------------------------------------------------------------------------------
def labelled_words(x_names: list[str], y_names: list[str], x_row: bool = True, extra: tuple = ()) -> list[dict]:
    """通り芯の記号を差し替えた頁の文字。x_row=False は図を回した形（x_names を縦一列・y_names を横一列に置く）"""
    words = [w for w in page_words() if w["text"] not in XS and w["text"] not in YS]
    if x_row:
        words += [word(name, x, 720.0) for name, x in zip(x_names, XS.values())]
        words += [word(name, 120.0, y) for name, y in zip(y_names, YS.values())]
    else:
        words += [word(name, x, 720.0) for name, x in zip(y_names, XS.values())]
        words += [word(name, 120.0, y) for name, y in zip(x_names, YS.values())]
    return words + list(extra)


def test_digit_and_letter_and_iroha_labels_make_a_grid():
    for xs, ys in ((["1", "2", "3", "4"], ["A", "B", "C"]), (["い", "ろ", "は", "に"], ["1", "2", "3"]),
                   (["イ", "ロ", "ハ", "ニ"], ["A", "B", "C"])):
        result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=labelled_words(xs, ys))
        assert result["status"] == "ok", (xs, ys, result.get("reason"))
        assert [band["line"] for band in result["bands"]] == [ys[1]]


def test_same_label_kind_on_both_axes_gives_the_reason():
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=labelled_words(["1", "2", "3", "4"], ["1", "2", "3"]))
    assert result["status"] == "no_grid" and "同じ書き方（数字だけ）" in result["reason"]


def test_rotated_figure_takes_the_direction_from_the_arrangement_not_from_dimension_numbers():
    """図を回して X の記号が縦一列・Y の記号が横一列に並ぶ図面（則武の形）。寸法の数字の並び（75・90…／15・25…）・
    部屋の番号（101・102…）・注記の中の近い仮名（は・ハ・ロ・イ）を通り芯の記号にしない"""
    noise = tuple(word(text, 220.0 + i * 40.0, 690.0) for i, text in enumerate(["75", "90", "105", "120", "135"]))
    noise += tuple(word(text, 220.0 + i * 40.0, 680.0) for i, text in enumerate(["15", "25", "35", "45", "55"]))
    noise += tuple(word(text, 220.0 + i * 40.0, 660.0) for i, text in enumerate(["101", "102", "103", "104", "105"]))  # 部屋の番号
    noise += tuple(word(text, 300.0 + i * 9.0, 640.0, 4.0) for i, text in enumerate(["は", "ハ", "ロ", "イ", "い"]))  # 注記の字
    words = labelled_words(["X1", "X2", "X3"], ["Y1", "Y2", "Y3", "Y4"], x_row=False, extra=noise)
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=words)
    assert result["status"] == "ok" and [band["line"] for band in result["bands"]] == ["X2"]
    assert result["measures"]["scale"]["mm_per_pt"] == pytest.approx(MM_PER_PT, rel=0.01)


def test_paper_named_with_an_equals_sign_is_not_the_scale_of_another_paper():
    """「A1=1:50」は A3 の頁の縮尺にしない（則武の図枠。A3 で読むと 1/50 になり、寸法の文字と食い違う）"""
    words = page_words(scale_text="A1=1:50")
    assert WB.title_scales(words, (W, H)) == []
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=words)
    assert result["status"] == "ok" and result["measures"]["scale"]["source"] == "text"


def test_slanted_structural_lines_are_counted_and_warned():
    slanted = [Segment(220.0 + i * 6.0, 250.0, 300.0 + i * 6.0, 330.0, STRUCT) for i in range(20)]
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]) + slanted)
    assert result["status"] == "ok" and result["measures"]["slanted"]["share"] > WB.SLANTED_WARN
    assert any("斜め" in text for text in result["warnings"])
    assert WB.compact_record(result)["warnings"] == result["warnings"]
    plain = read(h_band(YS["Y2"], XS["X1"], XS["X2"]))
    assert plain["measures"]["slanted"]["share"] == 0.0 and "warnings" not in plain


def test_thickness_can_be_given_from_outside_the_schedule():
    """壁の厚さは、符号表の壁リストでなくても、呼ぶ側が渡せる（人が答えた厚さなど）。渡した厚さの窓で帯を読み、
    記録の壁リストの鍵に残る"""
    answered = WallSchedule(thicknesses={"人の答え": 150.0})
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"], width_mm=150.0), schedule=answered)
    assert result["status"] == "ok" and len(result["bands"]) == 1 and result["bands"][0]["thickness_mm"] == 150.0
    assert answered.key() == [["人の答え", [150.0]]]


def test_a_row_written_at_both_ends_wins_over_a_row_of_member_symbols_of_the_same_count():
    """記号の数が同じ時は、図の反対の端にも同じ記号がある並びを通り芯にする（則武: 基礎梁の符号 FG3・FG4 の並びと
    Y1・Y2 の並び）"""
    names = ["Y1", "Y2", "Y3", "Y4"]
    members = [word(text, x, 690.0) for text, x in zip(["FG1", "FG2", "FG3", "FG4"], [230.0, 300.0, 370.0, 440.0])]
    words = members + labelled_words(["X1", "X2", "X3"], names, x_row=False)          # 部材の符号を先に置く
    words += [word(name, x, 110.0) for name, x in zip(names, XS.values())]            # 反対の端（上）にも同じ記号
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=words)
    assert result["status"] == "ok" and [band["line"] for band in result["bands"]] == ["X2"]
    assert result["grid"]["x"].keys() == set(names)


def test_bands_of_the_second_weight_are_counted_but_not_candidates():
    """躯体より細い群（長さ 5% 以上）の 2 本線の帯は候補にせず、外した物（thinner_lines）に数と長さを残す（直し 4・
    排水処理棟の W15A 0.36pt）。躯体の帯と同じ所の細い線は数えない"""
    mid = 0.36
    thin_wall = v_band(XS["X3"], YS["Y1"], YS["Y2"], weight=mid)
    inside = h_band(YS["Y2"], XS["X1"], XS["X2"], width_mm=120.0, weight=mid)      # 躯体の帯の中の細い線
    filler_mid = [Segment(210.0, 500.0 + i * 3, 330.0, 500.0 + i * 3, mid) for i in range(8)]   # 細い群を 5% 以上に
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]) + thin_wall + inside + filler_mid)
    assert result["status"] == "ok" and [band["line"] for band in result["bands"]] == ["Y2"]
    assert result["measures"]["weight"]["second"] == mid
    entry = result["excluded"]["thinner_lines"]
    assert entry["count"] == 1 and entry["length_mm"] == pytest.approx(8400, rel=0.02)
    assert entry["samples"][0]["line"] == "X3"


def test_label_rows_inside_the_figure_are_not_grid_labels():
    """通り芯の記号は図の外（反対の向きの通り芯の並びの外）に書く。図の中の部材の符号の並び（両端に同じ符号がある
    基礎梁の FG1〜FG4）を、同じ数・両端の記号の通り芯の並びと取り違えない（則武）"""
    names = ["Y1", "Y2", "Y3", "Y4"]
    inside = [word(text, x, y) for y in (200.0, 250.0)
              for text, x in zip(["FG1", "FG2", "FG3", "FG4"], [230.0, 300.0, 370.0, 440.0])]
    words = inside + labelled_words(["X1", "X2", "X3"], names, x_row=False)
    words += [word(name, x, 110.0) for name, x in zip(names, XS.values())]
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=words)
    assert result["status"] == "ok" and result["grid"]["x"].keys() == set(names)


def test_plain_labels_closer_than_their_size_are_not_grid_labels():
    """頭の文字の無い記号（いろは・英字・数字）は、記号の字の幅の何倍か離れて並ぶ。注記の中の「イ ロ ハ ニ ホ」の
    ように字が詰まって並ぶ物を通り芯にしない"""
    note = [word(text, 300.0 + i * 9.0, 640.0, 4.0) for i, text in enumerate(["イ", "ロ", "ハ", "ニ", "ホ"])]
    words = note + labelled_words(["X1", "X2", "X3"], ["Y1", "Y2", "Y3", "Y4"], x_row=False)
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=words)
    assert result["status"] == "ok" and [band["line"] for band in result["bands"]] == ["X2"]
    assert result["grid"]["x"].keys() == {"Y1", "Y2", "Y3", "Y4"}


# ---------------------------------------------------------------------------------------------
# code-review の直し（2026-11-15 直し 1〜6 の後）
# ---------------------------------------------------------------------------------------------
def test_letter_prefixed_labels_win_over_a_longer_column_of_plain_numbers():
    """頭の文字つきの記号（Y1〜）は、図の外に縦に並ぶ注記の番号（1〜10）より先にする（数で負けても通り芯と分かる書き方）"""
    notes = [word(str(i), 1100.0, 120.0 + i * 60.0) for i in range(1, 11)]          # 右の余白の注記の番号
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=page_words() + notes)
    assert result["status"] == "ok" and result["grid"]["y"].keys() == set(YS)


def test_text_and_title_that_agree_win_over_an_import_that_disagrees():
    """取込の対応が線の上でも、寸法の文字と図枠の縮尺の 2 つが合い取込だけが外れる時は、2 つの値で読み、食い違いの印を残す"""
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + grid_lines() + columns() + filler())
    result = wall_bands_from_lines(page, page_words(), SCHEDULE, frame=import_frame(spacing_mm=4200.0))
    scale = result["measures"]["scale"]
    assert result["status"] == "ok" and scale["source"] == "text" and scale["import_disagrees"] is True
    assert scale["mm_per_pt"] == pytest.approx(MM_PER_PT, rel=0.01)


def test_thin_bands_dropped_for_other_reasons_are_counted_without_samples():
    mid = 0.36
    filler_mid = [Segment(210.0, 500.0 + i * 3, 330.0, 500.0 + i * 3, mid) for i in range(8)]
    outside = h_band(600.0, 700.0, 800.0, weight=mid)                                  # 図の外の細い帯
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]) + filler_mid + outside)
    other = result["excluded"]["thinner_lines_other"]
    assert other["count"] >= 1 and other["samples"] == []
    assert "out_of_figure" not in result["excluded"]           # ほかの理由の数は躯体の太さの帯のまま


def test_lines_of_only_one_weight_are_joined_for_the_thinner_group():
    page = lines_from_segments((W, H), h_band(YS["Y2"], XS["X1"], XS["X2"]) + h_band(500.0, 210.0, 300.0, weight=0.36))
    assert {line.width for line in WB._join(page, 0.36, only=True)} == {0.36}
    assert {line.width for line in WB._join(page, 0.36)} == {0.36, STRUCT}


def test_pages_beyond_the_page_count_and_src_titles():
    from src.services.watches.drawing_words import wall_band_pages

    read, skipped = wall_band_pages({1: []}, {}, {1: {"members": 3}, 9: {"members": 2}}, None, page_count=5)
    assert set(read) == {1} and "頁数を超えている" in skipped[9]
    read, skipped = wall_band_pages({1: [], 2: []}, {"1": {"title": "鉄骨鉄筋コンクリート造 2階伏図"},
                                                     "2": {"title": "鉄骨梁伏図"}}, {}, None)
    assert set(read) == {1} and "鉄骨" in skipped[2]


def test_reading_basis_changes_with_the_import_and_the_wall_list(tmp_path, monkeypatch):
    """記録に壁の帯を読んだ時の材料の鍵（読みの版・壁リスト・取込の対応）を残し、取込の後に違えば読み直す材料にする"""
    from src.services.watches import drawing_words as DW

    empty = DW.wall_basis({}, SCHEDULE)
    imported = DW.wall_basis({2: import_frame()}, SCHEDULE)
    assert empty["frames"] == {} and list(imported["frames"]) == ["2"] and empty != imported
    assert DW.wall_basis({2: import_frame()}, SCHEDULE) == imported                     # 同じ材料なら同じ鍵
    assert DW.wall_basis({2: import_frame()}, WallSchedule(thicknesses={"W20": 200.0})) != imported
    monkeypatch.setattr(DW, "document_words", lambda content, page_count: {1: page_words() + _title("2階伏図"), 2: []})
    record = DW.read_drawing(_two_page_pdf(tmp_path), 2, SCHEDULE)
    assert record["wall_basis"] == empty


def test_reading_basis_keeps_kinds_and_beam_widths_and_ignores_row_order():
    """鍵は帯の読みが使う符号の種類と梁の幅を含み（どちらかだけ直しても読み直す）、取込の部材の行の順では変わらない
    （2026-11-18 残作業 03 の鍵の漏れ）"""
    import dataclasses
    import random

    from src.services.page_frames import page_frames
    from src.services.watches import drawing_words as DW

    base = DW.wall_basis({2: import_frame()}, SCHEDULE)
    types = {**SCHEDULE.types, "G2": {"WAL"}}                       # 種類だけ直す（厚さ・梁の幅は同じ）
    assert DW.wall_basis({2: import_frame()}, dataclasses.replace(SCHEDULE, types=types)) != base
    widths = {**SCHEDULE.widths, "G1": SCHEDULE.widths.get("G1", 300.0) + 50.0}   # 梁の幅だけ直す
    assert DW.wall_basis({2: import_frame()}, dataclasses.replace(SCHEDULE, widths=widths)) != base
    # 種類の集合の中の順では変わらない
    shuffled = {symbol: set(sorted(kinds, reverse=True)) for symbol, kinds in reversed(list(SCHEDULE.types.items()))}
    assert DW.wall_basis({2: import_frame()}, dataclasses.replace(SCHEDULE, types=shuffled)) == base

    # 名前のない柱（箱の当てはめ）と名前つき（通り芯）の両方で、行を並べ替えても対応と鍵が同じ
    for names in (False, True):
        rows = []
        for i, x in enumerate([1.0 / 3.0, 0.1 + 1e-9, 0.7, 0.45, 0.9]):
            for j, y in enumerate([0.2, 0.55 + 1e-9, 0.8, 0.37]):
                rows.append({"type": "COL", "source_drawing_id": "d", "source_page": 1,
                             "source_bbox": [x - 0.006, y - 0.006, x + 0.006, y + 0.006],
                             "ai_extracted": {"input_evidence": {"placement": {"grid_x": f"X{i}", "grid_y": f"Y{j}"}
                                                                 if names else {}}},
                             "pos_x": x * 61.3 + 0.0013 * ((i * 7 + j * 3) % 5),
                             "pos_y": -y * 47.9 + 0.0009 * ((i + j * 5) % 4), "floor_id": "f", "is_deleted": False})
        first = page_frames(rows)["d"][1]
        assert first["source"] == ("import_grid" if names else "import_points")
        for seed in range(20):
            mixed = rows[:]
            random.Random(seed).shuffle(mixed)
            again = page_frames(mixed)["d"][1]
            assert again == first
            assert DW.wall_basis({1: again}, SCHEDULE) == DW.wall_basis({1: first}, SCHEDULE)


def test_wall_bands_of_a_stale_record_are_left_out_of_the_copy_the_watches_use():
    """使う側の鮮度（2026-11-18 残作業 03 §4 の 1）: 壁の帯を読んだ時の材料が今と違う記録は、見張りが使う写しから
    壁の帯だけを外す（文字の手がかり・図名・凡例は残す・元の記録は変えない）。鍵の無い記録（壁の帯を読む前）も古い側。
    読む仕事が読み直す図面（wall_stale）と、見張りが帯を外す図面は同じ判定"""
    import copy
    import dataclasses

    from src.services.watches import drawing_words as DW

    frames = {2: import_frame()}
    bands = {"version": 1, "status": "ok", "bands": [{"symbol": "W18"}]}
    fresh = {"pages": {"2": {"title": "2階伏図", "cues": ["elevator"], "wall_bands": bands}},
             "unreadable": [], "wall_basis": DW.wall_basis(frames, SCHEDULE), "wall_list": SCHEDULE.key()}
    old_list = {**copy.deepcopy(fresh), "wall_basis": DW.wall_basis(frames, WallSchedule(thicknesses={"W20": 200.0}))}
    old_import = {**copy.deepcopy(fresh), "wall_basis": DW.wall_basis({}, SCHEDULE)}
    old_kinds = {**copy.deepcopy(fresh), "wall_basis": DW.wall_basis(
        frames, dataclasses.replace(SCHEDULE, types={**SCHEDULE.types, "W18": {"WAL", "GIR"}}))}
    no_key = {k: v for k, v in copy.deepcopy(fresh).items() if k != "wall_basis"}
    no_key["wall_pages_skipped"] = {"3": "理由"}
    records = {"a": fresh, "b": old_list, "c": old_import, "d": old_kinds, "e": no_key}
    before = copy.deepcopy(records)
    used, stale = DW.split_wall_stale(records, {key: frames for key in records}, SCHEDULE)
    assert stale == ["b", "c", "d", "e"]
    assert records == before                                                             # 元の記録は変えない
    assert used["a"] is fresh and "wall_stale" not in used["a"]
    for key in stale:
        assert DW.wall_stale(records[key], frames, SCHEDULE)                             # 読む仕事も読み直す
        page = used[key]["pages"]["2"]
        assert "wall_bands" not in page and page["title"] == "2階伏図" and page["cues"] == ["elevator"]
        assert used[key]["wall_stale"] is True and "wall_list" not in used[key]
        assert "wall_pages_skipped" not in used[key] and used[key]["unreadable"] == []
    assert not DW.wall_stale(fresh, frames, SCHEDULE)
    # 取込の対応が無い図面（frames が無い）でも、同じ判定（取込の前に読んだ記録は、取込が無いままなら新しい）
    unimported = {**copy.deepcopy(fresh), "wall_basis": DW.wall_basis(None, SCHEDULE)}
    assert DW.split_wall_stale({"x": unimported}, {}, SCHEDULE)[1] == []


def test_plain_grid_labels_are_not_taken_from_numbers_or_close_letters_of_the_same_kind():
    """本物の通り芯が頭の文字の無い記号（X が数字・Y が英字）の図でも、寸法の数字（75・90…）・部屋の番号（101…）・
    注記の字の詰まった並び（イ ロ ハ ニ ホ／1 2 3 4 5）を通り芯にしない（数では本物より多い）"""
    noise = [word(text, 220.0 + i * 40.0, 690.0) for i, text in enumerate(["75", "90", "105", "120", "135"])]
    noise += [word(text, 220.0 + i * 40.0, 660.0) for i, text in enumerate(["101", "102", "103", "104", "105"])]
    noise += [word(text, 300.0 + i * 9.0, 640.0, 4.0) for i, text in enumerate(["1", "2", "3", "4", "5"])]
    words = noise + labelled_words(["1", "2", "3", "4"], ["A", "B", "C"])
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=words)
    assert result["status"] == "ok" and result["grid"]["x"].keys() == {"1", "2", "3", "4"}
    assert [band["line"] for band in result["bands"]] == ["B"]


# ---------------------------------------------------------------------------------------------
# 意匠の平面詳細図（2026-11-22・意匠図の段 A の 2 まとまり目）: 寸法の文字が多い頁の縮尺・壁種別記号・記号の誤記
# ---------------------------------------------------------------------------------------------
def dense_dimensions(extra_text: str = "2,100", spans_with_full: set[str] | None = None) -> list[dict]:
    """通り芯の間に、間の長さの寸法（8,400）と、部屋の中の細かい寸法（2,100 など）が並ぶ頁（平面詳細図の形）。
    spans_with_full: 8,400 を書く間（"X1" なら X1〜X2 の間）。None は全部の間"""
    words = [w for w in page_words() if w["text"] != "8,400"]
    xs, ys = list(XS.items()), list(YS.items())
    for (name, a), (_n, b) in zip(xs, xs[1:]):
        if spans_with_full is None or name in spans_with_full:
            words.append(word("8,400", (a + b) / 2, 700.0, 9.0))
        words.append(word(extra_text, a + (b - a) * 0.3, 690.0, 9.0))
    for (name, a), (_n, b) in zip(ys, ys[1:]):
        if spans_with_full is None or name in spans_with_full:
            words.append(word("8,400", 140.0, (a + b) / 2, 9.0))
        words.append(word(extra_text, 150.0, a + (b - a) * 0.3, 9.0))
    return words


def test_title_scale_confirmed_by_the_dimension_text_breaks_a_tie_between_ratios():
    """どの間にも 8,400 と 2,100 が書かれ、寸法の文字の比が 2 つ同じ数の間で成り立つ時、図枠の縮尺（1/400）と合う方を採る
    （岐阜の意匠の平面詳細図 52・53・55・56 頁: 同点で一番小さい比を採って「縮尺の読みが合わない」で読めなかった）"""
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=dense_dimensions())
    assert result["status"] == "ok" and len(result["bands"]) == 1
    scale = result["measures"]["scale"]
    assert scale["source"] == "title_text" and scale["mm_per_pt"] == pytest.approx(MM_PER_PT, rel=0.01)
    assert scale["title_support"] == {"supporting_spans": 5, "spans": 5}
    assert scale["checks"]["text"] == pytest.approx(MM_PER_PT / 4, rel=0.01)       # 外れた自由な比も残す
    # 守り: 図枠の縮尺が寸法の文字で確かめられない（1/100 の 2,100 も 8,400 も無い）時は、今までどおり読まない
    no_full = [w for w in dense_dimensions() if w["text"] != "8,400"]
    assert read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=no_full)["status"] == "scale_conflict"


def test_title_scale_needs_the_dimension_text_on_half_of_the_spans():
    """図枠の縮尺に合う寸法の文字が半分以上の間にあれば、ほかの比が 1 つ多くの間で成り立っても図枠の側を採る
    （岐阜 58 頁: 10 の間のうち 8・60 頁: 4 のうち 3）。半分に届かなければ読まない"""
    most = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=dense_dimensions(spans_with_full={"X1", "X2", "Y1"}))
    assert most["status"] == "ok"
    assert most["measures"]["scale"]["title_support"] == {"supporting_spans": 3, "spans": 5}
    few = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=dense_dimensions(spans_with_full={"X1", "Y1"}))
    assert few["status"] == "scale_conflict" and few["bands"] == []


def test_wall_type_symbols_do_not_win_over_paired_grid_labels():
    """意匠図の壁種別記号（L1・L4a・L6a）は、縦に並んで図の両端に繰り返されても Y の通り芯にしない。頭の文字が
    X と Y の対（X・Y／XA・YA）になる組を先に採る（岐阜 54 頁: 記号の数が YA5〜YA7 と同じで、繰り返しの順位で勝った）"""
    walls = []
    for x in (160.0, 1100.0):                                    # 図の左の外と右の外に、同じ高さで繰り返す
        walls += [word(text, x, y) for text, y in zip(("L1", "L4a", "L6a"), YS.values())]
    result = read(h_band(YS["Y2"], XS["X1"], XS["X2"]), words=page_words(extra=tuple(walls)))
    assert result["status"] == "ok" and set(result["grid"]["y"]) == set(YS)


def test_one_misnumbered_grid_label_is_left_out_and_recorded():
    """通り芯の記号の並びの中に 1 つだけ番号の合わない記号（図面の誤記。岐阜 51 頁は XA12 の位置に XA16）があれば、
    それを外して並びにし、外した記号を物差しの表に残す（黙って捨てない）"""
    xs = list(XS.items())
    words = [w for w in page_words() if w["text"] not in XS]
    words += [word("X7" if name == "X2" else name, x, 720.0) for name, x in xs]
    result = read(h_band(YS["Y2"], XS["X3"], XS["X4"]), words=words)
    assert result["status"] == "ok" and set(result["grid"]["x"]) == {"X1", "X3", "X4"}
    assert result["measures"]["grid"]["label_outliers"] == ["X7"]
    # 守り: 1 つ外しても、残りの番号が位置の順に 1 ずつ進まない時（X1・X7・X3・X5）は誤記と見なさない
    skipping = [w for w in page_words() if w["text"] not in XS]
    skipping += [word({"X2": "X7", "X4": "X5"}.get(name, name), x, 720.0) for name, x in xs]
    other = read(h_band(YS["Y2"], XS["X3"], XS["X4"]), words=skipping)
    assert "label_outliers" not in (other["measures"].get("grid") or {})
    assert set(other.get("grid", {}).get("x", {})) != {"X1", "X3", "X5"}


def test_paper_names_and_scales_written_apart_in_the_title_block_are_paired():
    """図枠で用紙の名前と縮尺を離して 2 段に書く（「A1：」「A3：」の右に字 3 つ分あけて「1/100」「1/200」・岐阜の意匠図）。
    同じ行で右に近い縮尺を、その用紙の縮尺として読む（A3 の頁で A1 の 1/100 を縮尺の候補にしない）"""
    block = [word("A1：", 1000.0, 801.0, 5.5, 2.8), word("1/100", 1027.0, 801.0, 7.0, 2.8),
             word("A3：", 1000.0, 807.0, 5.5, 2.8), word("1/400", 1027.0, 807.0, 7.0, 2.8)]
    assert [t["text"] for t in WB.title_scales(block, (W, H))] == ["A3:1/400"]
    # 守り: 離れすぎた縮尺（字 6 つ分より遠い）や、別の行の縮尺は組にしない
    far = [word("A1：", 1000.0, 801.0, 5.5, 2.8), word("1/100", 1080.0, 801.0, 7.0, 2.8)]
    assert [t["text"] for t in WB.title_scales(far, (W, H))] == ["1/100"]
