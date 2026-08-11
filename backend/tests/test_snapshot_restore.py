"""スナップショット復元の回帰テスト（2026-07-28 フェーズ0-8）

固定する仕様:
- grids.floor_id / members.floor_id / members.parent_member_id は DB FK が NO ACTION の
  ため、復元時の削除は 親子解除 → members → grids → floors の明示順で行う
  （旧実装の floors への bulk DELETE は grids_floor_id_fkey 違反で必ず失敗していた）
- 親子リンク（parent_member_id・offset_from_parent_*）もスナップショットに含め往復する
- formwork_area_sfcgal（コア型採用値の源泉）が往復保存される
"""
from uuid import uuid4

from sqlalchemy import text

from src.db.models import Floor, Grid, Member, Project
from src.services.snapshot_service import SnapshotService


class TestSnapshotRestoreRoundtrip:
    async def _make_project(self, db, org, user):
        project = Project(
            id=uuid4(), organization_id=org.id,
            name="復元往復テスト", created_by=user.id,
        )
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        grid = Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="X1", coordinate=0.0)
        parent = Member(
            id=uuid4(), floor_id=floor.id, type="COL", name="C1",
            width=0.6, depth=0.6, height=3.0, pos_x=0.0, pos_y=0.0, pos_z=1.5,
            formwork_area=7.0, formwork_area_sfcgal=6.84,
        )
        child = Member(
            id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
            width=4.0, depth=0.2, height=3.0, pos_x=2.0, pos_y=0.0, pos_z=1.5,
            parent_member_id=parent.id, offset_from_parent_x=1.0,
            formwork_area=29.7, formwork_area_sfcgal=29.7,
        )
        db.add_all([project, floor, grid, parent, child])
        await db.commit()
        return project, parent, child

    async def test_restore_roundtrip_with_grids_and_parent_link(
        self, async_db_session, test_organization, test_user,
    ):
        project, parent, child = await self._make_project(
            async_db_session, test_organization, test_user)

        data = await SnapshotService.build_project_data(async_db_session, project.id)
        assert len(data["floors"]) == 1
        assert len(data["floors"][0]["members"]) == 2
        assert len(data["floors"][0]["grids"]) == 1

        # 旧実装はここで grids_floor_id_fkey の FK 違反で必ず失敗した
        stats = await SnapshotService.restore_project_data(
            async_db_session, project.id, data)
        # dropped_grid_refs=0 … 正規のスナップショットは自分の通り芯を含むので
        # 1件も落ちない（落ちるのは他組織/対象外の通り芯を指す参照だけ・段階5）
        # 件数の契約だけを見る（戻り値のキーは増える。2026-08-11 に
        # legacy_missing_columns を追加した。完全一致で縛ると、
        # 事実を1つ増やすたびに機能と無関係に赤くなる）
        assert stats["floors"] == 1
        assert stats["members"] == 2
        assert stats["dropped_grid_refs"] == 0
        assert stats["legacy_missing_columns"] is False, \
            "新形式で保存したのに旧形式と判定された"

        # 検証は DB 直読（SQL）で行う。同一セッションの identity map が旧世代の
        # ORM オブジェクトを返すテスト固有の staleness を避け、永続化された真値を固定する
        # （実運用の復元後読み取りは別リクエスト＝新セッションのため直読と等価）
        rows = (await async_db_session.execute(text("""
            SELECT m.name, m.parent_member_id, m.offset_from_parent_x,
                   m.formwork_area_sfcgal,
                   (SELECT count(*) FROM grids g WHERE g.floor_id = m.floor_id) AS grid_count
            FROM members m
            JOIN floors f ON f.id = m.floor_id
            WHERE f.project_id = :pid
            ORDER BY m.name
        """), {"pid": str(project.id)})).all()
        by_name = {r.name: r for r in rows}
        assert by_name["C1"].formwork_area_sfcgal == 6.84
        assert str(by_name["W1"].parent_member_id) == str(parent.id)
        assert by_name["W1"].offset_from_parent_x == 1.0
        assert by_name["C1"].grid_count == 1

    async def test_restore_twice_is_idempotent(
        self, async_db_session, test_organization, test_user,
    ):
        """同じスナップショットの連続復元が成功する（削除→再挿入の冪等性）"""
        project, _, _ = await self._make_project(
            async_db_session, test_organization, test_user)
        data = await SnapshotService.build_project_data(async_db_session, project.id)
        await SnapshotService.restore_project_data(async_db_session, project.id, data)
        stats = await SnapshotService.restore_project_data(
            async_db_session, project.id, data)
        # 件数の契約だけを見る（戻り値のキーは増える。2026-08-11 に
        # legacy_missing_columns を追加した。完全一致で縛ると、
        # 事実を1つ増やすたびに機能と無関係に赤くなる）
        assert stats["floors"] == 1
        assert stats["members"] == 2
        assert stats["dropped_grid_refs"] == 0
        assert stats["legacy_missing_columns"] is False, \
            "新形式で保存したのに旧形式と判定された"


