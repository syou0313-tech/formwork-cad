"""Synthetic persisted evidence gates through HTTP, PostgreSQL and real exports.

Only run in the exact-name-guarded dedicated database via the stage runner.
The opposite-axis F2 examples are synthetic, never customer member quantities.
Independent side areas: 2 * (.8 + 1.6) * .45 = 2.16 m2 each;
independent volumes: .8 * 1.6 * .45 = .576 m3 each. No bottom is adopted.
"""

import csv
from copy import deepcopy
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from pypdf import PdfReader
import pytest
import pytest_asyncio
from openpyxl import load_workbook
from sqlalchemy import text

from src.api.deps import get_db
from src.db.models import CalculationReason, Drawing, Floor, Member, Project
from src.main import app


@pytest_asyncio.fixture
async def client(client, async_session_factory):
    """Use production request lifetime, not the shared ORM identity map fixture.

    Parent client still configures background geometry to the same guarded DB.
    Each request closes its independent session, rolling back failures exactly
    like src.api.deps.get_db. This also exercises true persistence on reload.
    """
    previous = app.dependency_overrides[get_db]

    async def isolated_request_session():
        async with async_session_factory() as session:
            try:
                yield session
            finally:
                await session.close()

    app.dependency_overrides[get_db] = isolated_request_session
    yield client
    app.dependency_overrides[get_db] = previous


def _review():
    return {
        "basis": "design",
        "note": "Synthetic original plan checked",
        "dimensions_checked": True,
        "position_checked": True,
        "level_reference": "center",
        "level_value_m": 0.225,
        "level_datum": "floor",
    }


@pytest_asyncio.fixture
async def evidence_project(async_db_session, test_organization, test_user):
    p = Project(
        id=uuid4(),
        name="Synthetic opposite-axis F2 evidence",
        organization_id=test_organization.id,
        created_by=test_user.id,
        quantity_basis="design",
        settings={"status": "draft", "preserved_marker": "keep"},
    )
    f = Floor(id=uuid4(), project_id=p.id, name="1F", elevation=0, story_height=3)
    d = Drawing(
        id=uuid4(),
        project_id=p.id,
        filename="synthetic-evidence.pdf",
        mime="application/pdf",
        size_bytes=1,
        page_count=2,
        path="/unused/synthetic-input-evidence.pdf",
        content_sha256="a" * 64,
        page_roles=[
            {"page": 1, "role": "FLOOR_PLAN", "ok": True},
            {"page": 2, "role": "DETAIL", "ok": True},
        ],
    )
    db = async_db_session
    db.add(p)
    await db.flush()
    db.add_all([f, d])
    await db.flush()
    members = []
    for i, (width, depth) in enumerate(((0.8, 1.6), (1.6, 0.8))):
        m = Member(
            id=uuid4(),
            floor_id=f.id,
            type="FND",
            name=f"SYNTHETIC-F2-{i + 1}",
            width=width,
            depth=depth,
            height=0.45,
            pos_x=10.0 * i,
            pos_y=0,
            pos_z=0.225,
            offset_x=10.0 * i,
            offset_y=0.0,
            offset_z=0.225,
            source_drawing_id=d.id,
            source_page=1,
            source_bbox=[0.1 + i * 0.3, 0.1, 0.2 + i * 0.3, 0.2],
            formwork_area=2.16,
            formwork_area_sfcgal=2.16,
            concrete_volume=0.576,
            is_confirmed=True,
            needs_review=True,
            confidence_score=0.99,
            properties={"input_review": _review()},
            ai_extracted={
                "plan_read": {"name": "SYNTHETIC-F2", "width": 1.6, "depth": 1.6},
                "input_evidence": {
                    "version": 1,
                    "unresolved_fields": ["tile.input_evidence", "dimension_candidates.truncated"],
                },
            },
        )
        members.append(m)
        db.add(m)
    await db.flush()
    for m in members:
        db.add(
            CalculationReason(
                id=uuid4(),
                project_id=p.id,
                member_id=m.id,
                calculation_type="formwork",
                rule_applied="Independent synthetic side area",
                input_values={"gross_area": 2.16, "deduction": 0, "net_area": 2.16},
                output_value=2.16,
                reasoning="2 * (.8 + 1.6) * .45 sides; .8 * 1.6 * .45 volume. Synthetic only.",
            )
        )
    await db.commit()
    return SimpleNamespace(
        project=SimpleNamespace(
            id=p.id, organization_id=p.organization_id, created_by=p.created_by
        ),
        floor=SimpleNamespace(id=f.id),
        drawing=SimpleNamespace(id=d.id, path=d.path),
        members=[SimpleNamespace(id=m.id, name=m.name, db_member=m) for m in members],
    )


