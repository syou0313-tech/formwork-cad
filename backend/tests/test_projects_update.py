"""S2: プロジェクト更新 API (PUT /projects/{id}) テスト"""
import pytest
from uuid import uuid4

from src.db.models import Project, Floor, Organization, User


@pytest.fixture
async def update_project(async_db_session, test_organization, test_user):
    project = Project(
        id=uuid4(),
        name="更新テストPJ",
        description="Update Test",
        organization_id=test_organization.id,
        created_by=test_user.id,
        settings={"existing_key": "existing_value"},
    )
    async_db_session.add(project)
    floor = Floor(
        id=uuid4(),
        project_id=project.id,
        name="1F",
        elevation=0.0,
    )
    async_db_session.add(floor)
    await async_db_session.commit()
    await async_db_session.refresh(project)
    return project


class TestProjectUpdate:
    """PUT /api/projects/{id} テスト"""

    @pytest.mark.asyncio
    async def test_update_name(self, client, auth_cookies, update_project):
        """名前を更新できる"""
        res = await client.put(
            f"/api/projects/{update_project.id}",
            json={"name": "変更後の名前"},
            cookies=auth_cookies,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["name"] == "変更後の名前"

    @pytest.mark.asyncio
    async def test_update_settings_merge(self, client, auth_cookies, update_project):
        """settings はマージされる（既存キーを保持）"""
        res = await client.put(
            f"/api/projects/{update_project.id}",
            json={"settings": {"embedded_hardware": [{"type": "タラップ", "quantity": 5, "unit": "箇所"}]}},
            cookies=auth_cookies,
        )
        assert res.status_code == 200
        data = res.json()
        settings = data["settings"]
        assert settings["existing_key"] == "existing_value"
        assert len(settings["embedded_hardware"]) == 1
        assert settings["embedded_hardware"][0]["type"] == "タラップ"

    @pytest.mark.asyncio
    async def test_update_returns_settings(self, client, auth_cookies, update_project):
        """レスポンスに settings が含まれる"""
        res = await client.get(
            f"/api/projects/{update_project.id}",
            cookies=auth_cookies,
        )
        assert res.status_code == 200
        data = res.json()
        assert "settings" in data

    @pytest.mark.asyncio
    async def test_update_not_found(self, client, auth_cookies):
        """存在しないプロジェクトは404"""
        fake_id = uuid4()
        res = await client.put(
            f"/api/projects/{fake_id}",
            json={"name": "ghost"},
            cookies=auth_cookies,
        )
        assert res.status_code == 404

    @pytest.mark.asyncio
    async def test_update_idor_blocked(self, client, other_auth_cookies, update_project):
        """別組織のプロジェクトは更新できない"""
        res = await client.put(
            f"/api/projects/{update_project.id}",
            json={"name": "ハック"},
            cookies=other_auth_cookies,
        )
        assert res.status_code == 404
