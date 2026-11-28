"""整合性検証のボタン（2026-11-28・優先表 順 0 の ④・決定 15）。

旧版は API が {"validated": 件数} を返し、画面は isolated_count を読んでいたので、支えの無い梁があっても常に
「全ての部材が正常です」と出た。加えて旧版の SQL は内部結合で数えたので、何にも触れない（浮いた）梁は印も付かなかった。
今は見張り「つながり」「大梁・基礎梁の架かり方」の結果を返す。見張りを流せなかった時は「正常」と言わずに知らせる。
"""
from uuid import uuid4

from sqlalchemy import text

from src.db.models import Floor, Member, Project


async def _seed(db, organization, user, members):
    project = Project(id=uuid4(), name="整合性検証", organization_id=organization.id, created_by=user.id,
                      settings={"lowest_column_bottom": "floor"})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    rows = [Member(id=uuid4(), floor_id=floor.id, **m) for m in members]
    db.add_all(rows)
    await db.commit()
    return project, rows


def _column(name, x, y):
    return dict(type="COL", name=name, width=0.6, depth=0.6, height=3.3, pos_x=x, pos_y=y, pos_z=1.65)


def _girder(name, x0, x1, y):
    """X 向きの大梁（幅 0.4・せい 0.7・天端 3.3）"""
    return dict(type="GIR", name=name, width=x1 - x0, depth=0.4, height=0.7,
                pos_x=(x0 + x1) / 2, pos_y=y, pos_z=3.3 - 0.35)


async def _validate(client, project, cookies):
    return await client.post("/api/spatial-calc/validate", params={"project_id": str(project.id)}, cookies=cookies)


async def test_a_floating_girder_is_reported_not_called_normal(
        client, async_db_session, test_organization, test_user, auth_cookies):
    # 柱から柱へ架かる大梁と、何にも触れない大梁（旧版の SQL は内部結合のため、これに印を付けなかった）
    project, _ = await _seed(async_db_session, test_organization, test_user, [
        _column("C1", 0.0, 0.0), _column("C2", 6.0, 0.0), _girder("G1", 0.3, 5.7, 0.0),
        _girder("G9", 20.3, 25.7, 30.0)])
    response = await _validate(client, project, auth_cookies)
    assert response.status_code == 200, response.text
    body = response.json()
    keys = [item["key"] for item in body["items"]]
    assert "connectivity_floating" in keys
    floating = next(item for item in body["items"] if item["key"] == "connectivity_floating")
    assert "G9" in floating["evidence"] and "G1" not in floating["evidence"]
    assert body["open"] >= 1
    assert body["not_checked"] == []
    assert {c["watch"] for c in body["checks"]} >= {"connectivity_beams", "beam_framing"}


async def test_framed_girders_are_normal(client, async_db_session, test_organization, test_user, auth_cookies):
    project, _ = await _seed(async_db_session, test_organization, test_user, [
        _column("C1", 0.0, 0.0), _column("C2", 6.0, 0.0), _girder("G1", 0.3, 5.7, 0.0)])
    body = (await _validate(client, project, auth_cookies)).json()
    assert [i for i in body["items"] if i["kind"] == "connectivity"] == []
    assert body["not_checked"] == []
    # 通り芯の表が無い案件では、架かり方の見張りは芯を比べられない。数に残す（黙って「正常」にしない）
    framing = [i for i in body["items"] if i["kind"] == "beam_framing"]
    assert body["open"] == sum(1 for i in body["items"] if not i["resolved"])
    assert all(i["state"] in ("unanswered", "stale", "auto", "notified", "answered") for i in framing)


async def test_a_watch_that_could_not_run_is_not_reported_as_normal(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch):
    import src.services.watches.service as service

    def broken(*args, **kwargs):
        raise RuntimeError("壊れた見張り")

    monkeypatch.setattr(service, "connectivity", broken)
    project, _ = await _seed(async_db_session, test_organization, test_user, [
        _column("C1", 0.0, 0.0), _column("C2", 6.0, 0.0), _girder("G1", 0.3, 5.7, 0.0)])
    body = (await _validate(client, project, auth_cookies)).json()
    assert [n["watch"] for n in body["not_checked"]] == ["connectivity"]
    assert body["not_checked"][0]["label"] == "つながり"


async def test_old_support_marks_of_this_project_are_cleared_others_kept(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """旧版のボタンが付けた「Insufficient supports」の印（判定に穴があった）は、この案件の分だけ外す。
    ほかの理由の印・ほかの案件の印は触らない"""
    db = async_db_session
    project, rows = await _seed(db, test_organization, test_user, [
        _column("C1", 0.0, 0.0), _column("C2", 6.0, 0.0), _girder("G1", 0.3, 5.7, 0.0),
        _girder("G2", 0.3, 5.7, 3.0)])
    other, others = await _seed(db, test_organization, test_user, [_girder("G1", 0.3, 5.7, 0.0)])
    g1, g2, og = rows[2].id, rows[3].id, others[0].id
    await db.execute(text("UPDATE members SET integrity_status='INVALID', integrity_message='Insufficient supports' "
                          "WHERE id IN (:a, :c)"), {"a": str(g1), "c": str(og)})
    await db.execute(text("UPDATE members SET integrity_status='WARNING', integrity_message='別の理由' WHERE id = :b"),
                     {"b": str(g2)})
    await db.commit()
    body = (await _validate(client, project, auth_cookies)).json()
    assert body["cleared_old_marks"] == 1
    status = {r.id: (r.integrity_status, r.integrity_message) for r in (await db.execute(text(
        "SELECT id, integrity_status, integrity_message FROM members WHERE id IN (:a, :b, :c)"),
        {"a": str(g1), "b": str(g2), "c": str(og)})).fetchall()}
    assert status[g1] == ("VALID", None)
    assert status[g2] == ("WARNING", "別の理由")
    assert status[og] == ("INVALID", "Insufficient supports")
