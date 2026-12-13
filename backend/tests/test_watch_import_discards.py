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


def test_symbols_on_a_page_with_two_plans_count_members_on_the_other_plan_floor():
    """「R階伏図・PHR階伏図」の頁の符号は、どちらの図の物か位置が無いと決まらない（2026-11-14 レビュー）。頁のほかの伏図の階
    （塔屋）に部材があれば在ると数え、無い符号の文には「この頁には PHRF の伏図もある」と添える"""
    floors = _plan_floors() + [{"id": "ph", "name": "PHRF", "elevation": 20.0}]
    members = [{"id": "w", "floor_id": "ph", "name": "W15", "type": "WAL"}]
    symbols = page_symbol_candidates(PLAN_DRAWINGS, PLAN_RECORDS, floors, SCHEDULE)
    assert symbols["rf"]["W15"]["page_floors"] == ["PHRF"] and symbols["rf"]["W15"]["also_floor_ids"] == ["ph"]
    found, _c, _e, _n = discard_findings([], floors, members, [], symbols)
    rf = next(s for s in found if s.location["floor_id"] == "rf")
    assert "W15" not in rf.evidence and "W18 ×2" in rf.evidence
    assert "この頁には PHRF の伏図もあり" in rf.evidence
    assert "f4" not in {s.location["floor_id"] for s in found if "PHRF の伏図" in s.evidence}   # 4 階の頁には添えない


def test_a_symbol_in_another_case_counts_the_member_of_the_schedule_spelling_unless_the_page_has_both():
    """符号の表は大文字と小文字を区別しない（片持梁の cb50A と表の CB50A は同じ行・2026-11-14 レビュー）。頁にもう一方の
    書き方が無ければ、表の書き方で作った部材 CB50A で在ると数える。頁に両方の書き方がある時（大梁 B1 と小梁 b1）は、
    書き方ごとに数える（B1 の部材で b1 を在るとしない）"""
    floors = _plan_floors()
    members = [{"id": "c", "floor_id": "rf", "name": "CB50A", "type": "BEM"},
               {"id": "g", "floor_id": "f4", "name": "B1", "type": "GIR"}]
    symbols = {"rf": {"cb50A": {"count": 0, "pages": ["42 頁"], "callout": "片持梁:cb50A", "type": "BEM"}},
               "f4": {"B1": {"count": 5, "pages": ["41 頁"], "callout": None, "type": "GIR"},
                      "b1": {"count": 2, "pages": ["41 頁"], "callout": None, "type": "GIR"}}}
    found, _c, _e, _n = discard_findings([], floors, members, [], symbols)
    by_floor = {s.location["floor_id"]: s for s in found}
    assert set(by_floor) == {"f4"}
    assert "b1 ×2" in by_floor["f4"].evidence and "B1 ×5" not in by_floor["f4"].evidence


def test_the_old_slab_spelling_sla_in_the_schedule_is_a_formwork_type():
    """符号の表の床板の旧表記 SLA（「スラブ（旧表記）」）も型枠の部材の種類として数える（2026-11-14 レビュー）"""
    records = {"d1": {"pages": {"41": {"title": "4階伏図", "plan_extras": 1, "symbols": {"S1": 3}}}}}
    symbols = page_symbol_candidates(PLAN_DRAWINGS, records, _plan_floors(), {schedule_symbol("S1"): "SLA"})
    assert symbols["f4"]["S1"]["type"] == "SLA" and symbols["f4"]["S1"]["count"] == 3