async def _state(db, pid):
    row = await db.execute(
        text("""
        SELECT (SELECT to_jsonb(p) || jsonb_build_object('_xmin',p.xmin::text)
                  FROM projects p WHERE p.id=:pid) AS project,
               (SELECT COALESCE(jsonb_agg(jsonb_build_object('row',m::text,'_xmin',m.xmin::text)
                        ORDER BY m.id),'[]'::jsonb) FROM members m JOIN floors f ON f.id=m.floor_id
                  WHERE f.project_id=:pid) AS members,
               (SELECT COALESCE(jsonb_agg(to_jsonb(d) ORDER BY d.id),'[]'::jsonb)
                  FROM drawings d WHERE d.project_id=:pid) AS drawings,
               (SELECT COALESCE(jsonb_agg(to_jsonb(r) ORDER BY r.id),'[]'::jsonb)
                  FROM calculation_reasons r WHERE r.project_id=:pid) AS reasons,
               (SELECT COALESCE(jsonb_agg(to_jsonb(h) ORDER BY h.id),'[]'::jsonb)
                  FROM calculation_histories h WHERE h.project_id=:pid) AS histories,
               (SELECT COALESCE(jsonb_agg(to_jsonb(l) ORDER BY l.seq),'[]'::jsonb)
                  FROM operation_logs l WHERE l.project_id=:pid) AS logs
    """),
        {"pid": pid},
    )
    return deepcopy(dict(row.mappings().one()))


async def _get(client, cookies, url):
    r = await client.get(url, cookies=cookies)
    assert r.status_code == 200, r.text
    return r.json()


async def _member(client, cookies, member):
    return await _get(client, cookies, f"/api/members/{member.id}")


def _resolution_body(row, issues=None, *, confirm=False):
    issues = row["input_status"]["evidence_review"]["issues"] if issues is None else issues
    return {
        "changes": {},
        "expected": {},
        "confirm_input": confirm,
        "expected_input_fingerprint": row["input_status"]["input_fingerprint"],
        "evidence_resolutions": [
            {
                "issue_id": issue["id"],
                "note": f"Synthetic original checked for {issue['code']}: {row['name']} is "
                f"{row['width']} m on X and {row['depth']} m on Y, height .45 m.",
                "source_drawing_id": row["source_drawing_id"],
                "source_page": row["source_page"],
            }
            for issue in issues
        ],
    }


async def _patch(client, cookies, member, body, status=200):
    r = await client.patch(f"/api/members/{member.id}", cookies=cookies, json=body)
    assert r.status_code == status, r.text
    return r.json()


async def _resolve(client, cookies, member):
    row = await _member(client, cookies, member)
    return await _patch(client, cookies, member, _resolution_body(row, confirm=True))


def _put_body(row, **changes):
    keys = (
        "type",
        "name",
        "width",
        "depth",
        "height",
        "pos_x",
        "pos_y",
        "pos_z",
        "properties",
        "source_drawing_id",
        "source_page",
        "source_bbox",
    )
    return {**{k: deepcopy(row[k]) for k in keys}, **changes}


@pytest.mark.parametrize("route", ["patch", "put", "bulk", "batch"])
async def test_generic_confirmation_cannot_clear_unresolved_and_is_atomic(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
    route,
):
    c = evidence_project
    m = c.members[0]
    row = await _member(client, auth_cookies, m)
    assert row["input_status"]["quantity_blocking"]
    assert not row["input_status"]["can_confirm"] and not row["is_confirmed"]
    before = await _state(async_db_session, c.project.id)
    base = {
        "changes": {},
        "expected": {},
        "confirm_input": True,
        "expected_input_fingerprint": row["input_status"]["input_fingerprint"],
    }
    if route == "patch":
        r = await client.patch(f"/api/members/{m.id}", cookies=auth_cookies, json=base)
    elif route == "put":
        r = await client.put(
            f"/api/members/{m.id}", cookies=auth_cookies, json=_put_body(row, confirm_input=True)
        )
    elif route == "bulk":
        r = await client.patch(
            f"/api/floors/{c.floor.id}/members/bulk-update",
            cookies=auth_cookies,
            json={"member_ids": [str(x.id) for x in c.members], "updates": {"confirm_input": True}},
        )
    else:
        first = c.members[1]
        r = await client.patch(
            f"/api/floors/{c.floor.id}/members/batch",
            cookies=auth_cookies,
            json={
                "items": [
                    {
                        "member_id": str(first.id),
                        "changes": {"name": "MUST ROLLBACK"},
                        "expected": {"name": first.name},
                    },
                    {"member_id": str(m.id), **base},
                ]
            },
        )
    assert r.status_code == 422, r.text
    assert await _state(async_db_session, c.project.id) == before


