import pytest
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from src.db.models import Project, Floor, Member, Organization, User
from src.services.calculation_staleness import mark_stale
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

@pytest.fixture
async def spatial_project(async_db_session: AsyncSession, test_organization: Organization, test_user: User) -> Project:
    """空間計算用プロジェクト"""
    project = Project(
        id=uuid4(),
        name="空間計算V2テストPJ",
        description="Spatial Calculation V2 Test",
        organization_id=test_organization.id,
        created_by=test_user.id,
    )
    async_db_session.add(project)
    await async_db_session.commit()
    await async_db_session.refresh(project)
    return project

@pytest.fixture
async def spatial_floor(async_db_session: AsyncSession, spatial_project: Project) -> Floor:
    """空間計算用フロア"""
    floor = Floor(
        id=uuid4(),
        project_id=spatial_project.id,
        name="1F",
        elevation=0.0,
    )
    async_db_session.add(floor)
    await async_db_session.commit()
    await async_db_session.refresh(floor)
    return floor

@pytest.mark.asyncio
class TestSpatialCalculationServiceV2:
    """空間計算ロジック(V2: 最適化版)のテスト"""

    async def test_run_optimized_pipeline_basic(
        self,
        async_db_session: AsyncSession,
        spatial_project: Project,
        spatial_floor: Floor
    ):
        """最適化パイプラインの基本実行テスト"""
        # ID退避（Lazy Load 回避）
        fl_id = spatial_floor.id
        pj_id = spatial_project.id

        # データ準備: 柱と梁（干渉あり）
        col = Member(
            id=uuid4(), floor_id=fl_id, name="V2_Col", type="COL",
            height=3.0, pos_x=0.0, pos_y=0.0, pos_z=0.0, geometry="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))"
        )
        gir = Member(
            id=uuid4(), floor_id=fl_id, name="V2_Gir", type="GIR",
            height=1.0, pos_x=2.0, pos_y=0.0, pos_z=2.0, geometry="POLYGON((-2 0, 2 0, 2 1, -2 1, -2 0))" # Overlaps with Col at (0,0)-(1,1), Z=2-3 vs Col Z=0-3
        )
        # Girder is at pos_x=2.0. Polygon is local? No, standard logic assumes standard positioning.
        # Wait, previous test used absolute coords logic implicitly?
        # Let's use simple overlap.
        # Col: (0,0)-(1,1), H=3 -> Z=0~3.
        # Gir: If we want overlap, let's place it to cross Col.
        # set pos_x=0.5, pos_y=0.5 for centroid, but geometry is usually defined around insertion point?
        # Sho Theory standard: geometry is relative to insertion point? Or absolute?
        # GENERATE_SOLIDS uses: ST_MakeEnvelope(pos_x - w/2, ...)
        # So pos_x/y are centers.
        
        # Simpler setup:
        # Col at (0,0), 1x1. -> (-0.5, -0.5) to (0.5, 0.5)
        # Gir at (0,0), 5x1. -> (-2.5, -0.5) to (2.5, 0.5)
        # They overlap fully in plan.
        # Col Z=0, H=3. Gir Z=2, H=1 (top=3).
        # Overlap Z=2~3.
        # Vol Col = 1*1*3 = 3.
        # Vol Gir = 5*1*1 = 5.
        # Overlap Vol = 1*1*1 = 1.
        # Priority: Col(2) < Gir(3). Col wins. Gir loses 1.
        
        col.pos_x = 0.0; col.pos_y = 0.0; col.width = 1.0; col.depth = 1.0; col.height = 3.0
        gir.pos_x = 0.0; gir.pos_y = 0.0; gir.width = 5.0; gir.depth = 1.0; gir.height = 1.0; gir.pos_z = 2.0
        
        async_db_session.add_all([col, gir])
        await async_db_session.commit()

        # 1. 準備 (Solids生成) - V2パイプラインは内部でやらない？ 
        # run_optimized_pipeline は `calculate_net_geometries_batch` から呼ぶ。
        # generate_solids は別途比較が必要か、あるいはパイプラインに含まれるべきか。
        # V2 service has `run_full_pipeline` which includes `generate_solids`.
        # `run_optimized_pipeline` logic:
        # It calls `check_cache_hit`.
        # Then `calculate_net_geometries_batch`.
        # Note: `generate_solids` is NOT inside `calculate_net_geometries_batch`.
        # So we must run generate_solids first using legacy or V2 method.
        # V2 class should have `generate_solids`. Let's assume it inherits or we use legacy for that part.
        # Actually `SpatialCalculationServiceV2` has `calculate_solids`? No, let's use V1 for solid gen as it is shared.
        
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as SpatialCalculationService
        pj_id = spatial_project.id
        await SpatialCalculationService.generate_solids(async_db_session, pj_id)
        
        
        col_id = col.id
        gir_id = gir.id
        
        # 2. 最適化パイプライン実行
        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, pj_id, task_id=None, force_recalc=True
        )
        
        assert result["status"] == "success"
        
        # 3. 検証
        verify_sql = text("""
            SELECT 
                (SELECT ST_Volume(net_geometry) FROM members WHERE id = :col_id) as col_net,
                (SELECT ST_Volume(net_geometry) FROM members WHERE id = :gir_id) as gir_net
        """)
        row = (await async_db_session.execute(verify_sql, {"col_id": col_id, "gir_id": gir_id})).fetchone()
        
        # Col: 3.0 (No subtraction, high priority)
        assert abs(row[0] - 3.0) < 0.001
        # Gir: 5.0 - 1.0 = 4.0
        assert abs(row[1] - 4.0) < 0.001

    async def test_caching_behavior(
        self,
        async_db_session: AsyncSession,
        spatial_project: Project,
        spatial_floor: Floor
    ):
        """キャッシュによるスキップのテスト"""
        # 単純な部材1つ
        col = Member(
            id=uuid4(), floor_id=spatial_floor.id, name="CacheCol", type="COL",
            height=3.0, pos_x=10.0, pos_y=10.0, pos_z=0.0, width=1.0, depth=1.0,
            geometry="POLYGON((9.5 9.5, 10.5 9.5, 10.5 10.5, 9.5 10.5, 9.5 9.5))",
        )
        async_db_session.add(col)
        await async_db_session.commit()
        
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as SpatialCalculationService
        pj_id = spatial_project.id
        await SpatialCalculationService.generate_solids(async_db_session, pj_id)
        
        # 1回目: 強制再計算
        res1 = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, pj_id, task_id=None, force_recalc=True
        )
        assert res1["mode"] == "optimized_batch"
        
        # 2回目: force_recalc=False -> キャッシュヒットでスキップされるはず
        # ...
        
        # DBの状態を更新して再取得が必要かもしれないが、
        # SpatialCalculationServiceV2 は内部で `db.execute` するので、同じデータソース（DB）を見ていればOK。
        
        res2 = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, pj_id, task_id=None, force_recalc=False
        )
        
        assert res2["mode"] == "skipped"