async def test_a_page_shared_by_several_floors_records_no_floor_that_was_not_imported():
    """「2~4階伏図」「2・3階伏図」は同じ頁をそれぞれの階へ取り込む書き方なので、3F へ取り込んでも 2F・4F を「取り込まなかった
    階」にしない（2026-11-14 レビュー）。2 つの伏図が 1 枚の「R階伏図・PHR階伏図」は今までどおり PHRF を残す"""
    from types import SimpleNamespace

    from src.services.watches.import_discards import skipped_floors_of_page

    class FakeDb:   # 階の名前だけを返す（図面の頁の種類の判定は無い）
        async def get(self, model, key):
            names = {"f3": "3F", "rf": "RF"}
            return SimpleNamespace(name=names[key]) if model.__name__ == "Floor" and key in names else None

    settings = {"drawing_words": {"d1": {"pages": {"40": {"title": "2~4階伏図"}, "41": {"title": "2・3階伏図"},
                                                    "44": {"title": "2－4階伏図"}, "42": {"title": "R階伏図・PHR階伏図"}}}}}
    for page in (40, 41, 44):
        assert await skipped_floors_of_page(FakeDb(), settings, "f3", "d1", page) == [], page
    assert await skipped_floors_of_page(FakeDb(), settings, "rf", "d1", 42) == ["PHRF"]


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


def test_footing_symbols_with_no_members_are_asked():
    """独立基礎（FND）も型枠の部材の種類（2026-11-14・壁打ちの決め）。伏図と符号の表に独立基礎の符号があって部材が 0 本なら
    聞く。数えないと、最下階の柱の下の基礎柱（独立基礎の上面まで）が黙って「基礎梁の下端まで」になる"""
    floors = [{"id": "fb", "name": "基礎", "elevation": -0.4}, {"id": "f1", "name": "1F", "elevation": 0.0}]
    records = {"d1": {"pages": {"37": {"title": "基礎伏図", "plan_extras": 1, "symbols": {"F1": 4, "FG1": 6}}}}}
    schedule = {schedule_symbol("F1"): "FND", schedule_symbol("FG1"): "FGB"}
    symbols = page_symbol_candidates(PLAN_DRAWINGS, records, floors, schedule)
    assert symbols["fb"]["F1"]["type"] == "FND" and symbols["fb"]["F1"]["count"] == 4
    members = [{"id": "g", "floor_id": "fb", "name": "FG1", "type": "FGB"}]
    found, _c, _e, _n = discard_findings([], floors, members, [], symbols)
    assert len(found) == 1 and "F1 ×4" in found[0].evidence and "FG1" not in found[0].evidence


def test_small_areas_in_the_record_note_are_not_rounded_to_zero():
    """取込の記録の文の面積は、量の書き方の部品で書く（0.3㎡ を「約 0㎡」にしない・2026-11-15）"""
    entry = {"floor_id": "f1", "drawing_id": "d1", "page": 1, "open_regions": 1, "open_area_m2": 0.3,
             "void_bays": 1, "void_area_m2": 4.25, "conflict_bays": 1, "conflict_area_m2": 12.5}
    _suspicions, _checks, _explained, notes = discard_findings([entry], _floors(), [], [])
    assert "梁で閉じない区画 1 件 約 0.3㎡" in notes["f1"]
    assert "床にしなかった区画 1 件 約 4.2㎡" in notes["f1"] or "床にしなかった区画 1 件 約 4.3㎡" in notes["f1"]
    assert "区画から作らなかった所 1 件 約 13㎡" in notes["f1"] and "約 0㎡" not in notes["f1"]
    # 0.05㎡ 未満でも、1 件あるのに「約 0㎡」と書かない（2026-11-15 レビュー）
    tiny = {**entry, "open_area_m2": 0.04, "void_bays": 0, "conflict_bays": 0}
    _suspicions, _checks, _explained, notes = discard_findings([tiny], _floors(), [], [])
    assert "梁で閉じない区画 1 件 0.05㎡ 未満" in notes["f1"] and "約 0㎡" not in notes["f1"]


