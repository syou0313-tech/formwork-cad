"""壁の区間への人の答え（段A の A-2・2026-11-19）。

  PUT /api/projects/{id}/wall-answers … 区間（階・壁の通り・両端の通り）ごとの答え（書く入口はここだけ）

守りたいこと:
- 種類・高さ（mm・0 より大きく 20,000 以下）・腰壁の測り始めの形を検査する。種類に要らない高さは断る
- 同じ区間を両端の向きの違う 2 件で持たない（鍵は両端を名前の順に並べる）
- 中身が同じ保存し直しでは、答えた人・時刻も要再計算の印も変えない。変わったら印を立て、操作の記録に残す
- 案件の設定の更新（PUT /api/projects/{id}）からは答えを書けない・消せない。他の案件の階・承認済みの案件は断る
- 本物と同じ形の client（要求ごとの取引）で、印・答え・記録が残る（反省の台帳 21）
"""
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.db.models import Floor, OperationLog, Project
from src.services import wall_answers
from src.services.wall_answers import (SETTING_KEY, WallAnswerError, answer_key, answer_thickness_m, merged, normalized,
                                       to_wall_answer)

NOW = datetime(2026, 11, 19, tzinfo=timezone.utc)
FLOOR = str(uuid4())


def _item(**extra):
    return {"floor_id": FLOOR, "line": "YA2", "start": "XA3", "end": "XA4", **extra}


# ---------------------------------------------------------------------------------------------
# 形の検査（DB なし）
# ---------------------------------------------------------------------------------------------
def test_key_orders_the_two_ends_by_name():
    assert answer_key(FLOOR, "YA2", "XA4", "XA3") == answer_key(FLOOR, "YA2", "XA3", "XA4") == f"{FLOOR}|YA2|XA3|XA4"
    key, value = normalized(_item(start="XA4", end="XA3", kind="full"))
    assert key == f"{FLOOR}|YA2|XA3|XA4"
    assert (value["start"], value["end"]) == ("XA4", "XA3")   # 送られた順も残す


def test_each_kind_needs_exactly_its_heights():
    assert normalized(_item(kind="full"))[1] == {**_item(), "kind": "full", "reason": ""}
    assert normalized(_item(kind="koshi", koshi_mm=1150))[1]["koshi_from"] == "floor"
    value = normalized(_item(kind="koshi_tare", koshi_mm=650, tare_mm=490.04, koshi_from="bottom"))[1]
    assert (value["koshi_mm"], value["tare_mm"], value["koshi_from"]) == (650.0, 490.0, "bottom")
    for bad in (_item(kind="koshi"), _item(kind="tare"), _item(kind="koshi_tare", koshi_mm=650),
                _item(kind="full", koshi_mm=650), _item(kind="koshi", koshi_mm=650, tare_mm=490),
                _item(kind="tare", tare_mm=490, koshi_from="floor"), _item(kind="koshi", koshi_mm=650, koshi_from="FL"),
                _item(kind="wall")):
        with pytest.raises(WallAnswerError):
            normalized(bad)


@pytest.mark.parametrize("height, ok", [
    (0.1, True), (20000, True), (0, False), (-1, False), (20000.1, False),
    (float("nan"), False), (float("inf"), False), ("650", False), (True, False)])
def test_height_bounds(height, ok):
    item = _item(kind="koshi", koshi_mm=height)
    if ok:
        assert normalized(item)[1]["koshi_mm"] == round(float(height), 1)
    else:
        with pytest.raises(WallAnswerError):
            normalized(item)


@pytest.mark.parametrize("field, value", [
    ("line", ""), ("start", " "), ("end", "X|1"), ("line", "A" * 41), ("start", "XA4"), ("line", "XA3")])
def test_names_are_checked(field, value):
    with pytest.raises(WallAnswerError):
        normalized(_item(kind="full", **{field: value}))


