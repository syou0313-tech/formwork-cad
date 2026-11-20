"""MLIT R5 印刷p12 1(2)2 の先側接続控除。期待値は矩形の独立手計算。"""
import hashlib
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db import geometry_hash
from src.db.models import Floor, Member, Opening, Project
from src.services.audit_service import _contact_consistency, _contact_rows
from src.services.calculation_constants import CalculationMode
from src.services.calculation_scope_review import project_calculation_scope
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


@pytest.fixture
async def contact_project(async_db_session, test_organization):
    project = Project(id=uuid4(), name="Synthetic MLIT contacts",
                      organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    async_db_session.add_all([project, floor])
    await async_db_session.flush()
    return project, floor


def _member(floor, kind, width, depth, height, x, y, z, *, swap=False):
    if swap:
        width, depth, x, y = depth, width, y, x
    return Member(id=uuid4(), floor_id=floor.id, name=f"{kind}-{uuid4().hex[:6]}",
                  type=kind, width=width, depth=depth, height=height,
                  pos_x=x, pos_y=y, pos_z=z)


async def _calculate(db, project, members, mode=CalculationMode.STANDARD):
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, mode)


@pytest.mark.parametrize("swap", [False, True], ids=["x", "y"])
@pytest.mark.parametrize("slab_type", ["SLB", "SLA"])
# 底 .6＋側 h×2×2＋空いた両端 .3×h×2−接続 2×厚さ（基準 通則(2)1)、(3)2)）
@pytest.mark.parametrize("thickness,expected", [(0.2, 2.96), (0.6, 4.0)])
async def test_beam_slab_first_side_regardless_of_one_m2(
    async_db_session, contact_project, swap, slab_type, thickness, expected,
):
    project, floor = contact_project
    height = max(0.6, thickness + 0.4)
    beam = _member(floor, "GIR", 2, .3, height, 1, 0, height / 2, swap=swap)
    slab = _member(floor, slab_type, 2, 1, thickness, 1, .65,
                   height - thickness / 2, swap=swap)
    areas, breakdown = await _calculate(async_db_session, project, [beam, slab])
    assert areas[beam.id] == pytest.approx(expected)
    assert areas[slab.id] == 2.0  # 床板の底面は接続の二重控除をしない。
    bd = breakdown[str(beam.id)]
    assert bd["contact_deduction"] == pytest.approx(2 * thickness)
    assert bd["bottom_formwork"]["net_area_m2"] == pytest.approx(.6)
    assert any(c["deduction_rule"] == "mlit_beam_slab_first" and c["deducted"]
               for c in bd["contacts"])


@pytest.mark.parametrize("swap", [False, True], ids=["x", "y"])
async def test_column_cut_beam_deducts_only_its_surviving_slab_contact(
    async_db_session, contact_project, swap,
):
    project, floor = contact_project
    # Original span 3m; each column owns 0.5m. Surviving beam is 2m long.
    beam = _member(floor, "GIR", 3, .3, .6, 1.5, 0, .3, swap=swap)
    slab = _member(floor, "SLB", 3, 1, .2, 1.5, .65, .5, swap=swap)
    columns = [_member(floor, "COL", 1, 1, 3, x, 0, 1.5, swap=swap)
               for x in (0, 3)]
    areas, breakdown = await _calculate(async_db_session, project, [beam, slab, *columns])
    # Independent formula: 2*(2*.6+.3) - 2*.2. The missing column spans
    # cannot be deducted again using the slab's original 3m footprint.
    assert areas[beam.id] == 2.6
    bd = breakdown[str(beam.id)]
    # 床の接続 .4 に、柱に接する両端 .3×.6×2＝.36（面合計にも入り、接している分を引く）
    assert bd["contact_deduction"] == .76
    assert bd["bottom_formwork"]["net_area_m2"] == .6
    assert any(c["deduction_rule"] == "mlit_beam_slab_first" and c["deducted"]
               for c in bd["contacts"])


