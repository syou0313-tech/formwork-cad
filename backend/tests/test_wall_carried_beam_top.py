"""階の中間にある壁付きの梁の上面の型枠（2026-11-28・優先表 順 0 の ⑥・決定 15）。

基準 第4編第2章第2節 1 通則 (2)5)「階段の踏面及び階の中間にある壁付きの梁の上面は、その部分の上面型枠を
計測・計算の対象とする」。期待値は製品のコードを使わない手計算（各試験の説明文に式を書く）。

共通の形（階 1F・階の高さ 0。ほかの階は 3.5）:
  柱 C1・C2 0.6 角 × 高さ 3.5（中心 x=0・x=6、z 0〜3.5）。
  大梁 G1 6.0（x 0〜6・柱芯から柱芯）× 幅 0.4（y −0.2〜0.2）× せい 0.6、上面 1.8（z 1.2〜1.8）＝階の中間。
  壁 W1 厚さ 0.15（y −0.075〜0.075）× 長さ 5.4（柱の面から面・x 0.3〜5.7）、z 1.8〜3.5（梁の上に載る）。
上面の型枠 = 梁の上面 6.0 × 0.4 = 2.40 − 柱 C1・C2 の重なり 0.3 × 0.4 × 2 = 0.24 − 壁 5.4 × 0.15 = 0.81 → 1.35㎡
  （＝壁の両脇の (0.4 − 0.15) × 5.4）。
"""
from uuid import uuid4

import pytest
from shapely.geometry import box
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from src.services.wall_carried_beam_top import Block, wall_carried_top_area

TOP_STRIPS = 1.35


# ---------------------------------------------------------------------------------------------
# 判定と面積（部品だけ）
# ---------------------------------------------------------------------------------------------
def _block(kind, x0, x1, y0, y1, z0, z1, name):
    return Block(id=str(uuid4()), type=kind, name=name, plan=box(x0, y0, x1, y1), z0=z0, z1=z1)


def _scene(beam_top=1.8, wall_z0=None):
    beam = _block("GIR", 0, 6, -0.2, 0.2, beam_top - 0.6, beam_top, "G1")
    columns = [_block("COL", -0.3, 0.3, -0.3, 0.3, 0, 3.5, "C1"), _block("COL", 5.7, 6.3, -0.3, 0.3, 0, 3.5, "C2")]
    wall = _block("WAL", 0.3, 5.7, -0.075, 0.075, beam_top if wall_z0 is None else wall_z0, 3.5, "W1")
    return beam, columns, wall


def test_mid_storey_beam_with_a_wall_above_counts_the_strips_beside_the_wall():
    beam, columns, wall = _scene()
    area, reasons = wall_carried_top_area(beam, columns + [wall], [0.0, 3.5])
    assert area == pytest.approx(TOP_STRIPS)
    assert "基準 第4編第2章第2節1(2)5)" in reasons[0] and "計上 1.35" in reasons[0]


def test_a_wall_passing_through_the_beam_counts_the_same_strips():
    """壁 z 0〜3.5（梁を貫いて上へ続く）: 上面のすぐ上にある壁の平面 0.81 を除くのは同じ → 1.35"""
    beam, columns, wall = _scene(wall_z0=0.0)
    area, _ = wall_carried_top_area(beam, columns + [wall], [0.0, 3.5])
    assert area == pytest.approx(TOP_STRIPS)


def test_a_beam_at_a_floor_level_is_not_in_the_middle_of_the_storey():
    """上面 3.5 は 2F の床の高さ → 数えない（理由は残す）"""
    beam, columns, wall = _scene(beam_top=3.5)
    wall = _block("WAL", 0.3, 5.7, -0.075, 0.075, 3.5, 7.0, "W2")
    area, reasons = wall_carried_top_area(beam, columns + [wall], [0.0, 3.5])
    assert area == 0.0 and "階の床の高さ" in reasons[0]


