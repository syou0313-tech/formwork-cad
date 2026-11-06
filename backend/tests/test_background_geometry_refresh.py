"""裏の形状更新の契約（2026-11-05 接続枯渇の修正）

守りたいこと:
- 裏の処理は自前の接続を必ず返し、失敗を必ずログに出す（1 人の貼り付けで全利用者が止まらない）
- 裏の処理は数量と根拠を書かない。数量の正は積算実行だけ
- 再計算後の採用値は、裏の処理の成否に依存しない
- 再計算の待機中・走行中は形状へ書かない（再計算の開口切り抜きを消さない）

期待値は製品コードを使わない手計算（積算基準の部材別の式）:
  柱 C1・C2: 0.6×0.6×3.0。周長 2.4×高さ 3.0 = 7.20㎡、体積 1.08m³。
             梁の接触 0.3×0.7=0.21㎡ は 1.0㎡ 以下なので控除しない。
  梁 G1: 芯々 6.0（内法 5.4）、幅 0.3、せい 0.7。
         側面 2×0.7×5.4=7.56 ＋ 底面 0.3×5.4=1.62 = 9.18㎡、体積 0.3×0.7×5.4=1.134m³。
  せいを 0.8 にすると 2×0.8×5.4=8.64 ＋ 1.62 = 10.26㎡、体積 0.3×0.8×5.4=1.296m³。
"""
import ast
import asyncio
import logging
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.db.models import BackgroundTask, Floor, Grid, Member, Opening, Project, TaskStatus
from src.db.queries import spatial_queries as sq
from src.services import member_geometry_refresh as refresh
from src.services.calculation_service import CalculationService
from src.services.calculation_staleness import clear_stale, mark_stale
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

BEFORE = {"C1": (7.20, 1.08), "C2": (7.20, 1.08), "G1": (9.18, 1.134)}
AFTER = {"C1": (7.20, 1.08), "C2": (7.20, 1.08), "G1": (10.26, 1.296)}


def _beam_payload(**overrides):
    payload = {"type": "GIR", "name": "G1", "width": 6.0, "depth": 0.3, "height": 0.8,
               "pos_x": 3.0, "pos_y": 0.0, "pos_z": 2.6}
    payload.update(overrides)
    return payload


async def _seed_frame(db, organization, user, *, beam_grid=None):
    project = Project(id=uuid4(), name="裏の形状更新", organization_id=organization.id,
                      created_by=user.id, quantity_basis="design",
                      settings={"edge_face_policy": "exclude"})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    members = {}
    for name, kind, w, d, h, x, y, z in (
        ("C1", "COL", 0.6, 0.6, 3.0, 0.0, 0.0, 1.5),
        ("C2", "COL", 0.6, 0.6, 3.0, 6.0, 0.0, 1.5),
        ("G1", "GIR", 6.0, 0.3, 0.7, 3.0, 0.0, 2.65),
    ):
        members[name] = Member(
            id=uuid4(), floor_id=floor.id, name=name, type=kind, width=w, depth=d, height=h,
            pos_x=x, pos_y=y, pos_z=z, formwork_type="NORMAL", location_type="ABOVE_GROUND",
        )
    if beam_grid:
        grid = Grid(id=uuid4(), floor_id=floor.id, axis_type="Y", label="Y1", coordinate=0.0)
        db.add(grid)
        await db.flush()
        members["G1"].grid_id_y = grid.id
    db.add_all(members.values())
    await db.commit()
    return project, floor, members


async def _mark_edited(db, project_id):
    """API を通さず編集した試験用。編集は要再計算の印を立ててから裏の処理を予約する。"""
    await mark_stale(db, project_id, "試験の編集")
    await db.commit()


async def _recalculate(db, project_id):
    await Spatial.run_optimized_pipeline(db, project_id, force_recalc=True)
    return await EstimationService.calculate_project(db, project_id)


def _per_member(result):
    return {
        row["member_name"]: (row["adopted_area"], row["concrete_volume"])
        for row in result["results"]
    }


