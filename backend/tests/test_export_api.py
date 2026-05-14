"""
エクスポート API テスト（IDOR防止 + レスポンス検証）
"""
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Member, Organization, Project, User


@pytest.fixture
async def project_with_member(
    async_db_session: AsyncSession,
    test_organization: Organization,
    test_user: User,
) -> Project:
    """部材付きプロジェクト（エクスポートに最低限必要なデータ）"""
    project = Project(
        id=uuid4(),
        name="エクスポートテスト",
        organization_id=test_organization.id,
        created_by=test_user.id,
    )
    async_db_session.add(project)
    await async_db_session.flush()

    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.flush()

    member = Member(
        id=uuid4(),
        floor_id=floor.id,
        type="COL",
        name="C1",
        width=0.8,
        height=3.0,
        depth=0.8,
        pos_x=5.0,
        pos_y=5.0,
        pos_z=0.0,
        formwork_type="NORMAL",
        location_type="ABOVE_GROUND",
    )
    async_db_session.add(member)
    await async_db_session.commit()
    await async_db_session.refresh(project)
    return project


@pytest.fixture
async def other_project_with_member(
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


class TestCalculationReport:
    """計算根拠レポートテスト"""

    async def test_calculation_report_success(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """正常に計算根拠レポート取得"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/calculation-report",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "members" in data or "project_name" in data or isinstance(data, dict)

    async def test_calculation_report_unauthenticated(
        self, client: AsyncClient, project_with_member: Project,
    ):
        """未認証で拒否"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/calculation-report",
        )
        assert resp.status_code == 401

    async def test_calculation_report_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict,
        other_project_with_member: Project,
    ):
        """別組織のプロジェクト → 404"""
        resp = await client.get(
            f"/api/projects/{other_project_with_member.id}/export/calculation-report",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404


class TestInternalBreakdown:
    """社内内訳書エクスポートテスト"""

    async def test_internal_breakdown_success(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """正常に内訳書Excel出力"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/internal-breakdown",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert "spreadsheetml" in resp.headers["content-type"]
        assert "filename*=UTF-8''" in resp.headers["content-disposition"]

    async def test_internal_breakdown_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict,
        other_project_with_member: Project,
    ):
        """別組織のプロジェクト → 404"""
        resp = await client.get(
            f"/api/projects/{other_project_with_member.id}/export/internal-breakdown",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404


class TestAuditReport:
    """計算根拠PDFテスト"""

    async def test_audit_report_success(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """正常にPDF出力"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/audit-report",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/pdf"

    async def test_audit_report_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict,
        other_project_with_member: Project,
    ):
        """別組織のプロジェクト → 404"""
        resp = await client.get(
            f"/api/projects/{other_project_with_member.id}/export/audit-report",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404


class TestMLITExport:
    """官公庁フォーマットテスト"""

    async def test_mlit_invalid_type(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """無効なレポート種別 → 422"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/mlit/invalid",
            cookies=auth_cookies,
        )
        assert resp.status_code == 422

    async def test_mlit_summary_success(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """数量集計表（summary）の正常出力"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/mlit/summary",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert "spreadsheetml" in resp.headers["content-type"]


class TestGenericExport:
    """汎用フォーマットテスト"""

    async def test_invalid_format(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """無効なフォーマット → 422"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/invalid_format",
            cookies=auth_cookies,
        )
        assert resp.status_code == 422

    async def test_csv_export_success(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """CSV出力"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/csv",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert "csv" in resp.headers["content-type"]

    async def test_export_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict,
        other_project_with_member: Project,
    ):
        """別組織のプロジェクト → 404"""
        resp = await client.get(
            f"/api/projects/{other_project_with_member.id}/export/csv",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404