def test_odd_symbol_words_are_kept_in_the_record_and_asked_with_their_reason():
    """符号の形に合わず読まなかった語（「2G1」「G1・G2」）は、取込の記録に件数・理由・語を残し、部材にならない符号の
    疑いで聞く（優先表 C0 (1)・黙って捨てない）。件数は語の一覧を切り詰める前の数"""
    reading = {"odd_symbols": {"count": 30, "by_reason": {"LIST": 28, "LEADING_NUMBER": 2},
                               "texts": [f"G{i}・G{i + 1}" for i in range(28)] + ["2G1"]}}
    entry = entry_from("f1", "d1", 39, reading, [], "now")
    assert entry["odd_symbols"] == 30 and entry["odd_symbol_reasons"] == {"LIST": 28, "LEADING_NUMBER": 2}
    assert len(entry["odd_symbol_texts"]) == 20, "語の一覧は 20 まで。件数は切る前の 30"
    suspicions, _, _, _ = discard_findings([entry], _floors(), [], [])
    [asked] = [s for s in suspicions if s.kind == "discard_symbols"]
    assert asked.handling == "ask"
    assert "読まなかった語 30 件" in asked.evidence and "並べた書き方（G1・G2） 28 件" in asked.evidence
    assert "頭に数字の付いた書き方（2G1） 2 件" in asked.evidence
    old = discard_findings([entry_from("f1", "d1", 3, READING, [], "now")], _floors(), [], [])[0]
    assert all("読まなかった語" not in s.evidence for s in old), "古い記録（odd_symbols の無い記録）は前のまま"


# ---------------------------------------------------------------------------- 本数の突き合わせ（2026-11-20 優先表 C0 (2)）
# 1 本でも部材があれば済みとしていた（G1 が図面に 6 本・部材 4 本でも黙る）。新しい取込は符号ごとの行き先の本数を残し、
# 見張りが頁の符号の語の本数と「部材＋理由つきの記録（AI が部材でないと答えた凡例・表の語など）」を突き合わせる
from src.services.watches.import_discards import MAX_FATE_SYMBOLS, symbol_shortfalls  # noqa: E402

COUNT_RECORDS = {"d1": {"pages": {"41": {"title": "4階伏図", "plan_extras": 1, "symbols": {"B1": 5, "CB1": 2}}}}}


def _fated(not_member=None, unplaced=None, grid_named=None, page=41):
    reading = {"symbol_fates": {"not_member": not_member or {}, "unplaced": unplaced or {}, "grid_named": grid_named or {}}}
    return entry_from("f4", "d1", page, reading, [], "now")


def _beams(count, name="B1"):
    return [{"id": f"{name}-{i}", "floor_id": "f4", "name": name, "type": "GIR"} for i in range(count)]


def test_a_page_read_with_symbol_fates_is_recorded_even_when_nothing_was_dropped():
    entry = _fated()
    assert entry is not None and entry["symbol_fates"] == {"not_member": {}, "unplaced": {}, "grid_named": {}}
    many = {f"G{i}": 1 for i in range(MAX_FATE_SYMBOLS + 3)}
    capped = _fated(not_member=many)
    assert len(capped["symbol_fates"]["not_member"]) == MAX_FATE_SYMBOLS and capped["fate_symbols_omitted"] == 3


def test_removing_one_member_of_a_symbol_is_noticed_by_its_count():
    """わざと抜く試験: 図面に B1 が 5 本・CB1 が 2 本。全部が部材か理由つきの記録なら黙り、1 本抜くと気づく"""
    floors = _plan_floors()
    symbols = page_symbol_candidates(PLAN_DRAWINGS, COUNT_RECORDS, floors, SCHEDULE)
    entries = [_fated(not_member={"B1": 1})]          # B1 の 1 語は凡例（AI が部材でないと答えた）
    complete = _beams(4) + _beams(2, "CB1")
    found, checks, _e, _n = discard_findings(entries, floors, complete, [], symbols)
    assert found == [], "部材 4 本＋凡例の 1 語で、図面の 5 本に行き先がある"
    assert "部材でない理由の付いた符号の語 1 本" in checks[0]["detail"]

    found, _c, _e, _n = discard_findings(entries, floors, _beams(3) + _beams(2, "CB1"), [], symbols)
    (suspicion,) = found
    assert suspicion.kind == "discard_symbols" and suspicion.handling == "ask" and suspicion.low_m2 is None
    assert "B1（図面 5 本・部材 3 本・部材でない答え 1 本・行き先の無い 1 本）" in suspicion.evidence
    assert "CB1" not in suspicion.evidence

    # 取込で置けなかった語は、行き先の無い本数のうちに数えて示す（質問の材料）
    unplaced = [_fated(not_member={"B1": 1}, unplaced={"【B1】": 1})]
    found, _c, _e, _n = discard_findings(unplaced, floors, _beams(3) + _beams(2, "CB1"), [], symbols)
    assert "行き先の無い 1 本、うち取込で置けなかった 1 本" in found[0].evidence


