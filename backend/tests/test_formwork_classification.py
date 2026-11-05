"""型枠区分（formwork_type / location_type）のテスト

S1-A: 檀社長社内フォーマット用の型枠区分を Member モデルに追加
- FormworkType: NORMAL（普通型枠）/ EXPOSED（打放型枠）
- LocationType: FOUNDATION（基礎部）/ ABOVE_GROUND（地上部）/ EQUIPMENT_FOUNDATION（設備基礎）

段階1-3（2026-08-01）で以下を追加:
- 取込時の自動判定（部材型から機械的に決まる基礎部だけ・打放は判定しない）
- 人が変更した区分を再取込で戻さないこと
- 部材表からの複数選択→区分の一括変更API

DB を使わない単体テストと、DB/API を通す統合テストを同じファイルに置く
（「区分がどう決まるか」の仕様が1か所で読めることを優先）。
"""
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from src.db.models import Floor, FormworkType, LocationType, Member, Organization, Project, User
from src.services.formwork_classification_service import (
    FOUNDATION_MEMBER_TYPES,
    FormworkClassificationService,
)
from src.services.ai_vision_service import AIVisionService
from src.services.import_pipeline_service import ImportPipelineService

# モック抽出の原本。テストは monkeypatch でこれを差し替えるため、
# 差し替え前の関数をここで掴んでおく（掴まないと差し替え後に自分を呼んで無限再帰する）
_ORIGINAL_MOCK_EXTRACTION = AIVisionService.mock_extraction


# ============================================================
# Enum 値の検証（API / DB と整合する文字列値）
# ============================================================


class TestFormworkTypeEnum:
    """FormworkType Enum の値検証"""

    def test_has_normal(self):
        assert FormworkType.NORMAL.value == "NORMAL"

    def test_has_exposed(self):
        assert FormworkType.EXPOSED.value == "EXPOSED"

    def test_total_count(self):
        """v1 では 2 値のみ。追加時はテストを更新すること。"""
        assert len(FormworkType) == 2

    def test_is_str_enum(self):
        """str を継承していること（JSON シリアライズ・SQL Enum 対応）"""
        assert isinstance(FormworkType.NORMAL.value, str)


class TestLocationTypeEnum:
    """LocationType Enum の値検証"""

    def test_has_foundation(self):
        assert LocationType.FOUNDATION.value == "FOUNDATION"

    def test_has_above_ground(self):
        assert LocationType.ABOVE_GROUND.value == "ABOVE_GROUND"

    def test_has_equipment_foundation(self):
        assert LocationType.EQUIPMENT_FOUNDATION.value == "EQUIPMENT_FOUNDATION"

    def test_total_count(self):
        """v1 では 3 値のみ。追加時はテストを更新すること。"""
        assert len(LocationType) == 3

    def test_is_str_enum(self):
        assert isinstance(LocationType.FOUNDATION.value, str)


# ============================================================
# Member モデルのデフォルト値
# ============================================================


class TestMemberFormworkOmission:
    """Member インスタンス作成時の省略可能性

    注意: SQLAlchemy の Column(default=...) は DB INSERT 時に適用される仕様。
    Python レベルのインスタンス化直後は属性が None のまま。
    DB レベルのデフォルト値は migration の server_default で確保される
    （'NORMAL'::formworktype / 'ABOVE_GROUND'::locationtype）。
    DB INSERT 後の値は S1-B の統合テストで検証する。
    """

    def test_formwork_type_can_be_omitted_on_init(self):
        """formwork_type を省略してもインスタンス化できる"""
        m = Member(type="COL", name="C1-test")
        # インスタンス直後は None（DB INSERT 時に server_default で NORMAL が入る）
        assert m.formwork_type is None
        # 名前は普通に設定できる
        assert m.name == "C1-test"

    def test_location_type_can_be_omitted_on_init(self):
        """location_type を省略してもインスタンス化できる"""
        m = Member(type="COL", name="C1-test")
        assert m.location_type is None
        assert m.name == "C1-test"


