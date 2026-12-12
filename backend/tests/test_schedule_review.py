"""取込み後の断面照合。人が見た差分だけを、同じ案件へ一度だけ反映する。"""
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from src.core.security import create_access_token
from src.db.models import Floor, Member, MemberSchedule, OperationLog, Project, User
from src.services.member_schedule_service import MemberScheduleService


@pytest.fixture
async def floor(async_db_session, test_organization, test_user):
    project = Project(id=uuid4(), name="後から断面を追加", organization_id=test_organization.id,
                      created_by=test_user.id)
    floor = Floor(id=uuid4(), project=project, name="２Ｆ", elevation=3)
    async_db_session.add(floor)
    await async_db_session.commit()
    return floor


def _member(floor, name="C1", kind="COL", **kwargs):
    defaults = dict(width=0, depth=0, height=3, source_page=5,
                    ai_extracted={"plan_read": {"name": name}, "height_source": "declared"})
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind, **{**defaults, **kwargs})


def _section(floor, symbol="C1", kind="COL", scope="共通", width=0.5, depth=0.6):
    return MemberSchedule(project_id=floor.project_id, symbol=symbol, member_type=kind,
                          floor_scope=scope, width=width, depth=depth, source_page=2)


def _path(floor):
    return f"/api/projects/{floor.project_id}/schedules/review"


async def _preview(client, floor):
    response = await client.get(_path(floor))
    assert response.status_code == 200, response.text
    return {row["id"]: row for row in response.json()["items"]}


def _body(rows):
    return {"selected": {mid: row["token"] for mid, row in rows.items() if row["token"]}}


async def test_late_list_and_edit_are_reviewed_logged_and_reversible_to_common(
        real_client, auth_cookies, async_db_session, floor, test_user):
    db = async_db_session
    client = real_client
    client.cookies.update(auth_cookies)
    column = _member(floor, name="Ｃ-1")
    db.add(column)
    await db.commit()
    mid = str(column.id)
    assert (await _preview(client, floor))[mid]["status"] == "missing"
    common = _section(floor)
    exact = _section(floor, scope="2F", width=0.75)
    db.add_all([common, exact])
    await db.commit()
    rows = await _preview(client, floor)
    assert rows[mid]["scope"] == "2F"
    assert rows[mid]["changes"] == {"width": 0.75, "depth": 0.6}
    await db.refresh(column)
    assert column.width == 0
    body = _body(rows)
    response = await client.post(_path(floor), json=body)
    assert response.status_code == 200, response.text
    assert response.json()["applied"] == 1
    assert await _preview(client, floor) == {}
    retry = await client.post(_path(floor), json=body)
    assert retry.status_code == 409
    await db.refresh(column)
    assert (column.width, column.depth, column.height) == (0.75, 0.6, 3)
    assert column.needs_review and not column.is_confirmed
    assert column.ai_extracted["plan_read"]["name"] == "Ｃ-1"
    assert column.ai_extracted["schedule_evidence"]["id"] == str(exact.id)
    assert column.ai_extracted["schedule_scope_source"] == "floor"
    assert column.properties["value_contract"]
    assert await db.scalar(select(Project.calculation_stale_at).where(Project.id == floor.project_id))
    entry = (await db.scalars(select(OperationLog).where(OperationLog.target_id == column.id))).one()
    assert entry.old_value["width"] == 0 and entry.new_value["width"] == 0.75
    assert entry.new_value["schedule_evidence"]["id"] == str(exact.id)
    assert "ai_extracted" not in entry.new_value
    assert entry.user_id == test_user.id

    exact.width = 0.8
    await db.commit()
    assert (await _preview(client, floor))[mid]["changes"] == {"width": 0.8}
    await db.delete(exact)
    await db.commit()
    rows = await _preview(client, floor)
    assert rows[mid]["scope"] == "共通"
    assert rows[mid]["changes"] == {"width": 0.5}
    assert (await client.post(_path(floor), json=_body(rows))).status_code == 200
    await db.delete(common)
    await db.commit()
    assert (await _preview(client, floor))[mid]["status"] == "missing"
    await db.refresh(column)
    assert column.width == 0.5