def test_counts_are_not_compared_on_floors_imported_before_the_fates_were_kept():
    """古い取込（行き先の本数の無い記録・記録の無い頁）の階は、凡例・表の語を見分けられないので本数で比べない（前のまま）"""
    floors = _plan_floors()
    symbols = page_symbol_candidates(PLAN_DRAWINGS, COUNT_RECORDS, floors, SCHEDULE)
    members = _beams(1) + _beams(1, "CB1")
    assert discard_findings([], floors, members, [], symbols)[0] == []
    old = [entry_from("f4", "d1", 41, {"unplaced_symbols": ["B9"]}, [], "now")]
    assert "図面 5 本" not in "".join(s.evidence for s in discard_findings(old, floors, members, [], symbols)[0])
    other_page = [_fated(page=40)]      # その符号の頁（41 頁）が行き先の本数を持たない
    assert symbol_shortfalls(other_page, floors, members, {}, symbols, None, None) == {}
    omitted = [{**_fated(), "fate_symbols_omitted": 2}]
    assert symbol_shortfalls(omitted, floors, members, {}, symbols, None, None) == {}


def test_count_shortfalls_respect_dismissed_symbols_and_keep_the_fingerprint_without_them():
    floors = _plan_floors()
    symbols = page_symbol_candidates(PLAN_DRAWINGS, COUNT_RECORDS, floors, SCHEDULE)
    entries = [_fated()]
    members = _beams(2) + _beams(2, "CB1")
    found, _c, _e, _n = discard_findings(entries, floors, members, [{"floor_id": "f4", "symbol": "B1"}], symbols)
    assert found == [], "読取確認で対象外にした符号は本数でも聞かない"
    found, _c, _e, _n = discard_findings(entries, floors, members, [], symbols)
    short = found[0]
    without = discard_findings(entries, floors, _beams(5) + _beams(2, "CB1"), [], symbols)[0]
    assert without == [] and "行き先の無い 3 本" in short.evidence
    # 部材が 0 本の符号は今までどおり「0 本」で聞く（本数の文には入れない）
    found, _c, _e, _n = discard_findings(entries, floors, _beams(5), [], symbols)
    assert "CB1 ×2" in found[0].evidence and "CB1（図面" not in found[0].evidence


def test_sleeve_plans_are_not_counted_as_floor_plans_and_slabs_are_not_compared_by_count():
    """「2階梁スリーブ伏図」は頁の仕分けで伏図でない（岐阜の 67 頁が 2 階の梁の符号を倍に数えていた）。床板は網掛けの区画ごとに
    符号が書かれ、製品は区画をまとめた 1 枚にもなるので、本数では比べない（2026-11-20 C0 (2) の測り）"""
    floors = _plan_floors()
    records = {"d1": {"pages": {
        "41": {"title": "4階伏図", "plan_extras": 1, "symbols": {"B1": 2, "S1": 5}},
        "67": {"title": "4階梁スリーブ伏図", "plan_extras": 1, "symbols": {"B1": 2, "G9": 4}}}}}
    schedule = {**SCHEDULE, schedule_symbol("S1"): "SLB"}
    symbols = page_symbol_candidates(PLAN_DRAWINGS, records, floors, schedule)
    assert symbols["f4"]["B1"]["count"] == 2 and "G9" not in symbols["f4"]
    assert symbols["f4"]["B1"]["page_keys"] == [["d1", 41]]
    members = _beams(2) + [{"id": "s", "floor_id": "f4", "name": "S1", "type": "SLB"}]
    assert discard_findings([_fated()], floors, members, [], symbols)[0] == []


