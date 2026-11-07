"""AI取込モード（replace/append）の回帰テスト（2026-07-28 フェーズ1-4）

固定する仕様:
- replace: 未確定部材のみ置き換え・ロック/確定済みは保持・
  実行前に自動スナップショット「自動保存 (AI取込前)」を必ず作る
- append: 既存部材を一切消さず追記する（複数ページから1つの階を合成する用途）
"""
from uuid import uuid4

from geoalchemy2.elements import WKTElement
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.import_pipeline_service import ImportPipelineService


async def _make_floor(db, org, user):
    project = Project(id=uuid4(), organization_id=org.id,
                      name="取込モードテスト", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    unconfirmed = Member(id=uuid4(), floor_id=floor.id, type="COL", name="旧C1",
                         width=0.5, depth=0.5, height=3.0, pos_x=0, pos_y=0, pos_z=1.5)
    locked = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="確定W1",
                    width=4.0, depth=0.2, height=3.0, pos_x=2, pos_y=0, pos_z=1.5,
                    is_locked=True, formwork_area=29.7)
    # 特殊型枠（ラス）: 片寸法が正当に 0 → フットプリントは縮退（スナップ後 EMPTY）。
    # 旧実装は空ジオメトリの ST_Extrude が Z なし立体を返し取込全体が死んだ（2026-07-28 根治の回帰固定）
    degenerate = Member(id=uuid4(), floor_id=floor.id, type="LAS", name="ラス-T",
                        width=2.0, depth=0.0, height=0.0, pos_x=5, pos_y=5, pos_z=0,
                        is_locked=True, formwork_area=2.0,
                        geometry=WKTElement("POLYGON((5 5, 7 5, 7 5, 5 5, 5 5))", srid=0))
    db.add_all([project, floor, unconfirmed, locked, degenerate])
    await db.commit()
    return project, floor


class TestImportModes:
    async def test_replace_snapshots_then_replaces_unconfirmed_only(
        self, async_db_session, test_organization, test_user,
    ):
        project, floor = await _make_floor(async_db_session, test_organization, test_user)

        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace",
        )
        assert result["status"] == "SUCCESS"

        names = [r[0] for r in (await async_db_session.execute(text(
            "SELECT name FROM members WHERE floor_id = :f AND COALESCE(is_deleted,false)=false"),
            {"f": str(floor.id)})).all()]
        assert "旧C1" not in names, "未確定部材は置き換えられる"
        assert "確定W1" in names, "ロック済み（人間確定値）は保持される"
        assert len(names) > 1, "モック抽出の新部材が登録される"

        snap = (await async_db_session.execute(text(
            "SELECT count(*) FROM snapshots WHERE project_id = :p AND name = '自動保存 (AI取込前)'"),
            {"p": str(project.id)})).scalar_one()
        assert snap == 1, "置き換え前の自動スナップショットが必ず残る"

    async def test_append_keeps_all_existing(
        self, async_db_session, test_organization, test_user,
    ):
        project, floor = await _make_floor(async_db_session, test_organization, test_user)
        before = (await async_db_session.execute(text(
            "SELECT count(*) FROM members WHERE floor_id = :f"), {"f": str(floor.id)})).scalar_one()

        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="append",
        )
        assert result["status"] == "SUCCESS"

        names = [r[0] for r in (await async_db_session.execute(text(
            "SELECT name FROM members WHERE floor_id = :f"), {"f": str(floor.id)})).all()]
        assert "旧C1" in names and "確定W1" in names, "追記モードは既存を消さない"
        assert len(names) > before, "新部材が追記されている"


