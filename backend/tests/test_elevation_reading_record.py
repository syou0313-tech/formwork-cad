"""軸組図の網掛けの読みを、図面の文字を読む仕事（read_drawing）の記録に残す試験（2026-11-20・拾いこぼしを無くす 3 の 2 段目の (1)）。

- 頁の仕分け（保存した page_roles を先に、無ければ図名）が「軸組図・断面図・矩計」（SECTION）の頁だけ読む
- 頁ごとの記録 pages[頁].elevation_walls（読みの版・読めない理由・組は列の名前と値の並び）と、記録の elevation_reader
- 1 頁の失敗・時間の上限で、ほかの頁と図面全体の手がかりを失わない（理由を残す）
- 拾いこぼしの見張りは、読めた軸組図の頁を「飛ばした頁」から外し、読めなかった頁を理由ごとに数える
期待値は手計算（合成の頁は test_elevation_walls.py と同じ図: Y1 通・X1〜X4・1FL〜2FL 4,000mm・腰壁 X1-X2 0〜650mm・垂壁 X2-X3 3,200〜3,600mm）。
"""
from src.services import elevation_walls as E
from src.services.watches import drawing_words as DW
from src.services.watches.pickup import page_roles_count, pickup

from tests.test_elevation_walls import PEN, SIZE, chain, cross, elevation_words, hatch, legend_lines, legend_words


def _elevation_pdf(tmp_path, pages: int = 2) -> bytes:
    """合成の軸組図の頁の線を、頁の数だけ描いた PDF（文字は document_words の差し替えで渡す）"""
    from reportlab.pdfgen import canvas

    width, height = SIZE
    path = tmp_path / "elevations.pdf"
    c = canvas.Canvas(str(path), pagesize=(width, height))
    segments = legend_lines() + chain(500) + chain(450) + hatch(110, 24, 500, 8.125) + hatch(210, 24, 460, 5) \
        + cross(210, 10, 500, 3)
    for _page in range(pages):
        for s in segments:
            c.setLineWidth(s.width or PEN)
            c.line(s.x0, height - s.y0, s.x1, height - s.y1)
        c.showPage()
    c.save()
    return path.read_bytes()


def _words():
    return legend_words() + elevation_words()


def _pieces(record: dict) -> dict[str, dict]:
    columns = record["piece_columns"]
    [elevation] = record["elevations"]
    [story] = elevation["stories"]
    return {row[columns.index("bay")]: dict(zip(columns, row)) for row in story["pieces"]}


def test_read_drawing_reads_hatch_on_section_pages_only(tmp_path, monkeypatch):
    monkeypatch.setattr(DW, "document_words", lambda content, page_count: {1: _words(), 2: _words()})
    roles = [{"ok": True, "page": 1, "role": "SECTION"}, {"ok": True, "page": 2, "role": "DETAIL"}]
    record = DW.read_drawing(_elevation_pdf(tmp_path), 2, None, {}, roles)
    assert record["elevation_reader"] == E.READER_VERSION
    walls = record["pages"]["1"]["elevation_walls"]
    assert walls["status"] == "ok" and walls["version"] == E.READER_VERSION and walls["seconds"] >= 0
    assert "families" not in str(walls.get("legend"))            # 凡例の見本の群（角度の値）は記録に残さない
    pieces = _pieces(walls)
    assert set(pieces) == {"X1-X2", "X2-X3"}                     # 増打ち（× の網掛け）は壁でない
    assert (pieces["X1-X2"]["bottom_mm"], pieces["X1-X2"]["top_mm"]) == (0, 650)
    assert (pieces["X2-X3"]["bottom_mm"], pieces["X2-X3"]["top_mm"]) == (3200, 3600)
    assert "elevation_walls" not in record["pages"].get("2", {})  # 詳細図は読まない
    assert E.page_read(walls) and not E.page_read(None)