def test_counts_are_not_compared_for_verticals_moved_below_shared_pages_and_keep_the_answer_fingerprint():
    """レビュー（2026-11-20）: 「下の階」の設定の案件は、その階の柱・壁が 1 つ上の頁から来るので本数で比べない。頁にほかの階の伏図も
    ある符号は、どの階の部材か決まらないので比べない。部材を 1 本足し引きしても、答えた疑いの指紋は変わらない。
    杭を含む図名の伏図（「基礎・杭伏図」）は、前のまま伏図として数える"""
    floors = _plan_floors() + [{"id": "fd", "name": "基礎", "elevation": -1.0}, {"id": "ph", "name": "PHRF", "elevation": 20.0}]
    records = {"d1": {"pages": {
        "41": {"title": "4階伏図", "plan_extras": 1, "symbols": {"B1": 5, "W18": 4}},
        "42": {"title": "R階伏図・PHR階伏図", "plan_extras": 1, "symbols": {"W15": 3}},
        "37": {"title": "基礎・杭伏図", "plan_extras": 1, "symbols": {"G9": 2}}}}}
    symbols = page_symbol_candidates(PLAN_DRAWINGS, records, floors, SCHEDULE)
    assert symbols["fd"]["G9"]["count"] == 2
    walls = [{"id": f"w{i}", "floor_id": "f4", "name": "W18", "type": "WAL"} for i in range(2)]
    roof = [{"id": "r", "floor_id": "rf", "name": "W15", "type": "WAL"}]
    entries = [_fated(), entry_from("rf", "d1", 42, {"symbol_fates": {}}, [], "now")]
    short = symbol_shortfalls(entries, floors, _beams(4) + walls + roof, {}, symbols, None, None)
    assert set(short["f4"]) == {"B1", "W18"} and "rf" not in short, "頁にほかの階の伏図がある W15 は比べない"
    moved = symbol_shortfalls(entries, floors, _beams(4) + walls, {}, symbols, None, None, verticals_below=True)
    assert set(moved["f4"]) == {"B1"}
    first = discard_findings(entries, floors, _beams(4) + walls + roof, [], symbols)[0]
    second = discard_findings(entries, floors, _beams(3) + walls + roof, [], symbols)[0]
    f4 = next(s for s in first if s.location["floor_id"] == "f4")
    f4b = next(s for s in second if s.location["floor_id"] == "f4")
    assert f4.fingerprint == f4b.fingerprint and "B1（図面 5 本・部材 3 本・行き先の無い 2 本）" in f4b.evidence


# ---------------------------------------------------------------------------- 黙って捨てている所の記録（2026-11-21 C0 (3)）
# 位置の枠の無い符号の語・頁の通り芯に無い柱の答え・上限を超えた壁の答え・依頼外の答え・切り詰めた名前の数・記録の上限を
# 超えた古い頁を、切る前の件数で残し、見張りが聞く（量の分からない物は「量は不明」の質問）
from src.services.watches.import_discards import (  # noqa: E402
    MAX_ENTRIES, MAX_NAMES, SETTING_DISCARDS_OMITTED, omitted_entries,
)

DROPPED = {"no_box_words": {"count": 3, "texts": ["G7", "B9"]},
           "column_answers_off_grid": 2, "column_answers_off_grid_at": ["X9-Y1", "X10-Y1"],
           "walls_answered": 230, "walls_answer_cut": 30, "answers_outside_request": 4}


