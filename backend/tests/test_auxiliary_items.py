"""S1-D: 補助項目自動算出テスト ＋ 段階3-3: 人による上書き

段階3-3 が固定する仕様:
  - 自動算出値と上書き値は **別々に保持**され、実効値は上書きが勝つ
  - 上書き理由は必須（理由のない上書きは構造として作れない）
  - **再計算しても上書きは消えない**（上書きは別テーブル・自動値だけが追従する）
  - 上書き前後の値が監査ログ（operation_logs）に残る
"""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.auxiliary_items_service import (
    AUXILIARY_ITEM_NAMES,
    AuxiliaryItem,
    AuxiliaryItemsService,
)
from src.services.estimation_service import EstimationService, _horizontal_length


class TestAuxiliaryItems:
    """補助項目算出のテスト"""

    def _make_summary(self, total=100.0, wall=30.0, fnd=10.0, fgb=5.0,
                      wall_length=12.0, foundation_length=8.0):
        return {
            "total_formwork": total,
            "by_type": {
                "COL": {"count": 4, "formwork": 27.36, "concrete": 3.0},
                "WAL": {"count": 1, "formwork": wall, "concrete": 5.0},
                "FND": {"count": 1, "formwork": fnd, "concrete": 2.0},
                "FGB": {"count": 1, "formwork": fgb, "concrete": 1.0},
            },
            "wall_length": wall_length,
            "foundation_length": foundation_length,
        }

    def test_transport_equals_total(self):
        """運搬費数量 == コア型枠合計"""
        summary = self._make_summary(total=111.66)
        items = AuxiliaryItemsService.calculate(summary)
        transport = next(i for i in items if i.name == "運搬費")
        assert transport.quantity == 111.66
        assert transport.unit == "m²"

    def test_repair_equals_total(self):
        """躯体補修費数量 == コア型枠合計"""
        summary = self._make_summary(total=111.66)
        items = AuxiliaryItemsService.calculate(summary)
        repair = next(i for i in items if i.name == "躯体補修費")
        assert repair.quantity == 111.66

    def test_joint_strip_from_wall_length(self):
        """打継目地棒 == 壁延長（m 単位。㎡連動の旧仕様は単価崩壊のため廃止）"""
        summary = self._make_summary(wall_length=24.50)
        items = AuxiliaryItemsService.calculate(summary)
        joint = next(i for i in items if i.name == "打継目地棒")
        assert joint.quantity == 24.50
        assert joint.unit == "m"

    def test_induced_joint_from_wall_length(self):
        """誘発目地棒 == 壁延長（m 単位）"""
        summary = self._make_summary(wall_length=24.50)
        items = AuxiliaryItemsService.calculate(summary)
        induced = next(i for i in items if i.name == "誘発目地棒")
        assert induced.quantity == 24.50
        assert induced.unit == "m"

    def test_waterstop_from_foundation_length(self):
        """止水板 == 基礎部壁延長（FND + FGB・m 単位）"""
        summary = self._make_summary(foundation_length=16.0)
        items = AuxiliaryItemsService.calculate(summary)
        waterstop = next(i for i in items if i.name == "止水板")
        assert waterstop.quantity == 16.0
        assert waterstop.unit == "m"

    def test_empty_project(self):
        """部材0件 → 全数量0"""
        summary = {"total_formwork": 0, "by_type": {}}
        items = AuxiliaryItemsService.calculate(summary)
        assert all(i.quantity == 0 for i in items)
        assert len(items) == 5

    def test_returns_five_items(self):
        summary = self._make_summary()
        items = AuxiliaryItemsService.calculate(summary)
        assert len(items) == 5
        names = [i.name for i in items]
        assert "運搬費" in names
        assert "躯体補修費" in names
        assert "打継目地棒" in names
        assert "誘発目地棒" in names
        assert "止水板" in names