# =============================================================================
# 段階2（2026-08-02）: 高さ方向Zの基準統一と、接触相手の階スコープ
# =============================================================================
# 固定する仕様（規約の正典は backend/src/db/queries/spatial_queries.py 冒頭）:
#   members.pos_z = その階の床(FL)を0とした「階内相対」の部材中心Z
#   世界座標（絶対Z）= pos_z + floors.elevation  … 足すのは投影する側だけ
#   接触・減算の相手探索は同一階に限定する（階をまたぐ例外は設けない）
#
# なぜテストを厚くするか:
#   絶対Zを作る箇所が「ソリッド生成」「部材単体の再生成」「開口の3D生成」の3つに散る。
#   1つでも elevation を足し忘れると、その経路だけ階が重なって静かに誤控除が起きる
#   （＝金額が黙って下振れする）。3経路すべてをここで踏む。

FLOOR_HEIGHT = 3.5


def _z_member(floor_id, name, type_, w, h, d, cx, cy, cz, footprint_wkt):
    """部材1件。cz は**階内相対**の中心Z（pos_z の規約そのもの）"""
    return Member(
        id=uuid4(), floor_id=floor_id, name=name, type=type_,
        width=w, height=h, depth=d,
        pos_x=cx, pos_y=cy, pos_z=cz,
        geometry=footprint_wkt,
    )


async def _init_net_from_solid(db: AsyncSession, project_id):
    """net_geometry を solid で初期化する（ブーリアン減算は本節の関心外）"""
    await db.execute(text("""
        UPDATE members m SET net_geometry = m.solid_geometry
        FROM floors f WHERE m.floor_id = f.id AND f.project_id = :pid
    """), {"pid": str(project_id)})
    await db.commit()


async def _floor_z_ranges(db: AsyncSession, project_id) -> dict:
    """階ごとの部材の絶対Z範囲 {階名: (zmin, zmax)}"""
    rows = (await db.execute(text("""
        SELECT f.name, MIN(ST_ZMin(m.solid_geometry)), MAX(ST_ZMax(m.solid_geometry))
        FROM members m JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :pid AND m.solid_geometry IS NOT NULL
        GROUP BY f.name, f.elevation ORDER BY f.elevation
    """), {"pid": str(project_id)})).all()
    return {r[0]: (float(r[1]), float(r[2])) for r in rows}


async def _make_project(db: AsyncSession, org: Organization, user: User, name: str) -> Project:
    project = Project(id=uuid4(), name=name, description=name,
                      organization_id=org.id, created_by=user.id)
    db.add(project)
    await db.commit()
    return project


