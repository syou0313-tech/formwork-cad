"""見張り（見落としの疑い）の API（2026-11-12・計画の追記 9）。

  GET /api/projects/{id}/watch          … 疑い・確かめた項目・合計（読むだけ）
  PUT /api/projects/{id}/watch/answers  … 答えと区切りの値の上書き（書く入口はここだけ）

守りたいこと:
- 見張りは数量も設定も変えない。答えは面積を変えず、操作の記録に残す
- 部材が変わった後の古い画面の答え（指紋が違う）・選択肢の外・理由の無い区切りの値の上書きは断る
- 案件の設定の更新（PUT /api/projects/{id}）からは答えを書けない・消せない（古い写しで戻らない）
- 承認済みの案件には答えられない。積算準備と確定前の確認に、片付いていない疑いが出る（止めない）
"""
from uuid import uuid4

from sqlalchemy import select

from src.db.models import Floor, Member, OperationLog, Project
from src.services.watches import SETTING_ANSWERS

SPAN = 6.0
LEVELS = (("1F", 0.0), ("2F", 4.0), ("RF", 8.0))


async def _project(db, organization, user, *, first_floor_slabs=False, settings=None):
    """3×2 の柱の格子の 2 階建て。1 階の床板は既定で無い（見張りが気づく形）"""
    project = Project(id=uuid4(), name="見張り", organization_id=organization.id, created_by=user.id,
                      settings=settings)
    floors = {name: Floor(id=uuid4(), project_id=project.id, name=name, elevation=z) for name, z in LEVELS}
    db.add_all([project, *floors.values()])
    await db.commit()
    members = []
    for (name, z), (_, z_next) in zip(LEVELS, LEVELS[1:]):
        for i in range(4):
            for j in range(3):
                members.append(Member(id=uuid4(), floor_id=floors[name].id, name="C1", type="COL", width=0.6,
                                      depth=0.6, height=z_next - z, pos_x=i * SPAN, pos_y=j * SPAN,
                                      pos_z=(z_next - z) / 2))
    for name, _ in LEVELS:
        if name == "1F" and not first_floor_slabs:
            continue
        for i in range(3):
            for j in range(2):
                members.append(Member(id=uuid4(), floor_id=floors[name].id, name="S1", type="SLB", width=SPAN,
                                      depth=SPAN, height=0.15, pos_x=(i + 0.5) * SPAN, pos_y=(j + 0.5) * SPAN,
                                      pos_z=-0.075))
    for name, _ in LEVELS:   # 床を受ける大梁（天端が階の高さ）。梁も床板も無い高さは比べないため
        for j in range(3):
            members.append(Member(id=uuid4(), floor_id=floors[name].id, name="G1", type="GIR", width=3 * SPAN,
                                  depth=0.4, height=0.7, pos_x=1.5 * SPAN, pos_y=j * SPAN, pos_z=-0.35))
    db.add_all(members)
    await db.commit()
    return project


def _url(project, tail=""):
    return f"/api/projects/{project.id}/watch{tail}"


