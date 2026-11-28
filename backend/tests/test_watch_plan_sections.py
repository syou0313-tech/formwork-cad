"""見張り「伏図の頁の断面の図」（2026-11-23・決定 16・反省の台帳 42・描き方の知識 49）。合成の語と部材で確かめる。

小さな建物は、基礎伏図の頁の余白に断面 A-A〜C-C を描き、基礎梁の上の腰壁・立上りをそこにだけ描く。取込は断面の図を
読まないので、腰壁・立上りが 1 枚も無いまま見張りが黙った（初めての図面の照合用の案件）。守りたいこと:
- 図面の文字の記録に、断面の図の題（「A-A断面」「断面図 C-C」・縦書きで「A-」が落ちた「A断面」）を「A-A」の形で残す。
  「断面リスト」「柱断面リスト」（部材の寸法の表）・ただの「断面」は題にしない
- 伏図の頁（頁の役割が FLOOR_PLAN か、図名に「伏図」）に断面の図の題があり、その頁から作った部材の階と 1 つ上の階に
  壁が 0 枚なら聞く（基礎梁の上に立つ壁を上の階に入れる描き方・描き方の知識 6）。
  図名の文字が無い頁でも、頁の役割で伏図と分かれば聞く
- 同じ階か 1 つ上の階に壁が 1 枚でもあれば聞かない（2 つ上の階の壁では黙らない）。断面図の頁・部材の無い頁・前の版の記録は比べない（理由を確かめた項目に残す）
- 量は付けない（読んでいない）。推奨の答えも付けない
顧客の図面は使わない（実の図面での確かめは docs/verification の記録）。
"""
from src.services.watches.drawing_words import (
    SECTION_VIEWS_READER, page_record, read_drawing, section_views, section_views_stale,
)
from src.services.watches.plan_sections import KIND, plan_sections

H = 0.01


def word(text, x, y, w=0.04):
    return {"text": text, "bbox_2d": [x, y, x + w, y + H]}


def test_section_view_titles_are_read_in_one_shape_and_tables_are_not():
    lines = ["B-B断面4,000200土間", "A断面", "C-C断面X520,0001,600", "断面図D-D", "E-E'断面", "B-B断面",
             "断面リスト", "柱断面リスト", "S断面表", "梁断面", "断面寸法", "FG1-80(-200)"]
    assert section_views(lines) == ["B-B", "A-A", "C-C", "D-D", "E-E"]


def test_the_page_record_keeps_the_titles_only_when_found():
    record = page_record([word("B-B断", 0.26, 0.16), word("面", 0.30, 0.16, 0.01), word("FG1", 0.5, 0.5)])
    plain = page_record([word("柱断面リスト", 0.1, 0.1, 0.1), word("FG1", 0.5, 0.5)])
    assert record is not None and plain is not None
    assert record["section_views"] == ["B-B"]
    assert "section_views" not in plain


def test_the_drawing_record_carries_the_reader_mark(monkeypatch):
    from src.services.watches import drawing_words

    monkeypatch.setattr(drawing_words, "document_words", lambda content, count: {1: [word("A断面", 0.1, 0.1)]})
    record = read_drawing(b"%PDF", 1)
    assert record["section_views_reader"] == SECTION_VIEWS_READER
    assert record["pages"]["1"]["section_views"] == ["A-A"]
    # 印の無い記録（前の版）は読み直す対象。印のある記録は読み直さない
    assert section_views_stale({"pages": {}}) and not section_views_stale(record)


FLOORS = [dict(id="1F", name="1F", elevation=0.0), dict(id="2F", name="2F", elevation=4.0)]


def drawing(id_="d1", roles=(("FLOOR_PLAN", 1),)):
    return dict(id=id_, filename=f"{id_}.pdf", content_sha256=f"sha-{id_}",
                page_roles=[{"page": page, "role": role, "title": None} for role, page in roles])


def record(pages, reader=True):
    out = {"pages": pages}
    if reader:
        out["section_views_reader"] = SECTION_VIEWS_READER
    return out


def member(id_, type_, floor="1F", drawing_id="d1", page=1):
    return dict(id=id_, type=type_, floor_id=floor, source_drawing_id=drawing_id, source_page=page)