class TestHorizontalLength:
    """壁延長の導出（2026-07-28 敵対レビュー検出の回帰固定）

    長手判定は _calc_wall / _calc_foundation_beam と同一契約 max(width, depth)。
    Y方向部材はスパンが depth に入るため width 固定だと壁厚(0.18)を延長と誤認する。
    """

    def test_y_direction_wall_uses_depth(self):
        m = SimpleNamespace(width=0.18, depth=6.0)
        assert _horizontal_length(m) == 6.0

    def test_x_direction_wall_uses_width(self):
        m = SimpleNamespace(width=4.0, depth=0.2)
        assert _horizontal_length(m) == 4.0

    def test_none_dims_are_zero(self):
        m = SimpleNamespace(width=None, depth=None)
        assert _horizontal_length(m) == 0.0


# ============================================================
# 段階3-3: 人による上書き
# ============================================================

SUMMARY = {
    "total_formwork": 3460.96,
    "by_type": {},
    "wall_length": 188.0,
    "foundation_length": 42.0,
}


class TestEffectiveValue:
    """実効値 = 上書きがあれば上書き値、無ければ自動算出値"""

    def test_auto_value_when_no_override(self):
        """上書きが無ければ従来どおり自動算出値がそのまま実効値"""
        items = {i.name: i for i in AuxiliaryItemsService.calculate(SUMMARY)}
        joint = items["打継目地棒"]
        assert joint.quantity == 188.0
        assert joint.auto_quantity == 188.0
        assert joint.is_overridden is False

    def test_override_wins_and_auto_is_kept(self):
        """上書き値が実効値になり、自動算出値は **別のフィールドに残る**

        自動算出値を捨てると「元がいくらだったか」が消え、
        上書きが妥当かを誰も検算できなくなる。
        """
        overrides = {"打継目地棒": {"quantity": 120.0, "reason": "実配置から実測",
                                    "by": "檀社長", "at": "2026-08-03T10:00:00"}}
        items = {i.name: i for i in AuxiliaryItemsService.calculate(SUMMARY, overrides)}
        joint = items["打継目地棒"]
        assert joint.quantity == 120.0          # 実効値
        assert joint.auto_quantity == 188.0     # 自動算出値は消えない
        assert joint.is_overridden is True
        assert joint.override_reason == "実配置から実測"
        assert joint.overridden_by_name == "檀社長"

    def test_override_does_not_leak_to_other_items(self):
        """1項目の上書きは他項目に波及しない（誘発目地棒は自動値のまま）"""
        overrides = {"打継目地棒": {"quantity": 120.0, "reason": "実測"}}
        items = {i.name: i for i in AuxiliaryItemsService.calculate(SUMMARY, overrides)}
        assert items["誘発目地棒"].quantity == 188.0
        assert items["誘発目地棒"].is_overridden is False

    def test_override_basis_says_it_was_overridden(self):
        """根拠欄が「人が上書き（理由）」になり、自動算出値も併記される

        Excel の根拠欄・画面の根拠列がこの文字列を共有する。
        """
        overrides = {"打継目地棒": {"quantity": 120.0, "reason": "実配置から実測"}}
        items = {i.name: i for i in AuxiliaryItemsService.calculate(SUMMARY, overrides)}
        basis = items["打継目地棒"].basis
        assert "人が上書き（実配置から実測）" in basis
        assert "188.0" in basis     # 自動算出値が消えていない

    def test_auto_rows_are_marked_provisional(self):
        """自動算出のままの行は「仮」（係数が暫定1.0であることを黙らせない）"""
        items = AuxiliaryItemsService.calculate(SUMMARY)
        assert all(i.provisional for i in items)
        assert all(i.provisional_note for i in items)

    def test_overridden_row_is_not_provisional(self):
        """人が理由付きで決めた値は「仮」ではない"""
        overrides = {"止水板": {"quantity": 30.0, "reason": "敷設範囲を図面から拾い直し"}}
        items = {i.name: i for i in AuxiliaryItemsService.calculate(SUMMARY, overrides)}
        assert items["止水板"].provisional is False
        assert items["止水板"].provisional_note is None

    def test_zero_override_is_respected(self):
        """0 への上書きは「未設定」ではなく「0 と決めた」として扱う

        0 を falsy として自動値へ戻すと、人が「この工事では計上しない」と
        判断した結果が黙って自動値に戻る。
        """
        overrides = {"止水板": {"quantity": 0.0, "reason": "この工事では止水板を使わない"}}
        items = {i.name: i for i in AuxiliaryItemsService.calculate(SUMMARY, overrides)}
        assert items["止水板"].quantity == 0.0
        assert items["止水板"].is_overridden is True


