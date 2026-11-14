"""取込で捨てた・飛ばした物の記録と疑い（黙って捨てない・計画の追記 9・2026-11-12）。

守りたいこと:
- 取込の 1 頁ごとに、床板にしなかった区画の数と面積・部材にならない符号・鉄骨として外した符号・外した柱を残す
- その頁の分を置き換え、階を入れ替える取込ではその階の分を消す。捨てた物が無ければ記録しない
- 部材にならない符号は人に聞く疑い。読取確認で対象外にした符号・今は部材にある符号は出さない
- 鉄骨・外した柱は知らせる疑い（答えが無くても片付いた扱い）。案件の設定の更新からは記録を書けない
"""
from uuid import uuid4

from src.db.models import Floor, Project
from src.services.watches import summarize, thresholds_from
from src.services.watches.import_discards import SETTING_DISCARDS, discard_findings, entry_from, record_page

READING = {"bay_open_regions": 2, "bay_open_area": 72.0, "bay_voids": 1, "bay_void_area": 50.4,
           "bay_void_texts": ["階段A"], "bay_voids_by_ai": 1, "bay_void_area_by_ai": 10.0,
           "bay_symbol_conflicts": 1, "bay_conflict_area": 100.8, "unplaced_symbols": ["G2", "B3", "G2"]}
WARNINGS = [{"code": "W_STEEL_MEMBERS_SKIPPED", "detail": {"count": 2, "symbols": ["SC1", "S1"]}},
            {"code": "W_COLUMNS_END_BELOW", "detail": {"removed": 3, "symbols": {"C5": 2, "C6": 1}}}]


def test_entry_keeps_counts_areas_and_names_small():
    entry = entry_from("f1", "d1", 3, READING, WARNINGS, "now")
    assert (entry["open_regions"], entry["open_area_m2"], entry["void_bays"], entry["void_area_m2"]) == (2, 72.0, 2, 60.4)
    assert (entry["conflict_bays"], entry["conflict_area_m2"]) == (1, 100.8)
    assert entry["unplaced_symbols"] == ["B3", "G2"] and entry["void_texts"] == ["階段A"]
    assert (entry["steel"], entry["steel_symbols"], entry["columns_removed"]) == (2, ["SC1", "S1"], 3)
    assert entry["columns_removed_symbols"] == ["C5", "C6"]
    assert entry_from("f1", None, 1, {"bays": 3}, [], "now") is None, "捨てた物が無ければ記録しない"


def _floors():
    return [{"id": "f1", "name": "2F", "elevation": 4.0}, {"id": "f2", "name": "3F", "elevation": 8.0}]


def test_findings_ask_about_unplaced_symbols_and_notify_steel_and_removed_columns():
    entries = [entry_from("f1", "d1", 3, READING, WARNINGS, "now"), entry_from("gone", "d1", 4, READING, [], "now")]
    members = [{"id": "m1", "floor_id": "f1", "name": "B3", "type": "BEM"}]          # B3 は今は部材にある
    # G2 は対象外にした（全角と半角の違いは無くす。大文字と小文字は区別する決まり＝大梁 B1 と小梁 b1 は別）
    dismissed = [{"id": "x", "floor_id": "f1", "symbol": "Ｇ２", "scope": "symbol"}]
    suspicions, checks, explained, notes = discard_findings(entries, _floors(), members, dismissed)
    assert {s.kind for s in suspicions} == {"discard_steel", "discard_columns"}, "片付いた符号の疑いは出さない"
    assert explained == {"f1": 60.4} and "閉じない区画 2 件" in notes["f1"] and "階段A" in notes["f1"]
    assert [c["target"] for c in checks] == ["2F（取込の記録 1 頁）"], "消した階の記録は使わない"
    summary = summarize(suspicions, checks, {}, thresholds_from({}))
    assert {r["state"] for r in summary["suspicions"]} == {"notified"} and summary["totals"]["unresolved"] == 0

    suspicions, _, _, _ = discard_findings(entries[:1], _floors(), [], [])
    symbols = next(s for s in suspicions if s.kind == "discard_symbols")
    assert symbols.handling == "ask" and symbols.low_m2 is None and "B3・G2" in symbols.evidence
    summary = summarize(suspicions, [], {}, thresholds_from({}))
    row = next(r for r in summary["suspicions"] if r["kind"] == "discard_symbols")
    assert row["state"] == "unanswered" and summary["totals"]["unresolved_unknown"] == 1


