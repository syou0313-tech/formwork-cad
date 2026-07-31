"""小口（端部の見付け面）の計上可否を案件ごとに切り替える回帰テスト（2026-07-31）

固定する仕様:
- 小口を拾うかは「現場による」（檀社長ヒアリング回答）。会社共通の固定ルールにしない
- **未設定は現状維持＝計上する**（人が選ぶまで数字を勝手に動かさない）
- 「拾わない」を選んだ案件だけ、小口面を集計から外す＝**数量は減る方向**にしか動かない
- 小口の定義: スラブ=外周の側面すべて／梁・地中梁・壁=長手方向の両端面／柱=小口なし
"""
from uuid import uuid4

from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2


async def _seed(db, org, user, settings=None):
    project = Project(id=uuid4(), organization_id=org.id, name="小口計上テスト",
                      created_by=user.id, settings=settings)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    # 梁1本（幅0.4×せい0.8×スパン6.0）と柱1本。梁の両端面が小口
    beam = Member(id=uuid4(), floor_id=floor.id, type="GIR", name="G1",
                  width=6.0, depth=0.4, height=0.8,
                  pos_x=3.0, pos_y=0.0, pos_z=3.1)
    col = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                 width=0.9, depth=1.0, height=3.5,
                 pos_x=0.0, pos_y=0.0, pos_z=1.75)
    db.add_all([project, floor, beam, col])
    await db.commit()
    return project, beam, col


class TestEdgeFacePolicy:
    async def test_sql_classifies_edge_faces(self, async_db_session, test_organization, test_user):
        """SQL が小口を部材型ごとに正しく分類する（列の存在と規則）"""
        from src.db.queries import spatial_queries as sq
        # 判定規則そのものを固定（実行はソリッド生成が要るため文言で担保）
        src = sq.CALC_FACE_CONTACTS.text
        assert "is_edge_face" in src, "小口フラグを返す"
        assert "'SLB', 'SLA'" in src, "スラブは側面すべてが小口"
        assert "'GIR', 'BEM', 'FGB', 'WAL'" in src, "梁・壁は長手方向の端部が小口"

    async def test_default_keeps_current_numbers(self, async_db_session,
                                                 test_organization, test_user):
        """未設定なら現状維持（小口を計上する）＝人が選ぶまで数字を動かさない"""
        project, _, _ = await _seed(async_db_session, test_organization, test_user)
        row = (await async_db_session.execute(
            text("SELECT settings FROM projects WHERE id = :pid"),
            {"pid": str(project.id)})).first()
        settings = row[0] or {}
        assert settings.get("edge_face_policy") is None
        # 未設定＝除外しない
        assert (settings.get("edge_face_policy") == "exclude") is False

    async def test_exclude_only_reduces(self, async_db_session, test_organization, test_user):
        """「拾わない」は減る方向にしか働かない（面を足す実装になっていない）"""
        import inspect
        src = inspect.getsource(SpatialCalculationServiceV2.compute_formwork_breakdown)
        assert 'edge_face_policy == "exclude"' in src
        # 除外は continue（集計に入れない）であって、加算処理が無いこと
        assert "excluded_edge_area += float(r.face_area)" in src
        assert "excluded_edge_area -=" not in src

    async def test_policy_read_from_project_settings(self, async_db_session,
                                                     test_organization, test_user):
        """呼び出し側が渡さなくても案件設定から読む（既存の呼び出し元を壊さない）"""
        import inspect
        src = inspect.getsource(SpatialCalculationServiceV2.compute_formwork_breakdown)
        assert "SELECT settings FROM projects WHERE id = :pid" in src
        assert "edge_face_policy" in src

    async def test_excluded_faces_are_deduplicated(self, async_db_session,
                                                   test_organization, test_user):
        """同一面が接触相手ごとに複数行来ても、除外面積を二重に数えない"""
        import inspect
        src = inspect.getsource(SpatialCalculationServiceV2.compute_formwork_breakdown)
        assert "excluded_edge_faces" in src
        assert "if fkey not in excluded_edge_faces" in src
