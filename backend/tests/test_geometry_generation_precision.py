"""パラメータから生成する2D/3D形状の0.5mm中心座標回帰テスト。"""
from datetime import datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from src.db.geometry_hash import (
    EXPLICIT_GEOMETRY_HASH_PREFIX,
    geometry_hash_sql_expression,
)
from src.db.models import Floor, Grid, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_staleness import clear_stale, mark_stale
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.tasks.calculation_tasks import run_legacy_geometry_fallback

# 2026-08-27のversion導入前に保存されていたhashを再現する。
# 新しい正典を参照すると「旧hashがmissになる」回帰を検証できないため、旧材料を意図的に固定する。
_LEGACY_HASH_SQL = """
encode(
    sha256(
        (ROUND(COALESCE(m.width, 0)::numeric, 3)::text || ':' ||
         ROUND(COALESCE(m.height, 0)::numeric, 3)::text || ':' ||
         ROUND(COALESCE(m.depth, 0)::numeric, 3)::text || ':' ||
         ROUND(COALESCE(m.pos_x, 0)::numeric, 3)::text || ':' ||
         ROUND(COALESCE(m.pos_y, 0)::numeric, 3)::text || ':' ||
         ROUND(COALESCE(m.pos_z, 0)::numeric, 3)::text || ':' ||
         ROUND(COALESCE(f.elevation, 0)::numeric, 3)::text || ':' ||
         COALESCE(m.type, 'OTH'))::bytea
    ), 'hex'
)
"""


async def _seed_odd_millimetre_beam(db, org, user):
    project = Project(
        id=uuid4(), organization_id=org.id,
        name="奇数mm形状精度テスト", created_by=user.id,
    )
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    # 10,525mmスパンの中心は5,262.5mm。中心を先に1mmへ丸めると
    # 端点がずれ、旧GENERATE_POLYGONSでは10,526mmへ膨らんでいた。
    member = Member(
        id=uuid4(), floor_id=floor.id, type="FGB", name="FG-ODD",
        width=1.060, depth=10.525, height=2.000,
        pos_x=0.0, pos_y=5.2625, pos_z=-1.0,
    )
    db.add_all([project, floor, member])
    await db.commit()
    return project, member


async def _geometry_metrics(db, member_id):
    return (await db.execute(text("""
        SELECT
            ST_XMax(geometry) - ST_XMin(geometry) AS width,
            ST_YMax(geometry) - ST_YMin(geometry) AS depth,
            ST_Volume(solid_geometry) AS volume
        FROM members
        WHERE id = CAST(:member_id AS uuid)
    """), {"member_id": str(member_id)})).one()


async def _store_legacy_generated_geometry_and_hash(db, member_id):
    """旧1mm generatorの2D形状とversion無しhashを既存案件として保存する。"""
    await db.execute(text(f"""
        UPDATE members m
        SET geometry = ST_SnapToGrid(ST_MakeEnvelope(
                ROUND(m.pos_x::numeric, 3)::float
                    - ROUND(m.width::numeric, 3)::float / 2,
                ROUND(m.pos_y::numeric, 3)::float
                    - ROUND(m.depth::numeric, 3)::float / 2,
                ROUND(m.pos_x::numeric, 3)::float
                    + ROUND(m.width::numeric, 3)::float / 2,
                ROUND(m.pos_y::numeric, 3)::float
                    + ROUND(m.depth::numeric, 3)::float / 2,
                0
            ), 0.001),
            geometry_hash = {_LEGACY_HASH_SQL}
        FROM floors f
        WHERE m.floor_id = f.id
          AND m.id = CAST(:member_id AS uuid)
    """), {"member_id": str(member_id)})
    await db.commit()


async def _sql_geometry_hash_for_type(
    db,
    member_type,
    *,
    height=2.000,
    pos_z=-1.000,
):
    expression = geometry_hash_sql_expression("m", "f")
    return (await db.execute(text(f"""
        WITH m AS (
            SELECT
                CAST(1.060 AS double precision) AS width,
                CAST(:height AS double precision) AS height,
                CAST(10.525 AS double precision) AS depth,
                CAST(0.0005 AS double precision) AS pos_x,
                CAST(5.2625 AS double precision) AS pos_y,
                CAST(:pos_z AS double precision) AS pos_z,
                CAST(:member_type AS text) AS type
        ),
        f AS (SELECT CAST(0.000 AS double precision) AS elevation)
        SELECT {expression} FROM m CROSS JOIN f
    """), {
        "member_type": member_type,
        "height": height,
        "pos_z": pos_z,
    })).scalar_one()