class TestOverrideValidation:
    """上書き入力の検証（理由必須・値の境界）"""

    @pytest.mark.parametrize("reason", [None, "", "   ", "\n\t "])
    def test_reason_is_required(self, reason):
        """理由なしの上書きは受け付けない"""
        with pytest.raises(ValueError, match="上書き理由は必須"):
            AuxiliaryItemsService.validate("打継目地棒", 120.0, reason)

    def test_reason_is_stripped(self):
        _, reason = AuxiliaryItemsService.validate("打継目地棒", 120.0, "  実測  ")
        assert reason == "実測"

    def test_unknown_item_rejected(self):
        """存在しない補助項目名は弾く（幽霊の上書き行を作らせない）"""
        with pytest.raises(ValueError, match="存在しません"):
            AuxiliaryItemsService.validate("架空項目", 1.0, "理由")

    def test_negative_quantity_rejected(self):
        with pytest.raises(ValueError, match="負の値"):
            AuxiliaryItemsService.validate("打継目地棒", -1.0, "理由")

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), "abc", None])
    def test_non_numeric_rejected(self, bad):
        """NaN/Inf は比較が全て False になり境界チェックをすり抜けるため個別に弾く"""
        with pytest.raises(ValueError):
            AuxiliaryItemsService.validate("打継目地棒", bad, "理由")

    def test_absurd_quantity_rejected(self):
        with pytest.raises(ValueError, match="大きすぎます"):
            AuxiliaryItemsService.validate("打継目地棒", 10_000_000.0, "理由")


@pytest.fixture
async def project_with_wall(async_db_session, test_organization, test_user) -> Project:
    """壁1枚（水平延長 8.0 m）だけのプロジェクト。打継目地棒の自動値が 8.0 になる"""
    project = Project(id=uuid4(), name="補助項目上書きテスト",
                      organization_id=test_organization.id, created_by=test_user.id)
    async_db_session.add(project)
    await async_db_session.flush()

    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.flush()

    async_db_session.add(Member(
        id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
        width=8.0, height=3.0, depth=0.2,
        pos_x=4.0, pos_y=0.0, pos_z=1.5,
        formwork_type="NORMAL", location_type="ABOVE_GROUND",
    ))
    await async_db_session.commit()
    # 2026-08-03 段階4-2: 内訳書（Excel・画面プレビュー）は保存値を読むだけになった。
    # 一度も積算していないプロジェクトは 409（未計算）で出力できないため、
    # ここで数量を保存しておく
    await EstimationService.calculate_project(async_db_session, project.id)
    await async_db_session.refresh(project)
    return project


@pytest.fixture
async def viewer_auth_cookies(async_db_session, test_organization):
    """**同じ組織**の閲覧専用ユーザーの認証Cookie

    他組織（other_user）だと 404 で止まってしまい、権限チェックを通らない。
    403 を確かめるには「組織は同じだが書けない人」が要る。
    """
    from src.core.security import create_access_token, get_password_hash
    from src.db.models import User

    user = User(id=uuid4(), organization_id=test_organization.id,
                email=f"viewer-{uuid4()}@example.com",
                hashed_password=get_password_hash("password123"),
                full_name="閲覧専用ユーザー", role="viewer")
    async_db_session.add(user)
    await async_db_session.commit()
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role)}