def test_null_kind_removes_and_resave_of_the_same_answer_changes_nothing():
    saved, changed = merged({}, [_item(kind="koshi", koshi_mm=1150)], user_id="u1", now=NOW)
    key = answer_key(FLOOR, "YA2", "XA3", "XA4")
    assert changed == [key] and saved[key]["by"] == "u1" and saved[key]["at"] == NOW.isoformat()
    again, changed = merged(saved, [_item(start="XA4", end="XA3", kind="koshi", koshi_mm=1150.0)], user_id="u2",
                            now=NOW.replace(day=20))
    assert changed == [] and again == saved            # 端の向きが違うだけの保存し直し
    gone, changed = merged(saved, [_item(kind=None)], user_id="u2", now=NOW)
    assert gone == {} and changed == [key]


def test_too_many_answers_are_refused(monkeypatch):
    monkeypatch.setattr(wall_answers, "MAX_SAVED", 1)
    with pytest.raises(WallAnswerError):
        merged({}, [_item(kind="full"), _item(line="YA3", kind="full")], user_id="u", now=NOW)


@pytest.mark.parametrize("thickness, ok", [
    (180, True), (0.1, True), (3000, True), (0, False), (-1, False), (3000.1, False),
    (float("nan"), False), ("180", False), (True, False)])
def test_thickness_is_optional_for_every_kind_and_checked(thickness, ok):
    """壁の厚さ（2026-11-22 C5）: 伏図に帯が無い区間・厚さが決められない帯の区間で、人が答える。種類によらず任意"""
    for kind, extra in (("full", {}), ("tare", {"tare_mm": 490})):
        item = _item(kind=kind, thickness_mm=thickness, **extra)
        if ok:
            value = normalized(item)[1]
            assert value["thickness_mm"] == round(float(thickness), 1)
            assert answer_thickness_m(value) == pytest.approx(round(float(thickness), 1) / 1000.0)
        else:
            with pytest.raises(WallAnswerError):
                normalized(item)
    # 入れなければ保存しない（前の答えの形のまま・指紋が変わらない）
    assert "thickness_mm" not in normalized(_item(kind="full"))[1]
    assert answer_thickness_m(normalized(_item(kind="full"))[1]) is None


def test_part_wall_length_side_and_offset_are_optional_and_checked():
    """一部だけの壁（2026-11-23 第 82 回）: 壁の長さ（mm）・どちらの端から（端の通りの名前）・その端からの空き（mm）。
    長さは端の柱の面から（柱が無い端は通り芯から）測る。入れなければ前の形のまま（区間いっぱいの壁）"""
    value = normalized(_item(kind="tare", tare_mm=490, length_mm=1850, range_from="XA4"))[1]
    assert (value["length_mm"], value["range_from"]) == (1850.0, "XA4") and "offset_mm" not in value
    both = normalized(_item(kind="full", length_mm=2170, offset_mm=3400, range_from="XA3"))[1]
    assert (both["length_mm"], both["offset_mm"], both["range_from"]) == (2170.0, 3400.0, "XA3")
    assert normalized(_item(kind="full", length_mm=1000, offset_mm=0))[1]["offset_mm"] == 0.0
    assert "range_from" not in normalized(_item(kind="full", length_mm=1000))[1]     # どちらの端からは任意
    plain = normalized(_item(kind="full"))[1]
    assert not {"length_mm", "offset_mm", "range_from"} & set(plain)
    for bad in ({"length_mm": 0}, {"length_mm": -1}, {"length_mm": float("nan")}, {"length_mm": "1850"},
                {"length_mm": True}, {"length_mm": 100000.1},
                {"length_mm": 1000, "range_from": "XA5"},             # 区間の端の通りでない
                {"length_mm": 1000, "range_from": "YA2"},
                {"offset_mm": 300}, {"range_from": "XA3"},             # 長さが無いのに空き・端だけ
                {"length_mm": 1000, "offset_mm": -1}, {"length_mm": 1000, "offset_mm": float("inf")},
                {"length_mm": 1000, "offset_mm": "0"}):
        with pytest.raises(WallAnswerError):
            normalized(_item(kind="full", **bad))


