"""頁の行き先の台帳（読取のハーネス 段 2 の A・作業指示書 W5 の (2)）。

どの頁にも行き先（部材を読んだ／軸組図の壁を読んだ／読む段の準備中／部材を読まない頁／人に役割を確かめる…）を付け、
行き先の決まっていない頁を数える。合格の線「行き先の無い頁 0」の物差し。数量の列は書き換えない。
"""
from src.services.reading.page_ledger import DESTINATIONS, page_ledger, summarize
from src.services.watches.pickup import page_roles_count, pickup


def _drawings():
    return [
        {"id": "d1", "filename": "a.pdf", "page_count": 6,
         "page_roles": [{"page": 1, "role": "FLOOR_PLAN"}, {"page": 2, "role": "FLOOR_PLAN"},
                        {"page": 3, "role": "SECTION"}, {"page": 4, "role": "COVER_OR_NOTES"},
                        {"page": 5, "role": "OTHER", "title": "1階平面詳細図"}, {"page": 6, "role": "OTHER", "title": "杭伏図"}]},
        {"id": "d2", "filename": "b.pdf", "page_count": 4, "page_roles": None},
        {"id": "d3", "filename": "c.pdf", "page_count": 1, "page_roles": None},
    ]


def _records():
    return {"d2": {"pages": {"1": {"title": "大梁リスト"}, "2": {"title": "Y1通り軸組図"}, "3": {"cues": ["stair"]}},
                   "unreadable": [4]}}


def _members():
    return [{"id": "m1", "source_drawing_id": "d1", "source_page": 1},
            {"id": "m2", "source_drawing_id": "d1", "source_page": 1}]


def test_every_page_gets_one_destination():
    """全部の頁が台帳に 1 行ずつ入り、行き先が空の行は無い（黙って捨てる頁を作らない）"""
    ledger = page_ledger(_drawings(), _records(), _members())
    assert len(ledger) == 11
    assert {(e["drawing_id"], e["page"]) for e in ledger} == {("d1", p) for p in range(1, 7)} | \
        {("d2", p) for p in range(1, 5)} | {("d3", 1)}
    for entry in ledger:
        assert entry["destination"] in DESTINATIONS
        assert entry["destination_label"] and entry["reason"]
        assert isinstance(entry["settled"], bool)


def test_destinations_by_role_and_members():
    by = {(e["drawing_id"], e["page"]): e for e in page_ledger(_drawings(), _records(), _members())}
    assert by[("d1", 1)]["destination"] == "members" and by[("d1", 1)]["member_count"] == 2
    # 取り込んだ図面の伏図の頁なのに部材が 1 つも無い頁は、行き先が決まっていない（拾いこぼしの疑い）
    assert by[("d1", 2)]["destination"] == "plan_without_members" and not by[("d1", 2)]["settled"]
    assert by[("d1", 3)]["destination"] == "pending_reader" and not by[("d1", 3)]["settled"]   # 断面図は読む段の準備中
    assert by[("d1", 4)]["destination"] == "pending_reader"                                     # 特記も読む（積算に効く記載）
    assert by[("d1", 5)]["destination"] == "architectural" and not by[("d1", 5)]["settled"]    # 意匠図の題
    assert by[("d1", 6)]["destination"] == "not_for_members" and by[("d1", 6)]["settled"]      # その他は理由つきで読まない
    assert by[("d2", 1)]["destination"] == "members" and by[("d2", 1)]["role_from"] == "title"
    assert by[("d2", 2)]["destination"] == "pending_reader"
    assert by[("d2", 3)]["destination"] == "ask_role"
    assert by[("d2", 4)]["destination"] == "no_text"
    assert by[("d3", 1)]["destination"] == "text_not_read"


def test_plan_page_of_a_drawing_without_members_is_not_flagged():
    """部材を 1 つも作っていない図面（まだ取り込んでいない）の伏図は、部材を読む頁のまま（取込の前に疑いを出さない）"""
    by = {(e["drawing_id"], e["page"]): e for e in page_ledger(_drawings(), _records(), [])}
    assert by[("d1", 2)]["destination"] == "members" and by[("d1", 2)]["member_count"] == 0


def test_summary_keeps_the_old_counts_and_adds_destinations():
    """見張りの頁の数え（page_roles_count）は台帳から作る。前からの数え（read・skipped…）は同じ値のまま"""
    ledger = page_ledger(_drawings(), _records(), _members())
    counted = summarize(ledger)
    assert counted["pages"] == 11
    assert counted["read"] == {"FLOOR_PLAN": 2, "SCHEDULE": 1}
    assert counted["skipped"] == {"SECTION": 2, "COVER_OR_NOTES": 1, "OTHER": 2}
    assert counted["untitled"] == 1 and counted["unreadable"] == 1 and counted["unread_drawing_pages"] == 1
    assert counted["destinations"]["pending_reader"] == 3
    assert counted["unsettled"] == 8      # 伏図で部材 0・準備中 3・意匠図・役割不明・文字なし・文字未読
    assert page_roles_count(_drawings(), _records()) == summarize(page_ledger(_drawings(), _records(), None))