class TestFloorRelativeZConvention:
    """Z基準: pos_z は階内相対・絶対Zは pos_z + floors.elevation"""

    async def test_three_floors_do_not_overlap_in_z(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """3階建てで各階の部材Z範囲が重ならない（0〜3.5 / 3.5〜7.0 / 7.0〜10.5）

        全階の pos_z は同じ値のまま（階内相対だから当然）。にもかかわらず
        世界座標では階が積み上がる、という規約そのものの確認。
        """
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "Z基準_3階")
        for i in range(3):
            floor = Floor(id=uuid4(), project_id=project.id, name=f"{i + 1}F",
                          elevation=i * FLOOR_HEIGHT)
            async_db_session.add(floor)
            await async_db_session.flush()
            # 階内相対で 0〜3.5m に立つ柱（中心 1.75）
            async_db_session.add(_z_member(
                floor.id, f"C{i + 1}", "COL", 0.6, FLOOR_HEIGHT, 0.6, 0.0, 0.0, 1.75,
                "POLYGON((-0.3 -0.3, 0.3 -0.3, 0.3 0.3, -0.3 0.3, -0.3 -0.3))"))
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)

        ranges = await _floor_z_ranges(async_db_session, project.id)
        assert ranges["1F"] == pytest.approx((0.0, 3.5), abs=0.001)
        assert ranges["2F"] == pytest.approx((3.5, 7.0), abs=0.001)
        assert ranges["3F"] == pytest.approx((7.0, 10.5), abs=0.001)

        # 階どうしが「面で接する」のは正常、「食い込む」のは異常
        ordered = [ranges["1F"], ranges["2F"], ranges["3F"]]
        for lower, upper in zip(ordered, ordered[1:]):
            assert upper[0] >= lower[1] - 0.001, \
                f"階のZ範囲が重なっている: {lower} と {upper}"

        # 格納値そのものは全階で同じ（＝elevation を pos_z へ書き戻していない）
        pos_z_values = (await async_db_session.execute(text(
            "SELECT DISTINCT m.pos_z FROM members m JOIN floors f ON m.floor_id = f.id"
            " WHERE f.project_id = :pid"), {"pid": str(project.id)})).scalars().all()
        assert [float(v) for v in pos_z_values] == pytest.approx([1.75])

    async def test_pipeline_is_idempotent_for_z(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """取込後パイプラインを2回流しても elevation が二重加算されない

        pos_z へ書き戻さない設計なので、何回流しても格納値も絶対Zも動かない。
        （旧実装の自動治癒は条件付きで pos_z に elevation を足し込んでおり、
          流すたびに一部の部材だけ絶対Zへ化けていた＝二重加算の発生源）
        """
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "Z基準_冪等性")
        floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=FLOOR_HEIGHT)
        async_db_session.add(floor)
        await async_db_session.flush()
        col = _z_member(floor.id, "C1", "COL", 0.6, 2.85, 0.6, 0.0, 0.0, 1.425,
                        "POLYGON((-0.3 -0.3, 0.3 -0.3, 0.3 0.3, -0.3 0.3, -0.3 -0.3))")
        col.is_anchor = True
        col.relative_x = 0.0
        col.relative_y = 0.0
        async_db_session.add(col)
        await async_db_session.commit()
        col_id = col.id

        async def _run_and_read():
            # 取込直後に走るのと同じ経路（座標解決 → 2D → 3D → 減算 → 型枠面積）
            await SpatialCalculationServiceV2.run_full_pipeline(async_db_session, project.id)
            row = (await async_db_session.execute(text("""
                SELECT pos_z, ST_ZMin(solid_geometry), ST_ZMax(solid_geometry),
                       formwork_area_sfcgal
                FROM members WHERE id = :mid
            """), {"mid": str(col_id)})).first()
            return tuple(float(v) for v in row)

        first = await _run_and_read()
        second = await _run_and_read()

        # 2F(elevation=3.5) の階内 0〜2.85m に立つ柱 → 絶対Z 3.5〜6.35
        assert first[0] == pytest.approx(1.425), "pos_z が書き換えられている"
        assert first[1] == pytest.approx(3.5, abs=0.001)
        assert first[2] == pytest.approx(6.35, abs=0.001)
        assert second == pytest.approx(first), \
            f"2回目で値が動いた（二重加算の疑い）: 1回目={first} 2回目={second}"

    async def test_auto_healing_never_touches_pos_z(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """自動治癒（通り芯スナップ）は pos_z を書き換えない

        旧 HEAL_VERTICAL_ALIGNMENT は「elevation > 1.0 かつ pos_z < elevation - 1.0」で
        pos_z に elevation を足していた。この条件はこの部材（elevation=3.5 / pos_z=1.425）に
        当たるため、旧実装なら 1.425 → 4.925 に化ける。削除したことをここで固定する。
        """
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "Z基準_自動治癒")
        floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=FLOOR_HEIGHT)
        async_db_session.add(floor)
        await async_db_session.flush()
        col = _z_member(floor.id, "C1", "COL", 0.6, 2.85, 0.6, 0.0, 0.0, 1.425,
                        "POLYGON((-0.3 -0.3, 0.3 -0.3, 0.3 0.3, -0.3 0.3, -0.3 -0.3))")
        async_db_session.add(col)
        await async_db_session.commit()

        await SpatialCalculationServiceV2.apply_auto_healing(async_db_session, project.id)

        pos_z = (await async_db_session.execute(text(
            "SELECT pos_z FROM members WHERE id = :mid"), {"mid": str(col.id)})).scalar_one()
        assert float(pos_z) == pytest.approx(1.425), \
            "自動治癒が pos_z に elevation を足し込んでいる（推測的Z治癒の復活）"