# 2026-11-11: 同じ種類の床板どうしは重なりを先の床板（西の x 0..2）に寄せる（基準 第2章第2節 4)）。
# 東の床板は x 2..3 に切られ、梁の面（柱に切られて x .5..2.5）の帯は西 1.5×.2 と東 .5×.2 で重ならない。
# 種類が違う床板（SLB×SLA）は順序を付けないので両方が残り、帯の共通部分 1×.2 を和集合で一度だけ引く。
@pytest.mark.parametrize("second_type,overlap", [("SLB", 0.0), ("SLA", .2)])
async def test_column_cut_beam_unions_overlapping_slab_contacts(
    async_db_session, contact_project, second_type, overlap,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 3, .3, .6, 1.5, 0, .3)
    slabs = [_member(floor, kind, 2, 1, .2, x, .65, .5) for kind, x in (("SLB", 1), (second_type, 2))]
    columns = [_member(floor, "COL", 1, 1, 3, x, 0, 1.5) for x in (0, 3)]
    areas, breakdown = await _calculate(async_db_session, project, [beam, *slabs, *columns])
    bd = breakdown[str(beam.id)]
    assert areas[beam.id] == 2.6
    # 床の接続 .4 に、柱に接する両端 .36（面合計にも入り、接している分を引く）
    assert bd["contact_deduction"] == .76
    assert bd["overlap_removed_amount"] == overlap
    assert bd["undetermined_contacts"] == 0


@pytest.mark.parametrize("mode", [CalculationMode.NET, CalculationMode.DIFF])
async def test_column_cut_first_side_change_does_not_change_net_or_diff(
    async_db_session, contact_project, mode,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 3, .3, .6, 1.5, 0, .3)
    slab = _member(floor, "SLB", 3, 1, .2, 1.5, .65, .5)
    columns = [_member(floor, "COL", 1, 1, 3, x, 0, 1.5) for x in (0, 3)]
    areas, breakdown = await _calculate(async_db_session, project, [beam, slab, *columns], mode)
    assert areas[beam.id] == 3.0  # Existing prior-only contract: 2*(2*.6+.3).
    bd = breakdown[str(beam.id)]
    assert not any(c["other_id"] == str(slab.id) for c in bd["contacts"])
    assert bd["undetermined_contacts"] == 0


@pytest.mark.parametrize("case", ["xy_gap", "z_gap", "end_only", "other_floor"])
async def test_cut_beam_noncontacts_do_not_create_undetermined_warnings(
    async_db_session, contact_project, case,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 3, .3, .6, 1.5, 0, .3)
    columns = [_member(floor, "COL", 1, 1, 3, x, 0, 1.5) for x in (0, 3)]
    dims = {"xy_gap": (3, 1, .2, 1.5, .66, .5),
            "z_gap": (3, 1, .2, 1.5, .65, .8),
            "end_only": (1, .3, .2, 3.5, 0, .5),
            "other_floor": (3, 1, .2, 1.5, .65, .5)}[case]
    slab = _member(floor, "SLB", *dims)
    if case == "other_floor":
        # 高さが同じ（どちらも 0）階どうしは重なり・接続を判定しない（2026-11-11 の守り）
        other_floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=0)
        async_db_session.add(other_floor)
        await async_db_session.flush()
        slab.floor_id = other_floor.id
    areas, breakdown = await _calculate(async_db_session, project, [beam, slab, *columns])
    assert areas[beam.id] == 3.0  # 底 .6＋側 2.4。両端は柱に接するので拾わない
    bd = breakdown[str(beam.id)]
    assert bd["undetermined_contacts"] == 0
    assert not any(c["other_id"] == str(slab.id) for c in bd["contacts"])


async def test_slab_cut_by_another_beam_deducts_only_the_remaining_band(
    async_db_session, contact_project,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 2, .3, .6, 1, 0, .3)
    slab = _member(floor, "SLB", 2, 1, .2, 1, .65, .5)
    # 小梁が床の半分を切る。切られた所に床は無いので、帯は残りの 1.0m×0.2m だけ。
    # 小梁の接続 1.0×0.6=0.6㎡ は 1.0㎡ 以下で引かない
    side_beam = _member(floor, "BEM", 1, .5, .6, .5, .4, .3)
    areas, breakdown = await _calculate(async_db_session, project, [beam, slab, side_beam])
    assert areas[beam.id] == 3.16  # 底 .6＋側 2.4＋両端 .36−帯 .2
    assert breakdown[str(beam.id)]["undetermined_contacts"] == 0
    # 床板の側の面で測った接続（ふつうの経路）には、代わりの経路の印は付かない
    assert breakdown[str(beam.id)]["marks_version"] == 2   # 印の版 2（2026-11-13: すき間の印）
    assert not any(c.get("outline_band") for c in breakdown[str(beam.id)]["contacts"])
    await Spatial.calculate_formwork_areas(async_db_session, project.id)
    scope = await project_calculation_scope(async_db_session, project)
    assert not any(i["member_id"] == str(beam.id) and i["code"] == "UNDETERMINED_CONTACT"
                   for i in scope["issues"])


