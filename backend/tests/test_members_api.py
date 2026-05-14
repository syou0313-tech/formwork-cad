"""
部材 API テスト（CRUD + IDOR防止 + 型枠区分）
"""
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Member, Organization, Project, User


@pytest.fixture
async def test_project(
    async_db_session: AsyncSession,
    test_organization: Organization,
    test_user: User,
) -> Project:
    """テスト用プロジェクト + 階"""
    project = Project(
        id=uuid4(),
        name="テストプロジェクト",
        organization_id=test_organization.id,
        created_by=test_user.id,
    )
    async_db_session.add(project)
    await async_db_session.flush()

    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.commit()
    await async_db_session.refresh(project)
    return project


@pytest.fixture
async def test_floor(async_db_session: AsyncSession, test_project: Project) -> Floor:
    """テスト用階"""
    from sqlalchemy import select
    result = await async_db_session.execute(
        select(Floor).where(Floor.project_id == test_project.id)
    )
    return result.scalar_one()


@pytest.fixture
async def other_project(
    async_db_session: AsyncSession,
    other_organization: Organization,
    other_user: User,
) -> Project:
    """別組織のプロジェクト（IDOR テスト用）"""
    project = Project(
        id=uuid4(),
        name="他社プロジェクト",
        organization_id=other_organization.id,
        created_by=other_user.id,
    )
    async_db_session.add(project)
    await async_db_session.flush()

    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.commit()
    await async_db_session.refresh(project)
    return project


@pytest.fixture
async def other_floor(async_db_session: AsyncSession, other_project: Project) -> Floor:
    """別組織の階（IDOR テスト用）"""
    from sqlalchemy import select
    result = await async_db_session.execute(
        select(Floor).where(Floor.project_id == other_project.id)
    )
    return result.scalar_one()


MEMBER_PAYLOAD = {
    "type": "COL",
    "name": "C1",
    "width": 0.8,
    "height": 3.0,
    "depth": 0.8,
    "pos_x": 5.0,
    "pos_y": 5.0,
    "pos_z": 0.0,
    "formwork_type": "EXPOSED",
    "location_type": "FOUNDATION",
}


class TestMemberCreate:
    """部材作成テスト"""

    async def test_create_member_success(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """正常に部材作成"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["type"] == "COL"
        assert data["name"] == "C1"
        assert data["formwork_type"] == "EXPOSED"
        assert data["location_type"] == "FOUNDATION"

    async def test_create_member_unauthenticated(
        self, client: AsyncClient, test_floor: Floor,
    ):
        """未認証で拒否"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            json=MEMBER_PAYLOAD,
        )
        assert resp.status_code == 401

    async def test_create_member_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict, other_floor: Floor,
    ):
        """別組織の階に部材作成 → 404"""
        resp = await client.post(
            f"/api/floors/{other_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        assert resp.status_code == 404

    async def test_create_member_default_classification(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """型枠区分省略時はデフォルト値"""
        payload = {
            "type": "WAL", "name": "W1",
            "width": 5.0, "height": 3.0, "depth": 0.2,
            "pos_x": 0, "pos_y": 0, "pos_z": 0,
        }
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=payload,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["formwork_type"] == "NORMAL"
        assert data["location_type"] == "ABOVE_GROUND"


class TestMemberList:
    """部材一覧テスト"""

    async def test_list_members_empty(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """空の一覧"""
        resp = await client.get(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 0
        assert data["members"] == []

    async def test_list_members_with_data(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """部材作成後に一覧で取得可能"""
        await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        resp = await client.get(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert resp.json()["total"] == 1

    async def test_list_members_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict, other_floor: Floor,
    ):
        """別組織の階の部材一覧 → 404"""
        resp = await client.get(
            f"/api/floors/{other_floor.id}/members",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404


class TestMemberGetAndDelete:
    """部材取得・削除テスト"""

    async def test_get_member_success(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """作成した部材を取得"""
        create_resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        member_id = create_resp.json()["id"]

        resp = await client.get(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert resp.json()["id"] == member_id

    async def test_get_member_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict,
        other_floor: Floor, other_auth_cookies: dict,
    ):
        """別組織の部材を取得 → 404"""
        # 別組織で部材作成
        create_resp = await client.post(
            f"/api/floors/{other_floor.id}/members",
            cookies=other_auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        member_id = create_resp.json()["id"]

        # 自組織の認証で他組織の部材にアクセス
        resp = await client.get(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404

    async def test_delete_member_success(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """部材削除"""
        create_resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        member_id = create_resp.json()["id"]

        resp = await client.delete(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200

        # 削除後は取得不可
        resp2 = await client.get(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
        )
        assert resp2.status_code == 404
