"""取込の置き換え単位と旧版の保存データの互換性。"""
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text

from src.db.models import Anchor, Floor, Member, Project
from src.services.import_pipeline_service import ImportPipelineService
from src.services.snapshot_service import SnapshotService


@pytest.fixture
async def building(async_db_session, test_organization, test_user):
    project = Project(id=uuid4(), organization_id=test_organization.id,
                      name="図面別の取込", created_by=test_user.id)
    floors = [Floor(id=uuid4(), project_id=project.id, name=f"{i + 1}F", elevation=i * 3.5)
              for i in range(2)]
    async_db_session.add_all([project, *floors])
    await async_db_session.commit()
    return project.id, floors[0].id, floors[1].id


async def read(db, project, floor, content=b"first", **kwargs):
    result = await ImportPipelineService.run_import_pipeline(
        db, project, content, floor, use_mock=True, run_calculation=False, **kwargs)
    assert result["status"] == "SUCCESS", result
    return result


async def ids(db, floor):
    return set((await db.execute(select(Member.id).where(Member.floor_id == floor))).scalars())


async def test_same_page_replaces_only_its_own_members_and_dimensions(async_db_session, building):
    db = async_db_session
    project, lower, upper = building
    manual = Member(id=uuid4(), floor_id=lower, type="COL", name="手動", pos_x=0, pos_y=0, pos_z=1)
    db.add(manual)
    await db.commit()
    first = await read(db, project, lower)
    original = await ids(db, lower) - {manual.id}
    assert len(original) == first["members_created"] > 0
    await read(db, project, lower, page=2)
    await read(db, project, lower, content=b"second")
    await read(db, project, upper)
    before = await ids(db, lower)
    upstairs = await ids(db, upper)
    assert len(before) == 3 * len(original) + 1
    assert len(upstairs) == len(original)
    again = await read(db, project, lower, mode="append")
    after = await ids(db, lower)
    assert before - after == original
    assert len(after) == len(before)
    assert await ids(db, upper) == upstairs
    assert again["snapshot_id"]
    assert "W_IMPORT_SOURCE_REPLACED" in {w["code"] for w in again["warnings"]}
    anchors = (await db.execute(select(Anchor).where(Anchor.project_id == project))).scalars().all()
    assert len(anchors) == len({(a.floor_id, a.source_key, a.type) for a in anchors}) == 8
    assert len({a.source_key for a in anchors if a.floor_id == lower}) == 3
    deleted = (await db.execute(text("""
        SELECT target_id FROM operation_logs WHERE project_id = :pid AND action_type = 'DELETE'
    """), {"pid": project})).scalars().all()
    assert set(deleted) == original


async def test_regions_are_a_set_and_whole_plan_is_separate(async_db_session, building):
    db = async_db_session
    project, floor, _ = building
    a = {"x1": 1, "x2": 2, "y1": 1, "y2": 2}
    b = {"x1": 3, "x2": 4, "y1": 1, "y2": 2}
    c = {"x1": 5, "x2": 6, "y1": 1, "y2": 2}
    await read(db, project, floor, jww_regions=[a, b])
    first = await ids(db, floor)
    disjoint = await read(db, project, floor, jww_regions=[c])
    kept = await ids(db, floor) - first
    assert len(kept) == len(first) > 0
    assert "W_IMPORT_REGION_OVERLAP" not in {w["code"] for w in disjoint["warnings"]}
    await read(db, project, floor, jww_regions=[b, {**a, "x1": 1.0}, a])
    after = await ids(db, floor)
    assert after.isdisjoint(first) and kept <= after and len(after) == 2 * len(first)
    whole = await read(db, project, floor)
    assert "W_IMPORT_REGION_OVERLAP" in {w["code"] for w in whole["warnings"]}
    assert after < await ids(db, floor)


async def test_confirmed_edited_and_locked_members_are_not_duplicated(async_db_session, building):
    db = async_db_session
    project, floor, _ = building
    await read(db, project, floor)
    original = await ids(db, floor)
    protected = list(original)[:4]
    assert len(protected) == 4
    for member_id, change in zip(protected, [
        "is_confirmed = true", "is_locked = true", "is_locked_by_approval = true",
        """properties = COALESCE(properties, '{}'::jsonb) || '{"human_modified": true}'::jsonb,
           name = '手直し'""",
    ]):
        await db.execute(text(f"UPDATE members SET {change} WHERE id = :id"), {"id": member_id})
    await db.commit()
    result = await read(db, project, floor)
    after = await ids(db, floor)
    assert set(protected) == original & after
    assert len(after) == len(original)
    assert (await db.execute(select(Member.name).where(Member.id == protected[-1]))).scalar_one() == "手直し"
    assert "W_IMPORT_SOURCE_PROTECTED" in {w["code"] for w in result["warnings"]}


