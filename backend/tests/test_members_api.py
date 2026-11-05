"""
部材 API テスト（CRUD + IDOR防止 + 型枠区分）
"""
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Member, Organization, Project, User


@pytest.fixture
async def test_project(
    async_db_session: AsyncSession,
    test_organization: Organization,
    test_user: User,
) -> Project:
    """テスト用プロジェクト + 階"""
    project = Project(
        id=uuid4(),
        name="テストプロジェクト",
        organization_id=test_organization.id,
        created_by=test_user.id,
    )
    async_db_session.add(project)
    await async_db_session.flush()

    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.commit()
    await async_db_session.refresh(project)
    return project


@pytest.fixture
async def test_floor(async_db_session: AsyncSession, test_project: Project) -> Floor:
    """テスト用階"""
    from sqlalchemy import select
    result = await async_db_session.execute(
        select(Floor).where(Floor.project_id == test_project.id)
    )
    return result.scalar_one()


@pytest.fixture
async def other_project(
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


@pytest.fixture
async def other_floor(async_db_session: AsyncSession, other_project: Project) -> Floor:
    """別組織の階（IDOR テスト用）"""
    from sqlalchemy import select
    result = await async_db_session.execute(
        select(Floor).where(Floor.project_id == other_project.id)
    )
    return result.scalar_one()


def error_message(resp) -> str:
    """エラー本文の人向けメッセージ

    src/core/error_handlers.py が HTTPException を
    {"error": {"code", "message", "details"}} に統一するため、そこから取る。
    """
    body = resp.json()
    if isinstance(body, dict) and "error" in body:
        return str(body["error"].get("message", ""))
    return str(body.get("detail", ""))


MEMBER_PAYLOAD = {
    "type": "COL",
    "name": "C1",
    "width": 0.8,
    "height": 3.0,
    "depth": 0.8,
    "pos_x": 5.0,
    "pos_y": 5.0,
    "pos_z": 0.0,
    "formwork_type": "EXPOSED",
    "location_type": "FOUNDATION",
}


class TestMemberCreate:
    """部材作成テスト"""

    async def test_create_member_success(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """正常に部材作成"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["type"] == "COL"
        assert data["name"] == "C1"
        assert data["formwork_type"] == "EXPOSED"
        assert data["location_type"] == "FOUNDATION"

    async def test_create_member_unauthenticated(
        self, client: AsyncClient, test_floor: Floor,
    ):
        """未認証で拒否"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            json=MEMBER_PAYLOAD,
        )
        assert resp.status_code == 401

    async def test_create_member_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict, other_floor: Floor,
    ):
        """別組織の階に部材作成 → 404"""
        resp = await client.post(
            f"/api/floors/{other_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        assert resp.status_code == 404

    async def test_create_member_default_classification(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """型枠区分省略時はデフォルト値"""
        payload = {
            "type": "WAL", "name": "W1",
            "width": 5.0, "height": 3.0, "depth": 0.2,
            "pos_x": 0, "pos_y": 0, "pos_z": 0,
        }
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=payload,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["formwork_type"] == "NORMAL"
        assert data["location_type"] == "ABOVE_GROUND"


class TestMemberList:
    """部材一覧テスト"""

    async def test_list_members_empty(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """空の一覧"""
        resp = await client.get(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 0
        assert data["members"] == []

    async def test_list_members_with_data(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """部材作成後に一覧で取得可能"""
        await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        resp = await client.get(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert resp.json()["total"] == 1

    async def test_list_members_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict, other_floor: Floor,
    ):
        """別組織の階の部材一覧 → 404"""
        resp = await client.get(
            f"/api/floors/{other_floor.id}/members",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404


class TestMemberGetAndDelete:
    """部材取得・削除テスト"""

    async def test_get_member_success(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """作成した部材を取得"""
        create_resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        member_id = create_resp.json()["id"]

        resp = await client.get(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert resp.json()["id"] == member_id

    async def test_get_member_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict,
        other_floor: Floor, other_auth_cookies: dict,
    ):
        """別組織の部材を取得 → 404"""
        # 別組織で部材作成
        create_resp = await client.post(
            f"/api/floors/{other_floor.id}/members",
            cookies=other_auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        member_id = create_resp.json()["id"]

        # 自組織の認証で他組織の部材にアクセス
        resp = await client.get(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404

    async def test_delete_member_success(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """部材削除"""
        create_resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        member_id = create_resp.json()["id"]

        resp = await client.delete(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200

        # 削除後は取得不可
        resp2 = await client.get(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
        )
        assert resp2.status_code == 404


class TestMemberProperties:
    """部材固有の属性（properties）の往復（2026-08-01 段階1-2）

    何を固定する仕様か:
        階段の段数・蹴上・踏面は金額に直結する（未保存だと段型枠を計上できず
        階段が約41%過小になる）。画面が入れた値が保存され、読み直しても
        同じ値が返ることを固定する。
    """

    STAIR_PAYLOAD = {
        "type": "STR",
        "name": "階段1",
        "width": 1.2,
        "height": 1.8,
        "depth": 3.6,
        "pos_x": 0.0,
        "pos_y": 0.0,
        "pos_z": 0.0,
    }

    async def test_properties_round_trip_through_put(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """POST で作った階段に PUT で段情報を入れると、GET で同じ値が返る"""
        create_resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=self.STAIR_PAYLOAD,
        )
        assert create_resp.status_code == 200
        assert create_resp.json()["properties"] == {"human_modified": True}  # 人の追加を再取込から保護
        member_id = create_resp.json()["id"]

        stair_props = {"step_count": 12, "riser": 150, "tread": 300}
        put_resp = await client.put(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
            json={**self.STAIR_PAYLOAD, "properties": stair_props},
        )
        assert put_resp.status_code == 200
        assert put_resp.json()["properties"] == {**stair_props, "human_modified": True}

        get_resp = await client.get(f"/api/members/{member_id}", cookies=auth_cookies)
        assert get_resp.status_code == 200
        assert get_resp.json()["properties"] == {**stair_props, "human_modified": True}

    async def test_properties_are_kept_when_request_omits_them(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """properties を含まない PUT は保存済みの段情報を消さない

        画面や外部連携が部材の一部だけを送ってきた時に段数が黙って消えると、
        次の積算で階段だけ数量が減る（人は気づけない）。
        """
        create_resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json={**self.STAIR_PAYLOAD,
                  "properties": {"step_count": 12, "riser": 150, "tread": 300}},
        )
        member_id = create_resp.json()["id"]

        put_resp = await client.put(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
            json={**self.STAIR_PAYLOAD, "name": "階段1改"},  # properties を送らない
        )
        assert put_resp.status_code == 200
        assert put_resp.json()["name"] == "階段1改"
        assert put_resp.json()["properties"] == {
            "step_count": 12, "riser": 150, "tread": 300, "human_modified": True}

    async def test_properties_can_be_cleared_explicitly(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """明示的に {} を送れば消せる（消す意思の表明だけを受け付ける）"""
        create_resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json={**self.STAIR_PAYLOAD, "properties": {"step_count": 12}},
        )
        member_id = create_resp.json()["id"]

        put_resp = await client.put(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
            json={**self.STAIR_PAYLOAD, "properties": {}},
        )
        assert put_resp.status_code == 200
        assert put_resp.json()["properties"] == {"human_modified": True}

    async def test_bulk_create_keeps_properties(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """一括作成（AI取込の受け口）でも段情報が保存される"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members/bulk",
            cookies=auth_cookies,
            json=[{**self.STAIR_PAYLOAD,
                   "properties": {"step_count": 14, "riser": 175, "tread": 280}}],
        )
        assert resp.status_code == 200
        assert resp.json()[0]["properties"] == {
            "step_count": 14, "riser": 175, "tread": 280, "human_modified": True}


class TestDimensionRange:
    """寸法の受け入れ範囲（2026-08-03 段階4-7）

    何を固定する仕様か:
        単位は m。mm のつもりで打った 900（＝幅 900 m）のような
        物理的にあり得ない値を入口で **理由つきで** 拒否する。
        黙って丸めたり切り捨てたりしない（数量が 1000 倍になった数字が
        そのまま内訳書と提出金額に乗るのを止める）。

    範囲そのものは暫定値であり積算基準ではない
        （src/api/members.py の _DEFAULT_DIMENSION_MAX_M / MEMBER_DIMENSION_MAX_M）。
    """

    async def test_width_900m_is_rejected_with_reason(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """幅 900 m は 400。本文に単位・受信値・正しい入力例が出る"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json={**MEMBER_PAYLOAD, "width": 900.0},
        )
        assert resp.status_code == 400
        detail = error_message(resp)
        assert "幅" in detail
        assert "900" in detail          # 受信値
        assert "単位は m" in detail      # なぜ弾いたか
        assert "0.9" in detail          # mm で打った場合の正しい値
        assert "積算基準ではありません" in detail  # 範囲が仮であること

    async def test_negative_dimension_is_rejected(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """負の寸法は 400（下限）"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json={**MEMBER_PAYLOAD, "height": -1.0},
        )
        assert resp.status_code == 400
        assert "高さ" in error_message(resp)
        assert "負の値" in error_message(resp)

    async def test_type_specific_limit_rejects_out_of_range(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """部材型ごとの範囲: スラブ厚 5 m は既定の全体上限(100m)内でも拒否される"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json={"type": "SLB", "name": "S1", "width": 6.0, "depth": 5.0,
                  "height": 5.0, "pos_x": 0, "pos_y": 0, "pos_z": 0},
        )
        assert resp.status_code == 400
        detail = error_message(resp)
        assert "SLB" in detail
        assert "0〜2 m" in detail  # SLB の height 上限

    async def test_in_range_dimensions_pass(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """実データの最大級（COL 高 28m）は通す＝正常な値を巻き込まない"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json={**MEMBER_PAYLOAD, "width": 1.0, "depth": 1.05, "height": 28.0},
        )
        assert resp.status_code == 200
        assert resp.json()["height"] == 28.0

    async def test_zero_is_treated_as_unset_not_rejected(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """0 は「未入力」。既存データ（YDS 幅 0 等）と補完挙動を壊さない"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json={**MEMBER_PAYLOAD, "height": 0.0},
        )
        assert resp.status_code == 200

    async def test_update_rejects_out_of_range_without_partial_write(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """PUT が範囲外で落ちたとき、名称だけ変わった中途半端な状態を残さない"""
        create_resp = await client.post(
            f"/api/floors/{test_floor.id}/members",
            cookies=auth_cookies,
            json=MEMBER_PAYLOAD,
        )
        member_id = create_resp.json()["id"]

        put_resp = await client.put(
            f"/api/members/{member_id}",
            cookies=auth_cookies,
            json={**MEMBER_PAYLOAD, "name": "C1改", "width": 900.0},
        )
        assert put_resp.status_code == 400

        after = (await client.get(f"/api/members/{member_id}", cookies=auth_cookies)).json()
        assert after["name"] == "C1"      # 名称も書き換わっていない
        assert after["width"] == 0.8

    async def test_bulk_create_reports_which_item_is_out_of_range(
        self, client: AsyncClient, auth_cookies: dict, test_floor: Floor,
    ):
        """一括作成は「何件目が範囲外か」を返す（全件捨てさせない）"""
        resp = await client.post(
            f"/api/floors/{test_floor.id}/members/bulk",
            cookies=auth_cookies,
            json=[MEMBER_PAYLOAD, {**MEMBER_PAYLOAD, "name": "C2", "width": 900.0}],
        )
        assert resp.status_code == 400
        assert "2 件目" in error_message(resp)

        # 拒否された一括作成は1件も入らない
        listed = await client.get(
            f"/api/floors/{test_floor.id}/members", cookies=auth_cookies
        )
        assert listed.json()["total"] == 0


class TestDimensionLimitConfig:
    """上限表そのものの読み込み（設定で変えられることを固定する）"""

    def test_defaults_are_used_when_env_is_empty(self):
        from src.api.members import _load_dimension_max
        limits = _load_dimension_max()
        assert limits["*"]["width"] == 200.0
        assert limits["COL"]["height"] == 50.0

    def test_env_override_merges_onto_defaults(self, monkeypatch):
        from src.api import members as members_module
        monkeypatch.setattr(
            members_module.settings, "MEMBER_DIMENSION_MAX_M",
            '{"COL": {"height": 12}}',
        )
        limits = members_module._load_dimension_max()
        assert limits["COL"]["height"] == 12.0   # 上書きされる
        assert limits["COL"]["width"] == 5.0     # 指定しなかった列は既定のまま
        assert limits["*"]["width"] == 200.0

    def test_broken_config_raises_instead_of_silently_falling_back(self, monkeypatch):
        """壊れた設定は例外。黙って既定値へ戻すと上限が効いていないことに気づけない"""
        from src.api import members as members_module
        monkeypatch.setattr(
            members_module.settings, "MEMBER_DIMENSION_MAX_M", "{not json",
        )
        with pytest.raises(ValueError, match="JSON"):
            members_module._load_dimension_max()

        monkeypatch.setattr(
            members_module.settings, "MEMBER_DIMENSION_MAX_M",
            '{"COL": {"radius": 3}}',
        )
        with pytest.raises(ValueError, match="width, depth, height"):
            members_module._load_dimension_max()
