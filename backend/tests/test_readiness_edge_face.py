"""小口（端部の見付け面）の扱いを人間に問う導線の回帰テスト（2026-07-31）

固定する仕様:
- スラブ・梁の端部を型枠に拾うかは「現場による」（檀社長ヒアリング回答）。
  会社共通の固定ルールにせず、**図面を解析した後に案件ごとへ人間が答える**（翔さん指示）
- 部材が1件も無い＝まだ解析していない段階では問わない（意味のない問いを出さない）
- 未確定は warning（積算は実行できる。error にして止めない＝防御でなく導線）
- 人間が答えた後は ok として記録が残る
"""
from uuid import uuid4

from httpx import AsyncClient

from src.db.models import Floor, Member, Project


async def _project_with_members(db, org, user, settings=None):
    project = Project(id=uuid4(), organization_id=org.id, name="小口テスト",
                      created_by=user.id, settings=settings)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    member = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                    width=0.9, depth=1.0, height=3.5, pos_x=0, pos_y=0, pos_z=1.75)
    db.add_all([project, floor, member])
    await db.commit()
    return project


def _item(payload, key):
    return next((i for i in payload["items"] if i["key"] == key), None)


class TestEdgeFacePolicyPrompt:
    async def test_asks_after_analysis(self, client: AsyncClient, async_db_session,
                                       test_organization, test_user, auth_cookies):
        project = await _project_with_members(async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{project.id}/readiness")
        assert r.status_code == 200
        item = _item(r.json(), "edge_face_policy")
        assert item is not None, "解析後は小口の扱いを人間に問う"
        assert item["level"] == "warning"
        assert "現場によって" in (item["hint_ja"] or "")

    async def test_does_not_ask_before_analysis(self, client: AsyncClient, async_db_session,
                                                test_organization, test_user, auth_cookies):
        """部材が無い＝まだ図面を解析していない段階では問わない"""
        project = Project(id=uuid4(), organization_id=test_organization.id,
                          name="小口テスト（空）", created_by=test_user.id)
        async_db_session.add(project)
        await async_db_session.commit()
        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{project.id}/readiness")
        assert _item(r.json(), "edge_face_policy") is None

    async def test_answered_is_recorded(self, client: AsyncClient, async_db_session,
                                        test_organization, test_user, auth_cookies):
        project = await _project_with_members(async_db_session, test_organization, test_user,
                                              settings={"edge_face_policy": "include"})
        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{project.id}/readiness")
        item = _item(r.json(), "edge_face_policy")
        assert item["level"] == "ok"
        assert "拾う" in item["label_ja"]

    async def test_unanswered_does_not_block_calculation(
            self, client: AsyncClient, async_db_session, test_organization, test_user, auth_cookies):
        """未確定でも積算は実行できる（防御でなく導線）"""
        project = await _project_with_members(async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{project.id}/readiness")
        assert r.json()["summary"]["can_calculate"] is True