class TestValidationGateProtectsData:
    """受け入れ検証ゲート（2026-07-30 WS-B）の生命線:
    却下時は replace でもスナップショット・DELETE・INSERT が一切走らない＝顧客データ無傷
    """

    async def test_rejected_import_leaves_members_intact(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        from src.services.ai_vision_service import AIVisionService
        project, floor = await _make_floor(async_db_session, test_organization, test_user)

        # 2026-07-30 実測の実応答（8頁目・2回連続クラッシュさせたもの）を注入
        monkeypatch.setattr(AIVisionService, "mock_extraction", lambda self: {
            "success": True,
            "members": [{"type": "SLB", "name": "S?", "is_anchor": False,
                         "relative_x": 0.0, "relative_y": 0.0, "pickup_order": 1}],
            "building_dimensions": {"width": 0.0, "depth": 0.0,
                                    "grid_spacings_x": None, "grid_spacings_y": None},
        })
        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace",
        )
        assert result["status"] == "REJECTED"
        assert result["step"] == "VALIDATION_GATE"
        assert result["error_code"] == "E_DIM_ZERO"
        assert "読み取れませんでした" in result["error"], "顧客に見せられる日本語である"

        # 既存部材（未確定含む）が1件も消えていない
        names = [r[0] for r in (await async_db_session.execute(text(
            "SELECT name FROM members WHERE floor_id = :f AND COALESCE(is_deleted,false)=false"),
            {"f": str(floor.id)})).all()]
        assert "旧C1" in names, "却下時は未確定部材も消えない（DELETE 未実行）"
        assert "確定W1" in names

        # スナップショットも作られない（却下＝DBに何も書かない）
        snap = (await async_db_session.execute(text(
            "SELECT count(*) FROM snapshots WHERE project_id = :p"),
            {"p": str(project.id)})).scalar_one()
        assert snap == 0

    async def test_success_with_warnings_returns_warnings(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """柱0本＝要確認で受理し、warnings が結果に載る（沈黙しない）"""
        from src.services.ai_vision_service import AIVisionService
        project, floor = await _make_floor(async_db_session, test_organization, test_user)

        base = AIVisionService(api_key=None).mock_extraction()
        base["members"] = [m for m in base["members"] if m["type"] != "COL"]
        monkeypatch.setattr(AIVisionService, "mock_extraction", lambda self: base)

        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="append",
        )
        assert result["status"] == "SUCCESS"
        assert result["gate_verdict"] == "NEEDS_REVIEW"
        codes = [w["code"] for w in result["warnings"]]
        assert "W_NO_COLUMNS" in codes


class TestProvenanceIsNotOverwritten:
    """ai_extracted は「AIが読んだ値」であって「システムが確定した値」ではない

    旧実装は幾何処理（通り芯からのスパン導出・階高の適用）を通した後の値を
    ai_extracted に記録していたため、照合モーダルが「AIはスパンを幅として読んだ」
    かのように人間へ見せていた＝チェック役に渡す証拠が汚れていた。
    """

    async def test_read_and_derived_are_recorded_separately(
        self, async_db_session, test_organization, test_user,
    ):
        project, floor = await _make_floor(async_db_session, test_organization, test_user)
        await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace",
        )

        rows = (await async_db_session.execute(text(
            "SELECT name, type, width, depth, height, ai_extracted FROM members "
            "WHERE floor_id = :f AND ai_extracted IS NOT NULL"), {"f": str(floor.id)})).all()
        assert rows, "取込部材に出所が記録されている"

        for name, mtype, width, depth, height, ai in rows:
            assert "derived" in ai, f"{name}: 確定値が読取値と別に記録されている"
            # 確定値は DB に入った実値と一致する（照合の基準になる）
            assert abs((ai["derived"]["width"] or 0) - (width or 0)) < 1e-9
            assert abs((ai["derived"]["depth"] or 0) - (depth or 0)) < 1e-9
            assert abs((ai["derived"]["height"] or 0) - (height or 0)) < 1e-9
            # 高さの出所が必ず分かる（申告値/階高/根拠なしの既定3m）
            assert ai.get("height_source") in ("declared", "section_depth", "floor_elevation", "missing", "variable_unresolved")

    async def test_beam_read_width_is_not_replaced_by_span(
        self, async_db_session, test_organization, test_user,
    ):
        """通り芯でスパンを確定した梁でも、AIが読んだ梁幅がそのまま残る"""
        project, floor = await _make_floor(async_db_session, test_organization, test_user)
        await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="replace",
        )

        beams = (await async_db_session.execute(text(
            "SELECT name, width, depth, ai_extracted FROM members "
            "WHERE floor_id = :f AND type IN ('GIR','BEM','FGB') "
            "AND ai_extracted IS NOT NULL"), {"f": str(floor.id)})).all()
        assert beams, "モック抽出に梁が含まれる"

        for name, width, depth, ai in beams:
            if not width or not depth:
                continue  # 長さが読めていない梁はスパンが無い（せいを長さにしない）
            span = max(width or 0, depth or 0)
            read_w = ai.get("width")
            if read_w is not None:
                assert abs(read_w - span) > 1e-9 or span == 0, (
                    f"{name}: AI読取値がスパンで塗り替えられている（証拠が汚れる）")