def test_section_pages_come_from_titles_when_roles_are_not_saved(tmp_path, monkeypatch):
    seen = []

    def fake(pdf_path, page, words):
        seen.append(page)
        return {"version": E.READER_VERSION, "status": "no_legend", "reason": "試験", "measures": {},
                "elevations": [], "skipped": []}

    pages = {1: _words(), 2: _words(), 3: []}
    titles = {id(pages[1]): "Y1通り軸組図", id(pages[2]): "2階伏図"}
    # 図名だけを差し替える（図枠の図名の読み方はこの試験の対象でない）
    monkeypatch.setattr(DW, "page_record", lambda words: {"title": titles[id(words)]} if words else None)
    monkeypatch.setattr(DW, "document_words", lambda content, page_count: pages)
    monkeypatch.setattr(E, "read_page_elevation_walls", fake)
    record = DW.read_drawing(_elevation_pdf(tmp_path, 3), 3, None, {}, None)
    assert seen == [1]                                            # 伏図と文字の無い頁は読まない
    assert record["pages"]["1"]["elevation_walls"]["status"] == "no_legend"
    assert record["unreadable"] == [3]


def test_one_page_failure_and_time_budget_keep_the_reason(tmp_path, monkeypatch):
    original = E.read_page_elevation_walls

    def fail_on_first(pdf_path, page, words):
        if page == 1:
            raise RuntimeError("試験: 1 頁目で失敗")
        return original(pdf_path, page, words)

    monkeypatch.setattr(DW, "document_words", lambda content, page_count: {1: _words(), 2: _words()})
    monkeypatch.setattr(E, "read_page_elevation_walls", fail_on_first)
    roles = [{"page": 1, "role": "SECTION"}, {"page": 2, "role": "SECTION"}]
    record = DW.read_drawing(_elevation_pdf(tmp_path), 2, None, {}, roles)
    first, second = record["pages"]["1"]["elevation_walls"], record["pages"]["2"]["elevation_walls"]
    assert first["status"] == "error" and "RuntimeError" in first["reason"] and first["version"] == E.READER_VERSION
    assert second["status"] == "ok" and set(_pieces(second)) == {"X1-X2", "X2-X3"}

    monkeypatch.setattr(DW, "ELEVATION_BUDGET_SECONDS", -1)
    record = DW.read_drawing(_elevation_pdf(tmp_path), 2, None, {}, roles)
    for page in ("1", "2"):
        walls = record["pages"][page]["elevation_walls"]
        assert walls["status"] == "time_budget" and "時間の上限" in walls["reason"]


def test_records_read_before_this_reader_are_stale_but_wall_materials_are_not():
    """軸組図の読みの版は壁の帯の鍵（wall_basis）に混ぜない。混ぜると、反映の後に壁の答えから壁を作る処理が
    古い記録を使わなくなる（数量が変わる）。読み直しは別の鍵で頼む"""
    old = {"pages": {}, "unreadable": [], "wall_basis": DW.wall_basis({}, None)}
    assert DW.elevation_stale(old)
    assert not DW.wall_stale(old, {}, None)
    assert not DW.elevation_stale({**old, "elevation_reader": E.READER_VERSION})
    assert DW.elevation_stale({**old, "elevation_reader": E.READER_VERSION - 1})


def _drawings():
    return [{"id": "d1", "filename": "a.pdf", "page_count": 4,
             "page_roles": [{"page": 1, "role": "FLOOR_PLAN"}, {"page": 2, "role": "SECTION"},
                            {"page": 3, "role": "SECTION"}, {"page": 4, "role": "SECTION"}]}]


def _records():
    ok = {"version": E.READER_VERSION, "status": "ok", "elevations": [{"name": "Y1", "stories": []}]}
    return {"d1": {"pages": {"2": {"elevation_walls": ok},
                             "3": {"elevation_walls": {"version": E.READER_VERSION, "status": "no_legend", "reason": "試験"}},
                             "4": {"elevation_walls": {**ok, "version": E.READER_VERSION - 1}}},
                   "unreadable": [], "elevation_reader": E.READER_VERSION}}