class TestMemberFormworkAssignment:
    """Member の型枠区分を変更できること"""

    def test_can_set_exposed(self):
        m = Member(
            type="WAL",
            name="W1-test",
            formwork_type=FormworkType.EXPOSED,
        )
        assert m.formwork_type == FormworkType.EXPOSED

    def test_can_set_foundation(self):
        m = Member(
            type="FND",
            name="F1-test",
            location_type=LocationType.FOUNDATION,
        )
        assert m.location_type == LocationType.FOUNDATION

    def test_can_set_equipment_foundation(self):
        m = Member(
            type="FND",
            name="EQ-base-test",
            location_type=LocationType.EQUIPMENT_FOUNDATION,
        )
        assert m.location_type == LocationType.EQUIPMENT_FOUNDATION

    def test_can_combine_exposed_and_foundation(self):
        """打放型枠×基礎部の組み合わせ（実図面で頻出）"""
        m = Member(
            type="WAL",
            name="W-basement-test",
            formwork_type=FormworkType.EXPOSED,
            location_type=LocationType.FOUNDATION,
        )
        assert m.formwork_type == FormworkType.EXPOSED
        assert m.location_type == LocationType.FOUNDATION


# ============================================================
# 自動判定ルール（部材型 → 部位区分）
# ============================================================


class TestLocationTypeAutoClassification:
    """部材型から機械的に決まる部位区分だけを自動判定する仕様を固定する

    金額直結（単価が1.3〜2倍変わる）のため、根拠が部材型だけで完結するもの以外は
    自動で決めない。ここが緩むと「AIが勝手に決めた基礎部」が見積に出る。
    """

    @pytest.mark.parametrize("member_type", ["FND", "FGB", "PIT"])
    def test_foundation_types_become_foundation(self, member_type):
        """基礎(FND)・地中梁(FGB)・ピット(PIT)は部材型だけで基礎部と決まる"""
        assert FormworkClassificationService.location_type_for(member_type) == LocationType.FOUNDATION

    @pytest.mark.parametrize("member_type", ["COL", "GIR", "BEM", "WAL", "SLB", "STR", "OTH"])
    def test_other_types_stay_above_ground(self, member_type):
        """基礎系以外は既定（地上部）のまま。図面を読まずに部位を決めない"""
        assert FormworkClassificationService.location_type_for(member_type) == LocationType.ABOVE_GROUND

    def test_unknown_and_empty_type_stay_above_ground(self):
        """未知の型・空・None でも例外を出さず既定へ倒す（取込を止めない）"""
        assert FormworkClassificationService.location_type_for(None) == LocationType.ABOVE_GROUND
        assert FormworkClassificationService.location_type_for("") == LocationType.ABOVE_GROUND
        assert FormworkClassificationService.location_type_for("ZZZ") == LocationType.ABOVE_GROUND

    def test_case_and_space_are_tolerated(self):
        """AI応答の 'fnd ' のような表記ゆれでも同じ判定になる"""
        assert FormworkClassificationService.location_type_for(" fnd ") == LocationType.FOUNDATION

    def test_equipment_foundation_is_never_auto_assigned(self):
        """設備基礎は図面の記載でしか決まらないので自動判定しない"""
        results = {FormworkClassificationService.location_type_for(t)
                   for t in ("FND", "FGB", "PIT", "COL", "GIR", "WAL", "SLB", "OTH", "STR")}
        assert LocationType.EQUIPMENT_FOUNDATION not in results

    def test_source_is_recorded_only_when_auto_classified(self):
        """出所（何を根拠に入った区分か）を後から追えること"""
        assert FormworkClassificationService.location_type_source("FND") == "member_type"
        assert FormworkClassificationService.location_type_source("COL") == "default"

    def test_foundation_type_set_is_explicit(self):
        """自動判定の対象を増やす時は必ずこのテストを更新させる（無言の拡大を防ぐ）"""
        assert FOUNDATION_MEMBER_TYPES == frozenset({"FND", "FGB", "PIT"})


# ============================================================
# 取込パイプライン（DB）
#
# 立体計算は回さない（run_calculation=False）:
# 型枠区分は部材を登録する時点で確定し、面積計算の入力にはならない。
# 立体計算を回すと1テストあたり数分かかり、内側ループで誰も走らせなくなる。
# 「区分を入れても面積が変わらない」ことは quantity_diff（実データ）で別途確認する。
# ============================================================