class TestAuxiliaryItemCanon:
    """補助項目の正典（名前と単位）が単価カタログと一致していること"""

    def test_units_match_the_price_catalog(self):
        """AUXILIARY_ITEM_UNITS と unit_price_service._AUX_ITEMS が完全一致

        片方だけに項目を足すと、内訳書には行が出るのに管理画面へ単価の入力欄が出ず、
        **金額0円のまま合計に入り続けて警告を消せない行**が生まれる
        （打込み金物手間で実際に起きた片肺と同じ）。
        両ファイルのコメントが「両方に足すこと」と書いているだけで、
        2026-08-03 の段階3検証時点ではそれを固定する物が無かった。
        """
        from src.services.auxiliary_items_service import AUXILIARY_ITEM_UNITS
        from src.services.unit_price_service import _AUX_ITEMS

        assert set(AUXILIARY_ITEM_UNITS.items()) == set(_AUX_ITEMS), (
            "補助項目の正典と単価カタログが食い違っています"
            f"（正典: {sorted(AUXILIARY_ITEM_UNITS.items())} / "
            f"カタログ: {sorted(_AUX_ITEMS)}）")

    def test_every_item_has_a_catalog_row(self):
        """内訳書が引く AUX:{名称} が管理画面のカタログに必ず出る"""
        from src.services.auxiliary_items_service import AUXILIARY_ITEM_NAMES
        from src.services.unit_price_service import CATALOG

        catalog_keys = {key for key, _, _ in CATALOG}
        missing = [f"AUX:{n}" for n in AUXILIARY_ITEM_NAMES
                   if f"AUX:{n}" not in catalog_keys]
        assert not missing, f"単価を登録する手段が無い補助項目があります: {missing}"


class TestOverrideIsolation:
    """上書きはプロジェクトをまたがない"""

    async def test_override_does_not_leak_into_another_project(
        self, async_db_session, test_organization, test_user,
        project_with_wall: Project,
    ):
        """あるプロジェクトの上書きが、別プロジェクトの数量として出ない

        get_overrides の project_id 絞りが消えると、別案件で入れた上書きが
        上書きしていない案件の**提出数量**として内訳書・Excel に出る。
        2026-08-03 の段階3検証では、この絞りを外してもテストが1件も落ちなかった
        （フィクスチャが常に1プロジェクトしか作っていなかったため）。
        """
        other = Project(id=uuid4(), name="別案件（上書きしていない）",
                        organization_id=test_organization.id, created_by=test_user.id)
        async_db_session.add(other)
        await async_db_session.flush()
        floor = Floor(id=uuid4(), project_id=other.id, name="1F", elevation=0.0)
        async_db_session.add(floor)
        await async_db_session.flush()
        async_db_session.add(Member(
            id=uuid4(), floor_id=floor.id, type="WAL", name="W-other",
            width=4.0, height=3.0, depth=0.2, pos_x=2.0, pos_y=0.0, pos_z=1.5,
            formwork_type="NORMAL", location_type="ABOVE_GROUND"))
        await async_db_session.commit()

        await AuxiliaryItemsService.set_override(
            db=async_db_session, project_id=project_with_wall.id,
            item_name="打継目地棒", quantity=120.0, reason="実配置から実測",
            user_id=test_user.id)
        await async_db_session.commit()

        # サービス層: 別プロジェクトの上書きは1件も見えない
        assert await AuxiliaryItemsService.get_overrides(
            async_db_session, other.id) == {}
        mine = await AuxiliaryItemsService.get_overrides(
            async_db_session, project_with_wall.id)
        assert mine["打継目地棒"]["quantity"] == 120.0

        # 提出数量まで: 別案件は自動算出値（壁延長 4.0 m）のまま
        calc = await EstimationService.calculate_project(async_db_session, other.id)
        item = {i["name"]: i for i in calc["summary"]["auxiliary_items"]}["打継目地棒"]
        assert item["quantity"] == 4.0
        assert item["is_overridden"] is False


