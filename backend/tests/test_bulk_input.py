"""S8 手動一括入力（Excel貼り付け投入）のテスト（2026-08-06）

固定する仕様:
- POST /floors/{id}/grids/bulk … 全件成功か全件拒否（何行目が悪いか名指し）。
  単発POSTと同じ重複拒否（表記ゆれ正規化込み）をリクエスト内相互にも適用。
  1本ごとに operation_logs へ INSERT 記録 → 要再計算が点灯する（相乗り機構）
- POST /projects/{id}/schedules（単発）/schedules/bulk … is_manual=True・
  confidence=1.0・(floor_scope, symbol) 重複は 409・mm→m 変換は更新APIと同じ流儀

背景: 実案件で通り芯30本・符号16件がUIから実質投入不能でスクリプト直挿しに
なった教訓（plan-joyful-reddy S8）。
"""
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy import select, text

from src.db.models import Floor, Grid, MemberSchedule, Project


async def _seed_project_floor(db, org, user):
    project = Project(id=uuid4(), organization_id=org.id,
                      name=f"一括入力_{uuid4().hex[:6]}", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add_all([project, floor])
    await db.commit()
    return project, floor


GRIDS_OK = [
    {"axis_type": "X", "label": "X1", "coordinate": 0.0},
    {"axis_type": "X", "label": "X2", "coordinate": 3.4},
    {"axis_type": "Y", "label": "Y1", "coordinate": 0.0},
]


class TestGridsBulk:
    async def test_bulk_create_logs_and_marks_stale(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        project, floor = await _seed_project_floor(
            async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        r = await client.post(f"/api/floors/{floor.id}/grids/bulk",
                              json=GRIDS_OK)
        assert r.status_code == 200, r.text
        assert r.json()["created"] == 3

        rows = (await async_db_session.execute(
            select(Grid).where(Grid.floor_id == floor.id))).scalars().all()
        assert len(rows) == 3

        # 1本ごとの監査ログ（件数一致）
        log_count = (await async_db_session.execute(text(
            "SELECT count(*) FROM operation_logs "
            "WHERE project_id = :pid AND target_table = 'grids' "
            "AND action_type = 'INSERT'"), {"pid": str(project.id)})).scalar()
        assert log_count == 3, "通り芯1本ごとの操作記録が残っていない"

        # 要再計算の点灯（記録の入口への相乗り機構が効く）
        stale = (await async_db_session.execute(text(
            "SELECT calculation_stale_at FROM projects WHERE id = :pid"),
            {"pid": str(project.id)})).scalar()
        assert stale is not None, "通り芯の一括追加で要再計算が点灯していない"

    async def test_intra_request_duplicate_rejects_all(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        """表記ゆれ（Ｘ１ vs X1）もリクエスト内重複として全件拒否"""
        _, floor = await _seed_project_floor(
            async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        r = await client.post(
            f"/api/floors/{floor.id}/grids/bulk",
            json=[{"axis_type": "X", "label": "X1", "coordinate": 0.0},
                  {"axis_type": "X", "label": "Ｘ１", "coordinate": 5.0}])
        assert r.status_code == 400
        assert "2行目" in r.json()["error"]["message"]
        count = (await async_db_session.execute(
            select(Grid).where(Grid.floor_id == floor.id))).scalars().all()
        assert count == [], "拒否したのに一部の通り芯が入っている（全件拒否契約違反）"

    async def test_existing_duplicate_rejects_all(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        _, floor = await _seed_project_floor(
            async_db_session, test_organization, test_user)
        async_db_session.add(Grid(id=uuid4(), floor_id=floor.id,
                                  axis_type="X", label="X1", coordinate=0.0))
        await async_db_session.commit()
        client.cookies.update(auth_cookies)
        r = await client.post(f"/api/floors/{floor.id}/grids/bulk",
                              json=GRIDS_OK)
        assert r.status_code == 400
        assert "X1" in r.json()["error"]["message"]
        rows = (await async_db_session.execute(
            select(Grid).where(Grid.floor_id == floor.id))).scalars().all()
        assert len(rows) == 1, "既存1本のみのはず（新規は全件拒否）"

    async def test_empty_and_over_limit(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        _, floor = await _seed_project_floor(
            async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        r = await client.post(f"/api/floors/{floor.id}/grids/bulk", json=[])
        assert r.status_code == 400
        too_many = [{"axis_type": "X", "label": f"X{i}", "coordinate": float(i)}
                    for i in range(201)]
        r2 = await client.post(f"/api/floors/{floor.id}/grids/bulk",
                               json=too_many)
        assert r2.status_code == 400
        assert "200" in r2.json()["error"]["message"]


class TestSchedulesManual:
    async def test_single_create_is_manual_and_mm_converted(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        project, _ = await _seed_project_floor(
            async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        r = await client.post(
            f"/api/projects/{project.id}/schedules",
            json={"symbol": "b8", "member_type": "BEM",
                  "width_mm": 450, "depth_mm": 900, "floor_scope": "2F"})
        assert r.status_code == 200, r.text
        row = (await async_db_session.execute(
            select(MemberSchedule)
            .where(MemberSchedule.project_id == project.id))).scalar_one()
        assert row.is_manual is True
        assert row.confidence == 1.0
        assert row.width == 0.45 and row.depth == 0.9  # mm→m（更新APIと同じ）
        assert row.symbol == "B8", "符号が正規化されていない（引当と同じ規則）"
        assert row.floor_scope == "2F"

    async def test_single_duplicate_409(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        project, _ = await _seed_project_floor(
            async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        body = {"symbol": "C1", "member_type": "COL"}
        assert (await client.post(
            f"/api/projects/{project.id}/schedules", json=body)).status_code == 200
        r = await client.post(f"/api/projects/{project.id}/schedules", json=body)
        assert r.status_code == 409
        assert "C1" in r.json()["error"]["message"]

    async def test_bulk_create_all_or_nothing(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        project, _ = await _seed_project_floor(
            async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        ok = [{"symbol": f"C{i}", "member_type": "COL", "width_mm": 900,
               "depth_mm": 900} for i in range(1, 17)]
        r = await client.post(f"/api/projects/{project.id}/schedules/bulk",
                              json=ok)
        assert r.status_code == 200, r.text
        assert r.json()["created"] == 16

        # 既存と衝突する行が1つでもあれば全件拒否
        mixed = [{"symbol": "C1", "member_type": "COL"},   # 既存と衝突
                 {"symbol": "G1", "member_type": "GIR"}]   # 新規
        r2 = await client.post(f"/api/projects/{project.id}/schedules/bulk",
                               json=mixed)
        assert r2.status_code == 409
        symbols = {row.symbol for row in (await async_db_session.execute(
            select(MemberSchedule)
            .where(MemberSchedule.project_id == project.id))).scalars().all()}
        assert "G1" not in symbols, "拒否したのに一部の符号が入っている"

    async def test_bulk_intra_request_duplicate_409(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        """表記ゆれ（ｃ１ vs C1）もリクエスト内重複として拒否"""
        project, _ = await _seed_project_floor(
            async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        r = await client.post(
            f"/api/projects/{project.id}/schedules/bulk",
            json=[{"symbol": "C1", "member_type": "COL"},
                  {"symbol": "ｃ１", "member_type": "COL"}])
        assert r.status_code == 409
        assert "2行目" in r.json()["error"]["message"]
        rows = (await async_db_session.execute(
            select(MemberSchedule)
            .where(MemberSchedule.project_id == project.id))).scalars().all()
        assert rows == []
