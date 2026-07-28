"""階（Floor）API の回帰テスト（2026-07-28 フェーズ1-1）

固定する仕様:
- 階の追加・複製・更新・削除ができる（RC9階の実案件入力の前提）
- 複製: 部材・開口・通り芯を新IDでコピー・pos_z は高さ差分でシフト・
  ロック/確認済みは未確定に戻す・親子リンクは複製セット内で張り直す
- elevation 変更は所属部材の pos_z を追従させる
- 削除: 最後の1階は不可・ロック部材が居る階は409・FK依存順で削除
- IDOR: 他組織の階には触れない
"""
from uuid import uuid4

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security import create_access_token
from src.db.models import Floor, Grid, Member, Organization, Project, User


def _cookies(user: User) -> dict:
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role,
    )}


@pytest_asyncio.fixture
async def floor_project(async_db_session: AsyncSession, test_organization: Organization, test_user: User):
    """1F（通り芯1本・親子つき部材2件・高さ1.5中心）を持つプロジェクト"""
    project = Project(id=uuid4(), organization_id=test_organization.id,
                      name="階APIテスト", created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    grid = Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="X1", coordinate=0.0)
    parent = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                    width=0.6, depth=0.6, height=3.0, pos_x=0.0, pos_y=0.0, pos_z=1.5)
    child = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
                   width=4.0, depth=0.2, height=3.0, pos_x=2.0, pos_y=0.0, pos_z=1.5,
                   parent_member_id=parent.id)
    async_db_session.add_all([project, floor, grid, parent, child])
    await async_db_session.commit()
    return project, floor


class TestFloorCreate:
    async def test_create_and_duplicate_name_rejected(
        self, client: AsyncClient, test_user: User, floor_project,
    ):
        project, _ = floor_project
        client.cookies.update(_cookies(test_user))
        r = await client.post(f"/api/projects/{project.id}/floors",
                              json={"name": "2F", "elevation": 3.0})
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "2F"

        r2 = await client.post(f"/api/projects/{project.id}/floors",
                               json={"name": "2F", "elevation": 6.0})
        assert r2.status_code == 400


class TestFloorDuplicate:
    async def test_duplicate_shifts_z_resets_lock_and_remaps_parent(
        self, client: AsyncClient, async_db_session, test_user: User, floor_project,
    ):
        project, floor = floor_project
        # 複製元にロックを付けて「複製先では未確定に戻る」ことを検証
        await async_db_session.execute(
            text("UPDATE members SET is_locked = true WHERE floor_id = :f"),
            {"f": str(floor.id)})
        await async_db_session.commit()

        client.cookies.update(_cookies(test_user))
        r = await client.post(f"/api/floors/{floor.id}/duplicate",
                              json={"name": "2F", "elevation": 3.0})
        assert r.status_code == 200, r.text
        assert r.json()["member_count"] == 2
        new_floor_id = r.json()["id"]

        rows = (await async_db_session.execute(text("""
            SELECT name, pos_z, is_locked, parent_member_id
            FROM members WHERE floor_id = :f ORDER BY name
        """), {"f": new_floor_id})).all()
        by_name = {r_.name: r_ for r_ in rows}
        assert by_name["C1"].pos_z == 4.5          # 1.5 + (3.0 - 0.0)
        assert by_name["C1"].is_locked is False    # 複製先は未確定
        # 親子は複製セット内の新IDへ張り直し（旧IDを指さない）
        assert by_name["W1"].parent_member_id is not None
        old_parent = (await async_db_session.execute(text(
            "SELECT id FROM members WHERE floor_id = :f AND name = 'C1'"),
            {"f": str(floor.id)})).scalar_one()
        assert by_name["W1"].parent_member_id != old_parent

        grids = (await async_db_session.execute(text(
            "SELECT count(*) FROM grids WHERE floor_id = :f"), {"f": new_floor_id})).scalar_one()
        assert grids == 1


class TestFloorUpdate:
    async def test_elevation_change_moves_members(
        self, client: AsyncClient, async_db_session, test_user: User, floor_project,
    ):
        project, floor = floor_project
        client.cookies.update(_cookies(test_user))
        r = await client.patch(f"/api/floors/{floor.id}",
                               json={"elevation": 4.0})
        assert r.status_code == 200, r.text
        z = (await async_db_session.execute(text(
            "SELECT min(pos_z) FROM members WHERE floor_id = :f"),
            {"f": str(floor.id)})).scalar_one()
        assert z == 5.5  # 1.5 + 4.0


class TestFloorDelete:
    async def test_last_floor_protected(
        self, client: AsyncClient, test_user: User, floor_project,
    ):
        _, floor = floor_project
        client.cookies.update(_cookies(test_user))
        r = await client.delete(f"/api/floors/{floor.id}")
        assert r.status_code == 400

    async def test_locked_floor_protected_then_deletable(
        self, client: AsyncClient, async_db_session, test_user: User, floor_project,
    ):
        project, floor = floor_project
        client.cookies.update(_cookies(test_user))
        r = await client.post(f"/api/floors/{floor.id}/duplicate",
                              json={"name": "2F", "elevation": 3.0})
        new_floor_id = r.json()["id"]
        await async_db_session.execute(
            text("UPDATE members SET is_locked = true WHERE floor_id = :f"),
            {"f": new_floor_id})
        await async_db_session.commit()

        r2 = await client.delete(f"/api/floors/{new_floor_id}")
        assert r2.status_code == 409  # ロック部材は保護

        await async_db_session.execute(
            text("UPDATE members SET is_locked = false WHERE floor_id = :f"),
            {"f": new_floor_id})
        await async_db_session.commit()
        r3 = await client.delete(f"/api/floors/{new_floor_id}")
        assert r3.status_code == 200
        left = (await async_db_session.execute(text(
            "SELECT count(*) FROM floors WHERE id = :f"), {"f": new_floor_id})).scalar_one()
        assert left == 0


class TestFloorIdor:
    async def test_other_org_cannot_touch(
        self, client: AsyncClient, other_user: User, floor_project,
    ):
        project, floor = floor_project
        client.cookies.update(_cookies(other_user))
        assert (await client.post(f"/api/projects/{project.id}/floors",
                                  json={"name": "2F", "elevation": 3.0})).status_code == 404
        assert (await client.post(f"/api/floors/{floor.id}/duplicate",
                                  json={"name": "2F", "elevation": 3.0})).status_code == 404
        assert (await client.delete(f"/api/floors/{floor.id}")).status_code == 404
