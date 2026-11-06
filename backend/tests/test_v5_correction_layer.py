"""v5.0 積算基準補正層（第2段）の回帰テスト

公共建築数量積算基準の控除規定が幾何計算(書込B)に正しく適用されることを固定する:
- 接続部 1.0㎡ 以下 → 控除しない
- 接続部 1.0㎡ 超   → 接触面積を控除
- pos_z は部材中心（全アプリ規約）: solid の z 範囲 = pos_z ± height/2
"""
import pytest
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Project, Floor, Member, Organization, User
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.services.calculation_constants import CalculationMode


@pytest.fixture
async def v5_project(async_db_session: AsyncSession, test_organization: Organization, test_user: User) -> Project:
    project = Project(
        id=uuid4(),
        name="v5補正層テストPJ",
        description="v5 correction layer test",
        organization_id=test_organization.id,
        created_by=test_user.id,
    )
    async_db_session.add(project)
    await async_db_session.commit()
    return project


@pytest.fixture
async def v5_floor(async_db_session: AsyncSession, v5_project: Project) -> Floor:
    floor = Floor(id=uuid4(), project_id=v5_project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.commit()
    return floor


def _member(floor_id, name, type_, w, h, d, cx, cy, cz, footprint_wkt):
    return Member(
        id=uuid4(), floor_id=floor_id, name=name, type=type_,
        width=w, height=h, depth=d,
        pos_x=cx, pos_y=cy, pos_z=cz,
        geometry=footprint_wkt,
    )


async def _prepare(db: AsyncSession, project_id):
    """ソリッド生成 + net 初期化（ブーリアン減算は本テストの関心外なので solid をそのまま使う）"""
    await SpatialCalculationServiceV2.generate_solids(db, project_id)
    await db.execute(text("""
        UPDATE members m SET net_geometry = m.solid_geometry
        FROM floors f WHERE m.floor_id = f.id AND f.project_id = :pid
    """), {"pid": str(project_id)})
    await db.commit()


class TestPosZCenterConvention:
    """pos_z=中心 規約: solid の z 範囲 = pos_z ± height/2"""

    async def test_solid_z_range(self, async_db_session, v5_project, v5_floor):
        col = _member(v5_floor.id, "C1", "COL", 0.6, 2.85, 0.6, 0.0, 0.0, 1.425,
                      "POLYGON((-0.3 -0.3, 0.3 -0.3, 0.3 0.3, -0.3 0.3, -0.3 -0.3))")
        async_db_session.add(col)
        await async_db_session.commit()
        await _prepare(async_db_session, v5_project.id)

        row = (await async_db_session.execute(text("""
            SELECT ST_ZMin(solid_geometry), ST_ZMax(solid_geometry)
            FROM members WHERE id = :mid
        """), {"mid": str(col.id)})).first()
        assert abs(float(row[0]) - 0.0) < 0.001, f"zmin={row[0]} (期待: 0.0 = 1.425 - 2.85/2)"
        assert abs(float(row[1]) - 2.85) < 0.001, f"zmax={row[1]} (期待: 2.85)"


class TestConnectionThreshold:
    """接続部控除の 1.0㎡ 閾値（公共建築数量積算基準）"""

    async def test_small_contact_not_deducted(self, async_db_session, v5_project, v5_floor):
        """壁の端(0.2×2.25=0.45㎡)が柱に接する。端は接続部を拾わず、柱の面は 1.0㎡ 以下なので引かない"""
        # 柱: 0.6角 h=2.85・中心(0,0)
        col = _member(v5_floor.id, "C1", "COL", 0.6, 2.85, 0.6, 0.0, 0.0, 1.425,
                      "POLYGON((-0.3 -0.3, 0.3 -0.3, 0.3 0.3, -0.3 0.3, -0.3 -0.3))")
        # 壁: 柱面(x=0.3)から x+ 方向へ 4m・t=0.2・h=2.25（端面 0.2*2.25=0.45㎡が柱面に接触）
        wall = _member(v5_floor.id, "W1", "WAL", 4.0, 2.25, 0.2, 2.3, 0.0, 1.125,
                       "POLYGON((0.3 -0.1, 4.3 -0.1, 4.3 0.1, 0.3 0.1, 0.3 -0.1))")
        async_db_session.add_all([col, wall])
        await async_db_session.commit()
        await _prepare(async_db_session, v5_project.id)

        area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            async_db_session, v5_project.id, CalculationMode.STANDARD
        )
        # 壁: 側面 4*2.25*2=18.0 + 空いた端 0.2*2.25=0.45 = 18.45
        assert abs(area_map[wall.id] - 18.45) < 0.01, f"wall={area_map[wall.id]}"
        bd = breakdown[str(wall.id)]
        assert bd["contact_deduction"] == 0.45
        assert any(c["deducted"] and c["deduction_rule"] == "mlit_edge_contact" for c in bd["contacts"])
        # 柱: 周長 2.4×2.85=6.84。面に壁 0.45㎡ が接するが 1.0㎡ 以下なので引かない
        assert abs(area_map[col.id] - 6.84) < 0.01
        col_bd = breakdown[str(col.id)]
        assert col_bd["contact_deduction"] == 0.0
        assert any(not c["deducted"] for c in col_bd["contacts"]), "接触は記録されつつ控除なしであること"

    async def test_large_contact_deducted(self, async_db_session, v5_project, v5_floor):
        """壁側面が大壁にベタ付き(2.0×2.0=4.0㎡) → 1.0㎡超なので接触面積を控除"""
        # 強い壁の代わりに優先順位の高い柱(巨大断面)を使う: 2.0m角 h=2.0
        big_col = _member(v5_floor.id, "BC", "COL", 2.0, 2.0, 2.0, 0.0, 0.0, 1.0,
                          "POLYGON((-1 -1, 1 -1, 1 1, -1 1, -1 -1))")
        # 壁: 柱面(y=1.0)に側面全面が接触する 2m 長・h=2.0・t=0.2
        wall = _member(v5_floor.id, "W2", "WAL", 2.0, 2.0, 0.2, 0.0, 1.1, 1.0,
                       "POLYGON((-1 1.0, 1 1.0, 1 1.2, -1 1.2, -1 1.0))")
        async_db_session.add_all([big_col, wall])
        await async_db_session.commit()
        await _prepare(async_db_session, v5_project.id)

        area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            async_db_session, v5_project.id, CalculationMode.STANDARD
        )
        # 壁 gross: 側面 2*2*2=8.0 + 端面 0.2*2*2=0.8 = 8.8
        # 柱側(y=1.0)の側面 4.0㎡ が全面接触 >1.0㎡ → 控除 → 8.8 - 4.0 = 4.8
        bd = breakdown[str(wall.id)]
        assert bd["contact_deduction"] >= 3.9, f"控除={bd['contact_deduction']} (期待≈4.0)"
        assert abs(area_map[wall.id] - 4.8) < 0.15, f"wall={area_map[wall.id]} (期待≈4.8)"
        assert any(c["deducted"] for c in bd["contacts"]), "1.0㎡超の接触が控除採用されること"

    async def test_net_mode_deducts_all_contacts(self, async_db_session, v5_project, v5_floor):
        """NETモード(幾何学的実数量)では 1.0㎡以下の接触も控除する"""
        col = _member(v5_floor.id, "C1", "COL", 0.6, 2.85, 0.6, 0.0, 0.0, 1.425,
                      "POLYGON((-0.3 -0.3, 0.3 -0.3, 0.3 0.3, -0.3 0.3, -0.3 -0.3))")
        wall = _member(v5_floor.id, "W1", "WAL", 4.0, 2.25, 0.2, 2.3, 0.0, 1.125,
                       "POLYGON((0.3 -0.1, 4.3 -0.1, 4.3 0.1, 0.3 0.1, 0.3 -0.1))")
        async_db_session.add_all([col, wall])
        await async_db_session.commit()
        await _prepare(async_db_session, v5_project.id)

        area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            async_db_session, v5_project.id, CalculationMode.NET
        )
        # NET: 端面の柱接触 0.45㎡ も控除 → 18.9 - 0.45 = 18.45
        assert abs(area_map[wall.id] - 18.45) < 0.05, f"wall NET={area_map[wall.id]} (期待≈18.45)"