async def test_scoped_anchors_survive_snapshot_restore(async_db_session, building):
    db = async_db_session
    project, floor, _ = building
    await read(db, project, floor, jww_regions=[{"x1": 0, "x2": 7, "y1": 0, "y2": 6}])
    snapshot = await SnapshotService.build_project_data(db, project)
    await read(db, project, floor, page=2)
    await SnapshotService.restore_project_data(db, project, snapshot)
    rows = (await db.execute(select(Anchor).where(Anchor.project_id == project))).scalars().all()
    assert len(rows) == 2
    assert all(row.is_partial for row in rows)
    assert {row.floor_id for row in rows} == {floor}
    assert {row.source_key for row in rows} == {a["source_key"] for a in snapshot["anchors"]}


async def test_distinct_drawings_and_legacy_rows(async_db_session, building):
    from src.db.models import Drawing

    db = async_db_session
    project, floor, _ = building
    first, second = uuid4(), uuid4()
    for key in (first, second):
        db.add(Drawing(id=key, project_id=project, filename="fixture.jww", path=f"{key}.jww",
                       mime="application/octet-stream", size_bytes=5, page_count=1))
    await db.commit()
    await read(db, project, floor, drawing_id=first)
    original = await ids(db, floor)
    await db.execute(text("""
        UPDATE members SET ai_extracted = ai_extracted - 'import_source_key' - 'import_floor_id' - 'jww_regions'
        WHERE floor_id = :fid
    """), {"fid": floor})
    await db.commit()
    second_result = await read(db, project, floor, drawing_id=second)
    assert "W_IMPORT_REGION_OVERLAP" in {w["code"] for w in second_result["warnings"]}
    other = await ids(db, floor) - original
    assert len(other) == len(original) > 0
    await read(db, project, floor, drawing_id=first)
    after = await ids(db, floor)
    assert other < after and after.isdisjoint(original)
    assert len(after) == len(original) * 2


@pytest.mark.parametrize("requests", [2, 4])
async def test_concurrent_page_rereads_leave_one_set(async_db_session, async_session_factory, building, requests):
    import asyncio

    project, floor, _ = building

    async def run():
        async with async_session_factory() as session:
            return await read(session, project, floor, mode="append")

    results = await asyncio.wait_for(asyncio.gather(*(run() for _ in range(requests))), timeout=30)
    count = len(await ids(async_db_session, floor))
    assert count > 0 and all(result["members_created"] == count for result in results)
    assert sum(bool(result["snapshot_id"]) for result in results) == requests - 1


async def test_anchors_compare_only_their_own_source_and_floor(
        async_db_session, building, client, auth_cookies):
    from src.db.models import Grid
    from src.services.coordinate_resolver_service import CoordinateResolverService
    from src.services.dimension_oracle_service import DimensionOracleService

    db = async_db_session
    project, lower, upper = building
    for floor, width, x in ((lower, 4, 0), (upper, 8, 100)):
        db.add(Anchor(project_id=project, floor_id=floor, source_key="a", type="WIDTH",
                      start_x=0, start_y=0, end_x=width, end_y=0, length=width))
        db.add(Member(floor_id=floor, type="WAL", name="W1", pos_x=x, pos_y=0, pos_z=1,
                      width=width, depth=0.3, height=2, ai_extracted={"import_source_key": "a"}))
        for index, value in enumerate((0, width)):
            db.add(Grid(floor_id=floor, label=f"X{index}", axis_type="X", coordinate=value))
    await db.commit()
    check = await CoordinateResolverService.validate_total_length(db, project)
    assert check["status"] == "OK"
    candidates = await DimensionOracleService.build_entered_candidates(db, project)
    assert {(r["value_mm"], tuple(r["floors"])) for r in candidates if r["kind"] == "anchor"} == {
        (4000, ("1F",)), (8000, ("2F",))}
    client.cookies.update(auth_cookies)
    response = await client.get(f"/api/projects/{project}/readiness")
    assert response.status_code == 200
    assert not any(item["key"] == "grid_total_mismatch" for item in response.json()["items"])
    db.add(Anchor(project_id=project, floor_id=lower, source_key="b", type="WIDTH",
                  start_x=0, start_y=0, end_x=12, end_y=0, length=12))
    db.add(Member(floor_id=lower, type="WAL", name="W2", pos_x=20, pos_y=0, pos_z=1,
                  width=12, depth=0.3, height=2, ai_extracted={"import_source_key": "b"}))
    await db.commit()
    assert (await CoordinateResolverService.validate_total_length(db, project))["status"] == "OK"
    response = await client.get(f"/api/projects/{project}/readiness")
    issue = next(i for i in response.json()["items"] if i["key"] == "grid_total_mismatch")
    assert "1F" in issue["hint_ja"] and "2F" not in issue["hint_ja"]