async def _column(db, name, member_id, column):
    return (await db.execute(
        text(f"SELECT {column} FROM members WHERE id = :id"), {"id": member_id},
    )).scalar_one()


@pytest.fixture
async def small_pool_factory(async_db_engine):
    engine = create_async_engine(async_db_engine.url, pool_size=1, max_overflow=0, pool_timeout=2)
    yield engine, async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


class TestConnectionsAreReturned:
    async def test_failed_refresh_returns_connection_and_logs(
        self, async_db_session, test_organization, test_user, small_pool_factory,
        monkeypatch, caplog,
    ):
        """途中の SQL 失敗を 20 回続けても、1 本のプールで次の問い合わせが通る"""
        project, _, members = await _seed_frame(async_db_session, test_organization, test_user)
        await _mark_edited(async_db_session, project.id)
        engine, factory = small_pool_factory
        refresh.configure(session_factory=factory, quiet_seconds=0)
        monkeypatch.setattr(sq, "INIT_NET_GEOMETRY_FOR_CLUSTER", text("SELECT no_such_function()"))

        with caplog.at_level(logging.ERROR, logger=refresh.__name__):
            for _ in range(20):
                await refresh.enqueue_geometry_refresh(project.id, {members["G1"].id})

        assert engine.pool.checkedout() == 0
        async with factory() as db:
            assert (await db.execute(text("SELECT 1"))).scalar_one() == 1
        errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
        assert len(errors) == 20
        assert all(str(project.id) in m and str(members["G1"].id) in m for m in errors)

    async def test_diff_failure_keeps_going_and_returns_connection(
        self, async_db_session, test_organization, test_user, small_pool_factory,
        monkeypatch, caplog,
    ):
        """部材単位の差分の失敗は次の部材へ進む（面積に効かず、次回再計算で作り直される）"""
        project, _, members = await _seed_frame(async_db_session, test_organization, test_user)
        await _recalculate(async_db_session, project.id)
        await async_db_session.commit()
        await _mark_edited(async_db_session, project.id)
        engine, factory = small_pool_factory
        monkeypatch.setattr(sq, "DIFF_CLUSTER_MEMBER", text("SELECT no_such_function(:tid, :s_ids)"))

        async with factory() as db:
            with caplog.at_level(logging.WARNING):
                result = await Spatial.refresh_cluster_geometry(db, project.id, {members["G1"].id})
        assert result["failed_count"] >= 1
        assert engine.pool.checkedout() == 0
        assert any("裏の形状差分に失敗" in r.getMessage() for r in caplog.records)

    async def test_session_factory_failure_does_not_escape(self, caplog):
        def broken():
            raise RuntimeError("接続できない")
        refresh.configure(session_factory=broken, quiet_seconds=0)
        with caplog.at_level(logging.ERROR, logger=refresh.__name__):
            await refresh.enqueue_geometry_refresh(uuid4(), {uuid4()})
        assert any("裏の形状更新に失敗" in r.getMessage() for r in caplog.records)

    def test_api_never_hands_a_session_to_background_tasks(self):
        """閉じた要求のセッションを裏へ渡す形（今回の原因）の再発を構造で防ぐ"""
        offenders = []
        for path in sorted((Path(__file__).parent.parent / "src" / "api").glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "add_task"):
                    for arg in [*node.args, *[k.value for k in node.keywords]]:
                        names = {n.id for n in ast.walk(arg) if isinstance(n, ast.Name)}
                        if names & {"db", "session"}:
                            offenders.append(f"{path.name}:{node.lineno}")
        assert not offenders, f"要求のセッションを裏の処理へ渡しています: {offenders}"


