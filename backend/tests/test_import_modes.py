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