class TestOverridePersistence:
    """DB に保存した上書きが、再計算をまたいで生き残ること"""

    async def test_override_survives_recalculation(
        self, async_db_session, project_with_wall: Project, test_user,
    ):
        """**再計算しても上書きが消えない**（自動算出値だけが追従する）

        これが崩れると、人が直した数量が積算実行のたびに黙って元へ戻る。
        """
        calc1 = await EstimationService.calculate_project(
            async_db_session, project_with_wall.id)
        auto = {i["name"]: i["quantity"]
                for i in calc1["summary"]["auxiliary_items"]}
        assert auto["打継目地棒"] == 8.0     # 自動算出値

        await AuxiliaryItemsService.set_override(
            db=async_db_session, project_id=project_with_wall.id,
            item_name="打継目地棒", quantity=120.0,
            reason="実配置から実測", user_id=test_user.id)

        # 再計算を2回まわす（1回目で消えない・2回目でも消えない）
        for _ in range(2):
            calc = await EstimationService.calculate_project(
                async_db_session, project_with_wall.id)
            item = {i["name"]: i for i in calc["summary"]["auxiliary_items"]}["打継目地棒"]
            assert item["quantity"] == 120.0        # 上書きが実効値のまま
            assert item["auto_quantity"] == 8.0     # 自動算出値は最新に追従
            assert item["is_overridden"] is True
            assert item["override_reason"] == "実配置から実測"
            assert item["overridden_by_name"] == test_user.full_name

    async def test_clear_returns_to_auto(
        self, async_db_session, project_with_wall: Project, test_user,
    ):
        """上書きを解除すると自動算出値へ戻る"""
        await AuxiliaryItemsService.set_override(
            db=async_db_session, project_id=project_with_wall.id,
            item_name="打継目地棒", quantity=120.0, reason="実測",
            user_id=test_user.id)
        old = await AuxiliaryItemsService.clear_override(
            async_db_session, project_with_wall.id, "打継目地棒")
        assert old == {"quantity": 120.0, "reason": "実測"}

        calc = await EstimationService.calculate_project(
            async_db_session, project_with_wall.id)
        item = {i["name"]: i for i in calc["summary"]["auxiliary_items"]}["打継目地棒"]
        assert item["quantity"] == 8.0
        assert item["is_overridden"] is False

    async def test_total_formwork_is_unchanged_by_override(
        self, async_db_session, project_with_wall: Project, test_user,
    ):
        """補助項目の上書きは **型枠数量の総量を動かさない**

        補助項目はコア型枠の集計から導いた別項目で、面積合計の構成要素ではない。
        ここが動くなら集計の配線が間違っている。
        """
        before = (await EstimationService.calculate_project(
            async_db_session, project_with_wall.id))["summary"]["total_formwork"]
        await AuxiliaryItemsService.set_override(
            db=async_db_session, project_id=project_with_wall.id,
            item_name="運搬費", quantity=99999.0, reason="極端な値でも総量は動かないこと",
            user_id=test_user.id)
        after = (await EstimationService.calculate_project(
            async_db_session, project_with_wall.id))["summary"]["total_formwork"]
        assert after == before