class TestContactSearchIsFloorScoped:
    """高さ（elevation）が同じ階どうしは接触を判定しない（2026-11-11 に意味を改めた）

    2026-08-02〜11-11 は接触相手を同じ階に限っていた。2026-11-11 からは高さの違う階の部材とも
    実際の形で判定する（tests/test_cross_floor_quantities.py）。ここに残す試験は、どちらの階も
    高さ 0 のまま（未設定）で全部の階が同じ高さの帯に重なる案件の守り（floor_pair_sql）を固定する。
    """

    @staticmethod
    def _scene(floor_id_col, floor_id_wall):
        """柱(2m角)と、その面にベタ付きする壁(2m×2m)。接触面積 4.0㎡ > 1.0㎡ 閾値。

        2つの部材を同じ階に置くか別の階に置くかだけを変えて比較できるようにする。
        """
        big_col = _z_member(floor_id_col, "BC", "COL", 2.0, 2.0, 2.0, 0.0, 0.0, 1.0,
                            "POLYGON((-1 -1, 1 -1, 1 1, -1 1, -1 -1))")
        wall = _z_member(floor_id_wall, "W2", "WAL", 2.0, 2.0, 0.2, 0.0, 1.1, 1.0,
                         "POLYGON((-1 1.0, 1 1.0, 1 1.2, -1 1.2, -1 1.0))")
        return big_col, wall

    async def test_same_floor_contact_is_still_deducted(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """同一階内の控除は従来どおり発生する（階スコープで潰していないことの確認）"""
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "階スコープ_同一階")
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        async_db_session.add(floor)
        await async_db_session.flush()
        col, wall = self._scene(floor.id, floor.id)
        async_db_session.add_all([col, wall])
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await _init_net_from_solid(async_db_session, project.id)

        area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            async_db_session, project.id
        )
        bd = breakdown[str(wall.id)]
        assert bd["contact_deduction"] >= 3.9, \
            f"同一階の接触が控除されていない: {bd['contact_deduction']}"
        assert abs(area_map[wall.id] - 4.8) < 0.15, f"wall={area_map[wall.id]} (期待≈4.8)"

    async def test_other_floor_is_not_a_contact_even_if_z_overlaps(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """高さが同じ（どちらも 0.0）別の階の部材とは、Zが重なっていても接触判定しない

        2つの階の elevation をどちらも 0.0 にして、Z基準を直す前の
        「全階が同じZ帯に重なる」状態を人工的に作る。階の条件が無かった旧実装は
        ここで控除が起き、壁の型枠面積が 8.8 → 4.8 に下振れしていた。
        高さの違う階との判定（2026-11-11）を入れても、高さが同じ階どうしは外す。
        """
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "階スコープ_Z重なり")
        f1 = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        f2 = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=0.0)
        async_db_session.add_all([f1, f2])
        await async_db_session.flush()
        col, wall = self._scene(f1.id, f2.id)   # 柱は1F・壁は2F（Zは完全に重なる）
        async_db_session.add_all([col, wall])
        await async_db_session.commit()

        # 前提の確認: 2部材の絶対Zは本当に重なっている（テストが空振りしていない証拠）
        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        zs = (await async_db_session.execute(text("""
            SELECT ST_ZMin(solid_geometry), ST_ZMax(solid_geometry)
            FROM members WHERE id IN (:a, :b)
        """), {"a": str(col.id), "b": str(wall.id)})).all()
        assert all(abs(float(z[0]) - 0.0) < 0.001 and abs(float(z[1]) - 2.0) < 0.001
                   for z in zs), "前提が崩れている（2部材のZが重なっていない）"

        await _init_net_from_solid(async_db_session, project.id)
        area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            async_db_session, project.id
        )
        bd = breakdown[str(wall.id)]
        assert bd["contact_deduction"] == 0.0, \
            f"別の階の部材で控除されている: {bd['contact_deduction']}"
        assert bd["contacts"] == [], f"別の階の部材が接触相手に載っている: {bd['contacts']}"
        # gross（側面 8.0 + 端面 0.8）がそのまま残る
        assert abs(area_map[wall.id] - 8.8) < 0.05, f"wall={area_map[wall.id]} (期待≈8.8)"

    async def test_single_floor_quantity_is_independent_of_elevation(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """単一階プロジェクトの数量は階の登録高さに左右されない

        基準プロジェクト（実質単一階・157部材）の数量が段階2で動いてはいけない、
        という要求の最小再現。全部材が同じ量だけ持ち上がるので相対関係は不変。
        """
        results = []
        for elevation in (0.0, 10.0):
            project = await _make_project(
                async_db_session, test_organization, test_user, f"単一階_GL{elevation}")
            floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=elevation)
            async_db_session.add(floor)
            await async_db_session.flush()
            col, wall = self._scene(floor.id, floor.id)
            async_db_session.add_all([col, wall])
            await async_db_session.commit()

            await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
            await _init_net_from_solid(async_db_session, project.id)
            area_map, _ = await SpatialCalculationServiceV2.compute_formwork_breakdown(
                async_db_session, project.id
            )
            results.append(sorted(round(v, 2) for v in area_map.values()))

        assert results[0] == results[1], \
            f"階の高さだけで数量が変わっている: GL0={results[0]} GL10={results[1]}"