def test_pickup_counts_read_elevation_pages_apart_from_skipped():
    counted = page_roles_count(_drawings(), _records())
    assert counted["read"] == {"FLOOR_PLAN": 1, "SECTION": 1}
    assert counted["skipped"] == {"SECTION": 2}                  # 読めなかった頁と古い版の読みは飛ばした頁のまま
    assert counted["elevation_unread"] == {"no_legend": 1}       # 古い版の読みは理由に数えない（読み直しを待つ）
    _result, [check] = pickup([], [], _drawings(), _records(), {})
    assert "軸組図の壁の網掛けを読んだ頁 1 頁" in check["detail"]
    assert "壁の網掛けを読めなかった頁 RC壁の凡例が無い 1 頁" in check["detail"]


def test_failed_page_roles_fall_back_to_titles_for_elevation_pages(tmp_path, monkeypatch):
    """頁の仕分けに失敗した頁（ok が False・役割は OTHER のまま保存される。基準の 157 部材の案件は AI の上限で 5 頁とも
    失敗）は、保存した役割を信じず図名で決める（2026-11-20 第 31 回・照合用のほかの案件で見つけた）"""
    seen = []

    def fake(pdf_path, page, words):
        seen.append(page)
        return {"version": E.READER_VERSION, "status": "no_legend", "reason": "試験", "measures": {},
                "elevations": [], "skipped": []}

    pages = {1: _words(), 2: _words()}
    titles = {id(pages[1]): "Y1通り軸組図", id(pages[2]): "2階伏図"}
    monkeypatch.setattr(DW, "page_record", lambda words: {"title": titles[id(words)]} if words else None)
    monkeypatch.setattr(DW, "document_words", lambda content, page_count: pages)
    monkeypatch.setattr(E, "read_page_elevation_walls", fake)
    roles = [{"ok": False, "page": 1, "role": "OTHER", "error": "AIの利用上限"},
             {"ok": False, "page": 2, "role": "OTHER", "error": "AIの利用上限"}]
    DW.read_drawing(_elevation_pdf(tmp_path, 2), 2, None, {}, roles)
    assert seen == [1]


def test_pickup_names_section_pages_without_text_and_ignores_failed_roles():
    """文字の層の無い軸組図の頁（排水処理棟の 3 頁）は、網掛けを読めなかった頁に「文字の層が無い」で数える
    （飛ばした頁に混ぜて理由を黙らない）。仕分けに失敗した頁の役割 OTHER は数えず、図名で決める"""
    drawings = [
        {"id": "a", "filename": "a.pdf", "page_count": 3,
         "page_roles": [{"ok": True, "page": 1, "role": "FLOOR_PLAN"}, {"ok": True, "page": 2, "role": "SECTION"},
                        {"ok": True, "page": 3, "role": "SECTION"}]},
        {"id": "b", "filename": "b.pdf", "page_count": 3,
         "page_roles": [{"ok": False, "page": n, "role": "OTHER", "error": "AIの利用上限"} for n in (1, 2, 3)]},
    ]
    records = {"a": {"pages": {"1": {"title": "伏図"}}, "unreadable": [2, 3]},
               "b": {"pages": {"1": {"title": "2階伏図"}, "2": {"title": "大梁リスト"}}, "unreadable": [3]}}
    counted = page_roles_count(drawings, records)
    assert counted["read"] == {"FLOOR_PLAN": 2, "SCHEDULE": 1}
    assert counted["skipped"] == {"SECTION": 2}
    assert counted["elevation_unread"] == {"no_text": 2}
    assert counted["unreadable"] == 1                            # 仕分けに失敗し文字も無い頁
    _result, [check] = pickup([], [], drawings, records, {})
    assert "壁の網掛けを読めなかった頁 文字の層が無い 2 頁" in check["detail"]
    assert "その他" not in check["detail"]