@pytest.mark.parametrize("beam_top,band,expected", [
    # 上面 FL−10（3.49）・FL−150（3.35）は床の高さの帯 0.15 の内 → 床の梁（図面の「梁天端 FL−10」の描き方）
    (3.49, None, 0.0), (3.35, None, 0.0),
    # FL−160（3.34）は帯の外 → 階の中間: 1.35。帯を 0 にすると FL−10 も階の中間として数える: 1.35
    (3.34, None, TOP_STRIPS), (3.49, 0, TOP_STRIPS),
])
def test_a_beam_near_a_floor_level_is_a_floor_beam(beam_top, band, expected):
    """柱は 0〜3.5、壁は梁の上面から 3.5 まで。床の高さの帯は案件の設定 wall_carried_top_floor_band_m（既定 0.15）"""
    beam, columns, wall = _scene(beam_top=beam_top)
    settings = {} if band is None else {"wall_carried_top_floor_band_m": band}
    area, reasons = wall_carried_top_area(beam, columns + [wall], [0.0, 3.5], settings)
    assert area == pytest.approx(expected)
    assert ("階の床の高さ" in reasons[0]) == (expected == 0.0)


def test_a_slab_whose_thickness_holds_the_beam_top_is_the_pour_surface():
    """床板 S2（厚さ 0.15・z 1.7〜1.85）が梁の脇に接し、梁の上面 1.8 が床板の厚さの範囲にある → 床の打ち上がり。数えない"""
    beam, columns, wall = _scene()
    slab = _block("SLB", 0.3, 5.7, 0.2, 2.0, 1.7, 1.85, "S2")
    area, reasons = wall_carried_top_area(beam, columns + [wall, slab], [0.0, 3.5])
    assert area == 0.0 and "床の打ち上がり" in reasons[0]


def test_a_slab_at_the_beam_top_makes_it_the_pour_surface():
    """踊り場の床板 S1（x 0.3〜5.7・y 0.2〜2.0・厚さ 0.15・上面 1.8）が梁に接する → 床の打ち上がり。数えない"""
    beam, columns, wall = _scene()
    slab = _block("SLB", 0.3, 5.7, 0.2, 2.0, 1.65, 1.8, "S1")
    area, reasons = wall_carried_top_area(beam, columns + [wall, slab], [0.0, 3.5])
    assert area == 0.0 and "床の打ち上がり" in reasons[0]


def test_a_wall_only_below_the_beam_is_not_a_wall_on_the_beam():
    """壁 z 0〜1.2（梁の下だけ）→ 上面はその打ち込みの上端。対象でない（理由も出さない）"""
    beam, columns, _ = _scene()
    below = _block("WAL", 0.3, 5.7, -0.075, 0.075, 0, 1.2, "W0")
    assert wall_carried_top_area(beam, columns + [below], [0.0, 3.5]) == (0.0, [])


def test_a_wall_as_wide_as_the_beam_leaves_no_strip():
    """壁の厚さ 0.4（梁と同じ）→ 上面は柱と壁で全部塞がる: 2.40 − 0.24 − 5.4 × 0.4 = 0"""
    beam, columns, _ = _scene()
    wide = _block("WAL", 0.3, 5.7, -0.2, 0.2, 1.8, 3.5, "W1")
    area, reasons = wall_carried_top_area(beam, columns + [wide], [0.0, 3.5])
    assert area == pytest.approx(0.0, abs=1e-9) and "計上 0.0" in reasons[0]


def test_crossing_beams_at_the_same_top_count_the_crossing_once():
    """南北の小梁 B1 0.3 × 4.0（x 2.85〜3.15・y −2〜2・上面 1.8）が G1 と交わる。上に壁は G1 の上だけ。
    G1（大梁）が さきの部分: G1 の上面は交わりを含む 1.35。B1 は壁が上に無いので対象外（0・理由なし）。
    小梁にも壁 W3（x 2.925〜3.075・y 0.2〜2.0）を載せると、B1 の上面 = 0.3 × 4.0 = 1.20 − G1 との交わり 0.3 × 0.4 = 0.12
    − 壁 0.15 × 1.8 = 0.27 → 0.81。G1 は B1 が上に無い（同じ高さ）ので 1.35 のまま。
    """
    beam, columns, wall = _scene()
    small = _block("BEM", 2.85, 3.15, -2, 2, 1.2, 1.8, "B1")
    assert wall_carried_top_area(small, columns + [wall, beam], [0.0, 3.5]) == (0.0, [])
    wall3 = _block("WAL", 2.925, 3.075, 0.2, 2.0, 1.8, 3.5, "W3")
    others = columns + [wall, wall3]
    assert wall_carried_top_area(small, others + [beam], [0.0, 3.5])[0] == pytest.approx(0.81)
    assert wall_carried_top_area(beam, others + [small], [0.0, 3.5])[0] == pytest.approx(TOP_STRIPS)