class TestOpeningFollowsAbsoluteZ:
    """開口の3D形状も同じZ基準に乗る（3つ目の投影経路）"""

    async def test_opening_is_placed_at_absolute_z_and_deducts(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """2階の壁の開口が、2階の高さに作られて実際に壁を貫く

        elevation を足し忘れると開口だけ1階の高さに置かれ、壁と交差しないため
        開口控除が黙って消える（数量が過大になる）。
        """
        from src.db.models import Opening
        from src.services.opening_service import OpeningProcessingService

        project = await _make_project(async_db_session, test_organization, test_user,
                                      "開口_絶対Z")
        floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=FLOOR_HEIGHT)
        async_db_session.add(floor)
        await async_db_session.flush()
        wall = _z_member(floor.id, "W1", "WAL", 4.0, 3.0, 0.2, 0.0, 0.0, 1.5,
                         "POLYGON((-2 -0.1, 2 -0.1, 2 0.1, -2 0.1, -2 -0.1))")
        async_db_session.add(wall)
        await async_db_session.flush()
        # 壁下端から 0.5m の位置に 1.2×1.8 の開口
        async_db_session.add(Opening(
            id=uuid4(), member_id=wall.id, type="WD", name="W-1",
            width=1.2, height=1.8, offset_x=1.0, offset_z=0.5, area=2.16))
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await OpeningProcessingService.ensure_wkt_for_project(async_db_session, project.id)

        row = (await async_db_session.execute(text("""
            SELECT ST_ZMin(o.geometry), ST_ZMax(o.geometry)
            FROM openings o JOIN members m ON o.member_id = m.id
            WHERE m.id = :mid
        """), {"mid": str(wall.id)})).first()
        # 壁の絶対Z: 3.5 + (1.5 - 3.0/2) = 3.5 〜 6.5 → 開口は 4.0 〜 5.8
        assert float(row[0]) == pytest.approx(4.0, abs=0.001), \
            f"開口の下端Z={row[0]}（期待4.0）。elevation の足し忘れの疑い"
        assert float(row[1]) == pytest.approx(5.8, abs=0.001)

    async def test_opening_geometry_is_rebuilt_when_the_floor_moves(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """階の高さを変えたら開口の3D形状も作り直される（古い高さに取り残さない）

        開口形状は「壁に貼り付いた実体」なので、壁が動いたのに作り直さないと
        壁と交差しなくなり開口控除が黙って消える。
        """
        from src.db.models import Opening
        from src.services.opening_service import OpeningProcessingService

        project = await _make_project(async_db_session, test_organization, test_user,
                                      "開口_階移動")
        floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=FLOOR_HEIGHT)
        async_db_session.add(floor)
        await async_db_session.flush()
        wall = _z_member(floor.id, "W1", "WAL", 4.0, 3.0, 0.2, 0.0, 0.0, 1.5,
                         "POLYGON((-2 -0.1, 2 -0.1, 2 0.1, -2 0.1, -2 -0.1))")
        async_db_session.add(wall)
        await async_db_session.flush()
        async_db_session.add(Opening(
            id=uuid4(), member_id=wall.id, type="WD", name="W-1",
            width=1.2, height=1.8, offset_x=1.0, offset_z=0.5, area=2.16))
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await OpeningProcessingService.ensure_wkt_for_project(async_db_session, project.id)

        # 階を 3.5m → 7.0m へ（部材の pos_z は階内相対なので触らない）
        floor.elevation = 7.0
        await async_db_session.commit()
        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await OpeningProcessingService.ensure_wkt_for_project(async_db_session, project.id)

        z_min = (await async_db_session.execute(text("""
            SELECT ST_ZMin(o.geometry) FROM openings o
            JOIN members m ON o.member_id = m.id WHERE m.id = :mid
        """), {"mid": str(wall.id)})).scalar_one()
        assert float(z_min) == pytest.approx(7.5, abs=0.001), \
            f"開口が古い高さに取り残されている: {z_min}（期待7.5）"