# 2026-11-12（見張りの段 3・代わりの経路の印）: 計算の根拠に印の版が残り、床板の側の面で測った接続（ふつうの経路）には
# 床の外形の帯の印 outline_band が付かない（帯の経路は、床板の側に梁の面と同じ面が無い時だけ。数量は変えない）
async def test_reasons_carry_the_marks_version_and_normal_contacts_have_no_band_mark(async_db_session, contact_project):
    project, floor = contact_project
    beam = _member(floor, "GIR", 3, .3, .6, 1.5, 0, .3)
    slab = _member(floor, "SLB", 3, 1, .2, 1.5, .5, .5)   # y 0..1。梁に切られて、梁の面に床板の面がある
    areas, breakdown = await _calculate(async_db_session, project, [beam, slab])
    bd = breakdown[str(beam.id)]
    assert bd["marks_version"] == 2   # 印の版 2（2026-11-13: すき間の印）
    slab_contacts = [c for c in bd["contacts"] if c["other_id"] == str(slab.id)]
    assert slab_contacts and slab_contacts[0]["deduction_rule"] == "mlit_beam_slab_first"
    assert not any("outline_band" in c for c in bd["contacts"])


# 2026-11-12（計画の追記 7 の確認 I・岐阜薬科大学の B1×PG1A×S18A と同じ形）: 床板の梁にかかる所が全部、直交する
# 梁に切られていて、床板が梁の面に届いていない時は、床の外形の帯で引かない（梁どうしの接続で 1.0㎡ の判定）。
#   大梁 B（東西）x 0..6 / y 0..0.5 / z 0..1、直交する大梁 P（南北）x -0.325..0.325 / y -5..0.25 / z 0..1、
#   床板 S x -3..0.3 / y -3..0.25 / z 0.82..1（梁 B に 0.25 入る。梁 B にかかる x 0..0.3 は P の中）。
#   同じ種類は東西が先: B が先で P は B に切られる。P は床板 S より先で、S の x -0.325..0.3 を切る。
#   梁 B: 底 6×0.5=3.0、側面 6×1=6 が 2 面（-y の面の P の接続 0.325×1 と S の接続 0.3×0.18 は 1.0㎡ 以下で
#   引かない）、西の端 0.5×1 のうち P に接する 0.25×1 は拾わず 0.25、東の端 0.5 → 15.75
#   （直す前は床の外形の帯 0.3×0.18=0.054 を面積によらず引いて 15.70）
async def test_slab_fully_cut_by_a_crossing_beam_does_not_use_the_outline_band(
    async_db_session, contact_project,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 6, .5, 1, 3, .25, .5)
    crossing = _member(floor, "GIR", .65, 5.25, 1, 0, -2.375, .5)
    slab = _member(floor, "SLB", 3.3, 3.25, .18, -1.35, -1.375, .91)
    areas, breakdown = await _calculate(async_db_session, project, [beam, crossing, slab])
    assert areas[beam.id] == 15.75
    bd = breakdown[str(beam.id)]
    assert bd["undetermined_contacts"] == 0
    assert not any(c["other_id"] == str(slab.id) and c["deducted"]
                   and c.get("deduction_rule") != "mlit_edge_contact" for c in bd["contacts"])
    await Spatial.calculate_formwork_areas(async_db_session, project.id)
    scope = await project_calculation_scope(async_db_session, project)
    assert not any(i["member_id"] == str(beam.id) and i["code"] == "UNDETERMINED_CONTACT"
                   for i in scope["issues"])