class TestGeometryIsRefreshed:
    async def test_put_refreshes_solid_and_net_on_new_connection(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        """修正前は UNNEST と一時関数の不在で失敗していた経路。

        client の裏の処理は NullPool で、commit のたびに接続が替わる。
        一時関数の作り忘れがあればここで失敗する。
        """
        db = async_db_session
        project, _, members = await _seed_frame(db, test_organization, test_user)
        await _recalculate(db, project.id)
        beam = members["G1"].id

        response = await client.put(f"/api/members/{beam}", cookies=auth_cookies, json=_beam_payload())
        assert response.status_code == 200, response.text

        await db.commit()
        solid = await _column(db, "G1", beam, "ST_Volume(solid_geometry)")
        net = await _column(db, "G1", beam, "ST_Volume(net_geometry)")
        assert float(solid) == pytest.approx(6.0 * 0.3 * 0.8, abs=0.001)
        assert float(net) == pytest.approx(5.4 * 0.3 * 0.8, abs=0.001)

    async def test_put_writes_footprint_in_same_transaction_for_grid_member(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        """格子に紐付く部材の幅変更。裏の処理を走らせなくても、再計算は新しい寸法で計算する

        手計算: 幅 0.4 → 側面 2×0.7×5.4=7.56 ＋ 底面 0.4×5.4=2.16 = 9.72㎡、体積 0.4×0.7×5.4=1.512m³
        """
        db = async_db_session
        project, _, members = await _seed_frame(db, test_organization, test_user, beam_grid=True)
        await _recalculate(db, project.id)
        beam = members["G1"]

        def never_called():
            raise AssertionError("この試験では裏の処理を走らせない")
        refresh.configure(session_factory=never_called, quiet_seconds=0)
        response = await client.put(f"/api/members/{beam.id}", cookies=auth_cookies, json={
            "type": "GIR", "name": "G1", "width": 6.0, "depth": 0.4, "height": 0.7,
            "pos_x": 3.0, "pos_y": 0.0, "pos_z": 2.65, "grid_id_y": str(beam.grid_id_y),
        })
        assert response.status_code == 200, response.text

        await db.commit()
        area = await _column(db, "G1", beam.id, "ST_Area(geometry)")
        assert float(area) == pytest.approx(6.0 * 0.4, abs=0.001)

        result = _per_member(await _recalculate(db, project.id))
        assert result["G1"] == (9.72, 1.512)
        assert result["C1"] == (7.20, 1.08)


class TestAggregation:
    async def test_burst_is_collapsed_without_losing_members(self, monkeypatch):
        calls: list[set] = []

        async def record(db, project_id, member_ids):
            calls.append(set(member_ids))

        class FakeSession:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

        monkeypatch.setattr(Spatial, "refresh_cluster_geometry", staticmethod(record))
        refresh.configure(session_factory=FakeSession, quiet_seconds=0.05)

        project_id = uuid4()
        ids = [uuid4() for _ in range(29)]
        await asyncio.gather(*(refresh.enqueue_geometry_refresh(project_id, {i}) for i in ids))

        assert len(calls) <= 2
        assert set().union(*calls) == set(ids)

    async def test_at_most_two_run_at_once_across_projects(self, monkeypatch):
        running = 0
        peak = 0

        async def slow(db, project_id, member_ids):
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.05)
            running -= 1

        class FakeSession:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

        monkeypatch.setattr(Spatial, "refresh_cluster_geometry", staticmethod(slow))
        refresh.configure(session_factory=FakeSession, quiet_seconds=0)

        await asyncio.gather(*(
            refresh.enqueue_geometry_refresh(uuid4(), {uuid4()}) for _ in range(3)
        ))
        assert peak == 2


async def _geometry_fingerprint(db, member_id):
    return tuple((await db.execute(text(
        "SELECT md5(ST_AsEWKB(solid_geometry)::text), md5(ST_AsEWKB(net_geometry)::text)"
        " FROM members WHERE id = :id"), {"id": member_id})).one())


async def _net_volume(db, member_id):
    value = (await db.execute(text(
        "SELECT round(ST_Volume(net_geometry)::numeric, 3) FROM members WHERE id = :id",
    ), {"id": member_id})).scalar_one()
    return None if value is None else float(value)


async def _start_calculation(db, organization, project_id, status=TaskStatus.PENDING):
    task = BackgroundTask(
        id=uuid4(), organization_id=organization.id,
        name=f"Calculate Quantities for Project {project_id}", status=status,
    )
    db.add(task)
    await db.commit()
    return task


class TestDoesNotCompeteWithCalculation:
    """裏の処理は再計算の待機中・走行中に形状へ書かない（反証で見つかった順序の危険）

    期待値の手計算:
      梁 G1 の solid 体積 = 6.0×0.3×0.7 = 1.260m³、柱を引いた net 体積 = 0.3×0.7×5.4 = 1.134m³。
      壁 W1（6.0×3.0、厚 0.2、開口 2.0×1.0）= 面積 2×18−2×2＋空いた両端（開口に接する分を除く）1.0 = 33.00㎡、体積 3.6−0.4 = 3.200m³。
    """

    @pytest.mark.parametrize("status", [TaskStatus.PENDING, TaskStatus.RUNNING])
    async def test_nothing_is_written_while_calculation_is_active(
        self, async_db_session, async_session_factory, test_organization, test_user, caplog, status,
    ):
        db = async_db_session
        project, _, members = await _seed_frame(db, test_organization, test_user)
        await _recalculate(db, project.id)
        beam = members["G1"].id
        await db.execute(text("UPDATE members SET height = 0.8 WHERE id = :id"), {"id": beam})
        await db.commit()
        await _mark_edited(db, project.id)
        before = await _geometry_fingerprint(db, beam)
        task = await _start_calculation(db, test_organization, project.id, status)
        refresh.configure(session_factory=async_session_factory, quiet_seconds=0)

        with caplog.at_level(logging.INFO, logger=Spatial.__module__):
            await refresh.enqueue_geometry_refresh(project.id, {beam})
        await db.commit()
        assert await _geometry_fingerprint(db, beam) == before
        assert any("裏の形状更新をやめる" in r.getMessage() for r in caplog.records)

        # 対照: 再計算が終われば同じ呼び出しで solid が変わる（上の不変が空振りでない）
        task.status = TaskStatus.COMPLETED
        await db.commit()
        await refresh.enqueue_geometry_refresh(project.id, {beam})
        await db.commit()
        assert (await _geometry_fingerprint(db, beam))[0] != before[0]

    @pytest.mark.parametrize("calculation_starts, expected_volume", [(True, 1.260), (False, 1.134)])
    async def test_calculation_starting_midway_stops_remaining_diffs(
        self, async_db_session, async_session_factory, test_organization, test_user,
        monkeypatch, calculation_starts, expected_volume,
    ):
        """INIT の後に再計算が始まると、残りの差分をやめる（梁は柱を引かないまま）"""
        db = async_db_session
        project, _, members = await _seed_frame(db, test_organization, test_user)
        await _recalculate(db, project.id)
        await _mark_edited(db, project.id)
        real_check = Spatial._refresh_is_superseded
        calls = 0

        async def check_then_start(session, project_id, task_name):
            nonlocal calls
            calls += 1
            if calculation_starts and calls == 2:  # 1 回目は solid の前、2 回目は最初の差分の前
                await _start_calculation(db, test_organization, project.id)
            return await real_check(session, project_id, task_name)
        monkeypatch.setattr(Spatial, "_refresh_is_superseded", staticmethod(check_then_start))

        async with async_session_factory() as bg:
            result = await Spatial.refresh_cluster_geometry(bg, project.id, {members["G1"].id})

        await db.commit()
        assert calls >= 2
        assert (result["status"] == "stopped_for_calculation") is calculation_starts
        assert await _net_volume(db, members["G1"].id) == expected_volume

    async def test_statements_themselves_refuse_while_calculation_is_active(
        self, async_db_session, test_organization, test_user,
    ):
        """確認と書き込みの間に再計算が始まっても、INIT と差分の文は書かない"""
        db = async_db_session
        project, _, members = await _seed_frame(db, test_organization, test_user)
        await _recalculate(db, project.id)
        beam = str(members["G1"].id)
        columns = [str(members["C1"].id), str(members["C2"].id)]
        name = f"Calculate Quantities for Project {project.id}"
        await Spatial._ensure_diff_functions(db)
        await db.execute(text("UPDATE members SET net_geometry = NULL WHERE id = :id"), {"id": beam})
        await db.commit()
        await _mark_edited(db, project.id)
        task = await _start_calculation(db, test_organization, project.id)
        await Spatial._ensure_diff_functions(db)

        init = {"ids": [beam], "calc_task_name": name, "pid": str(project.id)}
        diff = {"tid": beam, "s_ids": columns, "calc_task_name": name, "pid": str(project.id)}
        assert (await db.execute(sq.INIT_NET_GEOMETRY_FOR_CLUSTER, init)).rowcount == 0
        assert await _net_volume(db, beam) is None

        await db.execute(text(
            "UPDATE members SET net_geometry = solid_geometry WHERE id = :id"), {"id": beam})
        assert (await db.execute(sq.DIFF_CLUSTER_MEMBER, diff)).rowcount == 0
        assert await _net_volume(db, beam) == 1.260

        # 対照: 再計算が終わった後は同じ文が書く
        task.status = TaskStatus.COMPLETED
        await db.commit()
        await Spatial._ensure_diff_functions(db)
        assert (await db.execute(sq.DIFF_CLUSTER_MEMBER, diff)).rowcount == 1
        assert await _net_volume(db, beam) == 1.134
        assert (await db.execute(sq.INIT_NET_GEOMETRY_FOR_CLUSTER, init)).rowcount == 1
        assert await _net_volume(db, beam) == 1.260

    async def test_refresh_landing_after_opening_cut_keeps_hand_value(
        self, async_db_session, async_db_engine, test_organization, test_user, monkeypatch,
    ):
        """再計算の開口切り抜きの後・面積計算の前に割り込んでも、壁は手計算の 33.00㎡"""
        db = async_db_session
        project = Project(id=uuid4(), name="順序", organization_id=test_organization.id,
                          created_by=test_user.id, quantity_basis="design",
                          settings={"edge_face_policy": "exclude"})
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
        db.add_all([project, floor])
        await db.flush()
        wall = Member(id=uuid4(), floor_id=floor.id, name="W1", type="WAL", width=6.0, depth=0.2,
                      height=3.0, pos_x=3.0, pos_y=0.0, pos_z=1.5, formwork_type="NORMAL",
                      location_type="ABOVE_GROUND")
        db.add(wall)
        await db.flush()
        db.add(Opening(id=uuid4(), member_id=wall.id, type="WINDOW", name="O1", width=2.0,
                       height=1.0, offset_x=0.0, offset_z=0.0, area=2.0))
        await db.commit()
        await _start_calculation(db, test_organization, project.id, TaskStatus.RUNNING)

        other = create_async_engine(
            async_db_engine.url, poolclass=NullPool,
            execution_options={"isolation_level": "READ COMMITTED"},
        )
        maker = async_sessionmaker(other, class_=AsyncSession, expire_on_commit=False)
        real_areas = Spatial.calculate_formwork_areas
        results = []

        async def refresh_then_areas(session, project_id, **kwargs):
            await session.commit()
            async with maker() as bg:
                results.append(await Spatial.refresh_cluster_geometry(bg, project_id, {wall.id}))
            return await real_areas(session, project_id, **kwargs)
        monkeypatch.setattr(Spatial, "calculate_formwork_areas", staticmethod(refresh_then_areas))

        try:
            per_member = _per_member(await _recalculate(db, project.id))
        finally:
            await other.dispose()

        assert per_member == {"W1": (33.00, 3.2)}
        assert [r["status"] for r in results] == ["stopped_for_calculation"]
        await db.commit()
        assert (await _column(db, "W1", wall.id, "formwork_area_sfcgal")) == pytest.approx(33.0)


class TestRefreshAfterCalculationFinished:
    """再計算が編集を取り込み終えた後に裏の処理が走っても、開口の切り抜きを消さない

    期待値の手計算（壁 W1 = 6.0×3.0、厚 0.2、開口 2.0×1.0）:
      切り抜きありの net 体積 = 3.6 − 0.4 = 3.200m³、切り抜きなしの net 体積 = 3.600m³。
      面積 = 2×18 − 2×2 ＋ 空いた両端 1.0 = 33.00㎡。
    """

    # 壁 6×3 の両面 36 − 開口 2×1 の両面 4 ＋ 空いた両端。開口は左端に接するので左端は .2×2、右端は .2×3 → 33.0
    async def _seed_wall(self, db, organization, user):
        project = Project(id=uuid4(), name="完了後の順序", organization_id=organization.id,
                          created_by=user.id, quantity_basis="design",
                          settings={"edge_face_policy": "exclude"})
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
        db.add_all([project, floor])
        await db.flush()
        wall = Member(id=uuid4(), floor_id=floor.id, name="W1", type="WAL", width=6.0, depth=0.2,
                      height=3.0, pos_x=3.0, pos_y=0.0, pos_z=1.5, formwork_type="NORMAL",
                      location_type="ABOVE_GROUND")
        db.add(wall)
        await db.flush()
        db.add(Opening(id=uuid4(), member_id=wall.id, type="WINDOW", name="O1", width=2.0,
                       height=1.0, offset_x=0.0, offset_z=0.0, area=2.0))
        await db.commit()
        return project, wall

    async def test_refresh_after_clean_calculation_keeps_opening_cut(
        self, async_db_session, async_session_factory, test_organization, test_user, caplog,
    ):
        db = async_db_session
        project, wall = await self._seed_wall(db, test_organization, test_user)
        assert _per_member(await _recalculate(db, project.id)) == {"W1": (33.00, 3.2)}
        await db.commit()
        assert await _net_volume(db, wall.id) == 3.2
        assert (await db.execute(text(
            "SELECT calculation_stale_at FROM projects WHERE id = :id"), {"id": project.id},
        )).scalar_one() is None
        before = await _geometry_fingerprint(db, wall.id)
        refresh.configure(session_factory=async_session_factory, quiet_seconds=0)

        with caplog.at_level(logging.INFO, logger=Spatial.__module__):
            await refresh.enqueue_geometry_refresh(project.id, {wall.id})
        await db.commit()

        assert await _geometry_fingerprint(db, wall.id) == before
        assert await _net_volume(db, wall.id) == 3.2
        assert any("裏の形状更新をやめる" in r.getMessage() for r in caplog.records)

        # 対照: 新しい編集（要再計算の印あり）なら同じ呼び出しで作り直す。上の不変は空振りでない
        await _mark_edited(db, project.id)
        await refresh.enqueue_geometry_refresh(project.id, {wall.id})
        await db.commit()
        assert await _net_volume(db, wall.id) == 3.6

    async def test_opening_background_does_not_write_zero_to_other_members(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        """開口の裏の処理は案件の他の部材へ書かない。未計算の部材は 0 にならない"""
        db = async_db_session
        project, wall = await self._seed_wall(db, test_organization, test_user)
        floor_id = wall.floor_id
        response = await client.post(f"/api/floors/{floor_id}/members", cookies=auth_cookies, json={
            "type": "COL", "name": "C9", "width": 0.6, "depth": 0.6, "height": 3.0,
            "pos_x": 20.0, "pos_y": 0.0, "pos_z": 1.5,
        })
        assert response.status_code == 200, response.text
        new_id = response.json()["id"]

        response = await client.post(f"/api/members/{wall.id}/openings", cookies=auth_cookies, json={
            "type": "WINDOW", "name": "O2", "width": 1.0, "height": 1.0,
            "offset_x": 3.0, "offset_z": 1.0,
        })
        assert response.status_code in (200, 201), response.text
        await db.commit()

        for member_id in (wall.id, new_id):
            assert await _column(db, "", member_id, "effective_area") is None

    async def test_update_effective_areas_skips_members_without_b_value(
        self, async_db_session, test_organization, test_user,
    ):
        db = async_db_session
        project, wall = await self._seed_wall(db, test_organization, test_user)
        await db.execute(text("UPDATE members SET effective_area = 12.5 WHERE id = :id"), {"id": wall.id})
        await db.execute(sq.UPDATE_EFFECTIVE_AREAS, {"pid": str(project.id)})
        await db.commit()
        assert await _column(db, "", wall.id, "effective_area") == 12.5

        await db.execute(text("UPDATE members SET formwork_area_sfcgal = 32.0 WHERE id = :id"), {"id": wall.id})
        await db.execute(sq.UPDATE_EFFECTIVE_AREAS, {"pid": str(project.id)})
        await db.commit()
        assert await _column(db, "", wall.id, "effective_area") == 32.0


class TestQuantitiesAreIndependentOfBackground:
    async def test_hand_values_before_and_after_edit(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        db = async_db_session
        project, _, members = await _seed_frame(db, test_organization, test_user)
        result = await _recalculate(db, project.id)
        assert _per_member(result) == BEFORE
        assert result["summary"]["total_formwork"] == 23.58

        response = await client.put(
            f"/api/members/{members['G1'].id}", cookies=auth_cookies, json=_beam_payload(),
        )
        assert response.status_code == 200, response.text

        await db.commit()
        result = await _recalculate(db, project.id)
        assert _per_member(result) == AFTER
        assert result["summary"]["total_formwork"] == 24.66

    @pytest.mark.parametrize("state", [
        "background_succeeded", "background_failed", "net_equals_solid", "net_is_null",
    ])
    async def test_adopted_values_do_not_depend_on_background_state(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
        monkeypatch, state,
    ):
        """裏の処理が成功・失敗・旧来の失敗状態のどれでも、再計算後は部材別に同じ手計算値"""
        db = async_db_session
        project, _, members = await _seed_frame(db, test_organization, test_user)
        await _recalculate(db, project.id)
        beam = members["G1"].id

        if state == "background_failed":
            async def boom(*_args):
                raise RuntimeError("裏の処理の失敗を模擬")
            monkeypatch.setattr(Spatial, "refresh_cluster_geometry", staticmethod(boom))

        response = await client.put(f"/api/members/{beam}", cookies=auth_cookies, json=_beam_payload())
        assert response.status_code == 200, response.text
        await db.commit()

        if state == "background_failed":
            monkeypatch.undo()
        elif state == "net_equals_solid":
            await db.execute(text(
                "UPDATE members SET net_geometry = solid_geometry WHERE id = :id"), {"id": beam})
            await db.commit()
        elif state == "net_is_null":
            await db.execute(text(
                "UPDATE members SET net_geometry = NULL WHERE id = :id"), {"id": beam})
            await db.commit()

        assert _per_member(await _recalculate(db, project.id)) == AFTER


class TestBackgroundDoesNotWriteQuantities:
    QUANTITY_COLUMNS = ("formwork_area", "formwork_area_sfcgal", "concrete_volume", "effective_area")

    async def _quantities(self, db, member_id):
        await db.commit()
        row = (await db.execute(text(
            f"SELECT {', '.join(self.QUANTITY_COLUMNS)} FROM members WHERE id = :id"
        ), {"id": member_id})).one()
        reasons = (await db.execute(text(
            "SELECT COUNT(*) FROM calculation_reasons WHERE member_id = :id"
        ), {"id": member_id})).scalar_one()
        return tuple(row), reasons

    async def test_edit_keeps_saved_values_until_recalculation(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        db = async_db_session
        project, _, members = await _seed_frame(db, test_organization, test_user)
        await _recalculate(db, project.id)
        beam = members["G1"].id
        before = await self._quantities(db, beam)

        response = await client.put(f"/api/members/{beam}", cookies=auth_cookies, json=_beam_payload())
        assert response.status_code == 200, response.text

        assert await self._quantities(db, beam) == before
        report = await CalculationService.get_formwork_report(db, project.id, "standard")
        row = next(d for d in report["details"] if d["name"] == "G1")
        assert row["formwork_area"] == 9.18, "再計算前は変更前の保存値のまま"
        assert report["completion"]["status"] == "partial", "変更前の保存値を確定扱いにしない"

    async def test_new_member_has_no_area_and_is_excluded(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        """新しい部材は積算実行まで面積なし。0 や確定に化けない"""
        db = async_db_session
        project, floor, _ = await _seed_frame(db, test_organization, test_user)
        await _recalculate(db, project.id)

        response = await client.post(f"/api/floors/{floor.id}/members", cookies=auth_cookies, json={
            "type": "COL", "name": "C3", "width": 0.6, "depth": 0.6, "height": 3.0,
            "pos_x": 12.0, "pos_y": 0.0, "pos_z": 1.5,
        })
        assert response.status_code == 200, response.text
        new_id = response.json()["id"]
        await db.commit()

        assert await _column(db, "C3", new_id, "formwork_area_sfcgal") is None
        assert float(await _column(db, "C3", new_id, "ST_Volume(solid_geometry)")) == pytest.approx(1.08, abs=0.001)

        report = await CalculationService.get_formwork_report(db, project.id, "standard")
        row = next(d for d in report["details"] if d["name"] == "C3")
        assert row["calculation_status"] == "excluded"
        assert row["area_source"] == "excluded"
        assert any("保存された数量がありません" in e for e in row["calculation_errors"])
        assert report["total_formwork_area"] == 23.58
        assert report["completion"]["status"] != "complete", "未計算の部材があるのに確定扱いにしない"

        result = _per_member(await _recalculate(db, project.id))
        assert result["C3"] == (7.20, 1.08)

    async def test_bulk_create_does_not_run_full_pipeline(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        db = async_db_session
        project, floor, _ = await _seed_frame(db, test_organization, test_user)
        await _recalculate(db, project.id)
        response = await client.post(f"/api/floors/{floor.id}/members/bulk", cookies=auth_cookies, json=[{
            "type": "COL", "name": "C3", "width": 0.6, "depth": 0.6, "height": 3.0,
            "pos_x": 12.0, "pos_y": 0.0, "pos_z": 1.5,
        }])
        assert response.status_code == 200, response.text
        new_id = response.json()[0]["id"]
        await db.commit()
        assert await _column(db, "C3", new_id, "formwork_area_sfcgal") is None
        assert await _column(db, "C3", new_id, "formwork_area") is None
        assert float(await _column(db, "C3", new_id, "ST_Volume(solid_geometry)")) == pytest.approx(1.08, abs=0.001)


class TestStaleMarkerStays:
    async def _stale_at(self, db, project_id):
        await db.commit()
        return (await db.execute(text(
            "SELECT calculation_stale_at FROM projects WHERE id = :id"), {"id": project_id},
        )).scalar_one()

    @pytest.mark.parametrize("background_fails", [False, True])
    async def test_refresh_never_clears_stale_marker(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
        monkeypatch, background_fails,
    ):
        db = async_db_session
        project, _, members = await _seed_frame(db, test_organization, test_user)
        await _recalculate(db, project.id)
        beam = members["G1"].id
        if background_fails:
            async def boom(*_args):
                raise RuntimeError("裏の処理の失敗を模擬")
            monkeypatch.setattr(Spatial, "refresh_cluster_geometry", staticmethod(boom))

        response = await client.put(f"/api/members/{beam}", cookies=auth_cookies, json=_beam_payload())
        assert response.status_code == 200, response.text

        assert await self._stale_at(db, project.id) is not None
        approve = await client.post(
            f"/api/projects/{project.id}/approve", cookies=auth_cookies, json={},
        )
        assert approve.status_code == 422, approve.text

    async def test_mark_newer_than_calculation_start_survives(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        """既存の契約の確認: 計算開始より後の編集の印は clear_stale で消えない"""
        from datetime import timedelta
        db = async_db_session
        project, _, members = await _seed_frame(db, test_organization, test_user)
        await _recalculate(db, project.id)
        response = await client.put(
            f"/api/members/{members['G1'].id}", cookies=auth_cookies, json=_beam_payload(),
        )
        assert response.status_code == 200, response.text
        stale_at = await self._stale_at(db, project.id)
        assert await clear_stale(db, project.id, stale_at - timedelta(seconds=5)) is False
        await db.commit()
        assert await self._stale_at(db, project.id) == stale_at