def test_answers_and_words_dropped_by_the_reading_are_recorded_with_counts_before_cutting():
    entry = entry_from("f1", "d1", 3, DROPPED, [], "now")
    assert entry is not None, "捨てた物がこれだけでも記録する"
    assert (entry["no_box_words"], entry["no_box_texts"]) == (3, ["G7", "B9"])
    assert (entry["column_answers_off_grid"], entry["column_answers_off_grid_at"]) == (2, ["X9-Y1", "X10-Y1"])
    assert (entry["walls_answer_cut"], entry["walls_answered"], entry["answers_outside_request"]) == (30, 230, 4)
    # 0 の物は書かない（前の記録と同じ形）
    old = entry_from("f1", "d1", 3, READING, WARNINGS, "now")
    assert not {"no_box_words", "column_answers_off_grid", "walls_answer_cut", "answers_outside_request",
                "unplaced_symbol_count"} & set(old)
    # 名前の一覧は MAX_NAMES まで。切る前の符号の数を残す（読取の記録が数を持たない時は一覧の数）
    many = [f"G{i}" for i in range(MAX_NAMES + 7)]
    capped = entry_from("f1", "d1", 3, {"unplaced_symbols": many[:50], "unplaced_symbol_count": 61}, [], "now")
    assert len(capped["unplaced_symbols"]) == MAX_NAMES and capped["unplaced_symbol_count"] == 61
    assert entry_from("f1", "d1", 3, {"unplaced_symbols": many}, [], "now")["unplaced_symbol_count"] == MAX_NAMES + 7


def test_the_watch_asks_about_dropped_answers_and_words_and_says_what_was_cut():
    entries = [entry_from("f1", "d1", 3, DROPPED, [], "now")]
    found, checks, _e, _n = discard_findings(entries, _floors(), [], [])
    answers = next(s for s in found if s.kind == "discard_answers")
    assert answers.handling == "ask" and answers.low_m2 is None and answers.high_m2 is None
    assert "柱 2 本" in answers.evidence and "X9-Y1" in answers.evidence
    assert "壁 230 枚のうち、上限を超えた 30 枚" in answers.evidence
    words = next(s for s in found if s.kind == "discard_symbols")
    assert "位置の枠が無く、符号の候補にできなかった語 3 件（B9・G7）" in words.evidence
    assert "使わなかった AI の答え 4 件" in checks[0]["detail"] and checks[0]["result"] == "suspect"
    # 答えると片付く（「あとで」は片付かない）
    summary = summarize(found, checks, {}, thresholds_from({}))
    assert next(r for r in summary["suspicions"] if r["kind"] == "discard_answers")["state"] == "unanswered"
    # 依頼外の答えだけなら質問にしない（聞いた符号の行き先は別に数える）
    only_stray = [entry_from("f1", "d1", 3, {"answers_outside_request": 2}, [], "now")]
    found, checks, _e, _n = discard_findings(only_stray, _floors(), [], [])
    assert found == [] and "使わなかった AI の答え 2 件" in checks[0]["detail"] and checks[0]["result"] == "ok"


def test_names_cut_by_the_record_limit_are_counted_in_the_question():
    many = [f"G{i}" for i in range(MAX_NAMES + 5)]
    entries = [entry_from("f1", "d1", 3, {"unplaced_symbols": many}, [], "now")]
    found, _c, _e, _n = discard_findings(entries, _floors(), [], [])
    symbols = next(s for s in found if s.kind == "discard_symbols")
    assert f"符号 {MAX_NAMES} 件が部材になりませんでした" in symbols.evidence
    assert "記録の上限で名前を省いた物が最大 5 件" in symbols.evidence
    # 名前の付いた 20 件が全部部材になっても、名前を省いた分は聞き続ける（レビュー）
    members = [{"id": n, "floor_id": "f1", "name": n, "type": "GIR"} for n in entries[0]["unplaced_symbols"]]
    found, _c, _e, _n = discard_findings(entries, _floors(), members, [])
    (symbols,) = [s for s in found if s.kind == "discard_symbols"]
    assert "部材になりませんでした" not in symbols.evidence and "最大 5 件" in symbols.evidence