async def test_internal_column_notch_deducts_only_original_beam_long_face(
    async_db_session, contact_project,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 3, .3, .6, 1.5, 0, .3)
    slab = _member(floor, "SLB", 3, 1, .2, 1.5, .65, .5)
    column = _member(floor, "COL", 1, 1, 3, 1.5, .55, 1.5)
    areas, breakdown = await _calculate(async_db_session, project, [beam, slab, column])
    # The notch takes .1*1 from the bottom. Two original long-face strips
    # contact the slab: (1+1)*.2. Its internal y=.05 face is not a slab joint.
    # 柱に切られてできた y=.05 の面は接続部なので拾わない（側面は南 3m と北 2m）
    assert areas[beam.id] == 3.76  # (3+2)*.6 + (.9-.1) - .4 + 空いた両端 .3*.6*2.
    bd = breakdown[str(beam.id)]
    contacts = [c for c in bd["contacts"] if c.get("deduction_rule") == "mlit_beam_slab_first"]
    assert sum(c["contact_area"] for c in contacts) == pytest.approx(.4)
    assert all(c["contact_plane"] == "y:0.15:1" for c in contacts)
    assert bd["undetermined_contacts"] == 0


async def test_small_contact_on_the_outer_face_of_an_l_shaped_wall_is_not_a_cut_face(
    async_db_session, contact_project,
):
    """不整形の部材の入隅の面は外接範囲の内側にあるが、切られた面ではない。1.0㎡ 以下は引かない。"""
    project, floor = contact_project
    db = async_db_session
    wall = _member(floor, "WAL", 3, 3, 3, 1.5, 1.5, 1.5)
    column = _member(floor, "COL", .3, .3, 3, 1.15, 1.15, 1.5)
    db.add_all([wall, column])
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await db.execute(text(
        "UPDATE members SET geometry = ST_GeomFromText('POLYGON((0 0,3 0,3 1,1 1,1 3,0 3,0 0))', ST_SRID(geometry)) "
        "WHERE id = :id"), {"id": wall.id})
    await db.commit()
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    _areas, breakdown = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    contacts = breakdown[str(wall.id)]["contacts"]
    assert any(c["other_id"] == str(column.id) for c in contacts)
    assert not any(c.get("deduction_rule") == "mlit_cut_face" for c in contacts)


async def test_slab_opening_away_from_the_edge_does_not_stop_the_band_deduction(
    async_db_session, contact_project,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 2, .3, .6, 1, 0, .3)
    slab = _member(floor, "SLB", 2, 1, .2, 1, .65, .5)
    opening = Opening(id=uuid4(), member_id=slab.id, type="OPN", width=.2, height=.2,
                      offset_x=.5, offset_z=0, shape="rect")
    areas, breakdown = await _calculate(async_db_session, project, [beam, slab, opening])
    assert areas[beam.id] == 2.96  # 底 .6＋側 2.4＋両端 .36−床の帯 2×.2
    assert not any(c["undetermined"] for c in breakdown[str(beam.id)]["contacts"])


@pytest.mark.parametrize("overlaps_column", [False, True], ids=["disjoint", "partial-shared"])
async def test_slab_polygon_and_column_rectangle_on_one_face_do_not_double_deduct(
    async_db_session, contact_project, overlaps_column,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 4, .3, 1, 2, 0, .5)
    column = _member(floor, "COL", 2, 1, 1, 1, .65, .5)
    slab = _member(floor, "SLB", 3 if overlaps_column else 2, 1, .2,
                   2.5 if overlaps_column else 3, .65, .9)
    areas, breakdown = await _calculate(async_db_session, project, [beam, column, slab])
    bd = breakdown[str(beam.id)]
    # The column merely touches the beam: a 2m² general deduction. The slab
    # adds its .4m² band beyond the column. It must never deduct that column region twice.
    # 床が柱に重なる形でも、重なる 1m×0.2m は 1 回だけ引くので同じ 2.4 になる。
    # 空いた両端 .3×1×2＝.6 を足す
    assert areas[beam.id] == 7.4
    assert bd["contact_deduction"] == 2.4
    assert not bd["undetermined_contacts"]
    slab_contacts = [c for c in bd["contacts"] if c["other_id"] == str(slab.id)]
    assert slab_contacts
    assert all(c["deducted"] for c in slab_contacts)


@pytest.mark.parametrize("swap", [False, True])
@pytest.mark.parametrize("beam_type", ["GIR", "BEM"])
async def test_equal_width_column_deducts_its_actual_side(
    async_db_session, contact_project, swap, beam_type,
):
    project, floor = contact_project
    col = _member(floor, "COL", .3, .3, 3, 0, 0, 1.5, swap=swap)
    beam = _member(floor, beam_type, 2, .3, .6, 1.15, 0, 2.7, swap=swap)
    areas, breakdown = await _calculate(async_db_session, project, [col, beam])
    assert areas[col.id] == 3.42  # 4*.3*3 - .3*.6
    assert areas[beam.id] == 3.18  # 内法入力の底面＋両側面＋空いた先端 .3*.6
    assert breakdown[str(col.id)]["contact_deduction"] == .18