class TestOverrideApi:
    """API 経由の上書き（権限・検証・監査ログ）"""

    def _url(self, project_id, item_name="打継目地棒"):
        return f"/api/projects/{project_id}/auxiliary-items/{item_name}"

    async def test_put_requires_reason(
        self, client: AsyncClient, auth_cookies: dict, project_with_wall: Project,
    ):
        """理由が空の上書きは 422（Pydantic の min_length で入口を閉じる）"""
        resp = await client.put(self._url(project_with_wall.id),
                                json={"quantity": 120.0, "reason": ""},
                                cookies=auth_cookies)
        assert resp.status_code == 422

    async def test_put_missing_reason_field(
        self, client: AsyncClient, auth_cookies: dict, project_with_wall: Project,
    ):
        """理由を送らないのも不可"""
        resp = await client.put(self._url(project_with_wall.id),
                                json={"quantity": 120.0}, cookies=auth_cookies)
        assert resp.status_code == 422

    async def test_put_whitespace_reason_rejected(
        self, client: AsyncClient, auth_cookies: dict, project_with_wall: Project,
    ):
        """空白だけの理由も弾く（min_length をすり抜ける経路を塞ぐ）"""
        resp = await client.put(self._url(project_with_wall.id),
                                json={"quantity": 120.0, "reason": "   "},
                                cookies=auth_cookies)
        assert resp.status_code == 400
        # エラー本文は http_exception_handler の統一フォーマット {"error": {...}}
        assert "上書き理由は必須" in resp.json()["error"]["message"]

    async def test_put_unknown_item_is_400(
        self, client: AsyncClient, auth_cookies: dict, project_with_wall: Project,
    ):
        resp = await client.put(self._url(project_with_wall.id, "架空項目"),
                                json={"quantity": 1.0, "reason": "理由"},
                                cookies=auth_cookies)
        assert resp.status_code == 400

    async def test_put_then_get_shows_effective_value(
        self, client: AsyncClient, auth_cookies: dict, project_with_wall: Project,
    ):
        """上書き後、一覧APIの実効値が上書き値になる（自動値も併記される）"""
        resp = await client.put(self._url(project_with_wall.id),
                                json={"quantity": 120.0, "reason": "実配置から実測"},
                                cookies=auth_cookies)
        assert resp.status_code == 200

        resp = await client.get(
            f"/api/projects/{project_with_wall.id}/auxiliary-items",
            cookies=auth_cookies)
        assert resp.status_code == 200
        items = {i["name"]: i for i in resp.json()["items"]}
        assert items["打継目地棒"]["quantity"] == 120.0
        assert items["打継目地棒"]["auto_quantity"] == 8.0
        assert items["打継目地棒"]["is_overridden"] is True
        # 上書きしていない項目は自動値のまま
        assert items["誘発目地棒"]["quantity"] == 8.0
        assert set(resp.json()["editable_names"]) == set(AUXILIARY_ITEM_NAMES)

    async def test_other_org_cannot_override(
        self, client: AsyncClient, other_auth_cookies: dict, project_with_wall: Project,
    ):
        """別組織のプロジェクトは 404（存在自体を漏らさない）"""
        resp = await client.put(self._url(project_with_wall.id),
                                json={"quantity": 120.0, "reason": "理由"},
                                cookies=other_auth_cookies)
        assert resp.status_code == 404

    async def test_unauthenticated_rejected(
        self, client: AsyncClient, project_with_wall: Project,
    ):
        resp = await client.put(self._url(project_with_wall.id),
                                json={"quantity": 120.0, "reason": "理由"})
        assert resp.status_code == 401

    async def test_delete_without_override_is_404(
        self, client: AsyncClient, auth_cookies: dict, project_with_wall: Project,
    ):
        resp = await client.delete(self._url(project_with_wall.id),
                                   cookies=auth_cookies)
        assert resp.status_code == 404

    async def test_audit_log_records_before_and_after(
        self, client: AsyncClient, auth_cookies: dict, async_db_session,
        project_with_wall: Project,
    ):
        """上書き前後の値が監査ログに残る（初回・更新・解除の3件）"""
        url = self._url(project_with_wall.id)
        await client.put(url, json={"quantity": 120.0, "reason": "実測"},
                         cookies=auth_cookies)
        await client.put(url, json={"quantity": 100.0, "reason": "再実測で修正"},
                         cookies=auth_cookies)
        await client.delete(url, cookies=auth_cookies)

        rows = (await async_db_session.execute(text("""
            SELECT action_type, target_name, old_value, new_value
            FROM operation_logs
            WHERE project_id = :pid AND target_table = 'auxiliary_item_overrides'
            ORDER BY created_at
        """), {"pid": str(project_with_wall.id)})).fetchall()

        assert len(rows) == 3
        # 1件目: 初回＝それまで自動算出値だったので old は無い
        assert rows[0].action_type == "AUX_OVERRIDE"
        assert rows[0].target_name == "打継目地棒"
        assert rows[0].old_value is None
        assert rows[0].new_value["quantity"] == 120.0
        assert rows[0].new_value["reason"] == "実測"
        # 2件目: 上書きの更新＝前後の値が両方残る
        assert rows[1].old_value["quantity"] == 120.0
        assert rows[1].new_value["quantity"] == 100.0
        assert rows[1].new_value["reason"] == "再実測で修正"
        # 3件目: 解除＝消えた値が残る
        assert rows[2].action_type == "AUX_OVERRIDE_CLEAR"
        assert rows[2].old_value["quantity"] == 100.0
        assert rows[2].new_value is None

    async def test_viewer_cannot_override(
        self, client: AsyncClient, viewer_auth_cookies: dict, project_with_wall: Project,
    ):
        """閲覧専用ロールは上書きも解除もできない（403）

        補助項目の上書きは **金額を動かす操作**。同組織なので 404 では隠れず、
        権限チェック（_require_write）だけがここを止めている。
        2026-08-03 の段階3検証では、そのチェックを丸ごと外しても
        テストが1件も落ちなかった（401 と 404 の試験しか無かった）。
        """
        url = self._url(project_with_wall.id)
        put = await client.put(url, json={"quantity": 120.0, "reason": "閲覧者が上書き"},
                               cookies=viewer_auth_cookies)
        assert put.status_code == 403, put.text
        delete = await client.delete(url, cookies=viewer_auth_cookies)
        assert delete.status_code == 403, delete.text

    async def test_viewer_rejection_leaves_nothing_behind(
        self, client: AsyncClient, viewer_auth_cookies: dict, async_db_session,
        project_with_wall: Project,
    ):
        """403 のとき、上書き行も監査ログも1件も作られない（弾いたのに残る、を防ぐ）"""
        await client.put(self._url(project_with_wall.id),
                         json={"quantity": 120.0, "reason": "閲覧者が上書き"},
                         cookies=viewer_auth_cookies)
        count = (await async_db_session.execute(text(
            "SELECT count(*) FROM auxiliary_item_overrides WHERE project_id = :pid"),
            {"pid": str(project_with_wall.id)})).scalar_one()
        assert count == 0

    async def test_override_is_rolled_back_when_the_audit_log_fails(
        self, client: AsyncClient, auth_cookies: dict, async_db_session,
        project_with_wall: Project, monkeypatch,
    ):
        """監査ログを書けなかったら **上書きも残さない**（記録の無い上書きを作らない）

        上書きと監査ログの commit が分かれていた頃は、ログの記録が失敗すると
        上書き行だけが確定して残った（＝金額を動かした操作が記録に出ない）。
        api/auxiliary_items.py の冒頭が禁じている状態そのもの。
        """
        from src.api import auxiliary_items as aux_api

        # ロールバックで ORM インスタンスが expire するため、先に値を取り出しておく
        pid = str(project_with_wall.id)

        async def _boom(**_kwargs):
            raise RuntimeError("監査ログの書き込みに失敗（模擬）")

        monkeypatch.setattr(aux_api, "log_operation", _boom)

        resp = await client.put(self._url(pid),
                                json={"quantity": 120.0, "reason": "実測"},
                                cookies=auth_cookies)
        assert resp.status_code == 500

        rows = (await async_db_session.execute(text(
            "SELECT count(*) FROM auxiliary_item_overrides WHERE project_id = :pid"),
            {"pid": pid})).scalar_one()
        assert rows == 0, "監査ログが残っていないのに上書きだけがDBに残っている"
        logs = (await async_db_session.execute(text(
            "SELECT count(*) FROM operation_logs WHERE project_id = :pid "
            "AND target_table = 'auxiliary_item_overrides'"), {"pid": pid})).scalar_one()
        assert logs == 0


