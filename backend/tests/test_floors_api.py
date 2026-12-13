"""階（Floor）API の回帰テスト（2026-07-28 フェーズ1-1）

固定する仕様:
- 階の追加・複製・更新・削除ができる（RC9階の実案件入力の前提）
- 複製: 部材・開口・通り芯を新IDでコピー・**pos_z はそのままコピー**・
  ロック/確認済みは未確定に戻す・親子リンクは複製セット内で張り直す
- elevation 変更でも **pos_z は書き換えない**
- 削除: 最後の1階は不可・ロック部材が居る階は409・FK依存順で削除
- IDOR: 他組織の階には触れない

2026-08-02 段階2でZ基準を確定したため、pos_z に関する2件の期待値を反転させた。
pos_z は「その階の床を0とした階内相対Z」で、世界座標は pos_z + floors.elevation。
階を複製しても階の高さを変えても、部材の**階内での高さ**は変わらないので pos_z は動かない。
旧実装は pos_z を絶対Zとみなして差分を足しており、階内相対で入る取込データと
食い違っていた（規約の正典: backend/src/db/queries/spatial_queries.py 冒頭）。
"""
import asyncio
from uuid import uuid4

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security import create_access_token
from src.db.models import Floor, Grid, Member, Organization, Project, User


def _cookies(user: User) -> dict:
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role,
    )}


@pytest_asyncio.fixture
async def floor_project(async_db_session: AsyncSession, test_organization: Organization, test_user: User):
    """1F（通り芯1本・親子つき部材2件・高さ1.5中心）を持つプロジェクト"""
    project = Project(id=uuid4(), organization_id=test_organization.id,
                      name="階APIテスト", created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    grid = Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="X1", coordinate=0.0)
    parent = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                    width=0.6, depth=0.6, height=3.0, pos_x=0.0, pos_y=0.0, pos_z=1.5)
    child = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
                   width=4.0, depth=0.2, height=3.0, pos_x=2.0, pos_y=0.0, pos_z=1.5,
                   parent_member_id=parent.id)
    async_db_session.add_all([project, floor, grid, parent, child])
    await async_db_session.commit()
    return project, floor


class TestFloorCreate:
    async def test_create_and_duplicate_name_rejected(
        self, client: AsyncClient, test_user: User, floor_project,
    ):
        project, _ = floor_project
        client.cookies.update(_cookies(test_user))
        r = await client.post(f"/api/projects/{project.id}/floors",
                              json={"name": "2F", "elevation": 3.0})
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "2F"

        r2 = await client.post(f"/api/projects/{project.id}/floors",
                               json={"name": "2F", "elevation": 6.0})
        assert r2.status_code == 400


class TestFloorDuplicate:
    async def test_duplicate_keeps_relative_z_resets_lock_and_remaps_parent(
        self, client: AsyncClient, async_db_session, test_user: User, floor_project,
    ):
        project, floor = floor_project
        # 複製元にロックを付けて「複製先では未確定に戻る」ことを検証
        await async_db_session.execute(
            text("UPDATE members SET is_locked = true WHERE floor_id = :f"),
            {"f": str(floor.id)})
        await async_db_session.commit()

        client.cookies.update(_cookies(test_user))
        r = await client.post(f"/api/floors/{floor.id}/duplicate",
                              json={"name": "2F", "elevation": 3.0})
        assert r.status_code == 200, r.text
        assert r.json()["member_count"] == 2
        new_floor_id = r.json()["id"]

        rows = (await async_db_session.execute(text("""
            SELECT name, pos_z, is_locked, parent_member_id
            FROM members WHERE floor_id = :f ORDER BY name
        """), {"f": new_floor_id})).all()
        by_name = {r_.name: r_ for r_ in rows}
        # 階内相対Zなのでそのまま複製される（絶対Zは 1.5 + 新elevation 3.0 = 4.5 になる）
        assert by_name["C1"].pos_z == 1.5
        assert by_name["C1"].is_locked is False    # 複製先は未確定
        # 親子は複製セット内の新IDへ張り直し（旧IDを指さない）
        assert by_name["W1"].parent_member_id is not None
        old_parent = (await async_db_session.execute(text(
            "SELECT id FROM members WHERE floor_id = :f AND name = 'C1'"),
            {"f": str(floor.id)})).scalar_one()
        assert by_name["W1"].parent_member_id != old_parent

        grids = (await async_db_session.execute(text(
            "SELECT count(*) FROM grids WHERE floor_id = :f"), {"f": new_floor_id})).scalar_one()
        assert grids == 1