def test_old_pages_dropped_by_the_entry_limit_are_said_on_the_floor_check():
    entries = [entry_from("f1", "d1", 3, READING, [], "now")]
    _f, checks, _e, _n = discard_findings(entries, _floors(), [], [], omitted={"f1": 4, "f2": 0, "gone": 2})
    (check,) = [c for c in checks if c["target"].startswith("2F")]
    assert f"記録の上限 {MAX_ENTRIES} 頁を超え、この階の古い頁 4 件の記録を外した" in check["detail"]
    assert not any(c["target"].startswith("3F") for c in checks), "0 件・消した階は書かない"
    assert omitted_entries({SETTING_DISCARDS_OMITTED: {"f1": 4, "f2": "x", "f3": 0}}) == {"f1": 4}
    assert omitted_entries({SETTING_DISCARDS_OMITTED: ["x"]}) == {}


async def test_record_page_counts_the_old_pages_it_drops_over_the_limit(
        async_db_session, test_organization, test_user, monkeypatch):
    from src.services.watches import import_discards

    monkeypatch.setattr(import_discards, "MAX_ENTRIES", 2)
    db = async_db_session
    project, floor, other = await _project(db, test_organization, test_user)
    drawing = uuid4()
    await record_page(db, project.id, floor.id, drawing, 1, "append", READING, [])
    await record_page(db, project.id, floor.id, drawing, 2, "append", READING, [])
    await record_page(db, project.id, other.id, drawing, 3, "append", READING, [])
    await record_page(db, project.id, other.id, drawing, 4, "append", READING, [])
    await db.refresh(project)
    assert [e["page"] for e in project.settings[SETTING_DISCARDS]] == [3, 4]
    assert project.settings[SETTING_DISCARDS_OMITTED] == {str(floor.id): 2}
    # 階を入れ替える取込は、その階の外した古い頁の数も消す（取り込み直した後も「外した」と言い続けない・レビュー）
    await record_page(db, project.id, floor.id, drawing, 5, "replace", READING, [])
    await db.refresh(project)
    # （上限 2 頁なので、今度はほかの階の古い頁 1 件を外して数える）
    assert project.settings[SETTING_DISCARDS_OMITTED] == {str(other.id): 1}


async def test_project_settings_update_cannot_write_the_dropped_page_counts(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, _floor, _ = await _project(async_db_session, test_organization, test_user)
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {SETTING_DISCARDS_OMITTED: {"x": 9}}})
    assert response.status_code == 200, response.text
    await async_db_session.refresh(project)
    assert SETTING_DISCARDS_OMITTED not in (project.settings or {})