# ---------------------------------------------------------------------------------------------
# 計算の流れ（隔離 DB・積算式 A と形の計算 B）
# ---------------------------------------------------------------------------------------------
async def _project(db, organization, user):
    project = Project(id=uuid4(), name="壁付きの梁の上面", organization_id=organization.id,
                      created_by=user.id, settings={})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    upper = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.5)
    db.add_all([project, floor, upper])
    await db.flush()
    return project, floor


def _member(floor, kind, width, depth, height, x, y, z, name):
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind, width=width, depth=depth,
                  height=height, pos_x=x, pos_y=y, pos_z=z, is_confirmed=True)


def _members(floor, beam_top=1.8, with_wall=True):
    members = [
        _member(floor, "COL", 0.6, 0.6, 3.5, 0, 0, 1.75, "C1"),
        _member(floor, "COL", 0.6, 0.6, 3.5, 6, 0, 1.75, "C2"),
        _member(floor, "GIR", 6.0, 0.4, 0.6, 3, 0, beam_top - 0.3, "G1"),
    ]
    if with_wall:
        height = 3.5 - beam_top
        members.append(_member(floor, "WAL", 5.4, 0.15, height, 3, 0, beam_top + height / 2, "W1"))
    return members


async def _geometry(db, project, members):
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id)


async def test_geometry_b_adds_the_top_strips_of_a_mid_storey_beam(async_db_session, test_organization, test_user):
    """形の計算 B の梁: 柱の面から面 5.4 の 底面 0.4 × 5.4 = 2.16 + 側面 0.6 × 5.4 × 2 = 6.48 = 8.64（両端は柱に切られた面）
    ＋ 上面の両脇 1.35 = 9.99。壁が無い時は 8.64 のまま（上面を数えない）。"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    members = _members(floor)
    areas, breakdown = await _geometry(db, project, members)
    beam = members[2]
    assert areas[beam.id] == pytest.approx(9.99)
    assert breakdown[str(beam.id)]["wall_carried_top_addition"] == pytest.approx(TOP_STRIPS)

    project2, floor2 = await _project(db, test_organization, test_user)
    bare = _members(floor2, with_wall=False)
    areas2, breakdown2 = await _geometry(db, project2, bare)
    assert areas2[bare[2].id] == pytest.approx(8.64)
    assert breakdown2[str(bare[2].id)]["wall_carried_top_addition"] == 0


async def test_formula_a_adds_the_same_top_strips(async_db_session, test_organization, test_user):
    """積算式 A の梁: 底面 0.4 × 6.0 = 2.40 + 側面 0.6 × 6.0 × 2 = 7.20 = 9.60（柱の被覆は 1 本 0.48㎡ ≤ 1.0 で引かない・
    両端は柱の中で接する）＋ 上面の両脇 1.35 = 10.95。根拠に条文を書く。"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    members = _members(floor)
    db.add_all(members)
    await db.commit()
    response = await EstimationService.calculate_project(db, project.id)
    area = (await db.execute(text("SELECT formwork_area FROM members WHERE id=:id"),
                             {"id": members[2].id})).scalar_one()
    assert area == pytest.approx(10.95)
    reasons = [r for item in response["results"] if item["member_id"] == str(members[2].id) for r in item["reasons"]]
    assert any("階の中間にある壁付きの梁の上面" in r for r in reasons)


async def test_formula_a_and_b_leave_a_floor_level_beam_alone(async_db_session, test_organization, test_user):
    """上面 3.5（2F の床の高さ）の梁の上に 2F の壁: 上面を数えない。B = 柱の面から面 8.64（梁の上の柱の延びは無い:
    柱は 3.5 まで）、A = 9.60。"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    members = [
        _member(floor, "COL", 0.6, 0.6, 3.5, 0, 0, 1.75, "C1"),
        _member(floor, "COL", 0.6, 0.6, 3.5, 6, 0, 1.75, "C2"),
        _member(floor, "GIR", 6.0, 0.4, 0.6, 3, 0, 3.2, "G1"),
        _member(floor, "WAL", 5.4, 0.15, 3.0, 3, 0, 5.0, "W1"),
    ]
    areas, breakdown = await _geometry(db, project, members)
    assert areas[members[2].id] == pytest.approx(8.64)
    assert breakdown[str(members[2].id)]["wall_carried_top_addition"] == 0
    await EstimationService.calculate_project(db, project.id)
    area = (await db.execute(text("SELECT formwork_area FROM members WHERE id=:id"),
                             {"id": members[2].id})).scalar_one()
    assert area == pytest.approx(9.60)