@pytest.mark.parametrize("case,expected", [
    # 空いた両端 .18×2 を足す。end_only は片方の端に床が .3×.2 接するので .06 減る
    ("z_gap", 3.36), ("xy_gap", 3.36), ("partial_z", 3.16),
    ("partial_length", 3.16), ("end_only", 3.3),
])
async def test_beam_slab_requires_actual_lateral_contact(
    async_db_session, contact_project, case, expected,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 2, .3, .6, 1, 0, .3)
    dims = {
        "z_gap": (2, 1, .2, 1, .65, .8),
        "xy_gap": (2, 1, .2, 1, .66, .5),
        "partial_z": (2, 1, .2, 1, .65, .6),
        "partial_length": (1, 1, .2, .5, .65, .5),
        "end_only": (1, .3, .2, 2.5, 0, .5),
    }[case]
    slab = _member(floor, "SLB", *dims)
    areas, _ = await _calculate(async_db_session, project, [beam, slab])
    assert areas[beam.id] == expected


@pytest.mark.parametrize("case,expected", [
    ("z_gap", 3.6), ("partial_z", 3.51), ("unequal_width", 3.6),
    ("offset_equal_width", 3.6), ("crossing_other_floor", 3.6),
])
async def test_column_rule_is_limited_to_aligned_equal_width_contact(
    async_db_session, contact_project, case, expected,
):
    project, floor = contact_project
    col = _member(floor, "COL", .3, .3, 3, 0, 0, 1.5)
    beam = _member(floor, "GIR", 2, .3, .6, 1.15, 0, 2.7)
    if case == "z_gap":
        beam.pos_z = 3.4
    elif case == "partial_z":
        beam.pos_z = 3.0
    elif case == "unequal_width":
        beam.depth = .2
    elif case == "offset_equal_width":
        beam.pos_y = .05
    elif case == "crossing_other_floor":
        # 高さが同じ（どちらも 0）階どうしは判定しない（2026-11-11 の守り）
        other = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=0)
        async_db_session.add(other)
        await async_db_session.flush()
        beam.floor_id = other.id
    areas, _ = await _calculate(async_db_session, project, [col, beam])
    assert areas[col.id] == expected


async def test_overlapping_slabs_deduct_the_union_not_the_sum(
    async_db_session, contact_project,
):
    """種類が違う床板（SLB×SLA）は重なったまま残る。梁の面の帯の共通部分は一度だけ引く。"""
    project, floor = contact_project
    beam = _member(floor, "GIR", 2, .3, .6, 1, 0, .3)
    first = _member(floor, "SLB", 1.5, 1, .2, .75, .65, .5)
    second = _member(floor, "SLA", 1.5, 1, .2, 1.25, .65, .5)
    areas, breakdown = await _calculate(async_db_session, project, [beam, first, second])
    assert areas[beam.id] == 2.96  # 接続 .3+.3-.2=.4㎡。空いた両端 .36 を足す
    bd = breakdown[str(beam.id)]
    assert bd["contact_deduction"] == .4
    assert bd["overlap_removed_amount"] == .2
    rows = _contact_rows(bd, 1.0)
    _, matches, note = _contact_consistency(rows, bd["contact_deduction"], bd)
    assert matches is False  # 元の各接触面積を隠さず重複分の説明を返す。
    assert "和集合" in note
    assert all("1㎡免除の対象外" in r["judgement"] for r in rows if r["deducted"])