FOUNDATION = [member("fg1", "FGB"), member("fg2", "FGB"), member("f1", "FND"), member("c1", "COL")]


def test_a_plan_page_with_section_views_and_no_walls_is_asked_without_an_amount():
    found, checks = plan_sections([drawing()], {"d1": record({"1": {"section_views": ["A-A", "B-B", "C-C"]}})},
                                  FOUNDATION, FLOORS)
    assert [row.key for row in found] == [f"{KIND}:d1:1"]
    row = found[0]
    assert row.kind == KIND and row.handling == "ask" and row.recommended is None and row.convention == 49
    assert row.low_m2 is None and row.high_m2 is None
    assert "A-A・B-B・C-C" in row.title and "1F" in row.title
    assert "部材 4 個" in row.evidence
    # 断面の図に描かれていることを先に案内する（「描かれていない」と言い切らない・反省の台帳 52）
    assert "断面の図に「土間の上に立つ細い四角と高さの寸法」だけで描かれ" in row.evidence
    assert "この断面の図にも伏図にも描かれず" not in row.evidence
    assert {o.value: o.resolves for o in row.options} == {"add": False, "elsewhere": False, "none": True, "separate": True}
    assert [c["result"] for c in checks] == ["suspect"]


def test_a_wall_on_the_same_floor_or_the_one_above_silences_it_but_two_floors_up_does_not():
    floors = [dict(id="B", name="基礎", elevation=-1.5)] + FLOORS
    base = [dict(m, floor_id="B") for m in FOUNDATION]
    rec = {"d1": record({"1": {"section_views": ["A-A"]}})}
    found, checks = plan_sections([drawing()], rec, base + [member("w1", "WAL", floor="B", drawing_id="other", page=3)],
                                  floors)
    assert found == [] and checks[0]["result"] == "ok" and "壁 1 枚" in checks[0]["detail"]
    found, checks = plan_sections([drawing()], rec, base + [member("w2", "RWL", floor="1F", drawing_id="other")], floors)
    assert found == [] and "基礎・1F" in checks[0]["detail"]
    found, _ = plan_sections([drawing()], rec, base + [member("w3", "WAL", floor="2F", drawing_id="other")], floors)
    assert len(found) == 1 and "基礎・1F" in found[0].evidence


def test_a_titled_plan_page_counts_even_without_a_role_and_section_drawing_pages_do_not():
    rec = {"d1": record({"1": {"section_views": ["A-A"], "title": "基礎伏図"},
                         "2": {"section_views": ["A-A"], "title": "断面図"}})}
    members = FOUNDATION + [member("fg9", "FGB", page=2)]
    found, checks = plan_sections([drawing(roles=())], rec, members, FLOORS)
    assert [row.key for row in found] == [f"{KIND}:d1:1"]
    assert [c["result"] for c in checks] == ["suspect", "skipped"]


def test_pages_without_titles_members_or_a_fresh_record_are_not_compared():
    rec = {"d1": record({"1": {"cues": ["dirt"]}, "2": {"section_views": ["A-A"]}}),
           "d2": record({"1": {"section_views": ["A-A"]}}, reader=False)}
    found, checks = plan_sections([drawing(roles=(("FLOOR_PLAN", 1), ("FLOOR_PLAN", 2))), drawing("d2")], rec,
                                  FOUNDATION, FLOORS)
    assert found == []
    assert [(c["target"], c["result"]) for c in checks] == [("d1.pdf の 2 頁", "skipped"), ("前の版の記録", "skipped")]
    assert "部材が無い" in checks[0]["detail"]


def test_the_fingerprint_does_not_move_when_members_are_added_on_the_page():
    rec = {"d1": record({"1": {"section_views": ["A-A"]}})}
    first, _ = plan_sections([drawing()], rec, FOUNDATION, FLOORS)
    second, _ = plan_sections([drawing()], rec, FOUNDATION + [member("f2", "FND")], FLOORS)
    assert first[0].fingerprint == second[0].fingerprint


# ---- 取込の断面の読み（section_readings・W5 の (5) の残り・2026-11-28）を人に見せる ----

