"""スナップショット往復で「人が選んだ入力」が消えない回帰テスト（2026-08-11）

固定する仕様:
- スナップショットは **数量に効く人の選択**を必ず含む。含まないと復元で NULL に戻り、
  復元直後に立つ「要再計算」に従って再計算した瞬間、数量が黙って動く。
    bottom_face_policy … 耐圧盤・土間の底面型枠の扱い（A式/B式の両方が読む。
                         実案件で 1,690.16 → 1,485.73 の差＝204.43 m² を生む列）
    properties         … 階段の段数・蹴上・側板。無いと蹴上・側板が計上されず過小になる
- 図面の出所（source_drawing_id / page / bbox / ai_extracted）も持ち出す。
  数量は動かないが「どの図面のどこから読んだか」を辿る手段（視覚トレーサビリティ）が消える。
- 旧形式（これらのキーが無いスナップショット）からの復元は **人へ伝える**。
  黙って未設定に戻さない。

この経路は承認時の「提出版」・再計算前の「自動保存」でも常時作られるため、
特別な操作をしなくても踏む。
"""
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Member, Organization, Project, User
from src.services.snapshot_service import SnapshotService


async def _seed(db: AsyncSession, org: Organization, user: User):
    project = Project(id=uuid4(), name="スナップショット列テスト",
                      organization_id=org.id, created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    slab = Member(id=uuid4(), floor_id=floor.id, type="SLB", name="FS1",
                  width=4.0, depth=3.0, height=0.3,
                  pos_x=2.0, pos_y=1.5, pos_z=0.15,
                  bottom_face_policy="exclude")          # 人が「底面は不要」と選んだ
    stair = Member(id=uuid4(), floor_id=floor.id, type="STR", name="ST1",
                   width=1.2, depth=3.0, height=3.0,
                   pos_x=6.0, pos_y=1.5, pos_z=1.5,
                   properties={"step_count": 10, "riser": 175, "side_depth": 250})
    db.add_all([project, floor, slab, stair])
    await db.commit()
    return project, floor, slab, stair


class TestSnapshotKeepsHumanInputs:
    async def test_build_includes_the_columns(
            self, async_db_session: AsyncSession, test_organization: Organization,
            test_user: User):
        """保存側: 人の選択と図面出所がスナップショットに入る"""
        project, _floor, slab, stair = await _seed(
            async_db_session, test_organization, test_user)

        data = await SnapshotService.build_project_data(async_db_session, project.id)
        members = {m["name"]: m for f in data["floors"] for m in f["members"]}

        assert members["FS1"]["bottom_face_policy"] == "exclude", \
            "底面型枠の扱いがスナップショットに入っていない（復元で数量が動く）"
        assert members["ST1"]["properties"] == {
            "step_count": 10, "riser": 175, "side_depth": 250}, \
            "階段の詳細がスナップショットに入っていない（復元で過小になる）"
        for key in ("source_drawing_id", "source_page", "source_bbox", "ai_extracted"):
            assert key in members["FS1"], f"図面出所 {key} が持ち出せていない"

    async def test_restore_round_trip_keeps_values(
            self, async_db_session: AsyncSession, test_organization: Organization,
            test_user: User):
        """往復: 保存→復元で値が戻る（復元後に再計算しても数量が動かない前提）"""
        project, _floor, slab, stair = await _seed(
            async_db_session, test_organization, test_user)
        data = await SnapshotService.build_project_data(async_db_session, project.id)

        await SnapshotService.restore_project_data(async_db_session, project.id, data)

        rows = (await async_db_session.execute(text("""
            SELECT m.name, m.bottom_face_policy, m.properties
            FROM members m JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = CAST(:pid AS uuid)
            ORDER BY m.name
        """), {"pid": str(project.id)})).all()
        by = {r[0]: (r[1], r[2]) for r in rows}

        assert by["FS1"][0] == "exclude", \
            "復元で底面型枠の扱いが消えた（再計算で 204 m² 級の差が出る経路）"
        assert by["ST1"][1] == {"step_count": 10, "riser": 175, "side_depth": 250}, \
            "復元で階段の詳細が消えた"

    async def test_legacy_snapshot_is_reported_not_silent(
            self, async_db_session: AsyncSession, test_organization: Organization,
            test_user: User):
        """旧形式（キーが無い）からの復元は事実を申告する。

        黙って未設定に戻すと「戻したのに数字が変わった」が説明できなくなる。
        後方互換自体は保つ（復元は成功する）。
        """
        project, _floor, _slab, _stair = await _seed(
            async_db_session, test_organization, test_user)
        data = await SnapshotService.build_project_data(async_db_session, project.id)
        # 旧形式を再現: 新設キーを落とす
        for f in data["floors"]:
            for m in f["members"]:
                m.pop("bottom_face_policy", None)
                m.pop("properties", None)

        stats = await SnapshotService.restore_project_data(
            async_db_session, project.id, data)

        assert stats["legacy_missing_columns"] is True, \
            "旧形式から復元したのに申告していない（黙って列が欠ける）"
        assert stats["members"] == 2, "旧形式でも復元自体は成功すること（後方互換）"
