"""
デモ用の解析（use_mock）は環境設定で許可した時だけ受ける

use_mock は架空の部材を案件へ入れ、図面の入力検査も飛ばす。試用環境は DEBUG=true で
動くので DEBUG には連動させず、専用の設定（既定は不許可）で止める。
"""
from unittest.mock import patch
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import Settings
from src.db.models import BackgroundTask, Floor, Member, Organization, Project, User


async def _project_floor(db: AsyncSession, org_id, user_id):
    project = Project(id=uuid4(), name="デモ遮断", description="", organization_id=org_id, created_by=user_id)
    db.add(project)
    await db.commit()
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(floor)
    await db.commit()
    return project, floor


async def _counts(db: AsyncSession, project: Project, floor: Floor) -> tuple[int, int]:
    tasks = (await db.execute(
        select(func.count()).select_from(BackgroundTask).where(
            BackgroundTask.name == f"ai-import-{project.id}")
    )).scalar_one()
    members = (await db.execute(
        select(func.count()).select_from(Member).where(Member.floor_id == floor.id)
    )).scalar_one()
    return tasks, members


def test_default_is_not_allowed():
    assert Settings.model_fields["ALLOW_MOCK_AI_IMPORT"].default is False


class TestMockImportGate:

    async def test_rejected_without_file(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, test_organization: Organization, auth_cookies: dict,
    ):
        project, floor = await _project_floor(async_db_session, test_organization.id, test_user.id)
        with patch("src.tasks.calculation_tasks.import_ai_layout_task") as task:
            resp = await client.post(
                f"/api/projects/{project.id}/floors/{floor.id}/import/ai?use_mock=true",
                cookies=auth_cookies,
            )
        assert resp.status_code == 403, resp.text
        assert "デモ用の解析はこの環境では使えません" in resp.json()["error"]["message"]
        task.apply_async.assert_not_called()
        assert await _counts(async_db_session, project, floor) == (0, 0)

    async def test_rejected_with_file(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, test_organization: Organization, auth_cookies: dict,
    ):
        project, floor = await _project_floor(async_db_session, test_organization.id, test_user.id)
        with patch("src.tasks.calculation_tasks.import_ai_layout_task") as task:
            resp = await client.post(
                f"/api/projects/{project.id}/floors/{floor.id}/import/ai?use_mock=true",
                cookies=auth_cookies,
                files={"file": ("dummy.pdf", b"dummy", "application/pdf")},
            )
        assert resp.status_code == 403, resp.text
        task.apply_async.assert_not_called()
        assert await _counts(async_db_session, project, floor) == (0, 0)

    async def test_other_organization_stays_404(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, test_organization: Organization, other_auth_cookies: dict,
    ):
        project, floor = await _project_floor(async_db_session, test_organization.id, test_user.id)
        resp = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai?use_mock=true",
            cookies=other_auth_cookies,
        )
        assert resp.status_code == 404, resp.text

    async def test_accepted_when_allowed(
        self, allow_mock_ai_import, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, test_organization: Organization, auth_cookies: dict,
    ):
        project, floor = await _project_floor(async_db_session, test_organization.id, test_user.id)
        with patch("src.tasks.calculation_tasks.import_ai_layout_task") as task:
            resp = await client.post(
                f"/api/projects/{project.id}/floors/{floor.id}/import/ai?use_mock=true",
                cookies=auth_cookies,
            )
        assert resp.status_code in (200, 202), resp.text
        task.apply_async.assert_called_once()
        args = task.apply_async.call_args.kwargs.get("args") or task.apply_async.call_args.args[0]
        assert args[3] is True  # use_mock が worker へ渡る