async def test_protect_manual_confirmed_locked_and_report_conflicts(
        real_client, auth_cookies, async_db_session, floor):
    client = real_client
    client.cookies.update(auth_cookies)
    protected = [_member(floor, **flags) for flags in (
        {"is_confirmed": True}, {"is_locked": True}, {"is_locked_by_approval": True},
        {"properties": {"human_modified": True}},
    )]
    ignored = [_member(floor, ai_extracted=None), _member(floor, is_deleted=True),
               _member(floor, properties={"dxf_import": {"layer": "柱"}})]
    steel, wrong, other, incomplete = [_member(floor, name) for name in ("C2", "C3", "C4", "C5")]
    async_db_session.add_all([
        *protected, *ignored, steel, wrong, other, incomplete, _section(floor),
        _section(floor, "C2", "STL"), _section(floor, "C3", "GIR"),
        _section(floor, "C4", scope="3F"), _section(floor, "C5", depth=None),
    ])
    await async_db_session.commit()
    rows = await _preview(client, floor)
    assert all(rows[str(m.id)]["status"] == "protected" for m in protected)
    assert all(str(m.id) not in rows for m in ignored)
    assert rows[str(steel.id)]["status"] == "steel"
    assert rows[str(steel.id)]["scope"] == "共通"
    assert rows[str(wrong.id)]["status"] == "conflict"
    assert "3F" in rows[str(other.id)]["message"]
    assert rows[str(incomplete.id)]["status"] == "missing"
    assert not any(row["token"] for row in rows.values())
    forged = {"selected": {str(m.id): "a" * 64 for m in protected + ignored + [steel]}}
    assert (await client.post(_path(floor), json=forged)).status_code == 409
    await async_db_session.refresh(steel)
    assert not steel.is_deleted and steel.width == 0


async def test_edited_list_or_concurrent_confirmation_rejects_entire_selection(
        real_client, auth_cookies, async_db_session, floor, other_auth_cookies):
    client = real_client
    client.cookies.update(auth_cookies)
    db = async_db_session
    first, second = _member(floor), _member(floor, "C2")
    section = _section(floor)
    db.add_all([first, second, section, _section(floor, "C2")])
    await db.commit()
    body = _body(await _preview(client, floor))
    section.width = 0.67
    await db.commit()
    assert (await client.post(_path(floor), json=body)).status_code == 409
    body = _body(await _preview(client, floor))
    second.is_confirmed = True
    await db.commit()
    assert (await client.post(_path(floor), json=body)).status_code == 409
    await db.refresh(first)
    assert first.width == 0
    assert not (await db.scalars(select(OperationLog))).all()
    client.cookies.update(other_auth_cookies)
    assert (await client.get(_path(floor))).status_code == 404
    assert (await client.post(_path(floor), json=body)).status_code == 404
    client.cookies.update(auth_cookies)
    project = await db.get(Project, floor.project_id)
    project.settings = {"status": "approved"}
    await db.commit()
    assert (await client.post(_path(floor), json=body)).status_code == 409
    assert not (await client.get(_path(floor))).json()["can_apply"]


async def test_section_axes_span_and_review_only_shapes(real_client, auth_cookies, async_db_session, floor):
    client = real_client
    client.cookies.update(auth_cookies)
    beam = _member(floor, "G1", "GIR", width=7.5, height=0, ai_extracted={
        "input_evidence": {"placement": {"direction": "X"}}, "height_source": "missing"})
    wall = _member(floor, "W1", "WAL", depth=6)
    slab = _member(floor, "S1", "SLB", width=4, depth=5, height=0)
    top = _member(floor, "S1", "SLB", width=4, depth=5, height=0.3,
                  ai_extracted={"level_source": "floor_top"})
    async_db_session.add_all([
        beam, wall, slab, top, _section(floor, "G1", "BEM", width=0.4, depth=0.7),
        _section(floor, "W1", "WAL", width=0.2, depth=None),
        _section(floor, "S1", "SLB", width=0.15, depth=None),
    ])
    await async_db_session.commit()
    rows = await _preview(client, floor)
    assert not rows[str(top.id)]["token"]
    assert rows[str(beam.id)]["changes"] == {"type": "BEM", "depth": 0.4, "height": 0.7}
    assert rows[str(wall.id)]["changes"] == {"width": 0.2}
    assert rows[str(slab.id)]["changes"] == {"height": 0.15}
    result = await client.post(_path(floor), json=_body(rows))
    assert result.status_code == 200, result.text
    assert result.json()["applied"] == 3
    for m in (beam, wall, slab, top):
        await async_db_session.refresh(m)
    assert (beam.width, beam.depth, beam.height, beam.type) == (7.5, 0.4, 0.7, "BEM")
    assert wall.depth == 6 and slab.width == 4 and slab.depth == 5
    assert top.height == 0.3