async def test_overlapping_slabs_of_one_type_keep_the_overlap_in_the_first_slab(
    async_db_session, contact_project,
):
    """同じ種類の床板の重なり x .5..1.5 は先（西）の床板に属する（基準 第2章第2節 4)・2026-11-11）。

    東の床板は x 1.5..2 に切られ、底面は .5×1=.5（西は 1.5×1=1.5。修正前は両方 1.5）。
    梁の帯は西 1.5×.2=.3 と東 .5×.2=.1 で重ならないので、控除行の合計 .4 が接続部控除と一致する。
    """
    project, floor = contact_project
    beam = _member(floor, "GIR", 2, .3, .6, 1, 0, .3)
    first = _member(floor, "SLB", 1.5, 1, .2, .75, .65, .5)
    second = _member(floor, "SLB", 1.5, 1, .2, 1.25, .65, .5)
    areas, breakdown = await _calculate(async_db_session, project, [beam, first, second])
    assert areas[beam.id] == 2.96
    assert areas[first.id] == 1.5
    assert areas[second.id] == .5
    bd = breakdown[str(beam.id)]
    assert bd["contact_deduction"] == .4
    assert bd["overlap_removed_amount"] == 0
    rows = _contact_rows(bd, 1.0)
    total, matches, _ = _contact_consistency(rows, bd["contact_deduction"], bd)
    assert matches is True and total == .4
    assert sorted(c["contact_area"] for c in bd["contacts"]
                  if c["deduction_rule"] == "mlit_beam_slab_first") == [.1, .3]


@pytest.mark.parametrize("mode,expected_beam,expected_slab", [
    # STANDARD の床板は底面だけ（基準 (4)2)）。外周の厚みが無いので、先側で引かれた接続が床に二重に現れない
    (CalculationMode.STANDARD, 4.0, 2.0),
    (CalculationMode.NET, 5.2, 4.4), (CalculationMode.DIFF, 5.2, 4.4),
])
async def test_later_part_is_not_deducted_again_in_standard_mode(
    async_db_session, contact_project, mode, expected_beam, expected_slab,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 2, .3, 1, 1, 0, .5)
    slab = _member(floor, "SLB", 2, 1, .6, 1, .65, .7)
    areas, breakdown = await _calculate(async_db_session, project, [beam, slab], mode)
    assert areas[beam.id] == expected_beam
    assert areas[slab.id] == expected_slab
    rows = _contact_rows(breakdown[str(slab.id)], 1.0)
    if mode == CalculationMode.STANDARD:
        assert any(c.get("deduction_rule") == "mlit_beam_slab_first" and c["deducted"]
                   for c in breakdown[str(beam.id)]["contacts"])
        assert breakdown[str(slab.id)]["contact_deduction"] == 0
    else:
        # 今回の訂正は積算STANDARDだけ。NET/DIFFの候補・面積契約を変えない。
        assert breakdown[str(beam.id)]["contacts"] == []
        assert len(rows) == 1 and rows[0]["deducted"]


async def test_contact_deduction_zero_is_saved_with_its_reason(
    async_db_session, contact_project,
):
    project, floor = contact_project
    col = _member(floor, "COL", .3, .3, 3, 0, 0, 1.5)
    col.formwork_area_sfcgal = 99
    beams = [
        _member(floor, "GIR", 2, .3, 3, x, 0, 1.5) for x in (-1.15, 1.15)
    ] + [
        _member(floor, "GIR", .3, 2, 3, 0, y, 1.5) for y in (-1.15, 1.15)
    ]
    areas, breakdown = await _calculate(async_db_session, project, [col, *beams])
    assert areas[col.id] == 0
    assert breakdown[str(col.id)]["contact_deduction"] == 3.6
    await Spatial.calculate_formwork_areas(async_db_session, project.id)
    assert (await async_db_session.execute(text(
        "SELECT formwork_area_sfcgal FROM members WHERE id=:id"), {"id": col.id})).scalar_one() == 0
    reason = (await async_db_session.execute(text("""
        SELECT output_value, input_values FROM calculation_reasons
        WHERE member_id=:id AND calculation_type='formwork_b'
    """), {"id": col.id})).one()
    assert reason.output_value == 0
    assert reason.input_values["contact_deduction"] == 3.6


async def test_column_equal_width_uses_the_existing_x_axis_tie_break(
    async_db_session, contact_project,
):
    project, floor = contact_project
    col = _member(floor, "COL", .3, .3, 3, 0, 0, 1.5)
    beam = _member(floor, "GIR", .3, .3, .6, .3, 0, 2.7)
    areas, _ = await _calculate(async_db_session, project, [col, beam])
    assert areas[col.id] == 3.42