class TestBooleanSubtractionIsFloorScoped:
    """ブーリアン減算（net_geometry）も、高さが同じ別の階の部材とは行わない

    2026-11-11 から減算の相手は「同じ階か、高さの違う階」（floor_pair_sql）。高さの違う階の
    減算は tests/test_cross_floor_quantities.py。ここは高さ 0 のままの 2 階の守りを、
    全件・バッチ・個別の再試行の各経路で固定する（以下は 2026-08-02 当時の経緯）。

    段階2は「接触控除の階スコープ」と「ブーリアン減算の階スコープ」の2系統を直したが、
    テストが押さえていたのは前者だけだった。減算側（calculate_net_geometries_batch の
    find_sql / calc_sql と _calculate_net_geometries_fallback）を案件スコープへ戻しても
    全テストが緑のままで、無検証のまま退行し得た（2026-08-02 敵対検証の指摘）。
    """

    @staticmethod
    def _pair(floor_id_col, floor_id_gir):
        """大梁の端に、それを貫く柱を1本置く。

        同一階なら優先順位（COL < GIR）で梁が柱に食われて 5.0 → 4.0 m3 になる。
        別の階に置けば（Zが重なっていても）梁は削られてはいけない。
        端に置くのは、減算後も1つに繋がった立体（＝ST_Volume が引ける形）を残すため。
        """
        col = _z_member(floor_id_col, "SUBCOL", "COL", 1.0, 4.0, 1.0, -2.0, 0.0, 2.0,
                        "POLYGON((-2.5 -0.5, -1.5 -0.5, -1.5 0.5, -2.5 0.5, -2.5 -0.5))")
        gir = _z_member(floor_id_gir, "SUBGIR", "GIR", 5.0, 1.0, 1.0, 0.0, 0.0, 2.5,
                        "POLYGON((-2.5 -0.5, 2.5 -0.5, 2.5 0.5, -2.5 0.5, -2.5 -0.5))")
        return col, gir

    @staticmethod
    async def _net_volume(db: AsyncSession, member_id) -> float:
        return float((await db.execute(text(
            "SELECT ST_Volume(net_geometry) FROM members WHERE id = :mid"),
            {"mid": str(member_id)})).scalar_one())

    @staticmethod
    async def _was_carved(db: AsyncSession, member_id) -> bool:
        """net_geometry が solid_geometry から削られたか（減算が働いたかの頑健な判定）

        減算結果は SFCGAL の都合で ST_Volume が引けない形になることがあるため、
        「そもそも削られたか」は形の同一性で見る。
        """
        same = (await db.execute(text(
            "SELECT ST_OrderingEquals(net_geometry, solid_geometry)"
            " FROM members WHERE id = :mid"), {"mid": str(member_id)})).scalar_one()
        return not bool(same)

    async def test_same_floor_subtraction_still_happens(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """同一階なら従来どおり減算される（階スコープで潰していないことの確認）"""
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "減算_同一階")
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        async_db_session.add(floor)
        await async_db_session.flush()
        col, gir = self._pair(floor.id, floor.id)
        async_db_session.add_all([col, gir])
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await SpatialCalculationServiceV2.calculate_net_geometries_optimized(
            async_db_session, project.id)

        assert not await self._was_carved(async_db_session, col.id), \
            "柱（優先順位が上）まで削られている"
        assert await self._was_carved(async_db_session, gir.id), \
            "同一階の減算が起きていない（テストが前提から空振りしている）"
        assert await self._net_volume(async_db_session, gir.id) == pytest.approx(4.0, abs=0.01)

    async def test_other_floor_is_never_subtracted_even_if_z_overlaps(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """高さが同じ別の階の部材は、Zが完全に重なっていても減算相手にならない

        2つの階の elevation をどちらも 0.0 にして、Z基準を直す前の
        「全階が同じZ帯に重なる」状態を人工的に作る。案件スコープのままだと
        梁が 5.0 → 4.0 m3 に削られる（＝他階の柱で数量が下振れする）。
        """
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "減算_他階")
        f1 = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        f2 = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=0.0)
        async_db_session.add_all([f1, f2])
        await async_db_session.flush()
        col, gir = self._pair(f1.id, f2.id)   # 柱は1F・梁は2F（Zは完全に重なる）
        async_db_session.add_all([col, gir])
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        # 前提の確認: 2部材のZは本当に重なっている（空振りしていない証拠）
        zs = (await async_db_session.execute(text("""
            SELECT ST_ZMin(solid_geometry), ST_ZMax(solid_geometry)
            FROM members WHERE id IN (:a, :b) ORDER BY 1
        """), {"a": str(col.id), "b": str(gir.id)})).all()
        assert float(zs[0][1]) > float(zs[1][0]), f"前提が崩れている（Zが重なっていない）: {zs}"

        await SpatialCalculationServiceV2.calculate_net_geometries_optimized(
            async_db_session, project.id)

        assert not await self._was_carved(async_db_session, gir.id), \
            "別の階の柱でブーリアン減算されている（階をまたぐ控除）"
        assert await self._net_volume(async_db_session, gir.id) == pytest.approx(5.0, abs=0.01)

    async def test_fallback_path_is_also_floor_scoped(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """バッチSQLが落ちた時のフォールバック経路も、高さが同じ階の守りを持つこと

        _fallback_diff_by_type は「遅いが確実」な退避路で、バッチが
        失敗した案件だけが通る。ここだけ案件スコープだと、失敗した案件でのみ
        階をまたぐ減算が起きる（＝再現条件が分からない数量ズレになる）。
        """
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "減算_フォールバック")
        f1 = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        f2 = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=0.0)
        async_db_session.add_all([f1, f2])
        await async_db_session.flush()
        col, gir = self._pair(f1.id, f2.id)
        async_db_session.add_all([col, gir])
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await async_db_session.execute(text("""
            UPDATE members m SET net_geometry = m.solid_geometry
            FROM floors f WHERE m.floor_id = f.id AND f.project_id = :pid
        """), {"pid": str(project.id)})
        await async_db_session.commit()

        await SpatialCalculationServiceV2._fallback_diff_by_type(
            async_db_session, project.id, "GIR", ["COL"])

        assert not await self._was_carved(async_db_session, gir.id), \
            "フォールバック経路で別の階の柱に削られている"
        assert await self._net_volume(async_db_session, gir.id) == pytest.approx(5.0, abs=0.01)

    async def test_fallback_path_still_subtracts_within_a_floor(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """フォールバック経路の同一階の減算（上のテストが空振りでない証拠）

        フォールバックは例外を握り潰す作り（logger.debug）なので、「削られなかった」
        だけを見ると『階スコープが効いた』のか『そもそも減算が失敗した』のかを
        区別できない。同一階なら確実に削れることをここで示し、上のテストの
        『削られない』が階スコープ由来であることを担保する。
        """
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "減算_フォールバック_同一階")
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        async_db_session.add(floor)
        await async_db_session.flush()
        col, gir = self._pair(floor.id, floor.id)
        async_db_session.add_all([col, gir])
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await async_db_session.execute(text("""
            UPDATE members m SET net_geometry = m.solid_geometry
            FROM floors f WHERE m.floor_id = f.id AND f.project_id = :pid
        """), {"pid": str(project.id)})
        await async_db_session.commit()

        await SpatialCalculationServiceV2._fallback_diff_by_type(
            async_db_session, project.id, "GIR", ["COL"])

        assert await self._was_carved(async_db_session, gir.id), \
            "フォールバック経路では同一階でも減算が起きない＝他階テストが空振りしている"


