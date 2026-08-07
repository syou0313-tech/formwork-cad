"""S10 走行中タスクの発見（GET /projects/{id}/tasks/active）のテスト（2026-08-07）

固定する仕様:
- 既知タスク名4種の**完全一致IN**（LIKE 禁止＝S2 の教訓）。紛らわしい別名は拾わない
- PENDING/RUNNING のみ（COMPLETED/FAILED は「走行中」でない）
- org-scoped（他社案件は 404・読み取り行列にも登録済み）
- kind 判定（import / import_batch / classify / calculation）
"""
from uuid import uuid4

from httpx import AsyncClient

from src.db.models import BackgroundTask, Floor, Project, TaskStatus


async def _seed_project(db, org, user):
    project = Project(id=uuid4(), organization_id=org.id,
                      name=f"走行中タスク_{uuid4().hex[:6]}", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add_all([project, floor])
    await db.commit()
    return project


def _task(org_id, name, status=TaskStatus.RUNNING):
    return BackgroundTask(id=uuid4(), organization_id=org_id, name=name,
                          status=status, result={"progress": 10})


class TestActiveTasks:
    async def test_lists_running_known_tasks_with_kind(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        project = await _seed_project(async_db_session, test_organization,
                                      test_user)
        pid = project.id
        async_db_session.add_all([
            _task(test_organization.id, f"ai-import-batch-{pid}"),
            _task(test_organization.id, f"Calculate Quantities for Project {pid}",
                  TaskStatus.PENDING),
        ])
        await async_db_session.commit()

        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{pid}/tasks/active")
        assert r.status_code == 200, r.text
        payload = r.json()
        assert payload["total"] == 2
        kinds = {t["kind"] for t in payload["tasks"]}
        assert kinds == {"import_batch", "calculation"}

    async def test_exact_match_only_no_like(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        """紛らわしい名前（前方一致・別案件ID付き）を拾わない＝LIKE 禁止の実証"""
        project = await _seed_project(async_db_session, test_organization,
                                      test_user)
        pid = project.id
        async_db_session.add_all([
            # 別案件のタスク（同一 org）
            _task(test_organization.id, f"ai-import-{uuid4()}"),
            # 前方一致だけの偽物
            _task(test_organization.id, f"ai-import-{pid}-retry"),
            _task(test_organization.id, f"ai-import-{pid}"),  # 本物
        ])
        await async_db_session.commit()

        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{pid}/tasks/active")
        assert r.status_code == 200
        payload = r.json()
        assert payload["total"] == 1, [t["name"] for t in payload["tasks"]]
        assert payload["tasks"][0]["name"] == f"ai-import-{pid}"

    async def test_finished_tasks_are_excluded(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        project = await _seed_project(async_db_session, test_organization,
                                      test_user)
        pid = project.id
        async_db_session.add_all([
            _task(test_organization.id, f"ai-import-{pid}", TaskStatus.COMPLETED),
            _task(test_organization.id, f"ai-classify-{pid}", TaskStatus.FAILED),
        ])
        await async_db_session.commit()

        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{pid}/tasks/active")
        assert r.status_code == 200
        assert r.json()["total"] == 0

    async def test_other_org_project_is_404(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, other_organization, other_user,
            auth_cookies):
        other_project = await _seed_project(async_db_session,
                                            other_organization, other_user)
        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{other_project.id}/tasks/active")
        assert r.status_code == 404