def test_bracketed_symbols_are_matched_without_their_brackets():
    """取込は括弧つきの符号を「【G2】」「≪B3≫」の文字のまま残す。部材と対象外の印は括弧の無い符号なので、括弧を外して比べる
    （2026-11-13・括弧つきの梁。外さないと、部材がある符号・対象外にした符号がまた疑いに出る）"""
    reading = {**READING, "unplaced_symbols": ["【G2】", "≪B3≫", "<b9>"]}
    entries = [entry_from("f1", "d1", 3, reading, [], "now")]
    members = [{"id": "m1", "floor_id": "f1", "name": "B3", "type": "BEM"}]
    dismissed = [{"id": "x", "floor_id": "f1", "symbol": "G2", "scope": "symbol"}]
    suspicions, _, _, _ = discard_findings(entries, _floors(), members, dismissed)
    (symbols,) = [s for s in suspicions if s.kind == "discard_symbols"]
    assert "<b9>" in symbols.evidence and "G2" not in symbols.evidence and "B3" not in symbols.evidence


async def _project(db, organization, user):
    project = Project(id=uuid4(), name="取込の記録", organization_id=organization.id, created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=4.0)
    other = Floor(id=uuid4(), project_id=project.id, name="3F", elevation=8.0)
    db.add_all([project, floor, other])
    await db.commit()
    return project, floor, other