class TestDeletedMemberExcluded:
    """削除済み部材は面計上からも接触判定(減算者)からも除外される"""

    async def test_deleted_not_counted_nor_subtracting(self, async_db_session, v5_project, v5_floor):
        col = _member(v5_floor.id, "C1", "COL", 2.0, 2.0, 2.0, 0.0, 0.0, 1.0,
                      "POLYGON((-1 -1, 1 -1, 1 1, -1 1, -1 -1))")
        wall = _member(v5_floor.id, "W1", "WAL", 2.0, 2.0, 0.2, 0.0, 1.1, 1.0,
                       "POLYGON((-1 1.0, 1 1.0, 1 1.2, -1 1.2, -1 1.0))")
        async_db_session.add_all([col, wall])
        await async_db_session.commit()
        await _prepare(async_db_session, v5_project.id)

        # 柱を削除 → 壁の 4.0㎡ 接触控除が消え、壁は満額になること
        await async_db_session.execute(
            text("UPDATE members SET is_deleted = TRUE WHERE id = :mid"),
            {"mid": str(col.id)},
        )
        await async_db_session.commit()

        area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            async_db_session, v5_project.id, CalculationMode.STANDARD
        )
        assert col.id not in area_map, "削除済み部材は面積計上されない"
        assert abs(area_map[wall.id] - 8.8) < 0.05, f"wall={area_map[wall.id]} (期待8.8・削除柱は減算者にならない)"