async def test_edit_after_plan_manual_wins_late_import_and_stale_edit(
        real_client, auth_cookies, async_db_session, floor):
    client = real_client
    client.cookies.update(auth_cookies)
    db = async_db_session
    column = _member(floor)
    db.add_all([column, _section(floor)])
    await db.commit()
    url = f"/api/projects/{floor.project_id}/schedules"
    original = (await client.get(url)).json()["schedules"][0]
    edit = url + "/" + original["id"]
    body = {"width_mm": 655, "expected_updated_at": original["updated_at"]}
    updated = await client.put(edit, json=body)
    assert updated.status_code == 200, updated.text
    assert updated.json()["is_manual"]
    stale = await client.put(edit, json={**body, "width_mm": 700})
    assert stale.status_code == 409
    extracted = [{"symbol": "C1", "member_type": "COL", "width_mm": 200, "depth_mm": 300}]
    result = await MemberScheduleService.save_extracted(db, floor.project_id, extracted)
    assert result["skipped_manual"] == 1
    rows = await _preview(client, floor)
    assert rows[str(column.id)]["changes"]["width"] == 0.655
    await db.refresh(column)
    assert column.width == 0
    project = await db.get(Project, floor.project_id)
    project.settings = {"status": "approved"}
    await db.commit()
    with pytest.raises(HTTPException) as exc:
        await MemberScheduleService.save_extracted(db, floor.project_id, extracted)
    assert exc.value.status_code == 409


async def test_viewer_cannot_apply_and_excessive_dimensions_are_not_offered(
        real_client, async_db_session, floor, test_organization):
    client = real_client
    viewer = User(id=uuid4(), organization_id=test_organization.id, role="viewer",
                  email=f"viewer-{uuid4()}@example.com", full_name="閲覧", hashed_password="x")
    normal = _member(floor)
    huge = _member(floor, name="C2")
    async_db_session.add_all([viewer, normal, huge, _section(floor), _section(floor, "C2", width=9)])
    await async_db_session.commit()
    token = create_access_token(user_id=viewer.id, organization_id=viewer.organization_id, role=viewer.role)
    client.cookies.update({"access_token": token})
    assert not (await client.get(_path(floor))).json()["can_apply"]
    rows = await _preview(client, floor)
    assert rows[str(huge.id)]["status"] == "conflict" and not rows[str(huge.id)]["token"]
    assert rows[str(normal.id)]["token"]
    assert (await client.post(_path(floor), json=_body(rows))).status_code == 403
    await async_db_session.refresh(normal)
    assert normal.width == 0


async def test_import_waits_for_project_lock_and_refreshes_previously_loaded_row(
        async_db_session, async_session_factory, floor):
    editor = async_db_session
    section = _section(floor)
    editor.add(section)
    await editor.commit()
    pid = floor.project_id
    extraction = [{"symbol": "C1", "member_type": "COL", "width_mm": 400, "depth_mm": 400}]
    async with async_session_factory() as importer:
        await MemberScheduleService.lock_project(editor, pid)
        # 行をまだ編集していなくても、先に案件を確保した側を待つ。
        await importer.execute(text("SET LOCAL lock_timeout = '300ms'"))
        with pytest.raises(DBAPIError) as exc:
            await MemberScheduleService.save_extracted(importer, pid, extraction)
        assert exc.value.orig.sqlstate == "55P03"
        await importer.rollback()
        stale = await importer.get(MemberSchedule, section.id)
        section.width, section.is_manual = 0.75, True
        await editor.commit()
        assert stale.width == 0.5 and not stale.is_manual
        result = await MemberScheduleService.save_extracted(importer, pid, extraction)
        assert result["skipped_manual"] == 1
        await editor.refresh(section)
        assert section.width == 0.75 and section.is_manual