def _mock_extraction_with_foundations() -> dict:
    """標準モック（2x2スパン）に基礎系3部材を足した抽出結果

    ゲート（受け入れ検証）を通す条件を保つため、建物寸法・通り芯はそのまま使う。
    基礎系は通り芯参照を持たせない（持たせるとゲートの参照整合の対象になる）。
    差し替え前の原本を掴んでおく（差し替え後の関数を呼ぶと無限再帰する）。
    """
    data = _ORIGINAL_MOCK_EXTRACTION(AIVisionService())
    data["members"] = list(data["members"]) + [
        {"type": "FND", "name": "F1", "width": 2.0, "depth": 2.0, "height": 0.6,
         "is_anchor": False, "relative_x": 0.0, "relative_y": 0.0,
         "pickup_order": 20, "confidence": 0.9},
        {"type": "FGB", "name": "FG1", "width": 6.0, "depth": 0.4, "height": 0.8,
         "is_anchor": False, "relative_x": -3.5, "relative_y": 0.0,
         "pickup_order": 21, "confidence": 0.9},
        {"type": "PIT", "name": "P1", "width": 1.5, "depth": 1.5, "height": 1.0,
         "is_anchor": False, "relative_x": -7.0, "relative_y": 6.0,
         "pickup_order": 22, "confidence": 0.9},
    ]
    return data


