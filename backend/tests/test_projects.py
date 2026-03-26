"""
プロジェクトAPI テスト + IDOR防止テスト
"""
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Organization, Project, User


class TestProjectList:
    """プロジェクト一覧テスト"""

    async def test_list_projects_authenticated(
        self, client: AsyncClient, test_user: User, auth_cookies: dict
    ):
        """認証済みで一覧取得"""
        response = await client.get(
            "/api/projects",
            cookies=auth_cookies
        )

        assert response.status_code == 200
        data = response.json()
        assert "projects" in data
        assert "total" in data

    async def test_list_projects_unauthenticated(self, client: AsyncClient):
        """未認証でアクセス拒否"""
        response = await client.get("/api/projects")

        assert response.status_code == 401


class TestProjectCreate:
    """プロジェクト作成テスト"""

    async def test_create_project_success(
        self, client: AsyncClient, test_user: User, auth_cookies: dict
    ):
        """正常にプロジェクト作成"""
        response = await client.post(
            "/api/projects",
            cookies=auth_cookies,
            json={
                "name": "テストプロジェクト",
                "description": "テスト用",
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "テストプロジェクト"
        assert "id" in data
        assert len(data["floors"]) == 1  # デフォルト階

    async def test_create_project_unauthenticated(self, client: AsyncClient):
        """未認証で作成拒否"""
        response = await client.post(
            "/api/projects",
            json={"name": "テスト", "description": ""}
        )

        assert response.status_code == 401


class TestIDORProtection:
    """IDOR防止テスト (他組織データへのアクセス遮断)"""

    @pytest.fixture
    async def other_project(
        self,
        async_db_session: AsyncSession,
        other_organization: Organization,
        other_user: User,
    ) -> Project:
        """別組織のプロジェクト"""
        project = Project(
            id=uuid4(),
            name="他社プロジェクト",
            description="IDOR テスト用",
            organization_id=other_organization.id,
            created_by=other_user.id,
        )
        async_db_session.add(project)
        await async_db_session.commit()
        await async_db_session.refresh(project)
        return project

    async def test_cannot_access_other_org_project(
        self,
        client: AsyncClient,
        auth_cookies: dict,  # 自組織ユーザーの認証
        other_project: Project,  # 他組織のプロジェクト
    ):
        """他組織のプロジェクトにアクセスできない"""
        response = await client.get(
            f"/api/projects/{other_project.id}",
            cookies=auth_cookies
        )

        # IDOR対策により404を返すべき (403ではなく404で存在自体を隠す)
        assert response.status_code == 404

    async def test_cannot_delete_other_org_project(
        self,
        client: AsyncClient,
        auth_cookies: dict,
        other_project: Project,
    ):
        """他組織のプロジェクトを削除できない"""
        response = await client.delete(
            f"/api/projects/{other_project.id}",
            cookies=auth_cookies
        )

        assert response.status_code == 404

    async def test_list_only_shows_own_org_projects(
        self,
        client: AsyncClient,
        async_db_session: AsyncSession,
        test_user: User,
        test_organization: Organization,
        auth_cookies: dict,
        other_project: Project,  # 他組織のプロジェクト（一覧に出てはいけない）
    ):
        """一覧には自組織のプロジェクトのみ表示"""
        # 自組織のプロジェクトを作成
        own_project = Project(
            id=uuid4(),
            name="自社プロジェクト",
            organization_id=test_organization.id,
            created_by=test_user.id,
        )
        async_db_session.add(own_project)
        await async_db_session.commit()

        response = await client.get(
            "/api/projects",
            cookies=auth_cookies
        )

        assert response.status_code == 200
        data = response.json()

        # 自組織のプロジェクトのみ含まれる
        project_ids = [p["id"] for p in data["projects"]]
        assert str(own_project.id) in project_ids
        assert str(other_project.id) not in project_ids


class TestPermissions:
    """権限テスト"""

    async def test_viewer_cannot_create_project(
        self,
        client: AsyncClient,
        async_db_session: AsyncSession,
        test_organization: Organization,
    ):
        """viewerはプロジェクト作成不可"""
        from src.core.security import create_access_token, get_password_hash

        # viewer ユーザー作成
        viewer = User(
            id=uuid4(),
            organization_id=test_organization.id,
            email="viewer@test.com",
            hashed_password=get_password_hash("password123"),
            role="viewer",
        )
        async_db_session.add(viewer)
        await async_db_session.commit()

        viewer_token = create_access_token(
            user_id=viewer.id,
            organization_id=viewer.organization_id,
            role=viewer.role,
        )

        response = await client.post(
            "/api/projects",
            cookies={"access_token": viewer_token},
            json={"name": "テスト", "description": ""}
        )

        assert response.status_code == 403
