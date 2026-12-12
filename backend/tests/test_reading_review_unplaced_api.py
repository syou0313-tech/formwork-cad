"""読取確認の「部材になっていない符号」の受け皿の API（2026-11-11・計画の追記 2 の確認 3-6）。

  GET    /api/floors/{id}/reading-review                      … 理由つきの候補・対象外にした符号・件数
  POST   /api/floors/{id}/reading-review/dismissed            … 理由を付けて「対象外にする」
  DELETE /api/floors/{id}/reading-review/dismissed/{印の ID}   … 候補へ戻す

守りたいこと:
- 符号表のある案件は、符号表で理由を付ける（鉄骨・符号表に無い・部材になっていない）。符号表の無い案件の候補は変えない
- 対象外の印は、今の候補にある符号・位置にだけ付く。理由は必須。面積も確認の状態も要再計算の印も変えない
- 印は案件の設定に残るが、案件の設定の更新（PUT /api/projects/{id}）からは書けない
- 他の組織・閲覧だけの利用者・承認済みの案件からは書けない

図面の頁の文字は、試験では差し替える（PDF の実体を使わない）。頁の位置 = 0.01 × 座標 ＋ 0.1。
"""
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.api import reading_review
from src.db.models import Drawing, Floor, Member, MemberSchedule, OperationLog, Project
from src.services.unplaced_labels import SETTING_DISMISSED


def word(text, x_m, y_m):
    px, py = x_m * 0.01 + 0.1, y_m * 0.01 + 0.1
    return {"text": text, "bbox_2d": [px - 0.002, py - 0.002, px + 0.002, py + 0.002]}


def box(x_m, y_m, half=0.4):
    """部材の読取範囲（頁の位置）。部材の位置から図面との対応付けを作るために入れる"""
    return [(x_m - half) * 0.01 + 0.1, (y_m - half) * 0.01 + 0.1, (x_m + half) * 0.01 + 0.1, (y_m + half) * 0.01 + 0.1]


# 頁の文字: G1 は梁のすぐ上（部材の符号）。G2・B9・SG1 は部材が無い。G2 は 2 か所
WORDS = [word("G1", 12.0, 1.0), word("G2", 20.0, 15.0), word("G2", 30.0, 25.0), word("B9", 5.0, 25.0),
         word("SG1", 20.0, 20.0), word("D13", 22.0, 15.0)]


async def _project(db, organization, user, *, schedule=True, settings=None):
    project = Project(id=uuid4(), name="部材になっていない符号", organization_id=organization.id, created_by=user.id,
                      settings=settings)
    floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=5.0)
    db.add_all([project, floor])
    await db.commit()
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="plan.pdf", mime="application/pdf", size_bytes=10,
                      page_count=3, path="/nonexistent/plan.pdf")
    db.add(drawing)
    await db.commit()
    common = dict(floor_id=floor.id, source_drawing_id=drawing.id, source_page=2, pos_z=0, is_confirmed=True)
    members = [
        Member(id=uuid4(), name="C1", type="COL", width=.8, depth=.8, height=3, pos_x=0, pos_y=0,
               relative_x=0, relative_y=0, source_bbox=box(0, 0), **common),
        Member(id=uuid4(), name="C1", type="COL", width=.8, depth=.8, height=3, pos_x=40, pos_y=30,
               relative_x=40, relative_y=30, source_bbox=box(40, 30), **common),
        Member(id=uuid4(), name="C1", type="COL", width=.8, depth=.8, height=3, pos_x=40, pos_y=0,
               relative_x=40, relative_y=0, source_bbox=box(40, 0), **common),
        Member(id=uuid4(), name="G1", type="GIR", width=40, depth=.5, height=.8, pos_x=20, pos_y=0,
               relative_x=20, relative_y=0, source_bbox=box(20, 0), **common),
    ]
    rows = []
    if schedule:
        rows = [MemberSchedule(id=uuid4(), project_id=project.id, floor_scope=scope, symbol=symbol, member_type=kind)
                for scope, symbol, kind in (("共通", "C1", "COL"), ("共通", "G1", "GIR"), ("共通", "G2", "GIR"),
                                            ("共通", "SG1", "STL"),
                                            # W9 は、3 階では壁、この階（2F）では鉄骨
                                            ("3F", "W9", "WAL"), ("2F", "W9", "STL"))]
    db.add_all([*members, *rows])
    await db.commit()
    return project, floor, drawing, members


@pytest.fixture
def page_text(monkeypatch):
    """図面の頁の文字を差し替える（PDF の実体を読まない）"""
    state = {"words": list(WORDS)}

    async def source(db, drawing, page):
        return b"pdf", "0" * 64

    async def words(db, drawing, page, *, source=None):
        return state["words"]

    monkeypatch.setattr(reading_review, "_page_source", source)
    monkeypatch.setattr(reading_review, "_page_words", words)
    return state