async def test_source_uses_the_rendered_region_after_clipping(async_db_session, building, monkeypatch):
    from unittest.mock import AsyncMock
    from src.services.ai_vision_service import AIVisionService
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.settings_service import SettingsService

    db = async_db_session
    project, floor, _ = building
    clipped = {"x1": 0, "x2": 6, "y1": 1, "y2": 5}

    def prepare(*args, **kwargs):
        return b"png", "image/png", {"source": "jww", "jww_regions": [clipped]}

    async def extract(self, *args, **kwargs):
        return self.mock_extraction()

    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(prepare))
    monkeypatch.setattr(SettingsService, "get_drawing_ai_api_key", AsyncMock(return_value=None))
    monkeypatch.setattr(AIVisionService, "extract_anchor_layout", extract)
    for x1 in (-1, 0):
        result = await ImportPipelineService.run_import_pipeline(
            db, project, b"JwwData", floor, run_calculation=False, jww_regions=[{**clipped, "x1": x1}])
        assert result["status"] == "SUCCESS", result
    assert len(await ids(db, floor)) == result["members_created"]
    assert "W_IMPORT_SOURCE_REPLACED" in {w["code"] for w in result["warnings"]}
    assert "W_IMPORT_REGION_OVERLAP" not in {w["code"] for w in result["warnings"]}


async def test_coordinates_need_an_anchor_from_the_same_source(async_db_session, building):
    from src.db.models import IntegrityStatus
    from src.services.coordinate_resolver_service import CoordinateResolverService

    db = async_db_session
    project, floor, _ = building
    anchor = Member(id=uuid4(), floor_id=floor, type="COL", name="C1", is_anchor=True,
                    pos_x=0, pos_y=0, ai_extracted={"import_source_key": "whole"})
    member = Member(id=uuid4(), floor_id=floor, type="WAL", name="W1", pos_x=20, pos_y=30,
                    relative_x=2, relative_y=3, ai_extracted={"import_source_key": "part"})
    db.add_all([anchor, member])
    await db.commit()
    moved = await CoordinateResolverService.resolve_coordinates(
        db, project, member_ids=[member.id], floor_id=floor)
    assert moved == 0
    await db.refresh(member)
    assert (member.pos_x, member.pos_y, member.integrity_status) == (20, 30, IntegrityStatus.WARNING)
    db.add(Member(id=uuid4(), floor_id=floor, type="COL", name="C2", is_anchor=True,
                  pos_x=0, pos_y=0, ai_extracted={"import_source_key": "part"}))
    await db.commit()
    assert await CoordinateResolverService.resolve_coordinates(
        db, project, member_ids=[member.id], floor_id=floor) == 1
    await db.refresh(member)
    assert (member.pos_x, member.pos_y, member.integrity_status) == (2, 3, IntegrityStatus.VALID)


async def test_partial_dimensions_are_not_building_totals(
        async_db_session, building, client, auth_cookies):
    from src.db.models import Grid
    from src.services.dimension_oracle_service import DimensionOracleService
    from tests.test_dimension_oracle import synthetic_jww

    db = async_db_session
    project, floor, _ = building
    drawing = synthetic_jww("6,000", "12,000")
    await read(db, project, floor, content=drawing, jww_regions=[{"x1": 0, "x2": 7, "y1": 0, "y2": 6}])
    for index, value in enumerate((0, 6, 12)):
        db.add(Grid(floor_id=floor, label=f"Y{index}", axis_type="Y", coordinate=value))
    await db.commit()
    client.cookies.update(auth_cookies)
    response = await client.get(f"/api/projects/{project}/readiness")
    assert response.status_code == 200
    assert not any(item["key"] == "grid_total_mismatch" for item in response.json()["items"])
    await read(db, project, floor, content=b"different plan")
    check = await DimensionOracleService.check(db, project, drawing, "fixture.jww")
    assert not any(row["kind"] == "anchor" for row in check["matched"] + check["entered_not_in_cad"])
    await read(db, project, floor, content=drawing)
    check = await DimensionOracleService.check(db, project, drawing, "fixture.jww")
    assert {row["value_mm"] for row in check["matched"] + check["entered_not_in_cad"]
            if row["kind"] == "anchor"} == {6000, 7000}


