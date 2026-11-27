"""座標補正ボタン（/api/spatial-calc/nudge）が、意図して置いた部材を動かさない（2026-11-28・決定 15 の ①）

補正は「通り芯から 10mm 以内の部材を通り芯へ寄せる」（画面の確認の文と API の説明）。次の部材は寄せない:
  - 読めた偏心（offset_x / offset_y が 0 でない）。図面に寄りの寸法がある部材を通り芯へ戻すと数量の位置が狂う
  - 人の固定（is_locked）・承認の固定（is_locked_by_approval）・確定済み（is_confirmed）・削除済み
  - 別の通り芯に結び付いた部材（grid_id が違う）・10mm 以内に通り芯が 2 本ある部材（どちらへ寄せるか決まらない）
寄せた後に作り直す 2D の形は、通常の再計算と同じ同期（REFRESH_DERIVED_POLYGONS_FOR_ALGORITHM）を使う。
旧版は案件の全部材の形をパラメータの矩形に置き換え（GENERATE_POLYGONS）、固定した部材の L 形の床も四角になった。
"""
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Grid, Member, Organization, Project, User
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

GRID_X = 5.0   # X 方向の通り芯の座標（m）


async def _scene(db: AsyncSession, org: Organization, user: User, name: str):
    project = Project(id=uuid4(), name=name, description=name, organization_id=org.id, created_by=user.id)
    db.add(project)
    await db.flush()
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(floor)
    await db.flush()
    grid = Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="X2", coordinate=GRID_X)
    db.add(grid)
    await db.flush()
    return project, floor, grid


def _column(floor_id, name, x, **kwargs):
    half = 0.3
    return Member(
        id=uuid4(), floor_id=floor_id, name=name, type="COL",
        width=0.6, depth=0.6, height=3.0, pos_x=x, pos_y=0.0, pos_z=1.5,
        geometry=f"POLYGON(({x - half} {-half}, {x + half} {-half}, {x + half} {half}, "
                 f"{x - half} {half}, {x - half} {-half}))",
        **kwargs,
    )


async def _pos_x(db: AsyncSession, member_id) -> float:
    return float((await db.execute(text("SELECT pos_x FROM members WHERE id = :m"),
                                   {"m": str(member_id)})).scalar_one())


@pytest.mark.asyncio
class TestNudgeKeepsIntentionalPositions:

    async def test_plain_member_within_10mm_is_snapped_and_counted(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        db = async_db_session
        project, floor, grid = await _scene(db, test_organization, test_user, "補正_寄せる")
        plain = _column(floor.id, "C1", GRID_X + 0.005)
        db.add(plain)
        await db.commit()

        count = await SpatialCalculationServiceV2.apply_nudge(db, project.id)

        assert count == 1
        assert await _pos_x(db, plain.id) == pytest.approx(GRID_X)
        row = (await db.execute(text(
            "SELECT grid_id_x, is_snapped, ST_XMin(geometry), ST_XMax(geometry) FROM members WHERE id = :m"),
            {"m": str(plain.id)})).one()
        assert str(row[0]) == str(grid.id) and row[1] is True
        assert (float(row[2]), float(row[3])) == pytest.approx((GRID_X - 0.3, GRID_X + 0.3))
        stale = (await db.execute(text("SELECT calculation_stale_at FROM projects WHERE id = :p"),
                                  {"p": str(project.id)})).scalar_one()
        assert stale is not None, "部材を動かしたのに積算の保存値が古いと示されていない"

    @pytest.mark.parametrize("field, value", [
        ("offset_x", 0.005),             # 読めた偏心
        ("is_locked", True),             # 人の固定
        ("is_locked_by_approval", True),  # 承認の固定
        ("is_confirmed", True),          # 確定済み
        ("is_deleted", True),            # 削除済み
    ])
    async def test_intentional_member_is_not_moved(
        self, async_db_session: AsyncSession, test_organization, test_user, field, value,
    ):
        db = async_db_session
        project, floor, _ = await _scene(db, test_organization, test_user, f"補正_{field}")
        kept = _column(floor.id, "C1", GRID_X + 0.005, **{field: value})
        db.add(kept)
        await db.commit()

        count = await SpatialCalculationServiceV2.apply_nudge(db, project.id)

        assert count == 0
        assert await _pos_x(db, kept.id) == pytest.approx(GRID_X + 0.005)

    async def test_member_beyond_10mm_is_not_moved(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """画面の確認の文は「10mm 以内」。旧版の SQL は 100mm 以内を寄せ、50mm の偏心も消した"""
        db = async_db_session
        project, floor, _ = await _scene(db, test_organization, test_user, "補正_50mm")
        far = _column(floor.id, "C1", GRID_X + 0.050)
        db.add(far)
        await db.commit()

        assert await SpatialCalculationServiceV2.apply_nudge(db, project.id) == 0
        assert await _pos_x(db, far.id) == pytest.approx(GRID_X + 0.050)

    async def test_member_tied_to_another_grid_is_not_moved(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        db = async_db_session
        project, floor, _ = await _scene(db, test_organization, test_user, "補正_別の通り芯")
        other = Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="X1", coordinate=0.0)
        db.add(other)
        await db.flush()
        tied = _column(floor.id, "C1", GRID_X + 0.005, grid_id_x=other.id)
        db.add(tied)
        await db.commit()

        assert await SpatialCalculationServiceV2.apply_nudge(db, project.id) == 0
        assert await _pos_x(db, tied.id) == pytest.approx(GRID_X + 0.005)

    async def test_member_between_two_close_grids_is_not_moved(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        db = async_db_session
        project, floor, _ = await _scene(db, test_organization, test_user, "補正_通り芯2本")
        db.add(Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="X2'", coordinate=GRID_X + 0.008))
        between = _column(floor.id, "C1", GRID_X + 0.004)
        db.add(between)
        await db.commit()

        assert await SpatialCalculationServiceV2.apply_nudge(db, project.id) == 0
        assert await _pos_x(db, between.id) == pytest.approx(GRID_X + 0.004)

    async def test_locked_non_rectangular_slab_keeps_its_outline(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """補正の後の形の作り直しが、ほかの部材の L 形を四角に置き換えない"""
        db = async_db_session
        project, floor, _ = await _scene(db, test_organization, test_user, "補正_L形の床")
        outline = "POLYGON((0 0, 4 0, 4 2, 2 2, 2 4, 0 4, 0 0))"   # 12㎡ の L 形
        slab = Member(id=uuid4(), floor_id=floor.id, name="S1", type="SLB",
                      width=4.0, depth=4.0, height=0.15, pos_x=2.0, pos_y=2.0, pos_z=-0.075,
                      geometry=outline, is_locked=True)
        db.add(slab)
        db.add(_column(floor.id, "C1", GRID_X + 0.005))
        await db.commit()

        assert await SpatialCalculationServiceV2.apply_nudge(db, project.id) == 1
        area = (await db.execute(text("SELECT ST_Area(geometry) FROM members WHERE id = :m"),
                                 {"m": str(slab.id)})).scalar_one()
        assert float(area) == pytest.approx(12.0), "L 形の床の形がパラメータの矩形（16㎡）に置き換わった"
