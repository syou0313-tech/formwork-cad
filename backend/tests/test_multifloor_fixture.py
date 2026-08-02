"""多階の合成フィクスチャ生成の回帰テスト（段階0-3・2026-08-01）

固定する仕様:
- 階の登録高さ（Floor.elevation）は階高ぶん階段状（0, h, 2h, …）に入る
- 各階の部材数・通り芯数は複製元の階と同数
- **部材の pos_z は階内相対のまま複製される**（elevation を足さない）
  ＝2026-08-02 の段階2で確定したZ基準そのもの（pos_z は階内相対・世界座標は
  pos_z + floors.elevation で作る）。段階0時点では「Z基準が未定義」という欠陥の
  再現だったが、段階2で規約が相対に確定したため、この期待値は規約の固定に役割が変わった。
  規約の正典: backend/src/db/queries/spatial_queries.py 冒頭。
  階が世界座標で積み上がることは tests/test_spatial_calculation_v2.py が固定する
- 複製元は部材が最も多い階（実測プロジェクトは 1F が部材0件のため）
- 3Dソリッドのソリッド性（PostGIS の SOLID フラグ）が複製後も保たれる
  ＝複製部材の体積が原本と一致する（落とすと積算値が別物になる）
- 元プロジェクトは読むだけで変更されない
"""
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from scripts.make_multifloor_fixture import build_multifloor_fixture
from src.db.models import Floor, Grid, Member, Opening, Organization, Project, User

# 複製元 2F の部材の pos_z（階内相対＝elevation 3.5 が足されていない実測値と同じ形）
SOURCE_POS_Z = [1.35, 2.0, 3.41]
SOURCE_ELEVATION = 3.5


@pytest_asyncio.fixture
async def source_project(
    async_db_session: AsyncSession, test_organization: Organization, test_user: User,
):
    """複製元プロジェクト（1F=部材0件 / 2F=部材3件・通り芯2本・開口1件・親子1組）"""
    project = Project(id=uuid4(), organization_id=test_organization.id,
                      name="多階フィクスチャ元", created_by=test_user.id,
                      settings={"edge_face_policy": "exclude"})
    empty_floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    src_floor = Floor(id=uuid4(), project_id=project.id, name="2F",
                      elevation=SOURCE_ELEVATION)
    gx = Grid(id=uuid4(), floor_id=src_floor.id, axis_type="X", label="X1", coordinate=0.0)
    gy = Grid(id=uuid4(), floor_id=src_floor.id, axis_type="Y", label="Y1", coordinate=2.0)

    parent = Member(id=uuid4(), floor_id=src_floor.id, type="COL", name="C1",
                    width=0.6, depth=0.6, height=2.7,
                    pos_x=0.0, pos_y=0.0, pos_z=SOURCE_POS_Z[0])
    child = Member(id=uuid4(), floor_id=src_floor.id, type="WAL", name="W1",
                   width=4.0, depth=0.2, height=2.7,
                   pos_x=2.0, pos_y=0.0, pos_z=SOURCE_POS_Z[1],
                   parent_member_id=parent.id)
    beam = Member(id=uuid4(), floor_id=src_floor.id, type="GIR", name="G1",
                  width=0.4, depth=0.8, height=0.8,
                  grid_id_x=gx.id, grid_id_y=gy.id,
                  pos_x=0.0, pos_y=2.0, pos_z=SOURCE_POS_Z[2])
    opening = Opening(id=uuid4(), member_id=child.id, type="WD", name="W-1",
                      width=1.2, height=1.8, offset_x=1.0, offset_z=0.5, area=2.16)

    async_db_session.add_all([project, empty_floor, src_floor, gx, gy,
                              parent, child, beam, opening])
    await async_db_session.commit()

    # 柱にソリッド（閉じた立体）の 3D 形状を持たせる。
    # ORM 経由では PostGIS の SOLID フラグが落ちる（EWKB/EWKT に載らない）ため、
    # 原本づくりも SQL で行う。0.6×0.6×2.7 = 0.972 m3
    await async_db_session.execute(text(
        "UPDATE members SET solid_geometry = ST_MakeSolid(ST_Extrude("
        "  ST_GeomFromText('POLYGON((0 0,0.6 0,0.6 0.6,0 0.6,0 0))'), 0, 0, 2.7))"
        " WHERE id = :member_id"
    ), {"member_id": str(parent.id)})
    await async_db_session.commit()
    return project