class TestFloorElevationChangeIsNotSilentlySkipped:
    """階の登録高さを直したら、キャッシュに素通りされず必ず作り直される

    3つの穴をまとめて塞ぐテスト（いずれも 2026-08-02 敵対検証で無検証と判明）:
      (1) ハッシュ材料に floors.elevation が入っていること
          （FIND_CHANGED_MEMBERS / CHECK_CACHE_HIT / UPDATE_GEOMETRY_HASHES）
      (2) run_optimized_pipeline の Step 0.5（generate_solids）が残っていること
      (3) 結果として solid_geometry が新しい高さで作り直されること
    どれか1つでも欠けると「階高を直したのに『計算済み』で素通りし、古い高さのまま
    完了と表示される」＝直したつもりで直っていない沈黙になる。
    """

    async def test_changing_floor_elevation_forces_recalculation(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "階高変更_キャッシュ")
        floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=FLOOR_HEIGHT)
        async_db_session.add(floor)
        await async_db_session.flush()
        col = _z_member(floor.id, "C1", "COL", 0.6, 2.85, 0.6, 0.0, 0.0, 1.425,
                        "POLYGON((-0.3 -0.3, 0.3 -0.3, 0.3 0.3, -0.3 0.3, -0.3 -0.3))")
        async_db_session.add(col)
        await async_db_session.commit()
        col_id = col.id
        floor_id = floor.id

        async def _z_range():
            row = (await async_db_session.execute(text(
                "SELECT ST_ZMin(solid_geometry), ST_ZMax(solid_geometry)"
                " FROM members WHERE id = :mid"), {"mid": str(col_id)})).first()
            return (float(row[0]), float(row[1]))

        # 1回目: 初期計算 → 2F(3.5) の階内 0〜2.85 → 絶対Z 3.5〜6.35
        first = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, task_id=None, force_recalc=True)
        assert first["mode"] != "skipped"
        assert await _z_range() == pytest.approx((3.5, 6.35), abs=0.001)

        # 2回目: 何も変えていない → キャッシュで素通りするのが正しい
        again = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, task_id=None, force_recalc=False)
        assert again["mode"] == "skipped", \
            "何も変えていないのに再計算している（キャッシュが効いていない）"

        # 3回目: 階の高さだけを 3.5 → 7.0 に変える（部材は一切触らない）
        await async_db_session.execute(text(
            "UPDATE floors SET elevation = 7.0 WHERE id = :fid"), {"fid": str(floor_id)})
        await async_db_session.commit()

        moved = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id, task_id=None, force_recalc=False)
        assert moved["mode"] != "skipped", \
            "階高を変えたのに『計算済み』で素通りした（ハッシュ材料に elevation が無い）"
        assert await _z_range() == pytest.approx((7.0, 9.85), abs=0.001), \
            "ソリッドが古い高さのまま残っている（Step 0.5 の generate_solids が無い）"


