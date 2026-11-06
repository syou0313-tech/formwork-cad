"""準備チェックから小口の選択を撤去した回帰テスト（2026-11-06）

小口の扱いは基準で決まるので問わない。保存済みの設定があっても出さず、古い画面が値を送っても失敗しない。
"""
from uuid import uuid4

import pytest
from httpx import AsyncClient

from src.db.models import Floor, Member, Project


@pytest.mark.parametrize("settings", [None, {"edge_face_policy": "include"}])
async def test_readiness_does_not_ask_edge_face_policy(
    client: AsyncClient, async_db_session, test_organization, test_user, auth_cookies, settings,
):
    project = Project(id=uuid4(), organization_id=test_organization.id, name="小口テスト",
                      created_by=test_user.id, settings=settings)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    member = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                    width=0.9, depth=1.0, height=3.5, pos_x=0, pos_y=0, pos_z=1.75)
    async_db_session.add_all([project, floor, member])
    await async_db_session.commit()
    client.cookies.update(auth_cookies)
    response = await client.get(f"/api/projects/{project.id}/readiness")
    assert response.status_code == 200
    assert all(item["key"] != "edge_face_policy" for item in response.json()["items"])


async def test_old_screen_can_still_send_the_setting(
    client: AsyncClient, async_db_session, test_organization, test_user, auth_cookies,
):
    project = Project(id=uuid4(), organization_id=test_organization.id, name="小口テスト",
                      created_by=test_user.id)
    async_db_session.add(project)
    await async_db_session.commit()
    client.cookies.update(auth_cookies)
    response = await client.put(f"/api/projects/{project.id}", json={"settings": {"edge_face_policy": "exclude"}})
    assert response.status_code == 200
