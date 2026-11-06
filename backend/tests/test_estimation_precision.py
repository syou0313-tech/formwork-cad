"""A式（積算式・EstimationService）精度改善の回帰テスト（2026-06-11 セキュリティ第2弾と同セッション）

固定する仕様:
1. 柱-梁接続: 両軸 AABB 重なりで「柱に到達した梁」のみ接続部評価
   （旧 OR 判定 = X範囲 or Y範囲の片方一致で遠隔梁も控除、の再発防止）
   通し梁は接続部2面。同幅柱梁を除き、1接続部あたり 1.0㎡ 以下は控除しない
2. 梁-スラブ接続: 実接触側面の共通高さ×接触長さを面積にかかわらず控除
   （旧実装 = 階内最初のスラブを無条件に両側控除して break、の再発防止）
3. スラブ開口: 1箇所 0.5㎡ 以下は控除しない・超過分は底面1面分を控除（A/B 両系統）
"""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.services.estimation_service import EstimationService


def _m(type_, name, w, h, d, x, y, z=0.0):
    """_calc_* が参照する属性だけ持つ軽量部材スタブ"""
    return SimpleNamespace(
        id=uuid4(), name=name, type=type_,
        width=w, height=h, depth=d,
        pos_x=x, pos_y=y, pos_z=z,
    )


def _opening(name, w, h):
    return SimpleNamespace(name=name, width=w, height=h, type="OTHER")


# ================================================================
# 1. 柱-梁接続（OR条件の是正）
# ================================================================

class TestColumnBeamContact:

    def test_far_beam_not_deducted(self):
        """旧OR判定の再発防止: X範囲は重なるが Y が 10m 離れた梁は控除しない"""
        col = _m("COL", "C1", 0.6, 2.85, 0.6, 0.0, 0.0)
        # x範囲 [0,10] は柱を含むが y=10 で遠隔。h=4.0 で旧判定なら 2.4㎡ 控除されていた
        far_beam = _m("GIR", "G-far", 10.0, 4.0, 0.35, 5.0, 10.0)
        r = EstimationService._calc_column(col, 0.6, 2.85, 0.6, [far_beam])
        assert r.deduction == 0.0
        assert abs(r.net_area - 0.6 * 4 * 2.85) < 0.001

    def test_touching_beam_over_threshold_deducted(self):
        """柱面に到達する梁（端部接続・1面）: 接触 1.05㎡ > 1.0㎡ → 控除"""
        col = _m("COL", "C1", 0.6, 3.0, 0.6, 0.0, 0.0)
        # X方向梁: x範囲 [0.3, 4.3]（柱面 x=0.3 に接触）・梁幅0.35・梁成3.0
        beam = _m("GIR", "G1", 4.0, 3.0, 0.35, 2.3, 0.0)
        r = EstimationService._calc_column(col, 0.6, 3.0, 0.6, [beam])
        assert abs(r.deduction - min(0.35, 0.6) * 3.0) < 0.001  # 1.05㎡・1面

    def test_through_beam_two_faces(self):
        """柱を貫通する通し梁: 接続部2面 × 1.05㎡ = 2.10㎡ 控除"""
        col = _m("COL", "C1", 0.6, 3.0, 0.6, 0.0, 0.0)
        beam = _m("GIR", "G1", 10.0, 3.0, 0.35, 0.0, 0.0)  # x範囲 [-5,5] で両側へ抜ける
        r = EstimationService._calc_column(col, 0.6, 3.0, 0.6, [beam])
        assert abs(r.deduction - 2 * min(0.35, 0.6) * 3.0) < 0.001

    def test_small_contact_not_deducted(self):
        """接続部 0.21㎡ ≤ 1.0㎡ → 控除しない（seed 相当の梁断面）"""
        col = _m("COL", "C1", 0.6, 2.85, 0.6, 0.0, 0.0)
        beam = _m("GIR", "G1", 4.0, 0.6, 0.35, 2.3, 0.0)
        r = EstimationService._calc_column(col, 0.6, 2.85, 0.6, [beam])
        assert r.deduction == 0.0
        # 接続自体は根拠に記録される（拾い漏れでなく閾値判定であることを固定）
        assert any("控除なし" in s for s in r.reasons)


# ================================================================
# 2. 梁-スラブ接続（無幾何判定・両側固定控除の是正）
# ================================================================

