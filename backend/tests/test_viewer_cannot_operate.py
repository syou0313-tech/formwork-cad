"""閲覧専用ユーザー（viewer）が作業系ルートを実行できないことの回帰テスト（2026-08-11）

走査テスト（test_write_role_coverage.py）は「コードにチェックの文字列があるか」しか見ない。
ここは**実際に叩いて 403 になること**を確かめる。2026-08-10 に PUT /api/projects で
見つかった穴の横展開で、取込・積算実行・undo・座標補正・タスク中止など15ルートが
viewer に開いていた（＝閲覧のつもりのアカウントが数量を動かせた）。

viewer に開いたままにするもの（意図的）:
    出力（/export/...）は require_export_permission が別に管理しており、
    「見る・出す」は viewer の仕事なので通す。ここでは扱わない。
"""
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security import create_access_token, get_password_hash
from src.db.models import Floor, Member, Organization, Project, User


@pytest.fixture
async def viewer_cookies(async_db_session: AsyncSession,
                         test_organization: Organization) -> dict:
    viewer = User(
        id=uuid4(),
        organization_id=test_organization.id,
        email=f"viewer_{uuid4().hex[:8]}@test.com",
        hashed_password=get_password_hash("password123"),
        role="viewer",
    )
    async_db_session.add(viewer)
    await async_db_session.commit()
    token = create_access_token(user_id=viewer.id,
                                organization_id=viewer.organization_id,
                                role=viewer.role)
    return {"access_token": token}


@pytest.fixture
async def seeded(async_db_session: AsyncSession, test_organization: Organization,
                 test_user: User):
    project = Project(id=uuid4(), name="viewer遮断テスト",
                      organization_id=test_organization.id, created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    member = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                    width=0.8, depth=0.8, height=3.0,
                    pos_x=0.0, pos_y=0.0, pos_z=1.5)
    async_db_session.add_all([project, floor, member])
    await async_db_session.commit()
    return project, floor, member


class TestViewerCannotRunWorkRoutes:
    async def test_viewer_is_blocked_on_work_routes(
            self, client: AsyncClient, viewer_cookies: dict, seeded):
        """作業系ルートは viewer に 403 を返す（1本ずつ実測）"""
        project, floor, member = seeded
        pid, fid = project.id, floor.id

        cases = [
            ("POST", f"/api/projects/{pid}/calculation/recalc", {}),
            ("POST", f"/api/projects/{pid}/openings/process", {}),
            ("POST", f"/api/projects/{pid}/estimation/calculate", {}),
            ("POST", f"/api/projects/{pid}/rebar/calculate", {}),
            ("POST", f"/api/operation-logs/undo", {"json": {"project_id": str(pid)}}),
            ("POST", "/api/spatial-calc/nudge", {"json": {"project_id": str(pid)}}),
            ("POST", "/api/spatial-calc/validate", {"json": {"project_id": str(pid)}}),
            ("POST", "/api/spatial-calc/calculate/quantities",
             {"json": {"project_id": str(pid)}}),
        ]
        leaked = []
        for method, url, kwargs in cases:
            resp = await client.request(method, url, cookies=viewer_cookies, **kwargs)
            # 403 が正。404/422 は「別の理由で弾かれた」＝役割チェックの証明にならない
            if resp.status_code != 403:
                leaked.append(f"{method} {url} → {resp.status_code}")
        assert not leaked, (
            "閲覧専用ユーザーが作業系ルートを実行できます（403 以外が返りました）:\n  "
            + "\n  ".join(leaked))

    async def test_member_can_still_run(
            self, client: AsyncClient, auth_cookies: dict, seeded):
        """締めすぎていないこと: 通常ユーザー（MEMBER 以上）は 403 にならない

        これが無いと「全部 403 にすれば緑」になり、機能を殺す修正が通ってしまう。
        """
        project, _floor, _member = seeded
        resp = await client.post(
            f"/api/projects/{project.id}/estimation/calculate", cookies=auth_cookies)
        assert resp.status_code != 403, \
            f"通常ユーザーまで弾いている（締めすぎ）: {resp.status_code} {resp.text[:200]}"