async def test_save_then_partial_then_full_resolution_is_persisted_and_raw_unchanged(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
    async_session_factory,
    test_user,
):
    c, m = evidence_project, evidence_project.members[0]
    reviewer_id = str(test_user.id)
    original = await _member(client, auth_cookies, m)
    raw = deepcopy(original["ai_extracted"])
    saved = await _patch(
        client, auth_cookies, m, {"changes": {"width": 0.81}, "expected": {"width": 0.8}}
    )
    assert saved["width"] == 0.81 and not saved["is_confirmed"]
    assert saved["input_status"]["quantity_blocking"]
    issues = saved["input_status"]["evidence_review"]["issues"]
    assert len(issues) >= 2
    partial = await _patch(client, auth_cookies, m, _resolution_body(saved, issues[:1]))
    assert partial["input_status"]["evidence_review"]["pending_count"] == len(issues) - 1
    assert partial["input_status"]["quantity_blocking"] and not partial["is_confirmed"]
    reloaded = await _member(client, auth_cookies, m)
    assert reloaded["input_status"] == partial["input_status"]
    pending = [
        i for i in reloaded["input_status"]["evidence_review"]["issues"] if not i["resolved"]
    ]
    final = await _patch(client, auth_cookies, m, _resolution_body(reloaded, pending, confirm=True))
    assert final["is_confirmed"] and final["input_status"]["is_confirmed"]
    assert not final["input_status"]["quantity_blocking"]
    assert final["input_status"]["evidence_review"]["pending_count"] == 0
    assert final["ai_extracted"] == raw
    async with async_session_factory() as db:
        stored = await db.get(Member, m.id)
        assert stored.ai_extracted == raw
        resolutions = stored.properties["input_evidence_resolutions"]
        assert len(resolutions) == len(issues)
        assert all(reviewer_id in str(v) for v in resolutions.values())
    project = await _get(client, auth_cookies, f"/api/projects/{c.project.id}")
    member = next(r for f in project["floors"] for r in f["members"] if r["id"] == str(m.id))
    listing = await _get(client, auth_cookies, f"/api/floors/{c.floor.id}/members")
    listed = next(r for r in listing["members"] if r["id"] == str(m.id))
    assert member["input_status"] == listed["input_status"] == final["input_status"]


@pytest.mark.parametrize(
    "bad",
    [
        "missing_fingerprint",
        "blank_note",
        "missing_source",
        "wrong_page",
        "unknown_issue",
        "duplicate_issue",
        "boolean_page",
        "same_input",
    ],
)
async def test_resolution_requires_saved_context_item_source_and_explanation(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
    bad,
):
    c, m = evidence_project, evidence_project.members[0]
    row = await _member(client, auth_cookies, m)
    body = _resolution_body(row)
    if bad == "missing_fingerprint":
        body.pop("expected_input_fingerprint")
    elif bad == "blank_note":
        body["evidence_resolutions"][0]["note"] = "  "
    elif bad == "missing_source":
        body["evidence_resolutions"][0].pop("source_drawing_id")
    elif bad == "wrong_page":
        body["evidence_resolutions"][0]["source_page"] = 2
    elif bad == "unknown_issue":
        body["evidence_resolutions"][0]["issue_id"] = "forged-issue"
    elif bad == "duplicate_issue":
        body["evidence_resolutions"].append(deepcopy(body["evidence_resolutions"][0]))
    elif bad == "boolean_page":
        body["evidence_resolutions"][0]["source_page"] = True
    else:
        body.update(changes={"width": row["width"]}, expected={"width": row["width"]})
    before = await _state(async_db_session, c.project.id)
    await _patch(client, auth_cookies, m, body, 422)
    assert await _state(async_db_session, c.project.id) == before


@pytest.mark.parametrize("route", ["patch", "put", "create"])
async def test_forged_server_resolution_properties_are_rejected(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
    route,
):
    c, m = evidence_project, evidence_project.members[0]
    row = await _member(client, auth_cookies, m)
    forged = {
        "made-up": {
            "context_fingerprint": row["input_status"]["input_fingerprint"],
            "note": "forged",
            "resolved": True,
        }
    }
    before = await _state(async_db_session, c.project.id)
    if route == "patch":
        r = await client.patch(
            f"/api/members/{m.id}",
            cookies=auth_cookies,
            json={
                "changes": {"properties": {"input_evidence_resolutions": forged}},
                "expected": {"properties": {"input_evidence_resolutions": None}},
            },
        )
    else:
        body = _put_body(
            row, properties={**row["properties"], "input_evidence_resolutions": forged}
        )
        if route == "create":
            r = await client.post(
                f"/api/floors/{c.floor.id}/members", cookies=auth_cookies, json=body
            )
        else:
            r = await client.put(f"/api/members/{m.id}", cookies=auth_cookies, json=body)
    assert r.status_code == 422, r.text
    assert await _state(async_db_session, c.project.id) == before