async def _floors_of(db: AsyncSession, project_id: UUID) -> list[Floor]:
    return list((await db.execute(
        select(Floor).where(Floor.project_id == project_id).order_by(Floor.elevation)
    )).scalars().all())


class TestFloorElevation:
    async def test_elevation_is_stacked_by_floor_height(
        self, async_db_session: AsyncSession, source_project: Project,
    ):
        """階の登録高さが階高ぶん階段状に入る（1F=0, 2F=h, 3F=2h …）"""
        result = await build_multifloor_fixture(
            db=async_db_session, source_project_id=source_project.id,
            floor_count=5, floor_height=3.5, new_project_name="_検証_多階フィクスチャ_5F",
        )
        floors = await _floors_of(async_db_session, result.project_id)

        assert [f.name for f in floors] == ["1F", "2F", "3F", "4F", "5F"]
        assert [f.elevation for f in floors] == pytest.approx([0.0, 3.5, 7.0, 10.5, 14.0])

    async def test_source_floor_is_the_one_with_most_members(
        self, async_db_session: AsyncSession, source_project: Project,
    ):
        """複製元は部材が最も多い階（1F は部材0件なので選ばれない）"""
        result = await build_multifloor_fixture(
            db=async_db_session, source_project_id=source_project.id,
            floor_count=2, floor_height=3.0, new_project_name="_検証_多階フィクスチャ_2F",
        )
        assert result.source_floor_name == "2F"