def test_part_wall_answer_reaches_the_calculation_with_the_end_it_starts_from():
    answer = to_wall_answer({"kind": "tare", "tare_mm": 490.0, "start": "XA3", "end": "XA4", "length_mm": 1850.0,
                             "offset_mm": 300.0, "range_from": "XA4"})
    assert (answer.length, answer.offset, answer.from_end) == (1.85, 0.3, "end")
    first = to_wall_answer({"kind": "full", "start": "XA3", "end": "XA4", "length_mm": 1000.0, "range_from": "XA3"})
    assert (first.length, first.offset, first.from_end) == (1.0, 0.0, "start")
    unsided = to_wall_answer({"kind": "full", "start": "XA3", "end": "XA4", "length_mm": 1000.0})
    assert unsided.from_end is None
    whole = to_wall_answer({"kind": "full"})
    assert (whole.length, whole.offset, whole.from_end) == (None, 0.0, None)


def test_to_wall_answer_is_in_metres():
    answer = to_wall_answer({"kind": "koshi_tare", "koshi_mm": 650.0, "tare_mm": 490.0, "koshi_from": "bottom"})
    assert (answer.kind, answer.koshi, answer.tare, answer.koshi_from) == ("koshi_tare", 0.65, 0.49, "bottom")
    assert to_wall_answer({"kind": "full"}).koshi is None


# ---------------------------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------------------------
async def _project(db, organization, user, settings=None):
    project = Project(id=uuid4(), name="壁の答え", organization_id=organization.id, created_by=user.id,
                      settings=dict(settings or {}))
    floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=4.0)
    db.add_all([project, floor])
    await db.commit()
    return project, floor


def _url(project):
    return f"/api/projects/{project.id}/wall-answers"


def _answer(floor, **extra):
    return {"floor_id": str(floor.id), "line": "YA2", "start": "XA3", "end": "XA4", **extra}