async def test_resolution_batch_rolls_back_earlier_valid_item_on_later_invalid_item(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
):
    c = evidence_project
    rows = [await _member(client, auth_cookies, m) for m in c.members]
    items = [{"member_id": row["id"], **_resolution_body(row, confirm=True)} for row in rows]
    items[1]["evidence_resolutions"][0]["note"] = ""
    before = await _state(async_db_session, c.project.id)
    r = await client.patch(
        f"/api/floors/{c.floor.id}/members/batch", cookies=auth_cookies, json={"items": items}
    )
    assert r.status_code == 422, r.text
    assert await _state(async_db_session, c.project.id) == before


@pytest.mark.parametrize(
    "change", ["dimension", "name", "position", "page", "drawing_content", "raw_reference"]
)
async def test_changed_saved_context_invalidates_resolution_and_rejects_stale_409(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
    change,
):
    c, m = evidence_project, evidence_project.members[0]
    resolved = await _resolve(client, auth_cookies, m)
    stale = _resolution_body(resolved, confirm=True)
    db = async_db_session
    if change in {"drawing_content", "raw_reference"}:
        if change == "drawing_content":
            await db.execute(
                text("UPDATE drawings SET content_sha256=:sha WHERE id=:id"),
                {"sha": "b" * 64, "id": c.drawing.id},
            )
        else:
            raw = deepcopy(resolved["ai_extracted"])
            raw["schedule_evidence"] = {"reference": "Different synthetic section"}
            await db.execute(
                text("UPDATE members SET ai_extracted=CAST(:raw AS jsonb) WHERE id=:id"),
                {"raw": __import__("json").dumps(raw), "id": m.id},
            )
        await db.commit()
        db.expire_all()
    else:
        field, value = {
            "dimension": ("width", 0.81),
            "name": ("name", "SYNTHETIC-F2-CHANGED"),
            "position": ("pos_x", 1.0),
            "page": ("source_page", 2),
        }[change]
        await _patch(
            client,
            auth_cookies,
            m,
            {"changes": {field: value}, "expected": {field: resolved[field]}},
        )
    current = await _member(client, auth_cookies, m)
    assert current["input_status"]["quantity_blocking"] and not current["is_confirmed"]
    assert current["input_status"]["evidence_review"]["pending_count"] >= 2
    assert any(i["state"] == "stale" for i in current["input_status"]["evidence_review"]["issues"])
    before = await _state(db, c.project.id)
    await _patch(client, auth_cookies, m, stale, 409)
    assert await _state(db, c.project.id) == before


@pytest.mark.parametrize("invalid", ["foreign_drawing", "missing_hash", "invalid_page"])
async def test_source_ownership_and_identity_are_verified_at_registration(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
    invalid,
):
    c, m = evidence_project, evidence_project.members[0]
    db = async_db_session
    foreign = Project(
        id=uuid4(),
        name="Other synthetic project",
        organization_id=c.project.organization_id,
        created_by=c.project.created_by,
    )
    db.add(foreign)
    await db.flush()
    foreign_drawing = Drawing(
        id=uuid4(),
        project_id=foreign.id,
        filename="synthetic-other.pdf",
        mime="application/pdf",
        size_bytes=1,
        page_count=1,
        path="/unused/synthetic-other.pdf",
        content_sha256="c" * 64,
    )
    db.add(foreign_drawing)
    await db.commit()
    if invalid == "foreign_drawing":
        await db.execute(
            text("UPDATE members SET source_drawing_id=:drawing WHERE id=:id"),
            {"drawing": foreign_drawing.id, "id": m.id},
        )
    elif invalid == "missing_hash":
        await db.execute(
            text("UPDATE drawings SET content_sha256=NULL WHERE id=:id"), {"id": c.drawing.id}
        )
    else:
        await db.execute(text("UPDATE members SET source_page=99 WHERE id=:id"), {"id": m.id})
    await db.commit()
    db.expire_all()
    current = await _member(client, auth_cookies, m)
    before = await _state(db, c.project.id)
    await _patch(
        client,
        auth_cookies,
        m,
        _resolution_body(current, confirm=True),
        404 if invalid == "foreign_drawing" else 422,
    )
    assert await _state(db, c.project.id) == before


async def test_deleted_source_keeps_raw_evidence_but_invalidates_saved_resolution(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
):
    c, m = evidence_project, evidence_project.members[0]
    resolved = await _resolve(client, auth_cookies, m)
    assert not Path(c.drawing.path).exists() and not Path(c.drawing.path).parent.exists()
    r = await client.delete(
        f"/api/projects/{c.project.id}/drawings/{c.drawing.id}", cookies=auth_cookies
    )
    assert r.status_code == 200, r.text
    current = await _member(client, auth_cookies, m)
    assert current["source_drawing_id"] is None
    assert current["ai_extracted"] == resolved["ai_extracted"]
    assert current["input_status"]["quantity_blocking"] and not current["is_confirmed"]
    before = await _state(async_db_session, c.project.id)
    await _patch(client, auth_cookies, m, _resolution_body(resolved), 409)
    assert await _state(async_db_session, c.project.id) == before