async def _make_project_floor(db, org: Organization, user: User) -> tuple[Project, Floor]:
    project = Project(id=uuid4(), organization_id=org.id,
                      name="型枠区分テスト", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add_all([project, floor])
    await db.commit()
    return project, floor


async def _classification_map(db, floor_id) -> dict[str, tuple[str, str]]:
    """{部材名: (formwork_type, location_type)}"""
    rows = (await db.execute(text("""
        SELECT name, formwork_type::text, location_type::text
        FROM members WHERE floor_id = :f AND COALESCE(is_deleted, false) = false
    """), {"f": str(floor_id)})).all()
    return {r[0]: (r[1], r[2]) for r in rows}


class TestImportAutoClassification:
    """AI取込で「部材型から決まる区分だけ」が入ることを固定する"""

    async def test_foundation_members_get_foundation_on_import(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """FND / FGB / PIT は取込時点で基礎部になる（人手の設定を待たない）"""
        project, floor = await _make_project_floor(
            async_db_session, test_organization, test_user)
        monkeypatch.setattr(AIVisionService, "mock_extraction",
                            lambda self: _mock_extraction_with_foundations())

        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace",
            run_calculation=False,
        )
        assert result["status"] == "SUCCESS"

        classification = await _classification_map(async_db_session, floor.id)
        for name in ("F1", "FG1", "P1"):
            assert classification[name][1] == "FOUNDATION", f"{name} が基礎部になっていない"

    async def test_non_foundation_members_stay_above_ground(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """柱・大梁・壁・床は既定（地上部）のまま＝推測で部位を動かさない"""
        project, floor = await _make_project_floor(
            async_db_session, test_organization, test_user)
        monkeypatch.setattr(AIVisionService, "mock_extraction",
                            lambda self: _mock_extraction_with_foundations())

        await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace",
            run_calculation=False,
        )

        classification = await _classification_map(async_db_session, floor.id)
        for name in ("C1", "C2", "G1", "W1", "S1"):
            assert classification[name][1] == "ABOVE_GROUND", f"{name} の部位が動いている"

    async def test_exposed_is_never_auto_assigned_on_import(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """打放（EXPOSED）は自動判定しない。全部材が既定 NORMAL のまま

        「図面のどの記載で打放と決まるか」が未確定（檀社長ヒアリング待ち）のため、
        推測で金額を動かさない。ここが緑でなくなったら判定根拠の確認が先。
        """
        project, floor = await _make_project_floor(
            async_db_session, test_organization, test_user)
        monkeypatch.setattr(AIVisionService, "mock_extraction",
                            lambda self: _mock_extraction_with_foundations())

        await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace",
            run_calculation=False,
        )

        classification = await _classification_map(async_db_session, floor.id)
        assert classification, "部材が1件も登録されていない"
        assert all(ft == "NORMAL" for ft, _ in classification.values()), \
            f"打放が自動で入っている: {classification}"

    async def test_location_type_source_is_recorded(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """区分の出所（部材型から機械判定 / 既定のまま）が部材に残る"""
        project, floor = await _make_project_floor(
            async_db_session, test_organization, test_user)
        monkeypatch.setattr(AIVisionService, "mock_extraction",
                            lambda self: _mock_extraction_with_foundations())

        await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace",
            run_calculation=False,
        )

        rows = dict((await async_db_session.execute(text("""
            SELECT name, ai_extracted->>'location_type_source'
            FROM members WHERE floor_id = :f
        """), {"f": str(floor.id)})).all())
        assert rows["F1"] == "member_type"
        assert rows["C1"] == "default"


class TestReimportKeepsHumanClassification:
    """人が変更した区分を再取込で戻さない（上書き保護）

    保護の仕組みは既存の is_confirmed / is_locked と同じ思想:
    replace は確定済み・ロック済み部材を DELETE しない。自動判定は
    新規登録する部材にしか効かないため、人の判断が上書きされない。
    """

    @pytest.mark.parametrize("flag", ["is_confirmed", "is_locked"])
    async def test_human_set_location_survives_reimport(
        self, async_db_session, test_organization, test_user, monkeypatch, flag,
    ):
        """人が「この基礎は地上部」と直した部材は、再取込しても地上部のまま"""
        project, floor = await _make_project_floor(
            async_db_session, test_organization, test_user)

        human = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name="人が直したF9",
            width=2.0, depth=2.0, height=0.6, pos_x=0, pos_y=0, pos_z=0,
            # 自動判定なら FOUNDATION になる部材型だが、人が地上部＋打放へ直した
            location_type=LocationType.ABOVE_GROUND,
            formwork_type=FormworkType.EXPOSED,
            **{flag: True},
        )
        async_db_session.add(human)
        await async_db_session.commit()

        monkeypatch.setattr(AIVisionService, "mock_extraction",
                            lambda self: _mock_extraction_with_foundations())
        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace",
            run_calculation=False,
        )
        assert result["status"] == "SUCCESS"

        classification = await _classification_map(async_db_session, floor.id)
        assert "人が直したF9" in classification, "人の確定部材が再取込で消えている"
        assert classification["人が直したF9"] == ("EXPOSED", "ABOVE_GROUND"), \
            "人が決めた区分が自動判定で戻された"
        # 新規に入った基礎は自動判定が効いている（保護と自動判定は両立する）
        assert classification["F1"][1] == "FOUNDATION"

    async def test_classification_changed_via_api_survives_reimport(
        self, client: AsyncClient, auth_cookies: dict, async_db_session,
        test_organization, test_user, monkeypatch,
    ):
        """画面の導線（一括変更API）で直した区分が、再取込でも戻らない

        なぜ「最初からフラグが立った部材」のテストと別に要るのか:
            上のテストは is_confirmed / is_locked を最初から True で作った部材しか
            通らない。実際に人が使う導線（部材表 → 一括変更 → PATCH bulk-update）が
            そのフラグを立てなければ、replace の DELETE 条件
            （is_locked=false かつ is_confirmed=false）に引っかかって削除され、
            自動判定の既定値で作り直される＝単価が 1.3〜2 倍変わる値が黙って戻る。
            保証（申し送り）と実挙動の乖離はこの経路でしか検出できない。
        """
        project, floor = await _make_project_floor(
            async_db_session, test_organization, test_user)

        # まず取込で FND を1件入れる（自動判定で FOUNDATION になる）
        monkeypatch.setattr(AIVisionService, "mock_extraction",
                            lambda self: _mock_extraction_with_foundations())
        first = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace", run_calculation=False,
        )
        assert first["status"] == "SUCCESS"
        assert (await _classification_map(async_db_session, floor.id))["F1"][1] == "FOUNDATION"

        # 人が画面から「これは設備基礎」に直す
        ids = await _member_ids(async_db_session, floor.id, ["F1"])
        resp = await client.patch(
            f"/api/floors/{floor.id}/members/bulk-update",
            cookies=auth_cookies,
            json={"member_ids": ids, "updates": {"location_type": "EQUIPMENT_FOUNDATION"}},
        )
        assert resp.status_code == 200, resp.text

        # 同じ図面をもう一度取り込む
        second = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace", run_calculation=False,
        )
        assert second["status"] == "SUCCESS"

        # 名前でなく ID で見る。replace は確定済み部材を消さずに残したうえで
        # 図面側の部材を新規登録するため、同名の部材が2件並ぶ（名前で引くと
        # 新しく入った方を見てしまい、保護が効いていても赤に見える）
        row = (await async_db_session.execute(text("""
            SELECT location_type::text, is_confirmed FROM members WHERE id = CAST(:id AS uuid)
        """), {"id": ids[0]})).first()
        assert row is not None, "人が区分を直した部材が再取込で削除された"
        assert row[0] == "EQUIPMENT_FOUNDATION", \
            "人が画面で決めた区分が再取込で自動判定値へ戻された"