class TestFloorUpdate:
    async def test_elevation_change_keeps_pos_z(
        self, client: AsyncClient, async_db_session, test_user: User, floor_project,
    ):
        """階の高さを変えても pos_z は動かない（階内相対Zだから階ごと一緒に動く）

        世界での高さは pos_z + floors.elevation = 1.5 + 4.0 = 5.5 になるが、
        それは3D形状を作るときに計算される値で、格納する pos_z は 1.5 のまま。
        """
        project, floor = floor_project
        client.cookies.update(_cookies(test_user))
        r = await client.patch(f"/api/floors/{floor.id}",
                               json={"elevation": 4.0})
        assert r.status_code == 200, r.text
        assert r.json()["elevation"] == 4.0
        z = (await async_db_session.execute(text(
            "SELECT min(pos_z) FROM members WHERE floor_id = :f"),
            {"f": str(floor.id)})).scalar_one()
        assert z == 1.5


class TestStoryHeightInput:
    """階高（story_height）の入力経路（2026-08-03 段階3-2 / 段階3 で検証を追加）

    なぜここを固定するか:
        story_height は **人が階の設定で入れる値ただ1つ**が出所で
        （breakdown_axes.axes_for_member）、この値が支保工の階高区分＝
        単価キー `CORE:…:{階高区分}` を選ぶ。つまり階の API が壊れると
        「間違った区分の単価が黙って当たり続ける」か
        「入れた階高が黙って消える」のどちらかが起きる。
        2026-08-03 の段階3検証時点で、この経路を確かめるテストは1件も無かった。
    """

    async def test_create_accepts_and_rejects_by_range(
        self, client: AsyncClient, test_user: User, floor_project,
    ):
        """未入力可・正の値のみ・上限あり（0 や桁の打ち間違いを弾く）"""
        project, _ = floor_project
        client.cookies.update(_cookies(test_user))

        ok = await client.post(f"/api/projects/{project.id}/floors",
                               json={"name": "2F", "elevation": 3.0,
                                     "story_height": 3.5})
        assert ok.status_code == 200, ok.text
        assert ok.json()["story_height"] == 3.5

        # 未入力（キーごと省略）は None のまま保持される。0 や既定値へ丸めない
        unset = await client.post(f"/api/projects/{project.id}/floors",
                                  json={"name": "3F", "elevation": 6.0})
        assert unset.status_code == 200, unset.text
        assert unset.json()["story_height"] is None

        for bad in (0, -1.0, 60.0):
            r = await client.post(f"/api/projects/{project.id}/floors",
                                  json={"name": f"NG{bad}", "elevation": 9.0,
                                        "story_height": bad})
            assert r.status_code == 422, f"階高 {bad} が通ってしまう: {r.text}"

    async def test_update_omitted_keeps_and_null_clears(
        self, client: AsyncClient, test_user: User, floor_project,
    ):
        """PATCH は **キー省略＝保持 / null＝未設定へ戻す**

        ここを取り違えると (a) 間違えて入れた階高を人が消せない
        （誤った区分の単価が当たり続ける）か、
        (b) 階名を直すたびに階高が消える、のどちらかが黙って起きる。
        """
        _, floor = floor_project
        client.cookies.update(_cookies(test_user))

        assert (await client.patch(f"/api/floors/{floor.id}",
                                   json={"story_height": 4.2})
                ).json()["story_height"] == 4.2

        # 階名だけ変更（story_height のキーを送らない）→ 階高は保持
        kept = await client.patch(f"/api/floors/{floor.id}", json={"name": "1FA"})
        assert kept.status_code == 200, kept.text
        assert kept.json()["story_height"] == 4.2

        # 明示的な null → 未設定へ戻る（人が消せる）
        cleared = await client.patch(f"/api/floors/{floor.id}",
                                     json={"story_height": None})
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["story_height"] is None

    async def test_question_fills_blank_height_only_once(
        self, client: AsyncClient, test_user: User, floor_project,
    ):
        """別の人が入力した階高を、開いたままの質問や再送で上書きしない。"""
        _, floor = floor_project
        url = f"/api/floors/{floor.id}"
        client.cookies.update(_cookies(test_user))
        blank_only = {"only_if_story_height_unset": True}
        assert (await client.patch(url, json=blank_only)).status_code == 422
        first = await client.patch(url, json={**blank_only, "story_height": 3.2})
        assert first.status_code == 200, first.text
        assert first.json()["story_height"] == 3.2
        conflict = await client.patch(url, json={**blank_only, "story_height": 4.0, "name": "別の名前"})
        assert conflict.status_code == 409, conflict.text
        saved = await client.patch(url, json={})
        assert saved.json()["story_height"] == 3.2
        assert saved.json()["name"] == "1F"
        # 従来の編集では、明示して訂正できる。
        assert (await client.patch(url, json={"story_height": 4.1})).json()["story_height"] == 4.1

    async def test_two_sessions_answering_the_same_blank_height_have_one_winner(
        self, real_client: AsyncClient, test_user: User, floor_project, read_back,
    ):
        _, floor = floor_project
        real_client.cookies.update(_cookies(test_user))
        responses = await asyncio.wait_for(asyncio.gather(*(
            real_client.patch(f"/api/floors/{floor.id}", json={
                "only_if_story_height_unset": True, "story_height": height,
            }) for height in (3.1, 4.2)
        )), timeout=15)
        assert sorted(r.status_code for r in responses) == [200, 409]
        winner = next(r.json()["story_height"] for r in responses if r.status_code == 200)
        async with read_back() as db:
            assert (await db.get(Floor, floor.id)).story_height == winner

    async def test_duplicate_inherits_but_lets_the_human_clear_it(
        self, client: AsyncClient, test_user: User, floor_project,
    ):
        """複製は既定で引き継ぐが、**人が空にした指定は握り潰さない**

        複製ダイアログは複製元の階高を初期表示する。人がそれを消して複製したら
        「この階の階高はまだ分からない」という明示的な意思表示なので、
        複製元の値を黙って入れてはいけない（その値が単価を選ぶ）。
        """
        _, floor = floor_project
        client.cookies.update(_cookies(test_user))
        await client.patch(f"/api/floors/{floor.id}", json={"story_height": 3.5})

        # キー省略 → 複製元を引き継ぐ
        inherited = await client.post(f"/api/floors/{floor.id}/duplicate",
                                      json={"name": "2F", "elevation": 3.0})
        assert inherited.status_code == 200, inherited.text
        assert inherited.json()["story_height"] == 3.5

        # 明示的な値 → その値
        explicit = await client.post(f"/api/floors/{floor.id}/duplicate",
                                     json={"name": "3F", "elevation": 6.0,
                                           "story_height": 4.8})
        assert explicit.json()["story_height"] == 4.8

        # 明示的な null（欄を空にして複製）→ 未設定のまま
        emptied = await client.post(f"/api/floors/{floor.id}/duplicate",
                                    json={"name": "4F", "elevation": 9.0,
                                          "story_height": None})
        assert emptied.status_code == 200, emptied.text
        assert emptied.json()["story_height"] is None, (
            "人が空にした階高に複製元の値が黙って入っている"
            "（一度も入力していない階高が支保工の単価を選ぶ）")