class TestGeometryGenerationPrecision:
    async def test_batch_generation_preserves_odd_millimetre_span(
        self, async_db_session, test_organization, test_user,
    ):
        project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )

        await async_db_session.execute(
            sq.GENERATE_POLYGONS, {"project_id": str(project.id)},
        )
        await async_db_session.execute(
            sq.GENERATE_SOLIDS, {"project_id": str(project.id)},
        )
        await async_db_session.commit()

        width, depth, volume = await _geometry_metrics(async_db_session, member.id)
        assert float(width) == pytest.approx(1.060, abs=1e-12)
        assert float(depth) == pytest.approx(10.525, abs=1e-12)
        assert float(volume) == pytest.approx(1.060 * 10.525 * 2.000, abs=1e-9)

    async def test_legacy_hash_triggers_normal_recalculation_and_geometry_migration(
        self, async_db_session, test_organization, test_user,
    ):
        """version無しhashの旧10.526m形状は通常再計算で直り、次回はhitする。"""
        project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        await _store_legacy_generated_geometry_and_hash(async_db_session, member.id)
        await SpatialCalculationServiceV2.generate_solids(
            async_db_session, project.id,
        )

        _width, old_depth, _volume = await _geometry_metrics(
            async_db_session, member.id,
        )
        assert float(old_depth) == pytest.approx(10.526, abs=1e-12)
        assert not (await SpatialCalculationServiceV2.check_cache_hit(
            async_db_session, project.id,
        ))["skip_calculation"], "旧versionのhashが新algorithmでもhitしている"
        assert member.id in await SpatialCalculationServiceV2.get_changed_members(
            async_db_session, project.id,
        )

        migrated = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        )
        assert migrated["mode"] != "skipped"
        width, depth, volume = await _geometry_metrics(async_db_session, member.id)
        assert float(width) == pytest.approx(1.060, abs=1e-12)
        assert float(depth) == pytest.approx(10.525, abs=1e-12)
        assert float(volume) == pytest.approx(1.060 * 10.525 * 2.000, abs=1e-9)

        cached = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        )
        assert cached["mode"] == "skipped"
        assert await SpatialCalculationServiceV2.get_changed_members(
            async_db_session, project.id,
        ) == []

    async def test_version_miss_preserves_explicit_non_rectangular_geometry(
        self, async_db_session, test_organization, test_user,
    ):
        """DXF等が持つ明示輪郭はhash移行の通常再計算でも矩形へ上書きしない。"""
        project = Project(
            id=uuid4(), organization_id=test_organization.id,
            name="非矩形DXF保護テスト", created_by=test_user.id,
        )
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        member = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name="DXF-TRAPEZOID",
            width=2.0, depth=1.0, height=1.0,
            # 明示WKTは絶対座標を正典とし、parameter中心とは意図的に一致させない。
            pos_x=0.0, pos_y=0.0, pos_z=0.5,
            geometry="POLYGON((9 0, 11 0, 10.75 1, 9.25 1, 9 0))",
        )
        async_db_session.add_all([project, floor, member])
        await async_db_session.commit()
        member_id = member.id

        # 形状はDXF輪郭のまま、hashだけversion導入前の正規値を持つ既存案件を作る。
        await async_db_session.execute(text(f"""
            UPDATE members m
            SET geometry_hash = {_LEGACY_HASH_SQL}
            FROM floors f
            WHERE m.floor_id = f.id AND m.id = CAST(:member_id AS uuid)
        """), {"member_id": str(member_id)})
        await async_db_session.commit()
        before = (await async_db_session.execute(text("""
            SELECT ST_AsEWKB(geometry) FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id)})).scalar_one()

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        )
        after, migrated_hash = (await async_db_session.execute(text("""
            SELECT ST_AsEWKB(geometry), geometry_hash
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id)})).one()

        assert result["mode"] != "skipped", "旧hashなのにalgorithm移行が走っていない"
        assert bytes(after) == bytes(before), "非矩形の明示geometryがgenerator矩形へ変わった"
        assert migrated_hash.startswith(EXPLICIT_GEOMETRY_HASH_PREFIX)
        assert (await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        ))["mode"] == "skipped", "非矩形の旧hashが新namespaceへ移行していない"

    async def test_non_rectangular_vertex_change_invalidates_explicit_hash(
        self, async_db_session, test_organization, test_user,
    ):
        """bbox・中心・paramsが同じでも非矩形の頂点変更はcache missになる。"""
        project = Project(
            id=uuid4(), organization_id=test_organization.id,
            name="非矩形EWKB hash", created_by=test_user.id,
        )
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        member = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name="DXF-VERTICES",
            width=2.0, depth=1.0, height=1.0,
            pos_x=0.0, pos_y=0.0, pos_z=0.5,
            geometry=(
                "POLYGON((-1 -0.5, 1 -0.5, 0.75 0.5, "
                "-0.75 0.5, -1 -0.5))"
            ),
        )
        async_db_session.add_all([project, floor, member])
        await async_db_session.commit()
        await async_db_session.execute(
            sq.UPDATE_GEOMETRY_HASHES, {"project_id": str(project.id)},
        )
        await async_db_session.commit()
        old_hash = (await async_db_session.execute(text("""
            SELECT geometry_hash FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).scalar_one()

        # bbox・中心・parameterは変えず、上辺の頂点だけを内側へ変更する。
        await async_db_session.execute(text("""
            UPDATE members
            SET geometry = ST_GeomFromText(
                'POLYGON((-1 -0.5, 1 -0.5, 0.5 0.5, -0.5 0.5, -1 -0.5))',
                0
            )
            WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})
        await async_db_session.commit()

        assert not (await SpatialCalculationServiceV2.check_cache_hit(
            async_db_session, project.id,
        ))["skip_calculation"]
        assert member.id in await SpatialCalculationServiceV2.get_changed_members(
            async_db_session, project.id,
        )

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        )
        new_hash = (await async_db_session.execute(text("""
            SELECT geometry_hash FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).scalar_one()
        assert result["mode"] != "skipped"
        assert new_hash.startswith(EXPLICIT_GEOMETRY_HASH_PREFIX)
        assert new_hash != old_hash
        assert (await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        ))["mode"] == "skipped"

    async def test_python_and_sql_geometry_hashes_are_identical(
        self, async_db_session, test_organization, test_user,
    ):
        """Python監査hashと実際のSQL cache hashは同じcanonical材料を使う。"""
        project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        await async_db_session.execute(
            sq.GENERATE_POLYGONS, {"project_id": str(project.id)},
        )
        await async_db_session.execute(
            sq.UPDATE_GEOMETRY_HASHES, {"project_id": str(project.id)},
        )
        await async_db_session.commit()
        sql_hash = (await async_db_session.execute(text("""
            SELECT geometry_hash FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).scalar_one()

        python_hash = SpatialCalculationServiceV2.compute_geometry_hash(
            width=member.width,
            height=member.height,
            depth=member.depth,
            pos_x=member.pos_x,
            pos_y=member.pos_y,
            pos_z=member.pos_z,
            member_type=member.type,
            floor_elevation=0.0,
        )
        assert python_hash == sql_hash

    async def test_half_millimetre_move_recalculates_geometry_then_hits_cache(
        self, async_db_session, test_organization, test_user,
    ):
        """0.5mm移動はhash missとなり、通常再計算で2D形状まで移動する。"""
        project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        member.pos_x = 0.0005

        other_project = Project(
            id=uuid4(), organization_id=test_organization.id,
            name="0.5mm移動_別案件", created_by=test_user.id,
        )
        other_floor = Floor(
            id=uuid4(), project_id=other_project.id, name="1F", elevation=0.0,
        )
        other_member = Member(
            id=uuid4(), floor_id=other_floor.id, type="FGB", name="OTHER-FG",
            width=1.060, depth=10.525, height=2.000,
            pos_x=0.0005, pos_y=5.2625, pos_z=-1.0,
        )
        async_db_session.add_all([other_project, other_floor, other_member])
        await async_db_session.commit()
        member_id = member.id
        other_member_id = other_member.id

        for project_id in (project.id, other_project.id):
            await async_db_session.execute(
                sq.GENERATE_POLYGONS, {"project_id": str(project_id)},
            )
            await async_db_session.execute(
                sq.UPDATE_GEOMETRY_HASHES, {"project_id": str(project_id)},
            )
        await async_db_session.commit()

        before = (await async_db_session.execute(text("""
            SELECT ST_AsEWKB(geometry) FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id)})).scalar_one()

        # 両案件とも0.5mm動かして2Dだけを古い位置に残す。対象案件だけ再計算する。
        await async_db_session.execute(text("""
            UPDATE members SET pos_x = 0.001
            WHERE id IN (CAST(:target AS uuid), CAST(:other AS uuid))
        """), {"target": str(member_id), "other": str(other_member_id)})
        await async_db_session.commit()
        other_before = (await async_db_session.execute(text("""
            SELECT ST_AsEWKB(geometry), geometry_hash
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(other_member_id)})).one()
        matches_before = (await async_db_session.execute(text("""
            SELECT ST_Equals(
                geometry,
                ST_SnapToGrid(ST_MakeEnvelope(
                    pos_x - ROUND(width::numeric, 3)::float / 2,
                    pos_y - ROUND(depth::numeric, 3)::float / 2,
                    pos_x + ROUND(width::numeric, 3)::float / 2,
                    pos_y + ROUND(depth::numeric, 3)::float / 2,
                    0
                ), 0.0005)
            )
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id)})).scalar_one()
        assert matches_before is False, "0.5mm移動でgeometryが変わるfixtureになっていない"

        assert not (await SpatialCalculationServiceV2.check_cache_hit(
            async_db_session, project.id,
        ))["skip_calculation"], "0.5mm移動を旧hashが見逃している"
        hash_at_half_mm = SpatialCalculationServiceV2.compute_geometry_hash(
            width=1.060,
            height=2.000,
            depth=10.525,
            pos_x=0.0005,
            pos_y=5.2625,
            pos_z=-1.000,
            floor_elevation=0.000,
            member_type="FGB",
        )
        hash_at_one_mm = SpatialCalculationServiceV2.compute_geometry_hash(
            width=1.060,
            height=2.000,
            depth=10.525,
            pos_x=0.001,
            pos_y=5.2625,
            pos_z=-1.000,
            floor_elevation=0.000,
            member_type="FGB",
        )
        assert hash_at_half_mm != hash_at_one_mm

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        )
        after = (await async_db_session.execute(text("""
            SELECT
                ST_AsEWKB(geometry),
                ST_Equals(
                    geometry,
                    ST_SnapToGrid(ST_MakeEnvelope(
                        pos_x - ROUND(width::numeric, 3)::float / 2,
                        pos_y - ROUND(depth::numeric, 3)::float / 2,
                        pos_x + ROUND(width::numeric, 3)::float / 2,
                        pos_y + ROUND(depth::numeric, 3)::float / 2,
                        0
                    ), 0.0005)
                ) AS matches_current_params
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id)})).one()

        assert result["mode"] != "skipped"
        assert bytes(after[0]) != bytes(before), "hash miss後も2D geometryが古い位置に残っている"
        assert after[1] is True
        assert (await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        ))["mode"] == "skipped"

        other_after = (await async_db_session.execute(text("""
            SELECT ST_AsEWKB(geometry), geometry_hash
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(other_member_id)})).one()
        assert bytes(other_after[0]) == bytes(other_before[0])
        assert other_after[1] == other_before[1]

    async def test_refresh_rolls_back_when_solid_generation_fails(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """2D移行と3D生成は同一transactionで、3D失敗時は双方未確定に戻る。"""
        project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        member_id = member.id
        await _store_legacy_generated_geometry_and_hash(async_db_session, member.id)
        before = (await async_db_session.execute(text("""
            SELECT ST_AsEWKB(geometry) FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id)})).scalar_one()

        await SpatialCalculationServiceV2.refresh_derived_polygons_for_algorithm(
            async_db_session, project.id,
        )
        migrated_inside_transaction = (await async_db_session.execute(text("""
            SELECT ST_AsEWKB(geometry) FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id)})).scalar_one()
        assert bytes(migrated_inside_transaction) != bytes(before)

        monkeypatch.setattr(sq, "GENERATE_SOLIDS", text("SELECT 1 / 0"))
        with pytest.raises(DBAPIError):
            await SpatialCalculationServiceV2.generate_solids(
                async_db_session, project.id,
            )
        await async_db_session.rollback()

        after_rollback = (await async_db_session.execute(text("""
            SELECT ST_AsEWKB(geometry) FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id)})).scalar_one()
        assert bytes(after_rollback) == bytes(before)

    async def test_downstream_failure_leaves_cache_miss_project_stale(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """最初の中間commit後に失敗しても、direct callerからstaleが見える。"""
        project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        await _store_legacy_generated_geometry_and_hash(async_db_session, member.id)

        async def fail_after_solid(*_args, **_kwargs):
            raise RuntimeError("injected downstream failure")

        monkeypatch.setattr(
            SpatialCalculationServiceV2,
            "calculate_net_geometries_batch",
            fail_after_solid,
        )
        with pytest.raises(RuntimeError, match="injected downstream failure"):
            await SpatialCalculationServiceV2.run_optimized_pipeline(
                async_db_session, project.id, force_recalc=False,
            )
        await async_db_session.rollback()

        stale_at, stale_reason = (await async_db_session.execute(text("""
            SELECT calculation_stale_at, calculation_stale_reason
            FROM projects WHERE id = CAST(:pid AS uuid)
        """), {"pid": str(project.id)})).one()
        assert stale_at is not None
        assert "形状" in stale_reason

    async def test_pipeline_failure_does_not_overwrite_existing_stale_marker(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """既存の入力変更理由・時刻は、再計算開始markerで上書きしない。"""
        project, _member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        await mark_stale(async_db_session, project.id, "通り芯の変更")
        await async_db_session.commit()
        before = (await async_db_session.execute(text("""
            SELECT calculation_stale_at, calculation_stale_reason
            FROM projects WHERE id = CAST(:pid AS uuid)
        """), {"pid": str(project.id)})).one()

        async def fail_after_solid(*_args, **_kwargs):
            raise RuntimeError("injected downstream failure")

        monkeypatch.setattr(
            SpatialCalculationServiceV2,
            "calculate_net_geometries_batch",
            fail_after_solid,
        )
        with pytest.raises(RuntimeError, match="injected downstream failure"):
            await SpatialCalculationServiceV2.run_optimized_pipeline(
                async_db_session, project.id, force_recalc=True,
            )
        await async_db_session.rollback()
        after = (await async_db_session.execute(text("""
            SELECT calculation_stale_at, calculation_stale_reason
            FROM projects WHERE id = CAST(:pid AS uuid)
        """), {"pid": str(project.id)})).one()
        assert after == before

    async def test_ten_millimetre_grid_move_updates_geometry_then_hits_cache(
        self, async_db_session, test_organization, test_user,
    ):
        """cascade_grid_move相当の10mm移動でも旧位置geometryを恒久化しない。"""
        project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        grid = Grid(
            id=uuid4(), floor_id=member.floor_id, axis_type="X", label="X1",
            coordinate=0.0,
        )
        async_db_session.add(grid)
        await async_db_session.commit()
        await async_db_session.execute(text("""
            UPDATE members SET grid_id_x = CAST(:grid_id AS uuid), offset_x = 0
            WHERE id = CAST(:member_id AS uuid)
        """), {"grid_id": str(grid.id), "member_id": str(member.id)})
        await async_db_session.execute(
            sq.GENERATE_POLYGONS, {"project_id": str(project.id)},
        )
        await async_db_session.execute(
            sq.UPDATE_GEOMETRY_HASHES, {"project_id": str(project.id)},
        )
        await async_db_session.commit()
        old_center = (await async_db_session.execute(text("""
            SELECT (ST_XMin(geometry) + ST_XMax(geometry)) / 2
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).scalar_one()

        # test schemaはtriggers.sqlのDDLを含まないため、cascade_grid_moveが実際に行う
        # members.pos_x UPDATEをそのまま再現する。2Dは旧位置に残る。
        await async_db_session.execute(text("""
            UPDATE members SET pos_x = pos_x + 0.010
            WHERE id = CAST(:member_id AS uuid)
        """), {"member_id": str(member.id)})
        await async_db_session.commit()
        moved_pos = (await async_db_session.execute(text("""
            SELECT pos_x FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).scalar_one()
        assert float(moved_pos) == pytest.approx(float(old_center) + 0.010, abs=1e-12)

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        )
        new_center, stale_at = (await async_db_session.execute(text("""
            SELECT
                (ST_XMin(m.geometry) + ST_XMax(m.geometry)) / 2,
                p.calculation_stale_at
            FROM members m
            JOIN floors f ON f.id = m.floor_id
            JOIN projects p ON p.id = f.project_id
            WHERE m.id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).one()
        assert result["mode"] != "skipped"
        assert float(new_center) == pytest.approx(float(moved_pos), abs=1e-12)
        assert stale_at is None, "direct pipeline成功時は自身の一時stale markerを下ろす"
        assert (await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        ))["mode"] == "skipped"

    async def test_inconsistent_rectangle_never_receives_current_hash(
        self, async_db_session, test_organization, test_user,
    ):
        """安全に移行できない矩形は旧hashを保持し、次回cache missを維持する。"""
        project = Project(
            id=uuid4(), organization_id=test_organization.id,
            name="不整合矩形hash保護", created_by=test_user.id,
        )
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        member = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name="RECT-MISMATCH",
            width=2.0, depth=1.0, height=1.0,
            pos_x=0.0, pos_y=0.0, pos_z=0.5,
            geometry="POLYGON((-1 -0.5, 1 -0.5, 1 0.5, -1 0.5, -1 -0.5))",
        )
        async_db_session.add_all([project, floor, member])
        await async_db_session.commit()
        await async_db_session.execute(
            sq.UPDATE_GEOMETRY_HASHES, {"project_id": str(project.id)},
        )
        await async_db_session.commit()
        old_hash = (await async_db_session.execute(text("""
            SELECT geometry_hash FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).scalar_one()

        # hash保存後に非grid経路でposだけ10mm動いた不整合を再現する。
        await async_db_session.execute(text("""
            UPDATE members SET pos_x = pos_x + 0.010
            WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})
        await async_db_session.commit()

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=True,
        )
        stored_hash = (await async_db_session.execute(text("""
            SELECT geometry_hash FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).scalar_one_or_none()
        assert result["mode"] != "skipped"
        assert stored_hash == old_hash
        assert not (await SpatialCalculationServiceV2.check_cache_hit(
            async_db_session, project.id,
        ))["skip_calculation"]

    @pytest.mark.parametrize("force_recalc", [False, True])
    async def test_current_hash_cannot_hide_inconsistent_rectangle(
        self, async_db_session, test_organization, test_user, force_recalc,
    ):
        """標準current hashが誤付与済みでも、実形状不整合をhit/stale解除しない。"""
        project = Project(
            id=uuid4(), organization_id=test_organization.id,
            name=f"current hash不整合保護 force={force_recalc}",
            created_by=test_user.id,
        )
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        member = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name="CURRENT-HASH-MISMATCH",
            width=2.0, depth=1.0, height=1.0,
            pos_x=0.0, pos_y=0.0, pos_z=0.5,
            geometry="POLYGON((9 -0.5, 11 -0.5, 11 0.5, 9 0.5, 9 -0.5))",
        )
        async_db_session.add_all([project, floor, member])
        await async_db_session.commit()

        # 旧実装・障害復旧SQL等が、形状を検査せず標準current v3 hashを付けた状態を再現。
        current_hash_sql = geometry_hash_sql_expression("m", "f")
        await async_db_session.execute(text(f"""
            UPDATE members m
            SET geometry_hash = {current_hash_sql}
            FROM floors f
            WHERE m.floor_id = f.id
              AND m.id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})
        await async_db_session.commit()
        before_geometry, before_hash = (await async_db_session.execute(text("""
            SELECT ST_AsEWKB(geometry), geometry_hash
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).one()

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=force_recalc,
        )
        after_geometry, after_hash, stale_at = (await async_db_session.execute(text("""
            SELECT ST_AsEWKB(m.geometry), m.geometry_hash, p.calculation_stale_at
            FROM members m
            JOIN floors f ON f.id = m.floor_id
            JOIN projects p ON p.id = f.project_id
            WHERE m.id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).one()

        assert result["mode"] != "skipped"
        assert result["cache_ineligible_count"] == 1
        assert bytes(after_geometry) == bytes(before_geometry)
        assert after_hash == before_hash, "不整合形状へhashを進めてはならない"
        assert stale_at is not None, "不整合を残したforceでもstaleを解除してはならない"
        assert member.id in await SpatialCalculationServiceV2.get_changed_members(
            async_db_session, project.id,
        )
        assert not (await SpatialCalculationServiceV2.check_cache_hit(
            async_db_session, project.id,
        ))["skip_calculation"]

    @pytest.mark.parametrize(
        ("case", "width", "depth", "empty_geometry", "repairable"),
        [
            ("null_with_dimensions", 2.0, 1.0, False, True),
            ("empty_with_dimensions", 2.0, 1.0, True, False),
            ("null_without_dimensions", None, None, False, False),
        ],
    )
    async def test_current_hash_requires_materialized_eligible_geometry(
        self,
        async_db_session,
        test_organization,
        test_user,
        case,
        width,
        depth,
        empty_geometry,
        repairable,
    ):
        """current hashだけではNULL/EMPTY/寸法欠損形状をcache hitにしない。"""
        project = Project(
            id=uuid4(), organization_id=test_organization.id,
            name=f"current hash実形状必須 {case}", created_by=test_user.id,
        )
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        member = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name=f"MISSING-{case}",
            width=width, depth=depth, height=1.0,
            pos_x=0.0, pos_y=0.0, pos_z=0.5,
            geometry=None,
        )
        async_db_session.add_all([project, floor, member])
        await async_db_session.commit()
        if empty_geometry:
            await async_db_session.execute(text("""
                UPDATE members
                SET geometry = ST_GeomFromText('POLYGON EMPTY', 0)
                WHERE id = CAST(:mid AS uuid)
            """), {"mid": str(member.id)})

        current_hash_sql = geometry_hash_sql_expression("m", "f")
        await async_db_session.execute(text(f"""
            UPDATE members m
            SET geometry_hash = {current_hash_sql}
            FROM floors f
            WHERE m.floor_id = f.id
              AND m.id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})
        await async_db_session.commit()

        assert member.id in await SpatialCalculationServiceV2.get_changed_members(
            async_db_session, project.id,
        )
        assert not (await SpatialCalculationServiceV2.check_cache_hit(
            async_db_session, project.id,
        ))["skip_calculation"]

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        )
        is_materialized, stale_at = (await async_db_session.execute(text("""
            SELECT
                m.geometry IS NOT NULL AND NOT ST_IsEmpty(m.geometry),
                p.calculation_stale_at
            FROM members m
            JOIN floors f ON f.id = m.floor_id
            JOIN projects p ON p.id = f.project_id
            WHERE m.id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).one()
        assert result["mode"] != "skipped"

        if repairable:
            assert is_materialized is True
            assert result["cache_ineligible_count"] == 0
            assert stale_at is None
            assert (await SpatialCalculationServiceV2.run_optimized_pipeline(
                async_db_session, project.id, force_recalc=False,
            ))["mode"] == "skipped"
        else:
            assert is_materialized is False
            assert result["cache_ineligible_count"] == 1
            assert stale_at is not None
            assert not (await SpatialCalculationServiceV2.check_cache_hit(
                async_db_session, project.id,
            ))["skip_calculation"]

    async def test_current_hash_requires_materialized_solid_geometry(
        self, async_db_session, test_organization, test_user,
    ):
        """valid 2Dとcurrent hashがあってもsolid欠損なら再生成してからhitする。"""
        project = Project(
            id=uuid4(), organization_id=test_organization.id,
            name="current hash solid必須", created_by=test_user.id,
        )
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        member = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name="MISSING-SOLID",
            width=2.0, depth=1.0, height=1.0,
            pos_x=0.0, pos_y=0.0, pos_z=0.5,
            geometry="POLYGON((-1 -0.5, 1 -0.5, 1 0.5, -1 0.5, -1 -0.5))",
            solid_geometry=None,
        )
        async_db_session.add_all([project, floor, member])
        await async_db_session.commit()
        current_hash_sql = geometry_hash_sql_expression("m", "f")
        await async_db_session.execute(text(f"""
            UPDATE members m
            SET geometry_hash = {current_hash_sql}
            FROM floors f
            WHERE m.floor_id = f.id
              AND m.id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})
        await async_db_session.commit()

        assert member.id in await SpatialCalculationServiceV2.get_changed_members(
            async_db_session, project.id,
        )
        assert not (await SpatialCalculationServiceV2.check_cache_hit(
            async_db_session, project.id,
        ))["skip_calculation"]

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        )
        solid_exists = (await async_db_session.execute(text("""
            SELECT solid_geometry IS NOT NULL
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).scalar_one()
        assert result["mode"] != "skipped"
        assert solid_exists is True
        assert result["cache_ineligible_count"] == 0
        assert (await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        ))["mode"] == "skipped"

    async def test_dimensionless_axis_rectangle_never_enters_explicit_cache(
        self, async_db_session, test_organization, test_user,
    ):
        """寸法欠損の軸平行矩形は由来を判別できず、explicit hashへ昇格しない。"""
        project = Project(
            id=uuid4(), organization_id=test_organization.id,
            name="寸法欠損矩形hash保護", created_by=test_user.id,
        )
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        member = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name="NO-DIM-RECT",
            width=None, depth=None, height=1.0,
            pos_x=0.0, pos_y=0.0, pos_z=0.5,
            geometry="POLYGON((-1 -0.5, 1 -0.5, 1 0.5, -1 0.5, -1 -0.5))",
            geometry_hash=None,
        )
        async_db_session.add_all([project, floor, member])
        await async_db_session.commit()

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, force_recalc=False,
        )
        stored_hash, stale_at = (await async_db_session.execute(text("""
            SELECT m.geometry_hash, p.calculation_stale_at
            FROM members m
            JOIN floors f ON f.id = m.floor_id
            JOIN projects p ON p.id = f.project_id
            WHERE m.id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})).one()

        assert result["mode"] != "skipped"
        assert result["cache_ineligible_count"] == 1
        assert stored_hash is None
        assert stale_at is not None
        assert not (await SpatialCalculationServiceV2.check_cache_hit(
            async_db_session, project.id,
        ))["skip_calculation"]

    async def test_degenerate_special_formwork_does_not_block_task_stale_clear(
        self, async_db_session, test_organization, test_user,
    ):
        """A専用特殊型枠のEMPTY/solid NULLはB cache完了条件から除外する。"""
        project = Project(
            id=uuid4(), organization_id=test_organization.id,
            name="特殊型枠cache scope", created_by=test_user.id,
        )
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        regular = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name="B-TARGET",
            width=1.0, depth=1.0, height=1.0,
            pos_x=0.0, pos_y=0.0, pos_z=0.5,
        )
        special = Member(
            id=uuid4(), floor_id=floor.id, type="LAS", name="A-ONLY-EMPTY",
            width=2.0, depth=0.0, height=1.0,
            pos_x=5.0, pos_y=5.0, pos_z=0.5,
        )
        async_db_session.add_all([project, floor, regular, special])
        await async_db_session.commit()
        await mark_stale(async_db_session, project.id, "特殊型枠入力の変更")
        await async_db_session.commit()
        calculation_started_at = datetime.utcnow()

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session,
            project.id,
            force_recalc=False,
            calculation_started_at=calculation_started_at,
            defer_stale_clear=True,
        )
        special_shape = (await async_db_session.execute(text("""
            SELECT ST_IsEmpty(geometry), solid_geometry IS NULL
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(special.id)})).one()

        assert result["mode"] != "skipped", "stale案件の初回計算は実行する"
        assert result["cache_ineligible_count"] == 0
        assert tuple(special_shape) == (True, True)
        assert await clear_stale(
            async_db_session, project.id, calculation_started_at,
        ), "A成功後のtask clearを特殊型枠が妨げてはならない"
        await async_db_session.commit()
        cache = await SpatialCalculationServiceV2.check_cache_hit(
            async_db_session, project.id,
        )
        assert cache == {"total": 1, "cache_hit": 1, "skip_calculation": True}

    async def test_soft_deleted_missing_geometry_is_outside_cache_scope(
        self, async_db_session, test_organization, test_user,
    ):
        """削除行はchanged/total/ineligibleから外し、active完了後にstaleを下ろせる。"""
        project = Project(
            id=uuid4(), organization_id=test_organization.id,
            name="soft delete cache scope", created_by=test_user.id,
        )
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        active = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name="ACTIVE",
            width=1.0, depth=1.0, height=1.0,
            pos_x=0.0, pos_y=0.0, pos_z=0.5,
        )
        deleted = Member(
            id=uuid4(), floor_id=floor.id, type="FND", name="DELETED-MISSING",
            width=None, depth=None, height=1.0,
            pos_x=2.0, pos_y=0.0, pos_z=0.5,
            is_deleted=True,
        )
        async_db_session.add_all([project, floor, active, deleted])
        await async_db_session.commit()
        await async_db_session.execute(
            sq.GENERATE_POLYGONS, {"project_id": str(project.id)},
        )
        await async_db_session.execute(
            sq.GENERATE_SOLIDS, {"project_id": str(project.id)},
        )
        await async_db_session.execute(
            sq.UPDATE_GEOMETRY_HASHES, {"project_id": str(project.id)},
        )
        await async_db_session.commit()
        await mark_stale(async_db_session, project.id, "部材の削除")
        await async_db_session.commit()
        calculation_started_at = datetime.utcnow()

        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session,
            project.id,
            force_recalc=False,
            calculation_started_at=calculation_started_at,
            defer_stale_clear=True,
        )
        deleted_state = (await async_db_session.execute(text("""
            SELECT geometry, solid_geometry, geometry_hash
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(deleted.id)})).one()

        assert result["mode"] != "skipped", "削除でstaleなら初回は強制再計算する"
        assert result["cache_ineligible_count"] == 0
        assert tuple(deleted_state) == (None, None, None)
        assert await SpatialCalculationServiceV2.get_changed_members(
            async_db_session, project.id,
        ) == []
        assert await clear_stale(
            async_db_session, project.id, calculation_started_at,
        )
        await async_db_session.commit()
        cache = await SpatialCalculationServiceV2.check_cache_hit(
            async_db_session, project.id,
        )
        assert cache == {"total": 1, "cache_hit": 1, "skip_calculation": True}

    async def test_task_owned_stale_marker_can_be_cleared_after_full_success(
        self, async_db_session, test_organization, test_user,
    ):
        """統合taskはB成功後もmarkerを保持し、A成功後の既存clear契約で下ろせる。"""
        project, _member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        calculation_started_at = datetime.utcnow()
        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session,
            project.id,
            force_recalc=True,
            calculation_started_at=calculation_started_at,
            defer_stale_clear=True,
        )
        assert result["mode"] != "skipped"
        stale_before_clear = (await async_db_session.execute(text("""
            SELECT calculation_stale_at FROM projects WHERE id = CAST(:pid AS uuid)
        """), {"pid": str(project.id)})).scalar_one()
        assert stale_before_clear == calculation_started_at

        assert await clear_stale(
            async_db_session, project.id, calculation_started_at,
        )
        await async_db_session.commit()
        stale_after_clear = (await async_db_session.execute(text("""
            SELECT calculation_stale_at FROM projects WHERE id = CAST(:pid AS uuid)
        """), {"pid": str(project.id)})).scalar_one_or_none()
        assert stale_after_clear is None

    async def test_fallback_regenerates_old_solid_and_is_idempotent_after_failure(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """fallback下流失敗後もcurrent solid+staleを残し、再実行で安全に完了する。"""
        project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        project_id = project.id
        member_id = member.id
        await async_db_session.execute(
            sq.GENERATE_POLYGONS, {"project_id": str(project_id)},
        )
        await async_db_session.execute(
            sq.GENERATE_SOLIDS, {"project_id": str(project_id)},
        )
        await async_db_session.execute(text("""
            UPDATE members
            SET solid_geometry = ST_Translate(solid_geometry, 0, 0, 10),
                geometry_hash = NULL
            WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id)})
        await async_db_session.commit()

        original_net = SpatialCalculationServiceV2.calculate_net_geometries_optimized

        async def fail_after_geometry(_db, _project_id):
            raise RuntimeError("fallback downstream failure")

        monkeypatch.setattr(
            SpatialCalculationServiceV2,
            "calculate_net_geometries_optimized",
            staticmethod(fail_after_geometry),
        )
        calculation_started_at = datetime.utcnow()
        with pytest.raises(RuntimeError, match="downstream failure"):
            await run_legacy_geometry_fallback(
                async_db_session, project_id, calculation_started_at,
            )

        first_solid, first_hash, first_stale = (await async_db_session.execute(
            text("""
                SELECT ST_AsEWKB(m.solid_geometry), m.geometry_hash,
                       p.calculation_stale_at
                FROM members m
                JOIN floors f ON f.id = m.floor_id
                JOIN projects p ON p.id = f.project_id
                WHERE m.id = CAST(:mid AS uuid)
            """),
            {"mid": str(member_id)},
        )).one()
        z_bounds = (await async_db_session.execute(text("""
            SELECT ST_ZMin(solid_geometry), ST_ZMax(solid_geometry)
            FROM members WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id)})).one()
        assert tuple(float(value) for value in z_bounds) == pytest.approx(
            (-2.0, 0.0), abs=1e-12,
        )
        assert first_hash is None, "下流失敗後にcurrent hashを保存してはならない"
        assert first_stale == calculation_started_at

        monkeypatch.setattr(
            SpatialCalculationServiceV2,
            "calculate_net_geometries_optimized",
            staticmethod(original_net),
        )
        result = await run_legacy_geometry_fallback(
            async_db_session, project_id, calculation_started_at,
        )
        second_solid, second_hash, second_stale = (await async_db_session.execute(
            text("""
                SELECT ST_AsEWKB(m.solid_geometry), m.geometry_hash,
                       p.calculation_stale_at
                FROM members m
                JOIN floors f ON f.id = m.floor_id
                JOIN projects p ON p.id = f.project_id
                WHERE m.id = CAST(:mid AS uuid)
            """),
            {"mid": str(member_id)},
        )).one()

        assert bytes(second_solid) == bytes(first_solid)
        assert second_hash is not None
        assert second_stale is None
        assert result["cache_ineligible_count"] == 0
        assert result["stale_cleared"] is True

    async def test_fallback_a_failure_returns_warning_evidence_and_keeps_stale(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """B完了後のA式失敗をsuccessへ丸めず、再計算markerと詳細を返す。"""
        project, _member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        project_id = project.id

        async def fail_estimation(_db, _project_id):
            raise RuntimeError("fallback A formula failed")

        monkeypatch.setattr(
            "src.services.estimation_service.EstimationService.calculate_project",
            fail_estimation,
        )
        calculation_started_at = datetime.utcnow()
        result = await run_legacy_geometry_fallback(
            async_db_session, project_id, calculation_started_at,
        )

        stale_at = (await async_db_session.execute(text("""
            SELECT calculation_stale_at
            FROM projects WHERE id = CAST(:pid AS uuid)
        """), {"pid": str(project_id)})).scalar_one()
        assert result["estimation_ok"] is False
        assert result["estimation_error"] == "fallback A formula failed"
        assert result["stale_cleared"] is False
        assert stale_at == calculation_started_at

    async def test_fallback_solid_failure_never_updates_hash_or_clears_stale(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        """fallbackのsolid再生成失敗はatomic rollbackし、後段へ進まない。"""
        project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        project_id = project.id
        member_id = member.id
        await async_db_session.execute(
            sq.GENERATE_POLYGONS, {"project_id": str(project_id)},
        )
        await async_db_session.execute(
            sq.GENERATE_SOLIDS, {"project_id": str(project_id)},
        )
        sentinel_hash = "fallback-old-hash"
        await async_db_session.execute(text("""
            UPDATE members
            SET solid_geometry = ST_Translate(solid_geometry, 0, 0, 10),
                geometry_hash = :sentinel
            WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member_id), "sentinel": sentinel_hash})
        await async_db_session.commit()

        async def fail_solid_generation(_db, _project_id):
            raise RuntimeError("fallback solid failure")

        monkeypatch.setattr(
            SpatialCalculationServiceV2,
            "generate_solids",
            staticmethod(fail_solid_generation),
        )
        clear_stale_mock = AsyncMock()
        monkeypatch.setattr(
            "src.services.calculation_staleness.clear_stale",
            clear_stale_mock,
        )
        with pytest.raises(RuntimeError, match="solid failure"):
            await run_legacy_geometry_fallback(
                async_db_session, project_id, datetime.utcnow(),
            )

        z_min, stored_hash, stale_at = (await async_db_session.execute(
            text("""
                SELECT ST_ZMin(m.solid_geometry), m.geometry_hash,
                       p.calculation_stale_at
                FROM members m
                JOIN floors f ON f.id = m.floor_id
                JOIN projects p ON p.id = f.project_id
                WHERE m.id = CAST(:mid AS uuid)
            """),
            {"mid": str(member_id)},
        )).one()
        assert float(z_min) == pytest.approx(8.0, abs=1e-12)
        assert stored_hash == sentinel_hash
        assert stale_at is None
        clear_stale_mock.assert_not_awaited()

    @pytest.mark.parametrize("member_type", [None, ""])
    async def test_none_and_empty_type_hash_match_between_python_and_sql(
        self, async_db_session, member_type,
    ):
        """型なしはNULL/空文字ともOTHへ正規化し、Python/SQLで同じhashにする。"""
        sql_hash = await _sql_geometry_hash_for_type(async_db_session, member_type)
        python_hash = SpatialCalculationServiceV2.compute_geometry_hash(
            width=1.060,
            height=2.000,
            depth=10.525,
            pos_x=0.0005,
            pos_y=5.2625,
            pos_z=-1.000,
            floor_elevation=0.000,
            member_type=member_type,
        )
        assert python_hash == sql_hash

    async def test_null_height_uses_solid_default_without_colliding_with_zero(
        self, async_db_session,
    ):
        """height NULLは実生成と同じ3mでhashし、0m入力と衝突しない。"""
        sql_null = await _sql_geometry_hash_for_type(
            async_db_session, "FND", height=None,
        )
        sql_zero = await _sql_geometry_hash_for_type(
            async_db_session, "FND", height=0.0,
        )
        python_null = SpatialCalculationServiceV2.compute_geometry_hash(
            width=1.060,
            height=None,
            depth=10.525,
            pos_x=0.0005,
            pos_y=5.2625,
            pos_z=-1.000,
            floor_elevation=0.000,
            member_type="FND",
        )
        python_zero = SpatialCalculationServiceV2.compute_geometry_hash(
            width=1.060,
            height=0.0,
            depth=10.525,
            pos_x=0.0005,
            pos_y=5.2625,
            pos_z=-1.000,
            floor_elevation=0.000,
            member_type="FND",
        )
        assert python_null == sql_null
        assert python_zero == sql_zero
        assert python_null != python_zero

    async def test_half_millimetre_pos_z_has_distinct_python_and_sql_hash(
        self, async_db_session,
    ):
        """中心Zの0.5mm差はsolid境界も0.5mm動かすためhashでも区別する。"""
        sql_zero = await _sql_geometry_hash_for_type(
            async_db_session, "FND", pos_z=0.0,
        )
        sql_half = await _sql_geometry_hash_for_type(
            async_db_session, "FND", pos_z=0.0005,
        )
        hash_args = {
            "width": 1.060,
            "height": 2.000,
            "depth": 10.525,
            "pos_x": 0.0005,
            "pos_y": 5.2625,
            "floor_elevation": 0.000,
            "member_type": "FND",
        }
        python_zero = SpatialCalculationServiceV2.compute_geometry_hash(
            **hash_args, pos_z=0.0,
        )
        python_half = SpatialCalculationServiceV2.compute_geometry_hash(
            **hash_args, pos_z=0.0005,
        )
        assert python_zero == sql_zero
        assert python_half == sql_half
        assert python_zero != python_half

    async def test_odd_millimetre_height_preserves_center_in_batch_and_single(
        self, async_db_session, test_organization, test_user,
    ):
        """奇数mm高さの±0.5mm境界を失わず、batch/singleの3Dを一致させる。"""
        project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )
        member.width = 1.0
        member.depth = 1.0
        member.height = 1.001
        member.pos_x = 0.0
        member.pos_y = 0.0
        member.pos_z = 0.0
        await async_db_session.commit()
        await async_db_session.execute(
            sq.GENERATE_POLYGONS, {"project_id": str(project.id)},
        )
        await async_db_session.execute(
            sq.GENERATE_SOLIDS, {"project_id": str(project.id)},
        )
        await async_db_session.commit()

        async def solid_metrics():
            return (await async_db_session.execute(text("""
                SELECT
                    ST_ZMin(solid_geometry),
                    ST_ZMax(solid_geometry),
                    ST_Volume(solid_geometry)
                FROM members WHERE id = CAST(:mid AS uuid)
            """), {"mid": str(member.id)})).one()

        batch = await solid_metrics()
        await async_db_session.execute(text("""
            UPDATE members SET solid_geometry = NULL
            WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(member.id)})
        await async_db_session.execute(
            sq.UPDATE_MEMBER_GEOMETRY_FROM_PARAMS, {"mid": str(member.id)},
        )
        await async_db_session.commit()
        single = await solid_metrics()

        expected = (-0.5005, 0.5005, 1.001)
        assert tuple(float(value) for value in batch) == pytest.approx(
            expected, abs=1e-12,
        )
        assert tuple(float(value) for value in single) == pytest.approx(
            expected, abs=1e-12,
        )

    async def test_single_member_regeneration_uses_same_precision(
        self, async_db_session, test_organization, test_user,
    ):
        _project, member = await _seed_odd_millimetre_beam(
            async_db_session, test_organization, test_user,
        )

        await async_db_session.execute(
            sq.UPDATE_MEMBER_GEOMETRY_FROM_PARAMS, {"mid": str(member.id)},
        )
        await async_db_session.commit()

        width, depth, volume = await _geometry_metrics(async_db_session, member.id)
        assert float(width) == pytest.approx(1.060, abs=1e-12)
        assert float(depth) == pytest.approx(10.525, abs=1e-12)
        assert float(volume) == pytest.approx(1.060 * 10.525 * 2.000, abs=1e-9)