class TestSingleMemberRebuildKeepsAbsoluteZ:
    """人が1部材を直した直後の再生成（3つ目の投影経路）も絶対Zに乗る

    spatial_queries.py 冒頭の規約は「絶対Zを作る箇所が3つに散る」と書き、
    3経路すべてをテストで固定していると宣言している。ところが3経路目である
    UPDATE_MEMBER_GEOMETRY_FROM_PARAMS（refresh_cluster_geometry が呼ぶ）だけは
    テストが無く、elevation を落としても赤くならなかった（2026-08-02 敵対検証）。
    壊れると「編集した部材だけが1階の高さへ落ちる」——規約が挙げている最悪ケース。
    """

    async def test_edited_member_is_rebuilt_at_absolute_z(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "部材単体_絶対Z")
        floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=FLOOR_HEIGHT)
        async_db_session.add(floor)
        await async_db_session.flush()
        col = _z_member(floor.id, "C1", "COL", 0.6, 2.85, 0.6, 0.0, 0.0, 1.425,
                        "POLYGON((-0.3 -0.3, 0.3 -0.3, 0.3 0.3, -0.3 0.3, -0.3 -0.3))")
        async_db_session.add(col)
        await async_db_session.commit()
        col_id = col.id

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)

        # 人が断面と階高（部材の高さ）を直した想定。pos_z は階内相対のまま触らない
        await async_db_session.execute(text(
            "UPDATE members SET width = 0.8, depth = 0.8, height = 3.0 WHERE id = :mid"),
            {"mid": str(col_id)})
        await async_db_session.commit()

        # 編集は要再計算の印を立てる（印が無ければ裏の処理は再計算の取り込み済みとしてやめる）
        await mark_stale(async_db_session, project.id, "部材の更新")
        await async_db_session.commit()

        await SpatialCalculationServiceV2.refresh_cluster_geometry(async_db_session, project.id, {col_id})

        row = (await async_db_session.execute(text("""
            SELECT pos_z, ST_ZMin(solid_geometry), ST_ZMax(solid_geometry)
            FROM members WHERE id = :mid
        """), {"mid": str(col_id)})).first()
        assert float(row[0]) == pytest.approx(1.425), "pos_z が書き換えられている"
        # 2F(elevation=3.5) の階内中心 1.425・高さ3.0 → 絶対Z 3.425 〜 6.425
        assert float(row[1]) == pytest.approx(3.425, abs=0.001), \
            f"部材単体の再生成で elevation を足していない（Zmin={row[1]}・期待3.425）"
        assert float(row[2]) == pytest.approx(6.425, abs=0.001)


class TestContactProvenanceIsRecorded:
    """接触の根拠に **相手の符号と面** が記録されること（2026-08-03 段階3 是正）

    なぜここを固定するか:
        控除内訳の画面（AuditService / CalculationModal）は保存済みの根拠を読むだけで、
        相手の符号を作っているのは **こちら側**（compute_formwork_breakdown）。
        検証時点では記録側にテストが1本も無く、other_id / other_name の4行を
        丸ごと削除しても全テストが緑のままだった。
        黙って戻ると新規計算の根拠から符号が消え、画面は全行
        「符号が未記録（再計算で記録）」になるが CI は気づけない。
    """

    async def test_contacts_carry_the_counterpart_id_name_and_face(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "接触の符号を記録する")
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        async_db_session.add(floor)
        await async_db_session.flush()
        col = _z_member(floor.id, "C1-X1Y1", "COL", 2.0, 2.0, 2.0, 0.0, 0.0, 1.0,
                        "POLYGON((-1 -1, 1 -1, 1 1, -1 1, -1 -1))")
        wall = _z_member(floor.id, "W-X1", "WAL", 2.0, 2.0, 0.2, 0.0, 1.1, 1.0,
                         "POLYGON((-1 1.0, 1 1.0, 1 1.2, -1 1.2, -1 1.0))")
        async_db_session.add_all([col, wall])
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await _init_net_from_solid(async_db_session, project.id)

        _, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            async_db_session, project.id)

        contacts = breakdown[str(wall.id)]["contacts"]
        assert contacts, "接触が1件も記録されていない"
        hit = [c for c in contacts if c.get("other_id") == str(col.id)]
        assert hit, (
            "相手部材の ID が根拠に残っていない"
            "（画面が符号を出せず『どの柱に食われたか』を人が確かめられない）")
        assert hit[0]["other_name"] == "C1-X1Y1", (
            f"相手部材の符号が残っていない: {hit[0]}")
        assert hit[0]["other_type"] == "COL"
        # どの面での接触か。同じ相手と複数面で接すると同じ符号が複数行並ぶため、
        # 面が無いと人には「理由なく重複した行」に見える
        assert hit[0].get("face_idx") is not None, "どの面での接触かが残っていない"
        assert hit[0].get("undetermined") is False

    async def test_clamp_bookkeeping_fields_are_always_present(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """面積上限クランプの記録欄が常にある（クランプ無しなら 0）

        欄が無いと audit_service が「合わない理由」を説明できず、
        控除行の合計と接続部控除の食い違いを無言で表示することになる。
        """
        project = await _make_project(async_db_session, test_organization, test_user,
                                      "クランプ記録欄")
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        async_db_session.add(floor)
        await async_db_session.flush()
        col = _z_member(floor.id, "C1", "COL", 2.0, 2.0, 2.0, 0.0, 0.0, 1.0,
                        "POLYGON((-1 -1, 1 -1, 1 1, -1 1, -1 -1))")
        async_db_session.add(col)
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await _init_net_from_solid(async_db_session, project.id)

        _, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            async_db_session, project.id)

        bd = breakdown[str(col.id)]
        assert bd["clamped_faces"] == 0
        assert bd["clamped_amount"] == 0.0