class TestFloorDelete:
    async def test_last_floor_protected(
        self, client: AsyncClient, test_user: User, floor_project,
    ):
        _, floor = floor_project
        client.cookies.update(_cookies(test_user))
        r = await client.delete(f"/api/floors/{floor.id}")
        assert r.status_code == 400

    async def test_locked_floor_protected_then_deletable(
        self, client: AsyncClient, async_db_session, test_user: User, floor_project,
    ):
        project, floor = floor_project
        client.cookies.update(_cookies(test_user))
        r = await client.post(f"/api/floors/{floor.id}/duplicate",
                              json={"name": "2F", "elevation": 3.0})
        new_floor_id = r.json()["id"]
        await async_db_session.execute(
            text("UPDATE members SET is_locked = true WHERE floor_id = :f"),
            {"f": new_floor_id})
        await async_db_session.commit()

        r2 = await client.delete(f"/api/floors/{new_floor_id}")
        assert r2.status_code == 409  # ロック部材は保護

        await async_db_session.execute(
            text("UPDATE members SET is_locked = false WHERE floor_id = :f"),
            {"f": new_floor_id})
        await async_db_session.commit()
        r3 = await client.delete(f"/api/floors/{new_floor_id}")
        assert r3.status_code == 200
        left = (await async_db_session.execute(text(
            "SELECT count(*) FROM floors WHERE id = :f"), {"f": new_floor_id})).scalar_one()
        assert left == 0


class TestFloorIdor:
    async def test_other_org_cannot_touch(
        self, client: AsyncClient, other_user: User, floor_project,
    ):
        project, floor = floor_project
        client.cookies.update(_cookies(other_user))
        assert (await client.post(f"/api/projects/{project.id}/floors",
                                  json={"name": "2F", "elevation": 3.0})).status_code == 404
        assert (await client.post(f"/api/floors/{floor.id}/duplicate",
                                  json={"name": "2F", "elevation": 3.0})).status_code == 404
        assert (await client.delete(f"/api/floors/{floor.id}")).status_code == 404