def test_pickup_check_says_how_many_pages_have_no_destination():
    _result, [check] = pickup(_members(), [], _drawings(), _records(), {})
    assert "行き先の決まっていない頁 8 頁" in check["detail"]
    assert "伏図なのに部材が 1 つも無い 1 頁" in check["detail"]


def test_architectural_title_is_normalized_like_the_drawing_set_watch():
    """図名の全角の空白・字間の空白は、見張り「図面のそろい」と同じく NFKC にして空白を除いてから意匠図か見る"""
    drawings = [{"id": "d", "filename": "x.pdf", "page_count": 2,
                 "page_roles": [{"page": 1, "role": "OTHER", "title": "立　面　図"}, {"page": 2, "role": "OTHER", "title": "立 面 図"}]}]
    assert [e["destination"] for e in page_ledger(drawings, {}, [])] == ["architectural", "architectural"]


def test_drawing_with_pageless_members_does_not_flag_plan_pages():
    """頁の分からない部材（source_page が空・手で足した部材や頁の無い写しの戻し）がある図面は、どの頁から作ったか
    分からないので、伏図の頁の部材 0 を疑いにしない"""
    members = _members() + [{"id": "m3", "source_drawing_id": "d1", "source_page": None}]
    by = {(e["drawing_id"], e["page"]): e for e in page_ledger(_drawings(), _records(), members)}
    assert by[("d1", 2)]["destination"] == "members"


# ---- 頁の中の図（W5 の (3)・reading/figures.py の記録） ----

def _figure_record(rows_by_page, reader=1):
    return {"pages": {"1": {"cues": ["stair"]}, "2": {"cues": ["stair"]}}, "unreadable": [],
            "figures_reader": reader,
            "figures": {str(page): {"version": 1, "status": "ok", "rows": rows} for page, rows in rows_by_page.items()}}


def test_untitled_page_takes_its_role_from_the_figure_titles():
    """図名で役割が決まらない頁は、頁の中の図の題がそろって 1 つの役割を示せば、その役割（読む段の準備中）にする"""
    drawings = [{"id": "d", "filename": "s.pdf", "page_count": 2, "page_roles": None}]
    record = _figure_record({
        1: [["elevation", "YA1通り軸組図", [0.1, 0.1, 0.5, 0.4]], ["elevation", "YA2通り軸組図", [0.1, 0.5, 0.5, 0.8]],
            ["untitled", None, [0.8, 0.8, 0.9, 0.9]], ["notes", None, [0.8, 0.1, 0.9, 0.2]]],
        2: [["plan", "基礎伏図", [0.1, 0.1, 0.7, 0.7]], ["section", "A-A断面図", [0.75, 0.1, 0.9, 0.3]]],
    })
    ledger = page_ledger(drawings, {"d": record}, [])
    first, second = ledger
    assert (first["role"], first["role_from"], first["destination"]) == ("SECTION", "figures", "pending_reader")
    # 注記の箱はどの頁にもあるので、ほかの種類の題があれば役割の判定に使わない
    assert first["figures"] == {"status": "ok", "count": 4, "kinds": {"elevation": 2, "untitled": 1, "notes": 1},
                                "unplaced": 0, "omitted": 0}
    # 伏図の題がある頁は、取込が読む頁を決めるので図の題からは役割を付けない（人に確かめる）
    assert (second["role"], second["destination"]) == (None, "ask_role")
    assert second["figures"]["kinds"] == {"plan": 1, "section": 1}
    figures = summarize(ledger)["figures"]
    assert figures == {"pages": 2, "kinds": {"elevation": 2, "untitled": 1, "notes": 1, "plan": 1, "section": 1},
                       "count": 6, "unplaced": 0, "omitted": 0, "failed_pages": {}}


def test_record_without_the_figure_reader_mark_has_no_figures():
    """図の検出を読んでいない記録（前の版）は図の数えを持たない（None）。役割も図からは決めない"""
    drawings = [{"id": "d", "filename": "s.pdf", "page_count": 1, "page_roles": None}]
    record = _figure_record({1: [["elevation", "YA1通り軸組図", [0.1, 0.1, 0.5, 0.4]]]}, reader=None)
    entry, = page_ledger(drawings, {"d": record}, [])
    assert entry["figures"] is None and entry["destination"] == "ask_role"
    assert summarize([entry])["figures"]["pages"] == 0


def test_other_figure_title_does_not_close_the_page_and_failures_are_counted():
    """図の題が「杭伏図」だけの頁は「部材を読まない頁」に閉じない（題の無い図に伏図があり得る・人に確かめる）。
    図の検出に失敗した頁は、まとめで失敗として数える（図を検出した頁に入れない）"""
    drawings = [{"id": "d", "filename": "s.pdf", "page_count": 2, "page_roles": None}]
    record = _figure_record({1: [["other", "杭伏図", [0.1, 0.1, 0.5, 0.4]], ["untitled", None, [0.5, 0.5, 0.9, 0.9]]]})
    record["figures"]["2"] = {"version": 1, "status": "error", "reason": "r", "rows": []}
    ledger = page_ledger(drawings, {"d": record}, [])
    assert [(e["role"], e["destination"]) for e in ledger] == [(None, "ask_role"), (None, "ask_role")]
    figures = summarize(ledger)["figures"]
    assert figures["pages"] == 1 and figures["failed_pages"] == {"error": 1}