def reading(drawing_id="d1", page=1, status="ok", candidates=(), questions=(), **extra):
    return dict(drawing_id=drawing_id, floor_id="1F", page=page, at="2026-11-28T12:00:00+00:00", version=1, reader=1,
                knowledge="reading-knowledge-1", status=status,
                figures=[{"title": "A-A断面", "status": "read"}, {"title": "B-B断面", "status": "read"}],
                candidates=list(candidates), questions=list(questions), excluded=[], **extra)


CANDIDATE = {"grid": "X1", "shape_id": "s1", "kind": "low_wall", "state": "derived", "thickness_mm": 150.0,
             "height_mm": 1000.0, "figure_title": "A-A断面", "evidence": {"page": 1}}
QUESTION = {"grid": "X2", "shape_id": "s2", "reason": "kind_unknown", "kind": None, "suggested_thickness_mm": 120.0,
            "suggested_height_mm": 400.0, "figure_title": "B-B断面", "evidence": {"page": 1}}
UNREAD = {"grid": None, "shape_id": None, "reason": "figure_not_read", "detail": "図の範囲が分からない",
          "figure_title": "C-C断面", "evidence": {"page": 1}}


def _ask(readings):
    return plan_sections([drawing()], {"d1": record({"1": {"section_views": ["A-A", "B-B", "C-C"]}})},
                         FOUNDATION, FLOORS, readings)


def test_the_reading_candidates_and_questions_are_shown_and_recommend_add():
    found, checks = _ask([reading(candidates=[CANDIDATE], questions=[QUESTION, UNREAD])])
    row = found[0]
    assert row.recommended == "add"
    assert "読んでいません" not in row.evidence
    assert "2 つのうち 2 つを通りごとに読みました" in row.evidence
    assert "候補 1・確かめが要る形 2" in row.evidence and "数量には入れていません" in row.evidence
    assert row.details[0] == "候補（確定前）: A-A断面の通り X1 に腰壁 高さ 1000・厚さ 150mm"
    assert "B-B断面の通り X2・種類（腰壁・立上り・柱など）を決められない（推奨 高さ 400・厚さ 120mm）" in row.details[1]
    assert row.details[2] == "確かめが要る形: C-C断面・図を読まなかった・図の範囲が分からない"
    # 数量は付けない・答えの欄（壁を作る口）はそのまま・量は人が答えるまで入れない
    assert row.low_m2 is None and row.high_m2 is None and row.fix == {"walls": True, "floors": ["1F"]}
    assert "候補 1・確かめが要る形 2" in checks[-1]["detail"]


def test_the_reading_does_not_change_the_fingerprint_so_answers_stay():
    plain, _ = _ask(None)
    read, _ = _ask([reading(candidates=[CANDIDATE])])
    assert plain[0].fingerprint == read[0].fingerprint and plain[0].key == read[0].key


def test_only_questions_do_not_recommend_and_failures_say_why():
    only, _ = _ask([reading(questions=[QUESTION])])
    assert only[0].recommended is None and "候補 0・確かめが要る形 1" in only[0].evidence
    failed, _ = _ask([reading(status="error", reason="頁の大きさを読めない")])
    assert failed[0].recommended is None and failed[0].details == ()
    assert "読めませんでした（頁の大きさを読めない）" in failed[0].evidence


def test_a_reading_of_another_drawing_or_page_is_not_used():
    found, _ = _ask([reading(drawing_id="d2", candidates=[CANDIDATE]), reading(page=2, candidates=[CANDIDATE]),
                     reading(drawing_id=None, candidates=[CANDIDATE])])
    assert found[0].recommended is None and "読んでいません" in found[0].evidence and found[0].details == ()


def test_many_reading_lines_are_capped_with_the_rest_counted():
    many = [dict(CANDIDATE, grid=f"X{i}") for i in range(15)]
    found, _ = _ask([reading(candidates=many, candidates_omitted=5)])
    assert len(found[0].details) == 13 and found[0].details[-1].startswith("ほか 8 件")
    assert "候補 20" in found[0].evidence


def test_a_page_with_walls_keeps_quiet_but_records_the_reading_counts():
    walls = FOUNDATION + [member("w1", "WAL")]
    found, checks = plan_sections([drawing()], {"d1": record({"1": {"section_views": ["A-A"]}})}, walls, FLOORS,
                                  [reading(candidates=[CANDIDATE])])
    assert found == [] and checks[-1]["result"] == "ok" and "断面の読みの候補 1" in checks[-1]["detail"]