# ============================================================
# 一括変更 API（部材表で複数選択 → 区分をまとめて変える）
# ============================================================


@pytest.fixture
async def bulk_floor(async_db_session, test_organization, test_user) -> Floor:
    """部材3件（うち1件はロック済み）を持つ階"""
    project, floor = await _make_project_floor(
        async_db_session, test_organization, test_user)
    async_db_session.add_all([
        Member(id=uuid4(), floor_id=floor.id, type="FND", name="F1",
               width=2.0, depth=2.0, height=0.6, pos_x=0, pos_y=0, pos_z=0),
        Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
               width=4.0, depth=0.2, height=3.0, pos_x=1, pos_y=0, pos_z=0),
        Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1-locked",
               width=0.6, depth=0.6, height=3.0, pos_x=2, pos_y=0, pos_z=0,
               is_locked=True),
    ])
    await async_db_session.commit()
    return floor


async def _member_ids(db, floor_id, names: list[str]) -> list[str]:
    rows = (await db.execute(text(
        "SELECT id::text, name FROM members WHERE floor_id = :f"), {"f": str(floor_id)})).all()
    by_name = {r[1]: r[0] for r in rows}
    return [by_name[n] for n in names]


class TestManualEntryAutoClassification:
    """手で足した部材にも取込と同じ区分判定が効くこと

    location_type は内訳書の単価キー `CORE:{formwork_type}:{location_type}` の一部で
    金額に直結する。取込由来の FND が FOUNDATION、手入力の FND が ABOVE_GROUND だと
    同じ基礎部材に別単価が当たる（由来が違うだけで金額が変わる）。
    """

    async def test_manual_foundation_member_gets_foundation(
        self, client: AsyncClient, auth_cookies: dict, async_db_session,
        test_organization, test_user,
    ):
        """区分を指定せずに FND を1件作ると基礎部になる"""
        _project, floor = await _make_project_floor(
            async_db_session, test_organization, test_user)

        resp = await client.post(
            f"/api/floors/{floor.id}/members",
            cookies=auth_cookies,
            json={"type": "FND", "name": "手入力F1", "width": 2.0, "depth": 2.0,
                  "height": 0.6, "pos_x": 0, "pos_y": 0, "pos_z": 0},
        )
        assert resp.status_code in (200, 201), resp.text
        assert resp.json()["location_type"] == "FOUNDATION"
        # 打放は判定根拠が未確定なので自動では付かない
        assert resp.json()["formwork_type"] == "NORMAL"

    async def test_manual_non_foundation_member_stays_above_ground(
        self, client: AsyncClient, auth_cookies: dict, async_db_session,
        test_organization, test_user,
    ):
        """基礎系以外は既定の地上部のまま（推測で部位を決めない）"""
        _project, floor = await _make_project_floor(
            async_db_session, test_organization, test_user)

        resp = await client.post(
            f"/api/floors/{floor.id}/members",
            cookies=auth_cookies,
            json={"type": "COL", "name": "手入力C1", "width": 0.6, "depth": 0.6,
                  "height": 3.0, "pos_x": 0, "pos_y": 0, "pos_z": 0},
        )
        assert resp.status_code in (200, 201), resp.text
        assert resp.json()["location_type"] == "ABOVE_GROUND"

    async def test_explicit_classification_is_respected(
        self, client: AsyncClient, auth_cookies: dict, async_db_session,
        test_organization, test_user,
    ):
        """明示された区分は自動判定より優先する（人の指定を握り潰さない）"""
        _project, floor = await _make_project_floor(
            async_db_session, test_organization, test_user)

        resp = await client.post(
            f"/api/floors/{floor.id}/members",
            cookies=auth_cookies,
            json={"type": "FND", "name": "手入力F2", "width": 2.0, "depth": 2.0,
                  "height": 0.6, "pos_x": 0, "pos_y": 0, "pos_z": 0,
                  "location_type": "EQUIPMENT_FOUNDATION", "formwork_type": "EXPOSED"},
        )
        assert resp.status_code in (200, 201), resp.text
        assert resp.json()["location_type"] == "EQUIPMENT_FOUNDATION"
        assert resp.json()["formwork_type"] == "EXPOSED"

    async def test_bulk_created_members_get_auto_classification(
        self, client: AsyncClient, auth_cookies: dict, async_db_session,
        test_organization, test_user,
    ):
        """一括作成でも同じ判定が効く（経路ごとに区分が違う状態を作らない）"""
        _project, floor = await _make_project_floor(
            async_db_session, test_organization, test_user)

        resp = await client.post(
            f"/api/floors/{floor.id}/members/bulk",
            cookies=auth_cookies,
            json=[
                {"type": "FGB", "name": "一括FG1", "width": 6.0, "depth": 0.4,
                 "height": 0.8, "pos_x": 0, "pos_y": 0, "pos_z": 0},
                {"type": "WAL", "name": "一括W1", "width": 4.0, "depth": 0.2,
                 "height": 3.0, "pos_x": 5, "pos_y": 0, "pos_z": 0},
            ],
        )
        assert resp.status_code in (200, 201), resp.text
        classification = await _classification_map(async_db_session, floor.id)
        assert classification["一括FG1"][1] == "FOUNDATION"
        assert classification["一括W1"][1] == "ABOVE_GROUND"