class TestBeamSlabContact:

    def test_interior_beam_both_sides(self):
        """梁を跨ぐスラブ: 両側面とも スラブ厚×接触長さ を控除（1.2㎡/側 > 1.0㎡）"""
        beam = _m("GIR", "G1", 8.0, 0.6, 0.35, 0.0, 0.0)
        slab = _m("SLB", "S1", 8.0, 0.15, 8.0, 0.0, 0.0)  # 梁の両側へ広がる
        r = EstimationService._calc_beam(beam, 8.0, 0.6, 0.35, [slab])
        assert abs(r.deduction - 2 * 0.15 * 8.0) < 0.001

    def test_edge_beam_one_side_only(self):
        """端部梁（スラブが片側のみ）: 片側 1.2㎡ のみ控除（旧実装は両側 2.4㎡）"""
        beam = _m("GIR", "G1", 8.0, 0.6, 0.35, 0.0, 0.0)
        # スラブ y範囲 [0.175, 4.175] = 梁の +側にのみ接触
        slab = _m("SLB", "S1", 8.0, 0.15, 4.0, 0.0, 2.175)
        r = EstimationService._calc_beam(beam, 8.0, 0.6, 0.35, [slab])
        assert abs(r.deduction - 0.15 * 8.0) < 0.001

    def test_distant_slab_not_deducted(self):
        """旧 break 実装の再発防止: 接触しないスラブは控除しない"""
        beam = _m("GIR", "G1", 8.0, 0.6, 0.35, 0.0, 0.0)
        slab = _m("SLB", "S-far", 8.0, 0.15, 4.0, 0.0, 50.0)
        r = EstimationService._calc_beam(beam, 8.0, 0.6, 0.35, [slab])
        assert r.deduction == 0.0

    def test_small_connection_deducted(self):
        """梁と床板は1.0㎡以下も控除（基準 第4編第2章第2節1(2)2）"""
        beam = _m("GIR", "G1", 4.0, 0.6, 0.35, 0.0, 0.0)
        slab = _m("SLB", "S1", 4.0, 0.15, 4.0, 0.0, 0.0)
        r = EstimationService._calc_beam(beam, 4.0, 0.6, 0.35, [slab])
        assert r.deduction == pytest.approx(1.2)
        assert any("梁と床板" in s and "面積閾値なし" in s for s in r.reasons)


def _swap_xy(*members):
    for member in members:
        member.width, member.depth = member.depth, member.width
        member.pos_x, member.pos_y = member.pos_y, member.pos_x


