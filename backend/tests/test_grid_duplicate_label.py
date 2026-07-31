"""通り芯ラベルの重複を拒否・可視化する回帰テスト（2026-07-31）

なぜ必要か:
  通り芯は梁・壁の長さを決める正典。ラベル→座標の解決は辞書（_build_grid_maps）で
  行うため、同じラベルが2本あると **後勝ちで片方が黙って採用され、間違った長さのまま
  計算が完走する**。エラーにならないので人が気づけない。

固定する仕様:
- 同一階・同一軸で同じラベルの新規登録は 400 で拒否（階名と同じ扱い）
- 表記ゆれ（Ｘ３ / X-3 / X 3）は正規化して同一とみなす
- 別の軸・別の階なら同じラベルでもよい
- 更新でラベルを変えて重複を作ることもできない（自分自身は除外）
- **既にある重複は自動統合しない**。どちらが図面の値かは人が図面で確かめる必要があるため、
  積算準備チェックで名指しして人に直してもらう
"""
from uuid import uuid4

from httpx import AsyncClient

from src.db.models import Floor, Grid, Member, Project


async def _floor(db, org, user, name="1F"):
    project = Project(id=uuid4(), organization_id=org.id, name="通り芯重複テスト",
                      created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name=name, elevation=0.0)
    db.add_all([project, floor])
    await db.commit()
    return project, floor


class TestRejectDuplicateLabel:
    async def test_same_label_same_axis_is_rejected(
            self, client: AsyncClient, async_db_session, test_organization,
            test_user, auth_cookies):
        _, floor = await _floor(async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        body = {"axis_type": "X", "label": "X1", "coordinate": 0.0}
        r1 = await client.post(f"/api/floors/{floor.id}/grids", json=body)
        assert r1.status_code == 200
        r2 = await client.post(f"/api/floors/{floor.id}/grids",
                               json={**body, "coordinate": 0.2})
        assert r2.status_code == 400
        body = r2.json()
        msg = body.get("detail") or (body.get("error") or {}).get("message") or ""
        assert "既にこの階に存在します" in msg

    async def test_label_variants_are_treated_as_same(
            self, client: AsyncClient, async_db_session, test_organization,
            test_user, auth_cookies):
        """Ｘ１ / X-1 / X 1 は同じ通り芯として扱う（符号表と同じ正規化）"""
        _, floor = await _floor(async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        await client.post(f"/api/floors/{floor.id}/grids",
                          json={"axis_type": "X", "label": "X1", "coordinate": 0.0})
        for variant in ("Ｘ１", "X-1", "X 1"):
            r = await client.post(f"/api/floors/{floor.id}/grids",
                                  json={"axis_type": "X", "label": variant,
                                        "coordinate": 1.0})
            assert r.status_code == 400, f"{variant} は X1 と同一とみなす"

    async def test_other_axis_is_allowed(
            self, client: AsyncClient, async_db_session, test_organization,
            test_user, auth_cookies):
        """X と Y は別空間なので同じラベルでもよい"""
        _, floor = await _floor(async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        await client.post(f"/api/floors/{floor.id}/grids",
                          json={"axis_type": "X", "label": "A", "coordinate": 0.0})
        r = await client.post(f"/api/floors/{floor.id}/grids",
                              json={"axis_type": "Y", "label": "A", "coordinate": 0.0})
        assert r.status_code == 200

    async def test_update_cannot_create_duplicate(
            self, client: AsyncClient, async_db_session, test_organization,
            test_user, auth_cookies):
        _, floor = await _floor(async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        await client.post(f"/api/floors/{floor.id}/grids",
                          json={"axis_type": "X", "label": "X1", "coordinate": 0.0})
        r2 = await client.post(f"/api/floors/{floor.id}/grids",
                               json={"axis_type": "X", "label": "X2", "coordinate": 9.1})
        gid = r2.json()["id"]
        # X2 を X1 に変えようとすると拒否
        r = await client.put(f"/api/grids/{gid}",
                             json={"axis_type": "X", "label": "X1", "coordinate": 9.1})
        assert r.status_code == 400

    async def test_update_self_is_allowed(
            self, client: AsyncClient, async_db_session, test_organization,
            test_user, auth_cookies):
        """自分自身のラベルを変えずに座標だけ直せる（自分は重複判定から除外）"""
        _, floor = await _floor(async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        r1 = await client.post(f"/api/floors/{floor.id}/grids",
                               json={"axis_type": "X", "label": "X1", "coordinate": 0.0})
        gid = r1.json()["id"]
        r = await client.put(f"/api/grids/{gid}",
                             json={"axis_type": "X", "label": "X1", "coordinate": 0.2})
        assert r.status_code == 200
        assert r.json()["coordinate"] == 0.2


class TestExistingDuplicatesAreSurfaced:
    async def test_readiness_names_the_duplicates(
            self, client: AsyncClient, async_db_session, test_organization,
            test_user, auth_cookies):
        """既にある重複は自動統合せず、積算準備チェックで名指しする"""
        project, floor = await _floor(async_db_session, test_organization, test_user)
        # 部材が0件だと「部材がありません」が error になり can_calculate が False になる。
        # ここで見たいのは「重複は積算を止めない」なので部材を1件置く
        async_db_session.add(Member(
            id=uuid4(), floor_id=floor.id, type="COL", name="C1",
            width=0.9, depth=1.0, height=3.5, pos_x=0, pos_y=0, pos_z=1.75))
        # API を通さず直接入れる（過去データ相当）
        async_db_session.add_all([
            Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="X1", coordinate=0.0),
            Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="X1", coordinate=0.2),
        ])
        await async_db_session.commit()

        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{project.id}/readiness")
        item = next((i for i in r.json()["items"] if i["key"] == "grid_duplicates"), None)
        assert item is not None, "重複を人に見せる"
        assert item["level"] == "warning"
        assert "X1" in (item["hint_ja"] or "")
        # 積算自体は止めない（防御でなく導線）
        assert r.json()["summary"]["can_calculate"] is True