async def _assert_provisional_surfaces(client, cookies, c, *, stale=False):
    """未解決の部材と同じ階の部材は、保存された値を仮の値として合計に入れ、仮の印を付けて確定にしない
    （2026-11-29 板 T-X0 の (2)。前は合計 0・全部が対象外だった）"""
    base = f"/api/projects/{c.project.id}"
    detail = await _get(client, cookies, base + "/calculation")
    listing = await _get(client, cookies, "/api/projects")
    listed = next(p for p in listing["projects"] if p["id"] == str(c.project.id))
    preview = await _get(client, cookies, base + "/export/internal-breakdown/rows")
    bottom = await _get(client, cookies, base + "/quantities/bottom-formwork")
    assert detail["total_formwork_area"] == preview["total_formwork"] == listed["total_formwork_area"] == 4.32
    assert detail["total_concrete_volume"] == listed["total_concrete_volume"] == 1.152
    assert detail["completion"]["status"] == "partial"
    # 答えを登録した後は入力が変わったので「要再計算」が先に出る（どちらも確定ではない）
    assert listed["calculation_status"] == ("outdated" if stale else "partial")
    assert detail["completion"]["excluded_count"] == 0
    assert detail["completion"]["provisional_count"] == 2
    assert detail["completion"] == listed["completion"] == preview["completion"]
    assert preview["report_notice"]["is_partial"] and preview["report_notice"]["is_draft"]
    assert "仮の数量を含む部材 2件（確かめ待ち・確定ではありません）" in preview["report_notice"]["notice"]
    assert all(
        r["calculation_status"] == "provisional" and not r["calculation_errors"] and r["provisional_reasons"]
        for r in detail["details"]
    )
    # 底受けは未解決として外さない（この合成の案件には形の計算の底の内訳が無いので、値は内訳の無い行として出る）
    assert bottom["summary"]["member_count"] == 2
    assert all(
        "INPUT_EVIDENCE_UNRESOLVED" not in r["bottom_formwork"]["reason_codes"] for r in bottom["rows"]
    )
    assert bottom["summary"]["provisional_count"] == sum(r["provisional"] for r in bottom["rows"])
    return detail


@pytest.mark.parametrize("held", ["none", "locked", "frozen"])
async def test_common_reads_mark_unresolved_as_provisional_and_preserve_held_database_rows(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
    held,
):
    c = evidence_project
    if held != "none":
        for m in c.members:
            m.db_member.is_locked = held == "locked"
            m.db_member.is_locked_by_approval = held == "frozen"
            m.db_member.pre_approval_formwork_area = 1.23
            m.db_member.pre_approval_formwork_area_sfcgal = 1.23
        await async_db_session.commit()
    before = await _state(async_db_session, c.project.id)
    await _assert_provisional_surfaces(client, auth_cookies, c)
    assert await _state(async_db_session, c.project.id) == before


@pytest.mark.parametrize("held", ["locked", "frozen"])
async def test_recalculation_keeps_locked_or_frozen_values_as_provisional_without_rewriting_them(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
    held,
):
    c = evidence_project
    for m in c.members:
        m.db_member.is_locked = held == "locked"
        m.db_member.is_locked_by_approval = held == "frozen"
        m.db_member.pre_approval_formwork_area = 1.23
        m.db_member.pre_approval_formwork_area_sfcgal = 1.23
    await async_db_session.commit()
    before = await _state(async_db_session, c.project.id)
    r = await client.post(
        f"/api/projects/{c.project.id}/estimation/calculate", cookies=auth_cookies
    )
    assert r.status_code == 200, r.text
    data = r.json()
    # 固定・凍結した値を仮の値として合計に入れる（2026-11-29 板 T-X0 の (2)。前は合計 0・2 件とも対象外）
    assert (data["summary"]["total_formwork"], data["summary"]["total_concrete"]) == (4.32, 1.152)
    assert data["completion"]["status"] == "partial" and data["completion"]["excluded_count"] == 0
    assert data["completion"]["provisional_count"] == 2
    assert all(row["calculation_status"] == "provisional" and row["adopted_area"] == 2.16 for row in data["results"])
    after = await _state(async_db_session, c.project.id)
    assert after["members"] == before["members"]
    assert after["reasons"] == before["reasons"]


async def test_resolving_one_member_keeps_the_same_floor_contact_dependent_provisional(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
):
    c = evidence_project
    await _resolve(client, auth_cookies, c.members[0])
    before = await _state(async_db_session, c.project.id)
    await _assert_provisional_surfaces(client, auth_cookies, c, stale=True)
    assert await _state(async_db_session, c.project.id) == before