class TestMlitContactExceptions:
    """公式基準p12の例外を実接触の面積で確認。DBや保存数量は使わない。"""

    @pytest.mark.parametrize("along_y", [False, True])
    @pytest.mark.parametrize("slab_type", ["SLB", "SLA"])
    # 底 .6＋側 h×2×2＋空いた両端 .3×h×2−接続 2×厚さ
    @pytest.mark.parametrize("thickness,expected", [(0.2, 2.96), (0.6, 4.0)])
    def test_beam_slab_source_examples(self, along_y, slab_type, thickness, expected):
        height = max(0.6, thickness + 0.4)
        beam = _m("GIR", "G1", 2, height, 0.3, 1, 0, height / 2)
        slab = _m(slab_type, "S1", 2, thickness, 1, 1, 0.65, height - thickness / 2)
        if along_y:
            _swap_xy(beam, slab)
        result = EstimationService._calc_beam(beam, beam.width, height, beam.depth, [slab])
        assert not result.has_error
        assert result.net_area == pytest.approx(expected)
        assert result.concrete_volume == pytest.approx(2 * 0.3 * height)
        assert result.bottom_formwork["net_area_m2"] == pytest.approx(0.6)

    @pytest.mark.parametrize("slab_z,expected", [(0.9, 0), (0.8, 0), (0.6, 0.4)])
    def test_beam_slab_uses_actual_vertical_overlap(self, slab_z, expected):
        beam = _m("GIR", "G1", 2, 0.6, 0.3, 1, 0, 0.3)
        slab = _m("SLB", "S1", 2, 0.4, 1, 1, 0.65, slab_z)
        result = EstimationService._calc_beam(beam, 2, 0.6, 0.3, [slab])
        assert not result.has_error
        assert result.deduction == pytest.approx(expected)

    def test_beam_slab_partial_length_and_same_face_union(self):
        beam = _m("GIR", "G1", 2, 0.6, 0.3, 1, 0, 0.3)
        slab1 = _m("SLB", "S1", 1.5, 0.2, 1, 0.75, 0.65, 0.3)
        slab2 = _m("SLB", "S2", 1.5, 0.2, 1, 1.25, 0.65, 0.4)
        result = EstimationService._calc_beam(beam, 2, 0.6, 0.3, [slab1, slab2, slab1])
        assert not result.has_error
        assert result.deduction == pytest.approx(0.5)  # 0.3+0.3−重複(1.0×0.1)

    @pytest.mark.parametrize("along_y", [False, True])
    @pytest.mark.parametrize("beam_type", ["GIR", "BEM"])
    def test_equal_width_column_beam_source_example(self, along_y, beam_type):
        column = _m("COL", "C1", 0.3, 3, 0.3, 0, 0, 1.5)
        beam = _m(beam_type, "G1", 2, 0.6, 0.3, 1.15, 0, 2.7)
        if along_y:
            _swap_xy(column, beam)
        result = EstimationService._calc_column(column, 0.3, 3, 0.3, [beam])
        assert not result.has_error
        assert result.net_area == pytest.approx(3.42)
        assert any("同幅の柱と梁" in reason for reason in result.reasons)

    @pytest.mark.parametrize("beam_z,expected", [(3.4, 0), (3.3, 0), (3.2, 0.03)])
    def test_column_beam_uses_actual_vertical_overlap(self, beam_z, expected):
        column = _m("COL", "C1", 0.3, 3, 0.3, 0, 0, 1.5)
        beam = _m("GIR", "G1", 2, 0.6, 0.3, 1.15, 0, beam_z)
        result = EstimationService._calc_column(column, 0.3, 3, 0.3, [beam])
        assert not result.has_error
        assert result.deduction == pytest.approx(expected)

    @pytest.mark.parametrize("depth,cross_offset", [(0.2, 0), (0.3005, 0), (0.3, 0.05)])
    def test_other_small_column_contacts_keep_threshold(self, depth, cross_offset):
        column = _m("COL", "C1", 0.3, 3, 0.3, 0, 0, 1.5)
        beam = _m("GIR", "G1", 2, 0.6, depth, 1.15, cross_offset, 2.7)
        result = EstimationService._calc_column(column, 0.3, 3, 0.3, [beam])
        assert not result.has_error
        assert result.deduction == 0
        assert any("控除なし" in reason for reason in result.reasons)

    @pytest.mark.parametrize("column_height,beam_height,beam_y", [(2.85, 3, 0), (4, 4, 0.3)])
    def test_other_column_contact_threshold_uses_actual_rectangle(self, column_height, beam_height, beam_y):
        """梁断面全体なら1㎡超でも、柱と重なる高さ・横断幅だけで判定する。"""
        column = _m("COL", "C1", 0.6, column_height, 0.6, 0, 0)
        beam = _m("GIR", "G1", 4, beam_height, 0.35, 2.3, beam_y)
        result = EstimationService._calc_column(column, 0.6, column_height, 0.6, [beam])
        assert not result.has_error
        assert result.deduction == 0
        assert any("控除なし" in reason for reason in result.reasons)

    def test_column_beam_same_face_union(self):
        column = _m("COL", "C1", 0.3, 3, 0.3, 0, 0, 1.5)
        beam1 = _m("GIR", "G1", 2, 0.6, 0.3, 1.15, 0, 2.7)
        beam2 = _m("GIR", "G2", 2, 0.6, 0.3, 1.15, 0, 2.5)
        result = EstimationService._calc_column(column, 0.3, 3, 0.3, [beam1, beam2, beam1])
        assert not result.has_error
        assert result.deduction == pytest.approx(0.24)  # 高さ[2.2,3.0]の0.8mだけ


# ================================================================
# 3. スラブ開口控除（A系統）
# ================================================================

class TestSlabOpeningA:

    def test_no_openings(self):
        slab = _m("SLB", "S1", 7.0, 0.15, 4.0, 0.0, 0.0)
        r = EstimationService._calc_slab(slab, 7.0, 0.15, 4.0, [])
        assert r.net_area == 28.0

    def test_small_opening_kept(self):
        """0.49㎡ ≤ 0.5㎡ → 型枠の欠除なし"""
        slab = _m("SLB", "S1", 7.0, 0.15, 4.0, 0.0, 0.0)
        r = EstimationService._calc_slab(slab, 7.0, 0.15, 4.0, [_opening("O1", 0.7, 0.7)])
        assert r.deduction == 0.0
        assert r.net_area == 28.0

    def test_large_opening_deducted_one_face(self):
        """1.8㎡ > 0.5㎡ → 底面1面分のみ控除（壁の両面控除と異なる）"""
        slab = _m("SLB", "S1", 7.0, 0.15, 4.0, 0.0, 0.0)
        r = EstimationService._calc_slab(slab, 7.0, 0.15, 4.0, [_opening("ST1", 1.2, 1.5)])
        assert abs(r.deduction - 1.8) < 0.001
        assert abs(r.net_area - (28.0 - 1.8)) < 0.001


# ================================================================
# 4. スラブ開口控除（B系統・補正層の算術控除）
# ================================================================