async def test_record_replaces_the_page_and_a_replacing_import_clears_the_floor(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project, floor, other = await _project(db, test_organization, test_user)
    drawing = uuid4()
    await record_page(db, project.id, floor.id, drawing, 1, "replace", READING, WARNINGS)
    await record_page(db, project.id, floor.id, drawing, 2, "append", READING, [])
    await record_page(db, project.id, other.id, drawing, 3, "replace", READING, [])
    await db.refresh(project)
    assert sorted((e["floor_id"] == str(floor.id), e["page"]) for e in project.settings[SETTING_DISCARDS]) == [
        (False, 3), (True, 1), (True, 2)]
    # 同じ頁をもう一度足す取込は、その頁の分を置き換える（捨てた物が無くなれば消える）
    await record_page(db, project.id, floor.id, drawing, 2, "append", {"bays": 1}, [])
    await db.refresh(project)
    assert sorted(e["page"] for e in project.settings[SETTING_DISCARDS]) == [1, 3]
    # 階を入れ替える取込は、その階の前の頁の分を消す
    await record_page(db, project.id, floor.id, drawing, 5, "replace", {"bays": 1}, [])
    await db.refresh(project)
    assert [e["page"] for e in project.settings[SETTING_DISCARDS]] == [3]


async def test_project_settings_update_cannot_write_or_drop_the_record(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, floor, _ = await _project(async_db_session, test_organization, test_user)
    await record_page(async_db_session, project.id, floor.id, None, 1, "replace", READING, WARNINGS)
    await async_db_session.refresh(project)
    saved = project.settings[SETTING_DISCARDS]
    for sent in ({SETTING_DISCARDS: []}, {SETTING_DISCARDS: [{"floor_id": "x"}]}, {"safety_factor": 1.1}):
        response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={"settings": sent})
        assert response.status_code == 200, response.text
        await async_db_session.refresh(project)
        assert project.settings[SETTING_DISCARDS] == saved, sent


# ---------------------------------------------------------------------------- 飛ばした階と図面の文字の符号（2026-11-14）
# 岐阜: 屋上の伏図の W15・W18・W18A と注記「片持梁:cb50A」は部材にならず、取込の記録の無い古い取込なので誰も聞かなかった
from src.services.watches.import_discards import page_symbol_candidates, schedule_symbol  # noqa: E402


def test_entry_keeps_skipped_floors_even_without_other_discards():
    entry = entry_from("f1", "d1", 42, {}, [], "now", ["PHRF"])
    assert entry is not None and entry["skipped_floors"] == ["PHRF"]
    assert entry_from("f1", "d1", 42, {}, [], "now", []) is None


PLAN_RECORDS = {"d1": {"pages": {
    "41": {"title": "4階伏図", "plan_extras": 1, "symbols": {"CB1": 2, "B1": 5, "XA1": 1, "EB100": 1, "W18": 1}},
    "42": {"title": "R階伏図・PHR階伏図", "plan_extras": 1, "symbols": {"W15": 2, "W18": 2},
           "callouts": [{"symbol": "cb50A", "text": "片持梁:cb50A"}]},
    "43": {"title": "4階伏図", "symbols": {"G9": 3}},                         # 前の版の記録（印が無い）は使わない
    "50": {"title": "大梁リスト", "plan_extras": 1, "symbols": {"G9": 3}}}}}   # 伏図でない頁は使わない
PLAN_DRAWINGS = [{"id": "d1", "filename": "構造図.pdf"}]
SCHEDULE = {schedule_symbol(s): t for s, t in (("CB1", "BEM"), ("B1", "GIR"), ("EB100", "STL"), ("W18", "WAL"),
                                                 ("W15", "WAL"), ("CB50A", "BEM"), ("G9", "GIR"))}


def _plan_floors():
    return [{"id": "f3", "name": "3F", "elevation": 8.0}, {"id": "f4", "name": "4F", "elevation": 12.0},
            {"id": "rf", "name": "RF", "elevation": 16.0}]


def test_page_symbols_with_no_members_on_the_floor_are_asked_without_an_amount():
    floors = _plan_floors()
    members = [{"id": "g", "floor_id": "f4", "name": "B1", "type": "GIR"},
               {"id": "w", "floor_id": "f3", "name": "W18", "type": "WAL"}]     # 4F の伏図の W18 は下の階の壁で足りる
    symbols = page_symbol_candidates(PLAN_DRAWINGS, PLAN_RECORDS, floors, SCHEDULE)
    assert set(symbols["f4"]) == {"CB1", "B1", "W18"}      # 通り芯の名前・鉄骨・符号の表に無い物は入らない
    assert set(symbols["rf"]) == {"W15", "W18", "cb50A"}   # 表は大文字（CB50A）、図面は小文字（cb50A）でも引ける
    assert symbols["rf"]["cb50A"]["callout"] == "片持梁:cb50A"
    found, checks, _e, _n = discard_findings([], floors, members, [], symbols)
    by_floor = {s.location["floor_id"]: s for s in found}
    assert set(by_floor) == {"f4", "rf"}
    assert "CB1 ×2" in by_floor["f4"].evidence and "B1" not in by_floor["f4"].evidence.replace("CB1", "")
    assert "W18" not in by_floor["f4"].evidence
    rf = by_floor["rf"]
    assert rf.handling == "ask" and rf.low_m2 is None and rf.high_m2 is None
    assert "cb50A（注記「片持梁:cb50A」・本数は分からない）" in rf.evidence and "W15 ×2" in rf.evidence and "W18 ×2" in rf.evidence
    assert {c["target"] for c in checks} == {"4F（図面の文字の符号）", "RF（図面の文字の符号）"}
    # 読取確認で対象外にした符号は出さない
    dismissed = [{"floor_id": "rf", "symbol": s} for s in ("W15", "W18", "cb50A")]
    found, _c, _e, _n = discard_findings([], floors, members, dismissed, symbols)
    assert "rf" not in {s.location["floor_id"] for s in found}


def test_slab_symbols_on_the_lowest_floor_page_count_the_floor_above_only_there():
    """一番下の階（基礎）の頁の床板の符号は、1 つ上の階（1 階）の床板でも在ると数える（基礎伏図の断面図に 1 階の床板 S30 が
    書かれる・岐阜の 37 頁・2026-11-14）。耐圧スラブ FS65 のように 1 階にも無い符号は聞く。ほかの階では、同じ符号が上の階に
    有っても数えない（2 階の床板の抜けを 3 階の床板で隠さない）"""
    floors = [{"id": "fd", "name": "基礎", "elevation": -0.4}, {"id": "f1", "name": "1F", "elevation": 0.0},
              {"id": "f2", "name": "2F", "elevation": 4.0}, {"id": "f3", "name": "3F", "elevation": 8.0}]
    members = [{"id": "s1", "floor_id": "f1", "name": "S30", "type": "SLB"},
               {"id": "s3", "floor_id": "f3", "name": "S15", "type": "SLB"}]
    symbols = {"fd": {"S30": {"count": 1, "pages": ["37 頁"], "callout": None, "type": "SLB"},
                      "FS65": {"count": 1, "pages": ["37 頁"], "callout": None, "type": "SLB"}},
               "f2": {"S15": {"count": 3, "pages": ["39 頁"], "callout": None, "type": "SLB"}}}
    found, _c, _e, _n = discard_findings([], floors, members, [], symbols)
    by_floor = {s.location["floor_id"]: s for s in found}
    assert set(by_floor) == {"fd", "f2"}
    assert "FS65" in by_floor["fd"].evidence and "S30" not in by_floor["fd"].evidence
    assert "S15" in by_floor["f2"].evidence      # 2 階の頁の S15 は、3 階に S15 が有っても数えない


def test_the_fingerprint_does_not_change_when_there_are_no_page_symbols():
    """図面の文字の符号が無い時は、前と同じ指紋（答えた疑いを出し直さない）"""
    from src.services.watches.core import fingerprint_of

    found, *_ = discard_findings([entry_from("f1", "d1", 3, READING, [], "now")], _floors(), [], [])
    symbols = [s for s in found if s.kind == "discard_symbols"]
    assert symbols and symbols[0].fingerprint == fingerprint_of(["discard_symbols", "f1", ["B3", "G2"]])


async def test_the_import_records_the_second_floor_of_the_page_title_it_did_not_import(
        async_db_session, test_organization, test_user):
    """取込は 1 頁を 1 つの階に入れる。図名「R階伏図・PHR階伏図」の頁を RF に取り込んだら、PHRF を飛ばした階として残す
    （図面のそろいの見張りが聞く）。図名に階が 1 つの頁・取り込んだ階そのものは残さない"""
    db = async_db_session
    project = Project(id=uuid4(), name="飛ばした階", organization_id=test_organization.id, created_by=test_user.id)
    roof = Floor(id=uuid4(), project_id=project.id, name="RF", elevation=16.0)
    drawing = uuid4()
    project.settings = {"drawing_words": {str(drawing): {"pages": {
        "42": {"title": "R階伏図・PHR階伏図"}, "41": {"title": "4階伏図"}}}}}
    db.add_all([project, roof])
    await db.commit()
    entry = await record_page(db, project.id, roof.id, drawing, 42, "append", {}, [])
    assert entry is not None and entry["skipped_floors"] == ["PHRF"]
    assert await record_page(db, project.id, roof.id, drawing, 41, "append", {}, []) is None
    await db.refresh(project)
    assert [e["page"] for e in project.settings[SETTING_DISCARDS]] == [42]


async def test_the_skipped_floor_counts_the_page_floors_not_the_floor_the_user_chose(
        async_db_session, test_organization, test_user):
    """頁の手がかりの階が 2 つ以上の時だけ残す: 図名は 1 つでも頁の中の図の題で 2 つ目の階があれば残す。取り込んだ階が手がかりに
    無い時（利用者が別の名前の階へ入れた）は、図名の最初の階を取り込んだ階とみなし、2 つ目以降だけを残す"""
    db = async_db_session
    project = Project(id=uuid4(), name="頁の階", organization_id=test_organization.id, created_by=test_user.id)
    roof = Floor(id=uuid4(), project_id=project.id, name="RF", elevation=16.0)
    other = Floor(id=uuid4(), project_id=project.id, name="5F", elevation=20.0)
    drawing = uuid4()
    project.settings = {"drawing_words": {str(drawing): {"pages": {
        "42": {"title": "R階伏図", "sub_plans": [{"title": "PHR階伏図", "floors": ["PHRF"]}]},
        "43": {"title": "R階伏図・PHR階伏図"}}}}}
    db.add_all([project, roof, other])
    await db.commit()
    entry = await record_page(db, project.id, roof.id, drawing, 42, "append", {}, [])
    assert entry is not None and entry["skipped_floors"] == ["PHRF"]
    entry = await record_page(db, project.id, other.id, drawing, 43, "append", {}, [])
    assert entry is not None and entry["skipped_floors"] == ["PHRF"]