@pytest.mark.parametrize("triangulated_member", ["beam", "slab"])
async def test_triangulated_equivalent_side_keeps_both_halves_of_the_rule(
    async_db_session, contact_project, triangulated_member,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 2, .3, 1, 1, 0, .5)
    slab = _member(floor, "SLB", 2, 1, .6, 1, .65, .7)
    await _calculate(async_db_session, project, [beam, slab])
    target = beam if triangulated_member == "beam" else slab
    await async_db_session.execute(text("""
        UPDATE members SET net_geometry = ST_Tesselate(net_geometry) WHERE id=:id
    """), {"id": target.id})
    await async_db_session.commit()
    shape = (await async_db_session.execute(text("""
        SELECT pg_temp.is_axis_aligned_box(solid_geometry) AS original_box,
               pg_temp.is_axis_aligned_box(net_geometry) AS net_box,
               (SELECT COUNT(*) FROM ST_Dump(net_geometry)) AS faces
        FROM members WHERE id=:id
    """), {"id": target.id})).one()
    assert shape.original_box and not shape.net_box and shape.faces > 6
    areas, breakdown = await Spatial.compute_formwork_breakdown(async_db_session, project.id)
    # Same physical boundary, different face representation. Verified opposing
    # planar unions enable the first-side rule and later-side exemption together.
    assert areas[beam.id] == 4.0
    assert areas[slab.id] == 2.0
    assert any(c.get("deduction_rule") == "mlit_beam_slab_first" and c["deducted"]
               for c in breakdown[str(beam.id)]["contacts"])
    assert all(breakdown[str(m.id)]["undetermined_contacts"] == 0 for m in (beam, slab))


async def test_old_algorithm_hash_recalculates_without_touching_frozen_quantities(
    async_db_session, contact_project,
):
    project, floor = contact_project
    beam = _member(floor, "GIR", 2, .3, .6, 1, 0, .3)
    slab = _member(floor, "SLB", 2, 1, .2, 1, .65, .5)
    locked = _member(floor, "COL", .3, .3, 3, 10, 0, 1.5)
    frozen = _member(floor, "COL", .3, .3, 3, 20, 0, 1.5)
    async_db_session.add_all([beam, slab, locked, frozen])
    await async_db_session.commit()
    await Spatial.run_optimized_pipeline(async_db_session, project.id, force_recalc=True)
    assert (await Spatial.check_cache_hit(async_db_session, project.id))["skip_calculation"]
    old_version = "geometry-v3-xy-z-boundary-snap-0.5mm-height-default-3m-cache-eligibility"
    for member in (beam, slab, locked, frozen):
        canonical = geometry_hash.geometry_hash_canonical(
            width=member.width, height=member.height, depth=member.depth,
            pos_x=member.pos_x, pos_y=member.pos_y, pos_z=member.pos_z,
            floor_elevation=0, member_type=member.type)
        old_hash = hashlib.sha256(canonical.replace(
            geometry_hash.GEOMETRY_ALGORITHM_VERSION, old_version, 1).encode()).hexdigest()
        await async_db_session.execute(text("""
            UPDATE members SET geometry_hash=:hash, formwork_area_sfcgal=99
            WHERE id=:id
        """), {"hash": old_hash, "id": member.id})
    await async_db_session.execute(text("""
        UPDATE members SET is_locked=true, formwork_area=77 WHERE id=:id
    """), {"id": locked.id})
    await async_db_session.execute(text("""
        UPDATE members SET is_locked_by_approval=true, formwork_area=88 WHERE id=:id
    """), {"id": frozen.id})
    protected_ids = [locked.id, frozen.id]
    before_reasons = (await async_db_session.execute(text("""
        SELECT id FROM calculation_reasons WHERE member_id = ANY(:ids) ORDER BY id
    """), {"ids": protected_ids})).scalars().all()
    await async_db_session.commit()
    assert not (await Spatial.check_cache_hit(async_db_session, project.id))["skip_calculation"]
    result = await Spatial.run_optimized_pipeline(async_db_session, project.id)
    assert not result.get("skipped")
    rows = (await async_db_session.execute(text("""
        SELECT id, formwork_area, formwork_area_sfcgal FROM members WHERE floor_id=:fid
    """), {"fid": floor.id})).all()
    saved = {r.id: r for r in rows}
    assert saved[beam.id].formwork_area_sfcgal == 2.96
    assert saved[locked.id].formwork_area == 77
    assert saved[frozen.id].formwork_area == 88
    assert saved[locked.id].formwork_area_sfcgal == 99
    assert saved[frozen.id].formwork_area_sfcgal == 99
    after_reasons = (await async_db_session.execute(text("""
        SELECT id FROM calculation_reasons WHERE member_id = ANY(:ids) ORDER BY id
    """), {"ids": protected_ids})).scalars().all()
    assert after_reasons == before_reasons