from src.db.models import Floor, Member, Opening, Organization, Project, User  # noqa: E402
from src.services.calculation_constants import CalculationMode  # noqa: E402
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2  # noqa: E402


@pytest.fixture
async def slab_opening_project(async_db_session, test_organization: Organization, test_user: User):
    project = Project(
        id=uuid4(), name="スラブ開口B系統テストPJ", description="slab opening B test",
        organization_id=test_organization.id, created_by=test_user.id,
    )
    async_db_session.add(project)
    await async_db_session.commit()
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.commit()
    return project, floor


class TestSlabOpeningB:

    async def test_arithmetic_deduction_in_correction_layer(self, async_db_session, slab_opening_project):
        """B系統: 0.5㎡超のスラブ開口のみ補正層が底面1面分を算術控除する"""
        project, floor = slab_opening_project

        def _slab(name, cy):
            return Member(
                id=uuid4(), floor_id=floor.id, name=name, type="SLB",
                width=7.0, height=0.15, depth=4.0,
                pos_x=0.0, pos_y=cy, pos_z=3.0,
                geometry=f"POLYGON((-3.5 {cy - 2.0}, 3.5 {cy - 2.0}, 3.5 {cy + 2.0}, -3.5 {cy + 2.0}, -3.5 {cy - 2.0}))",
            )

        s_small = _slab("S-small", 0.0)    # 小開口のみ → 控除なし
        s_large = _slab("S-large", 100.0)  # 大開口 → 1.8㎡ 控除（十分離して相互不干渉）
        async_db_session.add_all([s_small, s_large])
        await async_db_session.commit()

        async_db_session.add_all([
            Opening(member_id=s_small.id, type="OTHER", name="O-small",
                    width=0.7, height=0.7, offset_x=0.0, offset_z=0.0),
            Opening(member_id=s_large.id, type="OTHER", name="O-stair",
                    width=1.2, height=1.5, offset_x=0.0, offset_z=0.0),
        ])
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await async_db_session.execute(text("""
            UPDATE members m SET net_geometry = m.solid_geometry
            FROM floors f WHERE m.floor_id = f.id AND f.project_id = :pid
        """), {"pid": str(project.id)})
        await async_db_session.commit()

        area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            async_db_session, project.id, CalculationMode.STANDARD
        )

        bd_small = breakdown[str(s_small.id)]
        bd_large = breakdown[str(s_large.id)]
        assert bd_small["slab_opening_deduction"] == 0.0, "0.49㎡ ≤ 0.5㎡ は控除しない"
        assert abs(bd_large["slab_opening_deduction"] - 1.8) < 0.01, "1.8㎡ > 0.5㎡ は底面1面分を控除"
        # 同形状スラブなので面構成は同一 → 採用値の差 = 開口控除差
        assert abs((area_map[s_small.id] - area_map[s_large.id]) - 1.8) < 0.02

    async def test_opening_exceeding_gross_writes_zero_not_dropped(
        self, async_db_session, slab_opening_project,
    ):
        """敵対レビュー指摘の固定: 開口控除で net≤0 になっても area_map から脱落させず
        0.0 を書き込む（脱落すると開口控除前の旧 formwork_area_sfcgal が
        needs_review なしで採用値に残存する）"""
        project, floor = slab_opening_project

        slab = Member(
            id=uuid4(), floor_id=floor.id, name="S-huge-open", type="SLB",
            width=2.0, height=0.15, depth=2.0,
            pos_x=0.0, pos_y=300.0, pos_z=3.0,
            geometry="POLYGON((-1.0 299.0, 1.0 299.0, 1.0 301.0, -1.0 301.0, -1.0 299.0))",
        )
        async_db_session.add(slab)
        await async_db_session.commit()
        # スラブの全計上面より大きい開口（4㎡底面 < 50㎡開口）
        async_db_session.add(Opening(
            member_id=slab.id, type="OTHER", name="O-huge",
            width=10.0, height=5.0, offset_x=0.0, offset_z=0.0,
        ))
        await async_db_session.commit()

        await SpatialCalculationServiceV2.generate_solids(async_db_session, project.id)
        await async_db_session.execute(text("""
            UPDATE members m SET net_geometry = m.solid_geometry
            FROM floors f WHERE m.floor_id = f.id AND f.project_id = :pid
        """), {"pid": str(project.id)})
        await async_db_session.commit()

        area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            async_db_session, project.id, CalculationMode.STANDARD
        )
        assert slab.id in area_map, "net=0 でも脱落させない（旧値の無言残存防止）"
        assert area_map[slab.id] == 0.0
        bd = breakdown[str(slab.id)]
        # クランプにより控除は計上面の残面積を超えない
        assert bd["slab_opening_deduction"] <= bd["gross_faces_area"] + 0.01