class TestStoryHeightSurvivesRestore:
    """階高（支保工の階高区分の入力元）がスナップショット往復で消えないこと

    なぜ要るか（2026-08-03 段階3-2 の実装中に実測して見つけた欠落）:
        snapshot_service は floors の name / elevation しか保存していなかった。
        story_height を載せないまま列を足すと、復元のたびに人が入れた階高が
        **黙って NULL に戻る**。数量は変わらないので誰も気づかないが、
        内訳書の単価キーから階高区分が外れて金額だけが静かに変わる。
        この製品がいちばんやってはいけない壊れ方なので、往復をテストで固定する。
    """

    async def test_story_height_roundtrips(
        self, async_db_session, test_organization, test_user,
    ):
        project = Project(id=uuid4(), organization_id=test_organization.id,
                          name="階高往復テスト", created_by=test_user.id)
        # 入力済みの階と未入力の階を混ぜる（実案件で普通に起きる形）
        set_floor = Floor(id=uuid4(), project_id=project.id, name="1F",
                          elevation=0.0, story_height=4.2)
        unset_floor = Floor(id=uuid4(), project_id=project.id, name="2F",
                            elevation=4.2, story_height=None)
        db = async_db_session
        db.add_all([project, set_floor, unset_floor])
        await db.commit()

        data = await SnapshotService.build_project_data(db, project.id)
        saved = {f["name"]: f.get("story_height") for f in data["floors"]}
        assert saved == {"1F": 4.2, "2F": None}, (
            f"スナップショットに階高が入っていない（復元で消える）: {saved}")

        await SnapshotService.restore_project_data(db, project.id, data)

        rows = (await db.execute(text(
            "SELECT name, story_height FROM floors WHERE project_id = :p"),
            {"p": str(project.id)})).fetchall()
        assert {r.name: r.story_height for r in rows} == {"1F": 4.2, "2F": None}

    async def test_legacy_snapshot_without_story_height_restores_as_unset(
        self, async_db_session, test_organization, test_user,
    ):
        """段階3-2 以前に取った古いスナップショットも復元できる（未入力として入る）

        欠けているキーを elevation の差などで埋めないことも同時に固定する。
        """
        project = Project(id=uuid4(), organization_id=test_organization.id,
                          name="旧スナップショット復元", created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F",
                      elevation=0.0, story_height=3.0)
        db = async_db_session
        db.add_all([project, floor])
        await db.commit()

        legacy = {"floors": [{"id": str(floor.id), "name": "1F", "elevation": 0.0,
                              "grids": [], "members": []}],
                  "schema_version": 2}
        await SnapshotService.restore_project_data(db, project.id, legacy)

        row = (await db.execute(text(
            "SELECT story_height FROM floors WHERE project_id = :p"),
            {"p": str(project.id)})).first()
        assert row[0] is None, "旧スナップショットから階高を推測で埋めている"