async def test_put_saves_marks_stale_and_logs(client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    response = await client.put(_url(project), cookies=auth_cookies, json={"answers": [
        _answer(floor, kind="koshi", koshi_mm=1150, reason="軸組図 43 頁")]})
    assert response.status_code == 200, response.text
    key = answer_key(str(floor.id), "YA2", "XA3", "XA4")
    assert response.json()["changed"] == [key]
    await db.refresh(project)
    entry = project.settings[SETTING_KEY][key]
    assert (entry["kind"], entry["koshi_mm"], entry["koshi_from"], entry["reason"]) == ("koshi", 1150.0, "floor",
                                                                                         "軸組図 43 頁")
    assert entry["by"] == str(test_user.id)
    assert project.calculation_stale_reason == wall_answers.STALE_REASON
    logs = (await db.execute(select(OperationLog).where(OperationLog.project_id == project.id))).scalars().all()
    assert [log.action_type for log in logs] == ["SETTINGS_UPDATE"]
    assert logs[0].new_value[SETTING_KEY][key]["koshi_mm"] == 1150.0 and logs[0].old_value[SETTING_KEY][key] is None
    # 同じ答えの保存し直しは何も変えない（記録も増えない）
    project.calculation_stale_at = project.calculation_stale_reason = None
    await db.commit()
    response = await client.put(_url(project), cookies=auth_cookies, json={"answers": [
        _answer(floor, start="XA4", end="XA3", kind="koshi", koshi_mm=1150.0, reason="軸組図 43 頁")]})
    assert response.status_code == 200 and response.json()["changed"] == []
    await db.refresh(project)
    assert project.calculation_stale_reason is None
    assert len((await db.execute(select(OperationLog).where(OperationLog.project_id == project.id))).scalars().all()) == 1


async def test_put_saves_a_part_wall_and_refuses_an_end_outside_the_section(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """一部だけの壁の答え（2026-11-23 第 82 回）が API の入口を通って保存される。区間の端でない通りは 422"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    response = await client.put(_url(project), cookies=auth_cookies, json={"answers": [
        _answer(floor, kind="tare", tare_mm=490, length_mm=1850, range_from="XA4", reason="軸組図 44 頁")]})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    entry = project.settings[SETTING_KEY][answer_key(str(floor.id), "YA2", "XA3", "XA4")]
    assert (entry["length_mm"], entry["range_from"]) == (1850.0, "XA4") and "offset_mm" not in entry
    bad = await client.put(_url(project), cookies=auth_cookies, json={"answers": [
        _answer(floor, kind="tare", tare_mm=490, length_mm=1850, range_from="XA9")]})
    assert bad.status_code == 422, bad.text


async def test_put_refuses_bad_shapes_and_other_floors(
        client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    other, other_floor = await _project(db, test_organization, test_user)
    for answers in ([_answer(floor, kind="koshi")], [_answer(floor, kind="full", tare_mm=490)],
                    [_answer(floor, kind="tare", tare_mm=-1)], [_answer(other_floor, kind="full")],
                    [_answer(floor, kind="full", extra=1)]):
        response = await client.put(_url(project), cookies=auth_cookies, json={"answers": answers})
        assert response.status_code == 422, (answers, response.text)
    await db.refresh(project)
    assert SETTING_KEY not in (project.settings or {}) and project.calculation_stale_reason is None


async def test_project_settings_update_cannot_write_or_drop_wall_answers(
        client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    await client.put(_url(project), cookies=auth_cookies, json={"answers": [_answer(floor, kind="full")]})
    await db.refresh(project)
    saved = project.settings[SETTING_KEY]
    for sent in ({SETTING_KEY: {}}, {SETTING_KEY: {"x": {"kind": "tare"}}}, {SETTING_KEY: None}, {"safety_factor": 1.1}):
        response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={"settings": sent})
        assert response.status_code == 200, response.text
        await db.refresh(project)
        assert project.settings[SETTING_KEY] == saved, sent
    fresh, _ = await _project(db, test_organization, test_user)
    response = await client.put(f"/api/projects/{fresh.id}", cookies=auth_cookies,
                                json={"settings": {SETTING_KEY: {"x": {"kind": "full"}}}})
    assert response.status_code == 200
    await db.refresh(fresh)
    assert SETTING_KEY not in (fresh.settings or {})


async def test_approved_project_refuses_wall_answers(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, floor = await _project(async_db_session, test_organization, test_user, {"status": "approved"})
    response = await client.put(_url(project), cookies=auth_cookies, json={"answers": [_answer(floor, kind="full")]})
    assert response.status_code == 409, response.text


async def test_real_client_keeps_the_answer_the_stale_mark_and_the_record(
        real_client, read_back, async_db_session, test_organization, test_user, auth_cookies):
    project, floor = await _project(async_db_session, test_organization, test_user)
    project_id = project.id
    response = await real_client.put(f"/api/projects/{project_id}/wall-answers", cookies=auth_cookies, json={
        "answers": [_answer(floor, kind="tare", tare_mm=490)]})
    assert response.status_code == 200, response.text
    key = answer_key(str(floor.id), "YA2", "XA3", "XA4")
    async with read_back() as db:
        stored = (await db.execute(select(Project).where(Project.id == project_id))).scalar_one()
        logs = (await db.execute(select(OperationLog).where(OperationLog.project_id == project_id))).scalars().all()
    assert stored.settings[SETTING_KEY][key]["tare_mm"] == 490.0
    assert stored.calculation_stale_reason == wall_answers.STALE_REASON
    assert [log.action_type for log in logs] == ["SETTINGS_UPDATE"]
    response = await real_client.put(f"/api/projects/{project_id}/wall-answers", cookies=auth_cookies, json={
        "answers": [_answer(floor, kind=None)]})
    assert response.status_code == 200, response.text
    async with read_back() as db:
        stored = (await db.execute(select(Project).where(Project.id == project_id))).scalar_one()
        logs = (await db.execute(select(OperationLog).where(OperationLog.project_id == project_id))).scalars().all()
    assert SETTING_KEY not in (stored.settings or {}) and len(logs) == 2