async def _first(client, project, cookies):
    response = await client.get(_url(project), cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()


async def test_get_lists_the_missing_first_floor_and_changes_nothing(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    data = await _first(client, project, auth_cookies)
    assert [row["location"]["floors"] for row in data["suspicions"]] == [["1F"]]
    row = data["suspicions"][0]
    assert row["state"] == "unanswered" and row["fingerprint"] and row["recommended"] == "add"
    assert {o["value"] for o in row["options"]} == {"add", "void", "ground", "separate"}
    assert 0 < row["low_m2"] <= row["high_m2"]
    assert {c["result"] for c in data["checks"]} == {"suspect", "ok"}
    assert data["totals"]["unresolved"] == 1
    await async_db_session.refresh(project)
    assert not (project.settings or {}).get(SETTING_ANSWERS)


async def test_complete_project_has_no_suspicion(client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user, first_floor_slabs=True)
    data = await _first(client, project, auth_cookies)
    assert data["suspicions"] == [] and data["totals"]["count"] == 0


async def test_answer_resolves_writes_a_condition_and_is_logged(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    row = (await _first(client, project, auth_cookies))["suspicions"][0]
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": row["key"], "answer": "separate", "reason": "別工事", "fingerprint": row["fingerprint"]}]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["suspicions"][0]["state"] == "answered" and data["suspicions"][0]["resolved"]
    assert data["totals"]["unresolved"] == 0 and "別途" in data["conditions"][0]
    await async_db_session.refresh(project)
    saved = project.settings[SETTING_ANSWERS][row["key"]]
    assert saved["answer"] == "separate" and saved["reason"] == "別工事" and saved["fingerprint"] == row["fingerprint"]
    logs = (await async_db_session.execute(select(OperationLog).where(
        OperationLog.project_id == project.id))).scalars().all()
    assert any(log.action_type == "SETTINGS_UPDATE" and SETTING_ANSWERS in (log.new_value or {}) for log in logs)
    # 答えを外す
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies,
                                json={"answers": [{"key": row["key"], "answer": None}]})
    assert response.status_code == 200 and response.json()["totals"]["unresolved"] == 1


async def test_stale_unknown_or_invalid_answers_are_refused(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    row = (await _first(client, project, auth_cookies))["suspicions"][0]
    cases = [
        ({"key": row["key"], "answer": "separate", "fingerprint": "old"}, 409),
        ({"key": "floor_coverage:99.000", "answer": "separate", "fingerprint": row["fingerprint"]}, 409),
        ({"key": row["key"], "answer": "nothing", "fingerprint": row["fingerprint"]}, 422),
        ({"key": row["key"], "answer": "separate"}, 422),                       # 指紋が無い
        ({"key": "threshold:flag_min_m2", "answer": 50}, 422),                   # 理由が無い
        ({"key": "threshold:flag_min_m2", "answer": -1, "reason": "x"}, 422),    # 範囲の外
        ({"key": "threshold:no_such", "answer": 1, "reason": "x"}, 422),
    ]
    for answer, expected in cases:
        response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [answer]})
        assert response.status_code == expected, (answer, response.text)
    await async_db_session.refresh(project)
    assert not (project.settings or {}).get(SETTING_ANSWERS)


async def test_threshold_override_with_a_reason_changes_the_judgement(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": "threshold:flag_min_m2", "answer": 10000, "reason": "小さな建物なので大きい不足だけを見る"}]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["suspicions"] == [] and data["thresholds"]["flag_min_m2"] == 10000


async def test_project_settings_update_cannot_write_or_drop_answers(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    row = (await _first(client, project, auth_cookies))["suspicions"][0]
    await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": row["key"], "answer": "separate", "fingerprint": row["fingerprint"]}]})
    await async_db_session.refresh(project)
    saved = project.settings[SETTING_ANSWERS]
    for sent in ({SETTING_ANSWERS: {}}, {SETTING_ANSWERS: {row["key"]: {"answer": "ground"}}}, {"safety_factor": 1.1}):
        response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={"settings": sent})
        assert response.status_code == 200, response.text
        await async_db_session.refresh(project)
        assert project.settings[SETTING_ANSWERS] == saved, sent


async def test_approved_project_refuses_answers(client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user, settings={"status": "approved"})
    row = (await _first(client, project, auth_cookies))["suspicions"][0]
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": row["key"], "answer": "separate", "fingerprint": row["fingerprint"]}]})
    assert response.status_code == 409, response.text


async def test_readiness_and_scope_review_show_unresolved_suspicions_without_blocking(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    response = await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    data = response.json()
    item = next(i for i in data["items"] if i["key"] == "watch_suspicions")
    assert item["level"] == "warning" and item["count"] == 1 and "見込み" in item["hint_ja"]
    issues = {i["code"]: i for i in data["calculation_scope"]["issues"]}
    assert issues["WATCH_SUSPICIONS_UNRESOLVED"]["level"] == "review"
    assert data["calculation_scope"]["watch"]["totals"]["unresolved"] == 1


async def test_watch_failure_is_reported_without_breaking_readiness(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch):
    from src.services.watches import service

    def broken(*args, **kwargs):
        raise RuntimeError("壊れた見張り")

    monkeypatch.setattr(service, "floor_coverage", broken)
    project = await _project(async_db_session, test_organization, test_user)
    response = await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    item = next(i for i in response.json()["items"] if i["key"] == "watch_suspicions")
    assert item["level"] == "warning" and item["label_ja"] == "見落としの疑いを確かめられませんでした"
    data = await _first(client, project, auth_cookies)
    assert data["error"] == "RuntimeError" and "見張りを流せませんでした" in data["checks"][0]["detail"]


async def test_answers_of_vanished_suspicions_can_be_removed_and_are_tidied(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    row = (await _first(client, project, auth_cookies))["suspicions"][0]
    await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": row["key"], "answer": "add", "fingerprint": row["fingerprint"]}]})
    # 1 階の床板を足すと、疑いは消える。前の答えは外せる
    floor = (await async_db_session.execute(select(Floor).where(
        Floor.project_id == project.id, Floor.name == "1F"))).scalar_one()
    async_db_session.add_all([Member(id=uuid4(), floor_id=floor.id, name="S1", type="SLB", width=SPAN, depth=SPAN,
                                     height=0.15, pos_x=(i + 0.5) * SPAN, pos_y=(j + 0.5) * SPAN, pos_z=-0.075)
                              for i in range(3) for j in range(2)])
    await async_db_session.commit()
    assert (await _first(client, project, auth_cookies))["suspicions"] == []
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies,
                                json={"answers": [{"key": row["key"], "answer": None}]})
    assert response.status_code == 200, response.text
    await async_db_session.refresh(project)
    assert not (project.settings or {}).get(SETTING_ANSWERS)
    # 今の疑いに無い答えは、ほかの答えを保存した時に片付く（区切りの値の上書きは残る）
    project.settings = {**(project.settings or {}), SETTING_ANSWERS: {"floor_coverage:9.000": {"answer": "void"}}}
    await async_db_session.commit()
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": "threshold:small_m2", "answer": 5, "reason": "小さな穴も聞く"}]})
    assert response.status_code == 200, response.text
    await async_db_session.refresh(project)
    assert list(project.settings[SETTING_ANSWERS]) == ["threshold:small_m2"]