def test_symbols_skipped_outside_the_chosen_zone_are_recorded_and_notified_not_asked():
    """拾う工区を 1 つ選んだ取込（板 T-K0 の (4)）: 範囲の外として聞かなかった語は「行き先あり」に数え、読み落としとして
    聞かない。代わりに、読まなかった符号と柱の交点の数を知らせる（両方を拾うなら取り込み直す）"""
    floors = _plan_floors()
    symbols = page_symbol_candidates(PLAN_DRAWINGS, COUNT_RECORDS, floors, SCHEDULE)
    reading = {"symbol_fates": {"not_member": {}, "unplaced": {}, "grid_named": {}, "out_of_zone": {"B1": 2, "CB1": 2}},
               "work_zone_read": {"zone": "A", "boundary": "XA7", "edge": "XA6", "narrowed": True,
                                  "labels_skipped": 4, "symbols_skipped": ["B1", "CB1"], "columns_skipped": 3}}
    entry = entry_from("f4", "d1", 41, reading, [], "now")
    assert entry["symbol_fates"]["out_of_zone"] == {"B1": 2, "CB1": 2}
    assert entry["work_zone_skipped"] == {"zone": "A", "boundary": "XA7", "edge": "XA6", "labels": 4, "columns": 3,
                                          "symbols": ["B1", "CB1"]}
    # 図面の B1 5 本＝部材 3 本＋範囲の外 2 本。CB1 は 2 本とも範囲の外（部材 0 本でも聞かない）
    found, checks, _e, _n = discard_findings([entry], floors, _beams(3), [], symbols)
    (notice,) = found
    assert notice.kind == "discard_zone" and notice.handling == "notify" and notice.recommended == "ok"
    assert "拾う工区 A（境 XA7）" in notice.evidence and "XA6 より先の符号 4 個・柱の交点 3 か所" in notice.evidence
    assert "部材でない理由の付いた符号の語" not in checks[0]["detail"], "範囲の外は「部材でない理由」に数えない"
    # わざと抜く: 範囲の中の B1 を 1 本消すと、範囲の外の 2 本を足しても足りないので気づく
    found, _c, _e, _n = discard_findings([entry], floors, _beams(2), [], symbols)
    assert {s.kind for s in found} == {"discard_zone", "discard_symbols"}
    # 絞らなかった頁の記録は今までと同じ形（out_of_zone の鍵も work_zone_skipped も無い）
    plain = entry_from("f4", "d1", 41, {"symbol_fates": {"not_member": {}, "unplaced": {}, "grid_named": {}},
                                        "work_zone_read": {"narrowed": False, "labels_skipped": 0}}, [], "now")
    assert "out_of_zone" not in plain["symbol_fates"] and "work_zone_skipped" not in plain


def test_one_dismissal_cannot_hide_another_page_range_or_position():
    first = entry_from("f1", "d1", 3, {"unplaced_symbols": ["G2"]}, [], "now")
    second = {**first, "page": 4}
    mark = {"floor_id": "f1", "symbol": "G2", "scope": "symbol", "drawing_id": "d1", "page": 3}

    def asks(entries, marks, words=None):
        return any(s.kind == "discard_symbols" for s in discard_findings(entries, _floors(), [], marks, words)[0])

    assert not asks([first], [mark])
    assert asks([first], [{**mark, "scope": "label"}])
    assert asks([first], [{**mark, "partial": True}])
    assert asks([first, second], [mark])
    assert asks([first, {**second, "drawing_id": "d2", "page": 3}], [mark])
    assert asks([first, {**first, "source_key": "partial"}], [mark])
    assert not asks([first, second], [mark, {**mark, "page": 4}])
    assert asks([first], [mark], {"f1": {"G2": {"page_keys": [["d1", 3], ["d1", 4]], "count": 2}}})


def test_position_limited_symbol_dismissal_does_not_cover_later_missing_positions():
    entries = [entry_from("f1", "d1", 3, {"unplaced_symbols": ["G2"]}, [], "now")]
    mark = {"floor_id": "f1", "symbol": "G2", "scope": "symbol", "drawing_id": "d1", "page": 3,
            "positions": [[.3, .15]], "kind": "NOT_READ"}
    for extra in ({}, {"source_id": "a" * 64, "source_sha256": "b" * 64, "partial": False}):
        found = discard_findings(entries, _floors(), [], [{**mark, **extra}])[0]
        assert any(s.kind == "discard_symbols" for s in found)
    floors = _plan_floors()
    words = page_symbol_candidates(PLAN_DRAWINGS, COUNT_RECORDS, floors, SCHEDULE)
    counted = _beams(2) + _beams(2, "CB1")
    page = {**mark, "floor_id": "f4", "symbol": "B1", "page": 41}
    found = discard_findings([_fated()], floors, counted, [page], words)[0]
    assert any("行き先の無い 3 本" in s.evidence for s in found)