class TestBulkClassificationUpdate:
    """複数選択した部材の型枠区分をまとめて変えられること"""

    async def test_bulk_update_changes_classification(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, bulk_floor: Floor,
    ):
        """選択した部材の仕上げ・部位を1回のリクエストで変更できる"""
        ids = await _member_ids(async_db_session, bulk_floor.id, ["F1", "W1"])

        resp = await client.patch(
            f"/api/floors/{bulk_floor.id}/members/bulk-update",
            cookies=auth_cookies,
            json={"member_ids": ids,
                  "updates": {"formwork_type": "EXPOSED", "location_type": "FOUNDATION"}},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["updated_count"] == 2

        classification = await _classification_map(async_db_session, bulk_floor.id)
        assert classification["F1"] == ("EXPOSED", "FOUNDATION")
        assert classification["W1"] == ("EXPOSED", "FOUNDATION")

    async def test_bulk_update_skips_locked_members(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, bulk_floor: Floor,
    ):
        """ロック中（人間確定値）は一括変更に巻き込まれず、件数も正直に返す"""
        ids = await _member_ids(async_db_session, bulk_floor.id, ["F1", "C1-locked"])

        resp = await client.patch(
            f"/api/floors/{bulk_floor.id}/members/bulk-update",
            cookies=auth_cookies,
            json={"member_ids": ids, "updates": {"location_type": "EQUIPMENT_FOUNDATION"}},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["updated_count"] == 1 and body["skipped_count"] == 1

        classification = await _classification_map(async_db_session, bulk_floor.id)
        assert classification["F1"][1] == "EQUIPMENT_FOUNDATION"
        assert classification["C1-locked"][1] == "ABOVE_GROUND", "ロック済みが書き換わっている"

    async def test_bulk_update_rejects_unknown_value(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, bulk_floor: Floor,
    ):
        """綴り違いは 422 で拒否する（DBエラー500にも無言スキップにもしない）"""
        ids = await _member_ids(async_db_session, bulk_floor.id, ["F1"])

        resp = await client.patch(
            f"/api/floors/{bulk_floor.id}/members/bulk-update",
            cookies=auth_cookies,
            json={"member_ids": ids, "updates": {"location_type": "FOUNDAION"}},
        )
        assert resp.status_code == 422
        # 統一エラーフォーマット（error_handlers.http_exception_handler）
        assert "FOUNDATION" in resp.json()["error"]["message"], "正しい値を人に示す"

        classification = await _classification_map(async_db_session, bulk_floor.id)
        assert classification["F1"][1] == "ABOVE_GROUND", "拒否時は1件も変えない"

    async def test_bulk_update_protects_human_edits_without_confirming_inputs(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, bulk_floor: Floor,
    ):
        """区分訂正は再取込から保護するが、寸法・位置の確認済みとは扱わない。"""
        ids = await _member_ids(async_db_session, bulk_floor.id, ["F1", "W1"])

        resp = await client.patch(
            f"/api/floors/{bulk_floor.id}/members/bulk-update",
            cookies=auth_cookies,
            json={"member_ids": ids, "updates": {"location_type": "EQUIPMENT_FOUNDATION"}},
        )
        assert resp.status_code == 200, resp.text
        assert "is_confirmed" not in resp.json()["updated_fields"]

        rows = (await async_db_session.execute(text("""
            SELECT name, is_confirmed, properties FROM members WHERE floor_id = :f
        """), {"f": str(bulk_floor.id)})).all()
        flags = {r[0]: (r[1], r[2] or {}) for r in rows}
        for name in ("F1", "W1"):
            assert flags[name][0] is not True, "区分変更だけで寸法・位置を確認済みにしない"
            assert flags[name][1].get("human_modified") is True
        assert flags["C1-locked"][0] is not True, "対象外の部材まで確定させない"
        assert not flags["C1-locked"][1].get("human_modified"), "対象外の訂正記録を作らない"

    async def test_bulk_update_respects_explicit_unconfirm(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, bulk_floor: Floor,
    ):
        """区分変更と同時に指定した確認解除を保存する。"""
        ids = await _member_ids(async_db_session, bulk_floor.id, ["F1"])

        resp = await client.patch(
            f"/api/floors/{bulk_floor.id}/members/bulk-update",
            cookies=auth_cookies,
            json={"member_ids": ids,
                  "updates": {"location_type": "FOUNDATION", "is_confirmed": False}},
        )
        assert resp.status_code == 200, resp.text
        row = (await async_db_session.execute(text(
            "SELECT is_confirmed FROM members WHERE floor_id = :f AND name = 'F1'"),
            {"f": str(bulk_floor.id)})).first()
        assert row[0] is not True

    async def test_bulk_update_requires_authentication(
        self, client: AsyncClient, async_db_session, bulk_floor: Floor,
    ):
        """未認証は 401（他組織の数量を書き換えられない）"""
        ids = await _member_ids(async_db_session, bulk_floor.id, ["F1"])
        resp = await client.patch(
            f"/api/floors/{bulk_floor.id}/members/bulk-update",
            json={"member_ids": ids, "updates": {"location_type": "FOUNDATION"}},
        )
        assert resp.status_code == 401

    async def test_bulk_update_idor_blocked(
        self, client: AsyncClient, other_auth_cookies: dict, async_db_session, bulk_floor: Floor,
    ):
        """別組織の階への一括変更は 404（存在を教えない）"""
        ids = await _member_ids(async_db_session, bulk_floor.id, ["F1"])
        resp = await client.patch(
            f"/api/floors/{bulk_floor.id}/members/bulk-update",
            cookies=other_auth_cookies,
            json={"member_ids": ids, "updates": {"location_type": "FOUNDATION"}},
        )
        assert resp.status_code == 404