async def test_all_resolved_opposite_axes_recalculate_to_independent_values(
    client,
    auth_cookies,
    evidence_project,
):
    c = evidence_project
    for m in c.members:
        await _resolve(client, auth_cookies, m)
    r = await client.post(
        f"/api/projects/{c.project.id}/estimation/calculate", cookies=auth_cookies
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["summary"]["total_formwork"] == 4.32
    assert data["summary"]["total_concrete"] == 1.152
    assert data["completion"]["excluded_count"] == data["completion"]["unconfirmed_count"] == 0
    assert data["completion"]["provisional_count"] == 0
    for row in data["results"]:
        assert row["adopted_area"] == 2.16 and row["concrete_volume"] == 0.576
        assert row["calculation_status"] == "calculated"
    first, second = [await _member(client, auth_cookies, m) for m in c.members]
    assert (first["width"], first["depth"]) == (0.8, 1.6)
    assert (second["width"], second["depth"]) == (1.6, 0.8)


@pytest.mark.parametrize(
    "kind",
    [
        "csv",
        "excel",
        "pdf",
        "mlit/summary",
        "mlit/detail",
        "mlit/floor",
        "internal-breakdown",
        "audit-report",
    ],
)
async def test_actual_exports_carry_provisional_quantities_with_partial_notice_without_db_writes(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
    kind,
):
    c = evidence_project
    before = await _state(async_db_session, c.project.id)
    r = await client.get(f"/api/projects/{c.project.id}/export/{kind}", cookies=auth_cookies)
    assert r.status_code == 200, r.text
    if kind == "csv":
        rows = list(csv.DictReader(StringIO(r.content.decode("utf-8-sig"))))
        assert len(rows) == 2
        # 仮の値を刷る（2026-11-29 板 T-X0 の (2)。前は空欄）
        assert all(float(row["formwork_area"]) == 2.16 for row in rows)
        assert all(float(row["concrete_volume"]) == 0.576 for row in rows)
        content = "\n".join(" ".join(row.values()) for row in rows)
    elif kind in ("pdf", "audit-report"):
        assert r.content.startswith(b"%PDF-")
        doc = PdfReader(BytesIO(r.content))
        content = "\n".join(page.extract_text() for page in doc.pages)
    else:
        book = load_workbook(BytesIO(r.content), data_only=True)
        content = "\n".join(
            str(v) for sheet in book for row in sheet.values for v in row if v is not None
        )
        if kind == "excel":
            assert (book["Summary"]["B2"].value, book["Summary"]["B3"].value) == (4.32, 1.152)
    assert "未確定" in content or "計算済み小計" in content, content
    assert "SYNTHETIC-F2" in content, content
    assert "仮の数量" in content.replace("\n", ""), content
    assert await _state(async_db_session, c.project.id) == before


async def test_raw_ai_and_server_resolutions_cannot_be_cleared_or_transplanted(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
):
    c, m = evidence_project, evidence_project.members[0]
    resolved = await _resolve(client, auth_cookies, m)
    body = _put_body(resolved, ai_extracted={})
    echoed = await client.put(f"/api/members/{m.id}", cookies=auth_cookies, json=body)
    assert echoed.status_code == 200, echoed.text
    echoed = echoed.json()
    assert echoed["ai_extracted"] == resolved["ai_extracted"]
    assert (
        echoed["properties"]["input_evidence_resolutions"]
        == resolved["properties"]["input_evidence_resolutions"]
    )
    other = await _member(client, auth_cookies, c.members[1])
    before = await _state(async_db_session, c.project.id)
    for target, row, forged in (
        (m, echoed, {}),
        (c.members[1], other, resolved["properties"]["input_evidence_resolutions"]),
    ):
        await _patch(
            client,
            auth_cookies,
            target,
            {
                "changes": {"properties": {"input_evidence_resolutions": forged}},
                "expected": {
                    "properties": {
                        "input_evidence_resolutions": row["properties"].get(
                            "input_evidence_resolutions"
                        )
                    }
                },
            },
            422,
        )
        assert await _state(async_db_session, c.project.id) == before


async def test_confirmation_cannot_reuse_resolutions_while_changing_inputs_in_same_request(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
):
    c, m = evidence_project, evidence_project.members[0]
    resolved = await _resolve(client, auth_cookies, m)
    before = await _state(async_db_session, c.project.id)
    await _patch(
        client,
        auth_cookies,
        m,
        {
            "changes": {"width": 0.81},
            "expected": {"width": 0.8},
            "confirm_input": True,
            "expected_input_fingerprint": resolved["input_status"]["input_fingerprint"],
        },
        422,
    )
    assert await _state(async_db_session, c.project.id) == before


async def test_other_organization_cannot_read_or_resolve_member_evidence(
    client,
    auth_cookies,
    other_auth_cookies,
    evidence_project,
    async_db_session,
):
    c, m = evidence_project, evidence_project.members[0]
    row = await _member(client, auth_cookies, m)
    before = await _state(async_db_session, c.project.id)
    read = await client.get(f"/api/members/{m.id}", cookies=other_auth_cookies)
    assert read.status_code == 404, read.text
    write = await client.patch(
        f"/api/members/{m.id}", cookies=other_auth_cookies, json=_resolution_body(row, confirm=True)
    )
    assert write.status_code == 404, write.text
    assert await _state(async_db_session, c.project.id) == before


async def test_typed_only_level_evidence_confirmation_agrees_across_saved_readers(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
):
    c = evidence_project
    for m in c.members:
        m.db_member.ai_extracted = {
            "input_evidence": {
                "version": 1,
                "unresolved_fields": ["level.reference", "level.datum", "level.value_m"],
            }
        }
    await async_db_session.commit()
    for m in c.members:
        row = await _member(client, auth_cookies, m)
        assert not row["input_status"]["quantity_blocking"]
        assert all(
            i["resolution_kind"] == "typed_input"
            for i in row["input_status"]["evidence_review"]["issues"]
        )
        saved = await _patch(
            client,
            auth_cookies,
            m,
            {
                "changes": {},
                "expected": {},
                "confirm_input": True,
                "expected_input_fingerprint": row["input_status"]["input_fingerprint"],
            },
        )
        assert saved["input_status"]["is_confirmed"]
    before = await _state(async_db_session, c.project.id)
    for m in c.members:
        assert (await _member(client, auth_cookies, m))["input_status"]["is_confirmed"]
    project = await _get(client, auth_cookies, f"/api/projects/{c.project.id}")
    assert all(m["input_status"]["is_confirmed"] for f in project["floors"] for m in f["members"])
    detail = await _get(client, auth_cookies, f"/api/projects/{c.project.id}/calculation")
    assert detail["completion"]["unconfirmed_count"] == detail["completion"]["excluded_count"] == 0
    assert all(m["input_status"]["is_confirmed"] for m in detail["details"])
    scope = await _get(client, auth_cookies, f"/api/projects/{c.project.id}/calculation-scope")
    assert not any(i["code"] == "INPUT_REVIEW_REQUIRED" for i in scope["issues"])
    assert await _state(async_db_session, c.project.id) == before


async def test_partial_resolution_with_confirm_is_atomic_rejection(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
):
    c, m = evidence_project, evidence_project.members[0]
    row = await _member(client, auth_cookies, m)
    before = await _state(async_db_session, c.project.id)
    body = _resolution_body(row, row["input_status"]["evidence_review"]["issues"][:1], confirm=True)
    await _patch(client, auth_cookies, m, body, 422)
    assert await _state(async_db_session, c.project.id) == before


async def test_undo_of_dimension_edit_does_not_revive_original_evidence(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
):
    c, m = evidence_project, evidence_project.members[0]
    resolved = await _resolve(client, auth_cookies, m)
    await _patch(client, auth_cookies, m, {"changes": {"width": 0.81}, "expected": {"width": 0.8}})
    r = await client.post(
        f"/api/operation-logs/undo?project_id={c.project.id}", cookies=auth_cookies
    )
    assert r.status_code == 200 and r.json()["success"], r.text
    restored = await _member(client, auth_cookies, m)
    assert restored["width"] == 0.8
    assert restored["ai_extracted"] == resolved["ai_extracted"]
    assert not restored["is_confirmed"] and restored["input_status"]["quantity_blocking"]
    assert (
        restored["input_status"]["input_fingerprint"]
        != resolved["input_status"]["input_fingerprint"]
    )
    before = await _state(async_db_session, c.project.id)
    await _patch(client, auth_cookies, m, _resolution_body(resolved, confirm=True), 409)
    assert await _state(async_db_session, c.project.id) == before


async def test_grid_move_and_return_does_not_revive_original_evidence(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
):
    c, m = evidence_project, evidence_project.members[0]
    # Install only the existing production position triggers in the synthetic DB.
    # create_all intentionally does not install these; no real DB schema is touched.
    ddl = (Path(__file__).parents[1] / "src/db/triggers.sql").read_text(encoding="utf-8")
    for function in ("sync_member_position", "cascade_grid_move"):
        fragment = ddl.split(f"CREATE OR REPLACE FUNCTION {function}()", 1)[1].split(
            "$$ LANGUAGE plpgsql;", 1
        )[0]
        await async_db_session.execute(
            text(f"CREATE OR REPLACE FUNCTION {function}()" + fragment + "$$ LANGUAGE plpgsql;")
        )
    for trigger in ("trg_sync_member_position", "trg_cascade_grid_move"):
        fragment = ddl.split(f"CREATE TRIGGER {trigger}", 1)[1].split(";", 1)[0]
        await async_db_session.execute(text(f"CREATE TRIGGER {trigger}" + fragment + ";"))
    await async_db_session.commit()
    r = await client.post(
        f"/api/floors/{c.floor.id}/grids",
        cookies=auth_cookies,
        json={"axis_type": "X", "label": "X-SYNTHETIC", "coordinate": 0},
    )
    assert r.status_code == 200, r.text
    gid = r.json()["id"]
    row = await _member(client, auth_cookies, m)
    await _patch(
        client,
        auth_cookies,
        m,
        {"changes": {"grid_id_x": gid}, "expected": {"grid_id_x": row["grid_id_x"]}},
    )
    resolved = await _resolve(client, auth_cookies, m)
    for coordinate in (1.0, 0.0):
        r = await client.put(
            f"/api/grids/{gid}",
            cookies=auth_cookies,
            json={"axis_type": "X", "label": "X-SYNTHETIC", "coordinate": coordinate},
        )
        assert r.status_code == 200, r.text
    restored = await _member(client, auth_cookies, m)
    assert restored["pos_x"] == resolved["pos_x"] == 0
    assert not restored["is_confirmed"] and restored["input_status"]["quantity_blocking"]
    assert (
        restored["input_status"]["input_fingerprint"]
        != resolved["input_status"]["input_fingerprint"]
    )
    await _patch(client, auth_cookies, m, _resolution_body(resolved, confirm=True), 409)


async def test_snapshot_restore_does_not_revive_original_evidence(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
):
    c, m = evidence_project, evidence_project.members[0]
    resolved = await _resolve(client, auth_cookies, m)
    r = await client.post(
        f"/api/projects/{c.project.id}/snapshots",
        cookies=auth_cookies,
        json={"name": "Synthetic confirmed evidence snapshot"},
    )
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    await _patch(client, auth_cookies, m, {"changes": {"width": 0.81}, "expected": {"width": 0.8}})
    r = await client.post(f"/api/snapshots/{sid}/restore", cookies=auth_cookies)
    assert r.status_code == 200, r.text
    project = await _get(client, auth_cookies, f"/api/projects/{c.project.id}")
    restored = next(
        row
        for floor in project["floors"]
        for row in floor["members"]
        if row["name"] == resolved["name"]
    )
    assert restored["width"] == 0.8
    assert restored["ai_extracted"] == resolved["ai_extracted"]
    assert not restored["is_confirmed"] and restored["input_status"]["quantity_blocking"]
    assert (
        restored["input_status"]["input_fingerprint"]
        != resolved["input_status"]["input_fingerprint"]
    )
    assert any(i["state"] == "stale" for i in restored["input_status"]["evidence_review"]["issues"])
    before = await _state(async_db_session, c.project.id)
    await _patch(
        client,
        auth_cookies,
        SimpleNamespace(id=restored["id"]),
        _resolution_body(resolved, confirm=True),
        409,
    )
    assert await _state(async_db_session, c.project.id) == before


@pytest.mark.parametrize("provenance", ["unresolved", "confirmed", "manual"])
async def test_floor_duplicate_preserves_source_without_copying_confirmation(
    client,
    auth_cookies,
    evidence_project,
    async_db_session,
    provenance,
):
    c = evidence_project
    if provenance == "manual":
        for m in c.members:
            m.db_member.ai_extracted = {}
            m.db_member.properties = {}
            m.db_member.source_drawing_id = None
            m.db_member.source_page = None
            m.db_member.source_bbox = None
        await async_db_session.commit()
    elif provenance == "confirmed":
        for m in c.members:
            await _resolve(client, auth_cookies, m)
    originals = {m.name: await _member(client, auth_cookies, m) for m in c.members}
    r = await client.post(
        f"/api/floors/{c.floor.id}/duplicate",
        cookies=auth_cookies,
        json={"name": "2F-SYNTHETIC", "elevation": 3.0},
    )
    assert r.status_code == 200, r.text
    new_floor = r.json()["id"]
    duplicated = await _get(client, auth_cookies, f"/api/floors/{new_floor}/members")
    assert len(duplicated["members"]) == 2
    for row in duplicated["members"]:
        original = originals[row["name"]]
        assert row["id"] != original["id"]
        assert row["ai_extracted"] == original["ai_extracted"]
        assert row["source_drawing_id"] == original["source_drawing_id"]
        assert row["source_page"] == original["source_page"]
        assert row["source_bbox"] == original["source_bbox"]
        assert not row["is_confirmed"]
        assert "input_confirmation" not in (row["properties"] or {})
        assert row["input_status"]["quantity_blocking"] is (provenance != "manual")
        if provenance == "confirmed":
            assert all(
                i["state"] == "stale" for i in row["input_status"]["evidence_review"]["issues"]
            )
        if provenance == "manual":
            assert not row["input_status"]["confirmation_required"]
            assert not row["input_status"]["evidence_review"]["issues"]
    for m in c.members:
        current = await _member(client, auth_cookies, m)
        assert current["input_status"] == originals[m.name]["input_status"]
        assert current["ai_extracted"] == originals[m.name]["ai_extracted"]