async def test_dimension_check_uses_the_selected_stored_drawing(
        async_db_session, building, client, auth_cookies, tmp_path):
    from src.db.models import Drawing
    from src.services.import_sources import import_source_key
    from tests.test_dimension_oracle import synthetic_jww

    db = async_db_session
    project, floor, _ = building
    first, second = uuid4(), uuid4()
    data = synthetic_jww("6,000", "12,000")
    # 同じファイルを別の保管図面として取り込んでも、選んだ図面の寸法だけを扱う。
    for key in (first, second):
        path = tmp_path / f"{key}.jww"
        path.write_bytes(data)
        db.add(Drawing(id=key, project_id=project, filename="fixture.jww", path=str(path),
                       mime="application/octet-stream", size_bytes=len(data), page_count=1))
    await db.commit()
    for key in (first, second):
        await read(db, project, floor, content=data, drawing_id=key)
    await db.execute(text("""
        UPDATE anchors SET length = 12 WHERE project_id = :pid AND source_key = :key
    """), {"pid": project, "key": import_source_key(second, 1, "")})
    await db.commit()
    client.cookies.update(auth_cookies)
    for key, expected in ((first, {6000, 7000}), (second, {12000})):
        response = await client.post(f"/api/projects/{project}/dimension-oracle/check",
                                     data={"drawing_id": str(key)})
        assert response.status_code == 200
        check = response.json()
        assert {row["value_mm"] for row in check["matched"] + check["entered_not_in_cad"]
                if row["kind"] == "anchor"} == expected


async def test_reread_preserves_wall_and_hand_entered_openings(
        async_db_session, building, client, auth_cookies):
    from src.db.models import Opening

    db = async_db_session
    project, floor, _ = building
    regions = [{"x1": 0, "x2": 7, "y1": 0, "y2": 6}]
    await read(db, project, floor, jww_regions=regions)
    before = await ids(db, floor)
    wall = (await db.execute(select(Member.id).where(
        Member.floor_id == floor, Member.type == "WAL", Member.is_confirmed.is_(False)))).scalar_one()
    client.cookies.update(auth_cookies)
    window = {"type": "WINDOW", "name": "窓", "width": 1, "height": 1, "offset_x": .5, "offset_z": .5}
    single = await client.post(f"/api/members/{wall}/openings", json=window)
    assert single.status_code == 200
    bulk = await client.post(f"/api/projects/{project}/openings/bulk",
                             json=[{**window, "member_id": str(wall), "name": "窓2", "offset_x": 3}])
    assert bulk.status_code == 200
    query = select(Opening.id, Opening.member_id, Opening.name).where(Opening.member_id == wall)
    originals = set((await db.execute(query)).all())
    assert len(originals) == 2
    assert (UUID(single.json()["id"]), wall, "窓") in originals
    result = await read(db, project, floor, jww_regions=regions)
    after = await ids(db, floor)
    assert before & after == {wall}
    assert len(after) == len(before)
    assert set((await db.execute(query)).all()) == originals
    protected = next(w for w in result["warnings"] if w["code"] == "W_IMPORT_SOURCE_PROTECTED")
    assert protected["detail"]["skipped"] == 1


async def test_independent_floor_copy_is_not_part_of_a_plan_reread(
        async_db_session, building, client, auth_cookies):
    db = async_db_session
    project, floor, _ = building
    regions = [{"x1": 1, "x2": 7, "y1": 1, "y2": 6}]
    await read(db, project, floor, jww_regions=regions)
    original = await ids(db, floor)
    client.cookies.update(auth_cookies)
    copied = await client.post(f"/api/floors/{floor}/duplicate", json={"name": "3F", "elevation": 7.0})
    assert copied.status_code == 200
    new_floor = UUID(copied.json()["id"])
    copies = await ids(db, new_floor)
    assert len(copies) == len(original) > 0 and copies.isdisjoint(original)
    await db.execute(text("UPDATE members SET pos_x = 100 WHERE floor_id = :id"), {"id": new_floor})
    await db.commit()
    result = await read(db, project, floor, jww_regions=regions)
    assert result["dimension_validation"]["calculated_dimensions"]["width"] < 10
    assert await ids(db, new_floor) == copies
    assert original.isdisjoint(await ids(db, floor))
    # 印のない旧版の複製も、別階にあるだけで「下の階へ移した柱・壁」とは見なさない。
    await db.execute(text("""
        UPDATE members SET properties = properties - 'copied_from_floor_id' WHERE floor_id = :floor
    """), {"floor": new_floor})
    await db.commit()
    await read(db, project, floor, jww_regions=regions)
    assert await ids(db, new_floor) == copies