class TestMemberReplication:
    async def test_each_floor_has_same_member_count_as_source(
        self, async_db_session: AsyncSession, source_project: Project,
    ):
        """各階の部材数・通り芯数が複製元の階と同数になる"""
        result = await build_multifloor_fixture(
            db=async_db_session, source_project_id=source_project.id,
            floor_count=5, floor_height=3.5, new_project_name="_検証_多階フィクスチャ_5F",
        )
        assert result.members_per_floor == len(SOURCE_POS_Z)

        floors = await _floors_of(async_db_session, result.project_id)
        for f in floors:
            members = (await async_db_session.execute(
                select(func.count()).select_from(Member).where(Member.floor_id == f.id)
            )).scalar_one()
            grids = (await async_db_session.execute(
                select(func.count()).select_from(Grid).where(Grid.floor_id == f.id)
            )).scalar_one()
            assert members == len(SOURCE_POS_Z), f"{f.name} の部材数が一致しない"
            assert grids == 2, f"{f.name} の通り芯数が一致しない"

    async def test_pos_z_stays_floor_relative_on_every_floor(
        self, async_db_session: AsyncSession, source_project: Project,
    ):
        """部材の pos_z が階内相対のまま複製される（＝段階2で確定したZ基準）

        全階で pos_z の格納値は同一になる。「5F の部材が 1F と同じ高さに居る」という
        意味ではなく、pos_z は階の床からの高さだけを表し、世界での高さは
        pos_z + floors.elevation で決まる、という規約の確認である。
        （階が世界座標で積み上がることの確認は tests/test_spatial_calculation_v2.py）
        """
        result = await build_multifloor_fixture(
            db=async_db_session, source_project_id=source_project.id,
            floor_count=5, floor_height=3.5, new_project_name="_検証_多階フィクスチャ_5F",
        )
        floors = await _floors_of(async_db_session, result.project_id)

        for f in floors:
            pos_z = sorted((await async_db_session.execute(
                select(Member.pos_z).where(Member.floor_id == f.id)
            )).scalars().all())
            # elevation を足していない＝複製元の値そのまま
            assert pos_z == pytest.approx(sorted(SOURCE_POS_Z)), \
                f"{f.name}(elevation={f.elevation}) の pos_z が階内相対でない"

    async def test_relations_are_rewired_inside_the_new_floor(
        self, async_db_session: AsyncSession, source_project: Project,
    ):
        """親子リンク・通り芯参照・開口が複製先の階の中で閉じる（元を指さない）"""
        result = await build_multifloor_fixture(
            db=async_db_session, source_project_id=source_project.id,
            floor_count=3, floor_height=3.5, new_project_name="_検証_多階フィクスチャ_3F",
        )
        floors = await _floors_of(async_db_session, result.project_id)

        for f in floors:
            members = (await async_db_session.execute(
                select(Member).where(Member.floor_id == f.id)
            )).scalars().all()
            ids = {m.id for m in members}
            grid_ids = set((await async_db_session.execute(
                select(Grid.id).where(Grid.floor_id == f.id)
            )).scalars().all())

            child = next(m for m in members if m.name == "W1")
            assert child.parent_member_id in ids, "親が同じ階の複製部材でない"

            beam = next(m for m in members if m.name == "G1")
            assert beam.grid_id_x in grid_ids and beam.grid_id_y in grid_ids, \
                "通り芯参照が同じ階の複製通り芯でない"

            openings = (await async_db_session.execute(
                select(func.count()).select_from(Opening)
                .where(Opening.member_id.in_(ids))
            )).scalar_one()
            assert openings == 1, f"{f.name} の開口が複製されていない"

    async def test_solid_geometry_keeps_its_volume(
        self, async_db_session: AsyncSession, source_project: Project,
    ):
        """3Dソリッドが体積を保ったまま複製される（ソリッド性を落とさない）

        PostGIS の SOLID フラグは EWKB/EWKT 出力に載らないため、ORM でそのまま
        複製すると ST_Volume が 0 になり、複製部材が原本と別物の数量になる
        （2026-08-01 実測: 原本 3.15m3 → ORM複製 0m3）。ここを固定する。
        """
        result = await build_multifloor_fixture(
            db=async_db_session, source_project_id=source_project.id,
            floor_count=3, floor_height=3.5, new_project_name="_検証_多階フィクスチャ_3F",
        )
        volumes = (await async_db_session.execute(text(
            "SELECT ST_Volume(m.solid_geometry) FROM members m"
            " JOIN floors f ON m.floor_id = f.id"
            " WHERE f.project_id = CAST(:project_id AS uuid)"
            "   AND m.solid_geometry IS NOT NULL"
        ), {"project_id": str(result.project_id)})).scalars().all()

        assert len(volumes) == 3, "各階に3Dソリッドを持つ部材が1件ずつ複製されていない"
        assert volumes == pytest.approx([0.972, 0.972, 0.972]), \
            "複製後にソリッド性が落ちて体積が変わっている"

    async def test_source_project_is_untouched(
        self, async_db_session: AsyncSession, source_project: Project,
    ):
        """元プロジェクトは読むだけ（階数・部材数・pos_z が変わらない）"""
        await build_multifloor_fixture(
            db=async_db_session, source_project_id=source_project.id,
            floor_count=5, floor_height=3.5, new_project_name="_検証_多階フィクスチャ_5F",
        )
        src_floors = await _floors_of(async_db_session, source_project.id)
        assert [(f.name, f.elevation) for f in src_floors] == \
            [("1F", 0.0), ("2F", SOURCE_ELEVATION)]

        src_pos_z = sorted((await async_db_session.execute(
            select(Member.pos_z).where(Member.floor_id == src_floors[1].id)
        )).scalars().all())
        assert src_pos_z == pytest.approx(sorted(SOURCE_POS_Z))


class TestGuards:
    async def test_zero_floors_is_rejected(
        self, async_db_session: AsyncSession, source_project: Project,
    ):
        """階数0・階高0以下は生成せずに弾く（無音で空のフィクスチャを作らない）"""
        with pytest.raises(ValueError):
            await build_multifloor_fixture(
                db=async_db_session, source_project_id=source_project.id,
                floor_count=0, floor_height=3.5, new_project_name="_検証_不正",
            )
        with pytest.raises(ValueError):
            await build_multifloor_fixture(
                db=async_db_session, source_project_id=source_project.id,
                floor_count=3, floor_height=0.0, new_project_name="_検証_不正",
            )

    async def test_unknown_source_project_is_rejected(
        self, async_db_session: AsyncSession,
    ):
        """存在しない元プロジェクトIDは明示的に失敗する"""
        with pytest.raises(ValueError):
            await build_multifloor_fixture(
                db=async_db_session, source_project_id=uuid4(),
                floor_count=3, floor_height=3.5, new_project_name="_検証_不正",
            )
