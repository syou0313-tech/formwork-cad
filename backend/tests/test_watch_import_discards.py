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