# 2026-11-21（優先表 C1 (3)・岐阜の 1 階の小梁 b70 と同じ形）: 交差する先の小梁（東西が先）が梁の高さの中を通り、
# 梁の長い側面に穴（内側の輪）を開ける。穴が先の部材の外形で説明できる時は、その面に載る床板との接続を
# 判定できない（引かずに知らせる）にせず、基準（通則(2)2)「梁と床板」は面積によらず引く）どおり引く。
#   梁 A（南北）x -0.175..0.175 / y 0..6 / z -0.7..0、先の小梁 B（東西）x -2..2 / y 2.85..3.15。
#   below: B z -0.6..-0.15（穴は床板の帯の下）、床板 x -2..2 / y 0..2 / z -0.15..0。
#     A: 底 0.35×6=2.1、側面 (6×0.7−穴 0.3×0.45)×2=8.13、両端 0.35×0.7×2=0.49、接続 2×0.15×2=0.6 → 10.12
#   through_band: B z -0.45..-0.05（床板の帯にかかる。床板も B に切られる）、床板 y 0..6。
#     側面 (4.2−0.3×0.4)×2=8.16、接続 (6×0.15−0.3×0.1)×2=1.74 → 2.1+8.16+0.49−1.74=9.01
@pytest.mark.parametrize("case,expected,deducted", [
    ("below", 10.12, .6), ("through_band", 9.01, 1.74),
])
async def test_slab_on_a_beam_face_with_a_hole_from_a_preceding_beam_is_deducted(
    async_db_session, contact_project, case, expected, deducted,
):
    project, floor = contact_project
    beam = _member(floor, "BEM", .35, 6, .7, 0, 3, -.35)
    crossing = {"below": _member(floor, "BEM", 4, .3, .45, 0, 3, -.375),
                "through_band": _member(floor, "BEM", 4, .3, .4, 0, 3, -.25)}[case]
    slab = {"below": _member(floor, "SLB", 4, 2, .15, 0, 1, -.075),
            "through_band": _member(floor, "SLB", 4, 6, .15, 0, 3, -.075)}[case]
    areas, breakdown = await _calculate(async_db_session, project, [beam, crossing, slab])
    bd = breakdown[str(beam.id)]
    assert bd["undetermined_contacts"] == 0
    # 長い側面の接続だけを見る（through_band は、梁の中の B に切られた端の面〈切られた面で拾わない〉に床板の元の形が
    # 接する行 mlit_edge_contact も出る。数量は下の全体の値で見る）
    slab_contacts = [c for c in bd["contacts"] if c["other_id"] == str(slab.id) and c["deducted"]
                     and c["deduction_rule"] != "mlit_edge_contact"]
    assert {c["deduction_rule"] for c in slab_contacts} == {"mlit_beam_slab_first"}
    assert sum(c["contact_area"] for c in slab_contacts) == pytest.approx(deducted)
    assert areas[beam.id] == pytest.approx(expected)


# 同じ形で、穴を開けた先の小梁が無くなった（消した）のに梁の削った形だけが残る時は、穴を先の部材で説明できない。
# 床板の接続は今までどおり判定できない（引かずに知らせる）。面積は見ない（相手の無い穴の内側の面も拾われる作り物の形）
async def test_hole_not_explained_by_a_preceding_member_stays_undetermined(async_db_session, contact_project):
    project, floor = contact_project
    beam = _member(floor, "BEM", .35, 6, .7, 0, 3, -.35)
    crossing = _member(floor, "BEM", 4, .3, .45, 0, 3, -.375)
    slab = _member(floor, "SLB", 4, 2, .15, 0, 1, -.075)
    await _calculate(async_db_session, project, [beam, crossing, slab])
    await async_db_session.execute(text("UPDATE members SET is_deleted = true WHERE id = :id"),
                                   {"id": crossing.id})
    await async_db_session.commit()
    _, breakdown = await Spatial.compute_formwork_breakdown(async_db_session, project.id)
    bd = breakdown[str(beam.id)]
    assert bd["undetermined_contacts"] == 2
    assert not any(c["other_id"] == str(slab.id) and c["deducted"] for c in bd["contacts"])