class TestOverrideReachesOutput:
    """上書きが「提出物」まで届くこと（画面プレビューと Excel の両方）

    ここが繋がっていないと、画面では直ったのに元請へ出す Excel は自動値のまま、
    という最悪の食い違いが起きる。
    """

    async def test_excel_shows_overridden_quantity_and_reason(
        self, async_db_session, project_with_wall: Project, test_user,
    ):
        """Excel の数量が上書き値になり、根拠欄に「人が上書き（理由）」が出る"""
        import io

        from openpyxl import load_workbook

        from src.services.internal_breakdown_export_service import (
            InternalBreakdownExportService,
        )

        await AuxiliaryItemsService.set_override(
            db=async_db_session, project_id=project_with_wall.id,
            item_name="打継目地棒", quantity=120.0,
            reason="実配置から実測", user_id=test_user.id)

        data = await InternalBreakdownExportService.export(
            db=async_db_session, project_id=project_with_wall.id,
            project_name=project_with_wall.name)
        ws = load_workbook(io.BytesIO(data)).active

        target = None
        for row in ws.iter_rows(min_col=2, max_col=8):
            if row[0].value == "打継目地棒":
                target = row
                break
        assert target is not None, "Excel に打継目地棒の行が無い"

        quantity = target[2].value    # D 列: 数量
        basis = target[1].value or ""  # C 列: 根拠（品質・寸法）
        remark = target[6].value or ""  # H 列: 備考
        assert quantity == 120.0
        assert "人が上書き（実配置から実測）" in basis
        assert "8.0" in basis                 # 自動算出値も併記されている
        assert "人が上書き" in remark
        assert test_user.full_name in remark  # 誰が上書きしたか

    async def test_preview_rows_expose_edit_fields(
        self, async_db_session, project_with_wall: Project, test_user,
    ):
        """画面プレビューの行に編集用の欄（実効値・自動値・編集キー）が乗る"""
        from src.services.internal_breakdown_export_service import (
            InternalBreakdownExportService,
        )

        await AuxiliaryItemsService.set_override(
            db=async_db_session, project_id=project_with_wall.id,
            item_name="打継目地棒", quantity=120.0, reason="実測",
            user_id=test_user.id)

        result = await InternalBreakdownExportService.rows(
            db=async_db_session, project_id=project_with_wall.id)
        aux = next(s for s in result["sections"] if s["key"] == "auxiliary")
        by_name = {r["name"]: r for r in aux["rows"]}

        joint = by_name["打継目地棒"]
        assert joint["quantity"] == 120.0
        assert joint["auto_quantity"] == 8.0
        assert joint["is_overridden"] is True
        assert joint["override_reason"] == "実測"
        assert joint["editable"] is True
        assert joint["edit_key"] == "打継目地棒"
        assert joint["provisional"] is False

        # 上書きしていない行は「仮」の印と注記が出る（確定値と誤読させない）
        induced = by_name["誘発目地棒"]
        assert induced["quantity"] == 8.0
        assert induced["is_overridden"] is False
        assert induced["provisional"] is True
        assert induced["provisional_note"]
        assert induced["editable"] is True

        # コア型枠の行は編集対象ではない（部材の積み上げなので数量を直接は触らせない）
        core = next(s for s in result["sections"] if s["key"] == "core")
        assert all(r["editable"] is False for r in core["rows"])