async def test_same_content_with_and_without_drawing_id_only_warns_for_overlap(
        async_db_session, building):
    from src.db.models import Drawing

    db = async_db_session
    project, floor, _ = building
    key = uuid4()
    db.add(Drawing(id=key, project_id=project, filename="fixture.jww", path=f"{key}.jww",
                   mime="application/octet-stream", size_bytes=5, page_count=1))
    await db.commit()
    left = {"x1": 0, "x2": 3, "y1": 0, "y2": 6}
    right = {"x1": 4, "x2": 7, "y1": 0, "y2": 6}
    await read(db, project, floor, jww_regions=[left])
    original = await ids(db, floor)
    separate = await read(db, project, floor, drawing_id=key, jww_regions=[right])
    assert "W_IMPORT_REGION_OVERLAP" not in {w["code"] for w in separate["warnings"]}
    same = await read(db, project, floor, drawing_id=key, jww_regions=[left])
    assert "W_IMPORT_REGION_OVERLAP" in {w["code"] for w in same["warnings"]}
    assert original < await ids(db, floor)
    repeated = await read(db, project, floor, jww_regions=[left])
    assert "W_IMPORT_REGION_OVERLAP" in {w["code"] for w in repeated["warnings"]}
    assert len(await ids(db, floor)) == 3 * len(original)
    assert original.isdisjoint(await ids(db, floor))


@pytest.mark.parametrize("reject", [True, False])
async def test_schedule_lookup_holds_the_project_lock_and_releases_it_on_abort(
        async_db_session, async_session_factory, building, monkeypatch, reject):
    from src.services.member_schedule_service import MemberScheduleService

    db = async_db_session
    project, floor, _ = building
    locked = []

    async def available():
        async with async_session_factory() as other:
            return (await other.execute(text("""
                SELECT id FROM projects WHERE id = :id FOR UPDATE SKIP LOCKED
            """), {"id": project})).scalar_one_or_none() is not None

    async def lookup(db, project_id, members, floor_scope):
        locked.append(not await available())
        if not reject:
            raise RuntimeError("照合失敗")
        for member in members:
            if member["type"] == "COL":
                member["_schedule_status"] = "steel"
        return members, 0, 1

    monkeypatch.setattr(MemberScheduleService, "apply_to_members", staticmethod(lookup))
    result = await ImportPipelineService.run_import_pipeline(
        db, project, b"plan", floor, use_mock=True, run_calculation=False)
    assert result["status"] == ("REJECTED" if reject else "FAILED")
    assert not result["data_committed"]
    assert locked == [True]
    assert await available()
    assert not await ids(db, floor)


async def test_reread_keeps_parent_links_rebars_and_answers(async_db_session, building):
    from datetime import datetime, timezone
    from src.db.models import Confirmation, Rebar

    db = async_db_session
    project, floor, _ = building
    await read(db, project, floor)
    rows = (await db.execute(select(Member.name, Member.id).where(Member.floor_id == floor))).all()
    members = dict(rows)
    await db.execute(text("UPDATE members SET parent_member_id = :parent WHERE id = :child"),
                     {"parent": members["C1"], "child": members["G1"]})
    bar = Rebar(id=uuid4(), member_id=members["C2"], position="main", diameter=16, quantity=4, length=3)
    answer = Confirmation(id=uuid4(), project_id=project, kind="reading", source="test",
                          member_id=members["C3"], fingerprint="column", question="幅は？",
                          status="answered", target_key="width", answer={"value": .6},
                          answered_at=datetime.now(timezone.utc))
    db.add_all([bar, answer])
    await db.commit()
    await read(db, project, floor)
    after = await ids(db, floor)
    assert len(after) == len(members)
    assert set(members.values()) & after == {members[name] for name in ("C1", "C2", "C3", "G1")}
    assert (await db.execute(select(Member.parent_member_id).where(
        Member.id == members["G1"]))).scalar_one() == members["C1"]
    assert (await db.execute(select(Rebar.member_id).where(Rebar.id == bar.id))).scalar_one() == members["C2"]
    assert (await db.execute(select(Confirmation.member_id).where(
        Confirmation.id == answer.id))).scalar_one() == members["C3"]