def _url(floor, tail=""):
    return f"/api/floors/{floor.id}/reading-review{tail}"


async def _read(client, floor, cookies):
    response = await client.get(_url(floor), cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_add_requires_the_same_source_and_unplaced_positions(
    client, async_db_session, test_organization, test_user, auth_cookies, page_text, monkeypatch,
):
    monkeypatch.setattr("src.api.members.schedule_geometry_refresh", lambda *args: None)
    _, floor, _, _ = await _project(async_db_session, test_organization, test_user)
    data = await _read(client, floor, auth_cookies)
    params = {key: data[key] for key in ("source_id", "source_sha256", "candidates_sha256")}
    item = next(entry for entry in data["missing_symbols"] if entry["symbol"] == "G2")
    body = dict(type="GIR", name="G2", pos_x=item["x"], pos_y=item["y"], pos_z=0,
                width=1, depth=.5, height=.8)

    async def post(rows, **changes):
        return await client.post(f"/api/floors/{floor.id}/members/bulk", cookies=auth_cookies,
                                 params={**params, **changes}, json=rows)

    assert (await post([body], source_sha256="1" * 64)).status_code == 409
    assert (await post([body], candidates_sha256="2" * 64)).status_code == 409
    assert (await post([body, body])).status_code == 409
    assert (await post([body, dict(body, pos_x=190)])).status_code == 409
    created = await post([body])
    assert created.status_code == 200, created.text
    assert (await post([body])).status_code == 409
    saved = await async_db_session.scalars(select(Member).where(Member.floor_id == floor.id, Member.name == "G2"))
    assert len(saved.all()) == 1


def _open(data):
    return [(item["symbol"], item["reason"], item["y"]) for item in data["missing_symbols"]]


# ---------------------------------------------------------------- 読み出し
async def test_candidates_carry_reasons_from_the_schedule(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    project, floor, drawing, _ = await _project(async_db_session, test_organization, test_user)
    data = await _read(client, floor, auth_cookies)
    assert data["overlay"]["source"] == "members"
    assert _open(data) == [("B9", "NOT_IN_SCHEDULE", 25.0), ("G2", "NOT_READ", 15.0), ("G2", "NOT_READ", 25.0),
                           ("SG1", "STEEL", 20.0)]
    first = data["missing_symbols"][1]
    assert (first["type"], first["type_source"], first["schedule_types"], first["sample_member_id"]) == (
        "GIR", "schedule", ["GIR"], None)
    assert first["reason_text"] == "近くに同じ符号の部材がありません"
    assert (first["page_x"], first["page_y"]) == (0.3, 0.25)
    assert data["missing_summary"] == {"by_reason": {"NOT_READ": 2, "NOT_IN_SCHEDULE": 1, "STEEL": 1},
                                       "needs_decision": 3, "dismissed": 0, "checked": True}
    assert data["dismissed_symbols"] == []
    assert set(data["dismiss_reasons"]) == {"NOT_READ", "NOT_IN_SCHEDULE", "STEEL"}


async def test_reason_uses_the_schedule_rows_of_this_floor(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    """同じ符号が、階によって壁だったり鉄骨だったりする時は、この階の行で理由を決める"""
    project, floor, *_ = await _project(async_db_session, test_organization, test_user)
    page_text["words"] = [word("W9", 20.0, 15.0)]
    assert _open(await _read(client, floor, auth_cookies)) == [("W9", "STEEL", 15.0)]


async def test_unchecked_page_is_not_reported_as_zero_labels(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    """頁の文字が取れない（文字の層の無い図面）時は、「部材になっていない符号 0 件」ではなく「調べられなかった」"""
    project, floor, *_ = await _project(async_db_session, test_organization, test_user)
    page_text["words"] = []
    data = await _read(client, floor, auth_cookies)
    assert data["missing_symbols"] == [] and data["missing_summary"]["checked"] is False


async def test_project_without_schedule_keeps_the_old_candidates(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    """符号表の無い案件（伏図 1 枚を読む流れ）は、候補の出し方を変えない。理由の項目だけ足す"""
    project, floor, *_ = await _project(async_db_session, test_organization, test_user, schedule=False)
    data = await _read(client, floor, auth_cookies)
    # これまでの出し方: 決まった頭文字の符号だけ（SG1・D13 は符号の形として見ない）
    assert _open(data) == [("G2", "NOT_READ", 15.0), ("G2", "NOT_READ", 25.0), ("B9", "NOT_READ", 25.0)]
    assert all(item["schedule_types"] == [] for item in data["missing_symbols"])
    assert data["missing_summary"]["needs_decision"] == 3


# ---------------------------------------------------------------- 対象外にする・戻す
async def test_dismiss_one_label_then_restore(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    project, floor, drawing, members = await _project(async_db_session, test_organization, test_user)
    response = await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json={
        "symbol": "G2", "page_x": 0.3, "page_y": 0.25, "reason": "  この位置には部材を作らない  "})
    assert response.status_code == 200, response.text
    entry = response.json()["dismissed"]
    assert {k: entry[k] for k in ("floor_id", "drawing_id", "page", "symbol", "scope", "page_x", "page_y", "reason", "by")} == {
        "floor_id": str(floor.id), "drawing_id": str(drawing.id), "page": 2, "symbol": "G2", "scope": "label",
        "page_x": 0.3, "page_y": 0.25, "reason": "この位置には部材を作らない", "by": str(test_user.id)}

    data = await _read(client, floor, auth_cookies)
    assert _open(data) == [("B9", "NOT_IN_SCHEDULE", 25.0), ("G2", "NOT_READ", 25.0), ("SG1", "STEEL", 20.0)]
    assert [(i["symbol"], i["y"], i["dismissed_id"], i["dismissed_reason"]) for i in data["dismissed_symbols"]] == [
        ("G2", 15.0, entry["id"], "この位置には部材を作らない")]
    assert data["missing_summary"]["dismissed"] == 1 and data["missing_summary"]["needs_decision"] == 2

    # 面積・確認の状態・要再計算の印は変わらない。操作の記録に、誰が・何を・なぜが残る
    await async_db_session.refresh(project)
    assert project.calculation_stale_at is None
    assert project.settings[SETTING_DISMISSED] == [entry]
    rows = (await async_db_session.execute(select(Member).where(Member.floor_id == floor.id))).scalars().all()
    assert all(row.is_confirmed for row in rows)
    logs = (await async_db_session.execute(select(OperationLog).where(
        OperationLog.project_id == project.id).order_by(OperationLog.seq))).scalars().all()
    assert [(log.action_type, log.target_table) for log in logs] == [("SETTINGS_UPDATE", "projects")]
    assert logs[0].new_value[SETTING_DISMISSED]["added"]["reason"] == "この位置には部材を作らない"
    assert logs[0].new_value[SETTING_DISMISSED]["floor"] == "2F"

    # 同じ符号をもう一度対象外にはできない（もう候補に無い）
    again = await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json={
        "symbol": "G2", "page_x": 0.3, "page_y": 0.25, "reason": "二重"})
    assert again.status_code == 422 and "一覧にありません" in again.text

    # 戻す
    restored = await client.delete(_url(floor, f"/dismissed/{entry['id']}"), cookies=auth_cookies)
    assert restored.status_code == 200 and restored.json() == {"restored": entry["id"]}
    data = await _read(client, floor, auth_cookies)
    assert ("G2", "NOT_READ", 15.0) in _open(data) and data["dismissed_symbols"] == []
    await async_db_session.refresh(project)
    assert SETTING_DISMISSED not in (project.settings or {})
    assert (await client.delete(_url(floor, f"/dismissed/{entry['id']}"), cookies=auth_cookies)).status_code == 404


async def test_dismiss_all_labels_of_a_symbol(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    project, floor, *_ = await _project(async_db_session, test_organization, test_user)
    response = await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json={
        "symbol": "Ｇ２", "all_same_symbol": True, "reason": "別途工事"})
    assert response.status_code == 200, response.text
    entry = response.json()["dismissed"]
    assert entry["scope"] == "symbol" and "page_x" not in entry
    assert entry["kind"] == "NOT_READ" and entry["positions"] == [[0.3, 0.25], [0.4, 0.35]]
    data = await _read(client, floor, auth_cookies)
    assert _open(data) == [("B9", "NOT_IN_SCHEDULE", 25.0), ("SG1", "STEEL", 20.0)]
    assert [(i["symbol"], i["dismissed_scope"]) for i in data["dismissed_symbols"]] == [("G2", "symbol"), ("G2", "symbol")]
    # 後から同じ符号の文字が候補に増えた時（読み落とし）は、前の印で黙って対象外にしない
    page_text["words"] = WORDS + [word("G2", 10.0, 20.0)]
    data = await _read(client, floor, auth_cookies)
    assert _open(data) == [("B9", "NOT_IN_SCHEDULE", 25.0), ("G2", "NOT_READ", 20.0), ("SG1", "STEEL", 20.0)]
    assert data["missing_summary"]["dismissed"] == 2 and data["missing_summary"]["needs_decision"] == 2


@pytest.mark.parametrize("body, status, message", [
    ({"symbol": "G2", "page_x": 0.3, "page_y": 0.25, "reason": ""}, 422, "理由を入れてください"),
    ({"symbol": "G2", "page_x": 0.3, "page_y": 0.25, "reason": "あ" * 201}, 422, "200 文字まで"),
    ({"symbol": "G9", "all_same_symbol": True, "reason": "無い符号"}, 422, "一覧にありません"),
    ({"symbol": "G1", "all_same_symbol": True, "reason": "部材のある符号"}, 422, "一覧にありません"),
    ({"symbol": "G2", "reason": "位置なし"}, 422, "位置が指定されていません"),
    ({"symbol": "G2", "page_x": 0.5, "page_y": 0.5, "reason": "違う位置"}, 422, "この位置の符号"),
])
async def test_dismiss_rejects_bad_input(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text, body, status, message):
    project, floor, *_ = await _project(async_db_session, test_organization, test_user)
    response = await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json=body)
    assert response.status_code == status, response.text
    assert message in response.text
    await async_db_session.refresh(project)
    assert SETTING_DISMISSED not in (project.settings or {})


async def test_unknown_field_is_rejected(client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    project, floor, *_ = await _project(async_db_session, test_organization, test_user)
    response = await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json={
        "symbol": "G2", "all_same_symbol": True, "reason": "x", "floor_id": str(uuid4())})
    assert response.status_code == 422


async def test_entry_of_another_floor_cannot_be_restored_through_this_floor(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    project, floor, *_ = await _project(async_db_session, test_organization, test_user)
    other_floor = Floor(id=uuid4(), project_id=project.id, name="3F", elevation=9.0)
    async_db_session.add(other_floor)
    await async_db_session.commit()
    entry = (await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json={
        "symbol": "G2", "all_same_symbol": True, "reason": "別途工事"})).json()["dismissed"]
    assert (await client.delete(_url(other_floor, f"/dismissed/{entry['id']}"), cookies=auth_cookies)).status_code == 404
    # 別の階の候補には、この階の印を当てない
    await async_db_session.refresh(project)
    assert [item["floor_id"] for item in project.settings[SETTING_DISMISSED]] == [str(floor.id)]


async def test_other_organization_cannot_dismiss_or_restore(
        client, async_db_session, test_organization, test_user, auth_cookies, other_auth_cookies, page_text):
    project, floor, *_ = await _project(async_db_session, test_organization, test_user)
    body = {"symbol": "G2", "all_same_symbol": True, "reason": "他社"}
    assert (await client.post(_url(floor, "/dismissed"), cookies=other_auth_cookies, json=body)).status_code == 404
    entry = (await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json=body)).json()["dismissed"]
    assert (await client.delete(_url(floor, f"/dismissed/{entry['id']}"), cookies=other_auth_cookies)).status_code == 404
    await async_db_session.refresh(project)
    assert len(project.settings[SETTING_DISMISSED]) == 1


async def test_approved_project_cannot_be_changed(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    project, floor, *_ = await _project(async_db_session, test_organization, test_user,
                                        settings={"status": "approved"})
    response = await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json={
        "symbol": "G2", "all_same_symbol": True, "reason": "承認の後"})
    assert response.status_code == 409, response.text
    assert (await client.delete(_url(floor, f"/dismissed/{'a' * 32}"), cookies=auth_cookies)).status_code == 409
    await async_db_session.refresh(project)
    assert SETTING_DISMISSED not in (project.settings or {})


async def test_project_settings_update_cannot_write_or_drop_dismissed_labels(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    """画面が設定の全体を送り返しても、対象外の印は変わらない（古い写しで消えない・勝手に足せない）"""
    project, floor, *_ = await _project(async_db_session, test_organization, test_user)
    entry = (await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json={
        "symbol": "G2", "all_same_symbol": True, "reason": "別途工事"})).json()["dismissed"]
    for sent in ({SETTING_DISMISSED: []}, {SETTING_DISMISSED: [{**entry, "reason": "書き換え"}]}, {"safety_factor": 1.1}):
        response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={"settings": sent})
        assert response.status_code == 200, response.text
        await async_db_session.refresh(project)
        assert project.settings[SETTING_DISMISSED] == [entry], sent
    # 印の無い案件に、設定の更新から印を足すこともできない
    other, *_ = await _project(async_db_session, test_organization, test_user)
    response = await client.put(f"/api/projects/{other.id}", cookies=auth_cookies,
                                json={"settings": {SETTING_DISMISSED: [entry]}})
    assert response.status_code == 200, response.text
    await async_db_session.refresh(other)
    assert SETTING_DISMISSED not in (other.settings or {})
