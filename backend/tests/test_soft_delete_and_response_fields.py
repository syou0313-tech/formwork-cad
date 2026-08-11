"""ソフト削除の保存と、応答フィールドの欠落の回帰テスト（2026-08-11 バグハント）

固定する仕様:
1. PUT /api/members/{id} に is_deleted を明示して送ったら **保存される**。
   旧実装はこの列を一度も代入しておらず、画面の🗑️（PUT で is_deleted=true を送る）が
   保存されないまま「ゴミ箱に移動しました」と出て、リロードで復活していた。
   削除したはずの部材は積算にも残り続ける＝数量が消したつもりの分だけ多いまま出る。
2. is_deleted を**送らない**更新では削除状態を変えない。
   MemberCreate の既定 False をそのまま代入すると、削除済み部材の改名1回で黙って復活する。
3. GET /api/projects/{id} の応答に is_deleted が載る。
   画面はゴミ箱方式（削除済みも受け取り取り消し線＋復元ボタン）なので、
   応答に無いと削除状態が再読込のたびに消える。
4. GET /api/projects/{id} の応答に story_height が載る。
   DB には保存されているのに応答へ積んでおらず、階設定が常に「未設定」表示だった。
"""
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Member, Organization, Project, User


async def _seed(db: AsyncSession, org: Organization, user: User):
    project = Project(id=uuid4(), name="ソフト削除テスト",
                      organization_id=org.id, created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F",
                  elevation=0.0, story_height=3.4)
    member = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                    width=0.8, depth=0.8, height=3.0,
                    pos_x=0.0, pos_y=0.0, pos_z=1.5)
    db.add_all([project, floor, member])
    await db.commit()
    return project, floor, member


def _payload(member, **overrides) -> dict:
    """PUT が受ける MemberCreate 相当（画面は部材全体を送り返す）"""
    body = {
        "type": member.type, "name": member.name,
        "width": member.width, "depth": member.depth, "height": member.height,
        "pos_x": member.pos_x, "pos_y": member.pos_y, "pos_z": member.pos_z,
        "is_confirmed": False, "is_locked": False,
    }
    body.update(overrides)
    return body


class TestSoftDeletePersists:
    async def test_put_saves_is_deleted(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session: AsyncSession, test_organization: Organization,
            test_user: User):
        """🗑️（PUT で is_deleted=true）が DB に保存される"""
        project, _floor, member = await _seed(
            async_db_session, test_organization, test_user)

        resp = await client.put(f"/api/members/{member.id}", cookies=auth_cookies,
                                json=_payload(member, is_deleted=True))
        assert resp.status_code == 200, resp.text

        saved = (await async_db_session.execute(text(
            "SELECT is_deleted FROM members WHERE id = CAST(:mid AS uuid)"
        ), {"mid": str(member.id)})).scalar()
        assert saved is True, "ソフト削除が保存されていない（旧実装のバグ）"

    async def test_put_can_restore(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session: AsyncSession, test_organization: Organization,
            test_user: User):
        """is_deleted=false を送れば復元できる（ゴミ箱からの戻し）"""
        project, _floor, member = await _seed(
            async_db_session, test_organization, test_user)
        await client.put(f"/api/members/{member.id}", cookies=auth_cookies,
                         json=_payload(member, is_deleted=True))
        resp = await client.put(f"/api/members/{member.id}", cookies=auth_cookies,
                                json=_payload(member, is_deleted=False))
        assert resp.status_code == 200, resp.text
        saved = (await async_db_session.execute(text(
            "SELECT is_deleted FROM members WHERE id = CAST(:mid AS uuid)"
        ), {"mid": str(member.id)})).scalar()
        assert saved is False

    async def test_update_without_is_deleted_keeps_state(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session: AsyncSession, test_organization: Organization,
            test_user: User):
        """is_deleted を送らない更新で削除状態を変えない。

        既定値 False をそのまま代入する実装にすると、削除済み部材の改名1回で
        黙って復活し、数量が増える（新しい沈黙を作らないための条件）。
        """
        project, _floor, member = await _seed(
            async_db_session, test_organization, test_user)
        await client.put(f"/api/members/{member.id}", cookies=auth_cookies,
                         json=_payload(member, is_deleted=True))

        body = _payload(member)          # is_deleted を含めない
        body["name"] = "改名しただけ"
        resp = await client.put(f"/api/members/{member.id}", cookies=auth_cookies,
                                json=body)
        assert resp.status_code == 200, resp.text

        row = (await async_db_session.execute(text(
            "SELECT name, is_deleted FROM members WHERE id = CAST(:mid AS uuid)"
        ), {"mid": str(member.id)})).first()
        assert row[0] == "改名しただけ", "改名が保存されていない"
        assert row[1] is True, "is_deleted を送っていないのに削除状態が戻った"


class TestResponseFieldsNotDropped:
    async def test_project_response_carries_is_deleted_and_story_height(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session: AsyncSession, test_organization: Organization,
            test_user: User):
        """案件詳細の応答に is_deleted と story_height が載る。

        どちらも DB には保存されているのに応答へ積んでおらず、
        画面は「削除が再読込で戻る」「階高が常に未設定」に見えていた。
        """
        project, _floor, member = await _seed(
            async_db_session, test_organization, test_user)
        await client.put(f"/api/members/{member.id}", cookies=auth_cookies,
                         json=_payload(member, is_deleted=True))

        data = (await client.get(f"/api/projects/{project.id}",
                                 cookies=auth_cookies)).json()
        floor = data["floors"][0]
        assert floor["story_height"] == 3.4, \
            f"階高が応答に載っていない: {floor.get('story_height')}"

        target = [m for m in floor["members"] if m["id"] == str(member.id)]
        assert target, "部材が応答から消えた（ゴミ箱方式では削除済みも返す）"
        assert target[0]["is_deleted"] is True, \
            "is_deleted が応答に載っていない（画面が削除状態を復元できない）"
