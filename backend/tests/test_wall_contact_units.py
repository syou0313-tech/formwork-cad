"""壁の接触単位は三角片ではなく、同一壁面・同一相手。独立寸法で受入する。"""
from decimal import Decimal, ROUND_HALF_UP
from math import acos, cos, pi, sin, sqrt
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from shapely.geometry import Polygon, box
from sqlalchemy import text

from src.db.models import Floor, Member, Opening, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import CalculationMode
from src.services.opening_service import OpeningProcessingService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


def _two_places(value):
    return float(Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def circle_contact_oracle():
    """壁の片面6㎡と、中心(1.6,1.5)・r=.6の円のx<=2部分。製品helperは不使用。"""
    radius, center_x, center_z, cut_x = .6, 1.6, 1.5, 2.0
    polygon = Polygon([(center_x + radius*cos(2*pi*i/128), center_z + radius*sin(2*pi*i/128))
                       for i in range(128)])
    covered_opening = polygon.intersection(box(0, 0, 2, 3)).area
    x = cut_x - center_x
    uncovered_cap = radius**2 * acos(x/radius) - x*sqrt(radius**2-x**2)
    analytic_opening = pi*radius**2
    analytic_covered = analytic_opening-uncovered_cap
    gross = 31.2-2*polygon.area
    contact = 6-covered_opening
    return {
        "circle_segments": 128,
        "polygon_opening_area": polygon.area,
        "analytic_opening_area": analytic_opening,
        "polygon_contact_area": contact,
        "analytic_contact_area": 6-analytic_covered,
        "polygon_wall_gross": gross,
        "polygon_wall_net": gross-contact,
        "analytic_wall_net": 31.2-2*analytic_opening-(6-analytic_covered),
        "expected_saved_area": _two_places(gross-contact),
        "expected_saved_contact": _two_places(contact),
    }


async def _from_rows(rows, mode=CalculationMode.STANDARD):
    db = MagicMock()
    db.commit = AsyncMock()
    async def execute(query, params=None):
        result = MagicMock()
        result.all.return_value = []
        result.fetchall.return_value = []
        result.fetchone.return_value = SimpleNamespace(settings={})
        if query is sq.LIST_FLOORS_ORDERED:
            result.all.return_value = [(uuid4(), "1F")]
        elif query is sq.CALC_FACE_CONTACTS_ONE_FLOOR:
            result.all.return_value = rows
        return result
    db.execute = AsyncMock(side_effect=execute)
    return await Spatial.compute_formwork_breakdown(db, uuid4(), mode, edge_face_policy="include")


def _row(mid, other, index, area, contact, plane="y:max", kind="WAL"):
    return SimpleNamespace(member_id=mid, member_type=kind, face_idx=index, face_kind="side",
                           face_area=area, other_id=other, other_type="COL", contact_area=contact,
                           contact_method="sfcgal", contact_plane=plane)


@pytest.mark.parametrize("pieces", [[1.2], [.6, .6]])
@pytest.mark.parametrize("mode", [CalculationMode.STANDARD, CalculationMode.NET])
async def test_one_contact_is_independent_of_triangle_count(pieces, mode):
    mid, other = uuid4(), uuid4()
    areas, breakdown = await _from_rows([_row(mid, other, i, 2*c, c) for i, c in enumerate(pieces)], mode)
    assert areas[mid] == 1.2  # gross2.4 - 接触1.2
    assert breakdown[str(mid)]["contact_deduction"] == 1.2
    if mode == CalculationMode.STANDARD:
        assert all(c["contact_group_area"] == 1.2 for c in breakdown[str(mid)]["contacts"])
        assert all(c["contact_threshold_unit"] == "wall_plane_same_member" for c in breakdown[str(mid)]["contacts"])


@pytest.mark.parametrize("separate", ["other_member", "plane", "source_member"])
async def test_different_contact_units_do_not_combine_two_small_contacts(separate):
    mid, other = uuid4(), uuid4()
    first = _row(mid, other, 1, 1.2, .6)
    second = _row(uuid4() if separate == "source_member" else mid,
                  uuid4() if separate == "other_member" else other, 2, 1.2, .6,
                  "y:min" if separate == "plane" else "y:max")
    areas, breakdown = await _from_rows([first, second])
    assert sum(areas.values()) == pytest.approx(2.4)
    assert all(bd["contact_deduction"] == 0 for bd in breakdown.values())


@pytest.mark.parametrize("total,expected_deducted", [(.99, False), (1, False), (1.004, False),
                                                     (1.005, True), (1.01, True)])
async def test_rounding_is_applied_after_contact_pieces_are_summed(total, expected_deducted):
    mid, other = uuid4(), uuid4()
    rows = [_row(mid, other, i, 1.2, total/2) for i in range(2)]
    areas, breakdown = await _from_rows(rows)
    contacts = breakdown[str(mid)]["contacts"]
    assert all(c["deducted"] is expected_deducted for c in contacts)
    assert areas[mid] == _two_places(2.4-total if expected_deducted else 2.4)


async def test_duplicate_same_face_and_other_does_not_double_contact():
    mid, other = uuid4(), uuid4()
    row = _row(mid, other, 1, 2.4, 1.2)
    areas, breakdown = await _from_rows([row, row])
    assert areas[mid] == 1.2
    assert breakdown[str(mid)]["contact_deduction"] == 1.2
    assert len(breakdown[str(mid)]["contacts"]) == 1


async def test_polygon_union_includes_only_individually_qualified_contacts():
    mid = uuid4()
    qualified = _row(mid, uuid4(), 1, 3, 1.2)
    small = _row(mid, uuid4(), 1, 3, .6)
    qualified.contact_polygon = box(0, 0, 1.2, 1).__geo_interface__
    small.contact_polygon = box(.9, 0, 1.5, 1).__geo_interface__
    areas, breakdown = await _from_rows([qualified, small])
    # .6㎡の相手は独立して免除。重なり0.3㎡を含め、unionの対象へ入れない。
    assert areas[mid] == 1.8
    assert breakdown[str(mid)]["contact_deduction"] == 1.2
    assert breakdown[str(mid)]["overlap_removed_amount"] == 0
    assert [contact["deducted"] for contact in breakdown[str(mid)]["contacts"]] == [True, False]


async def test_unqualified_non_box_plane_keeps_existing_per_face_contract():
    mid, other = uuid4(), uuid4()
    areas, breakdown = await _from_rows([_row(mid, other, i, 1.2, .6, plane=None) for i in range(2)])
    assert areas[mid] == 2.4
    assert breakdown[str(mid)]["contact_deduction"] == 0


def test_circle_oracle_separates_geometry_approximation_from_quantity_rounding():
    oracle = circle_contact_oracle()
    # 128角形の円近似は0.01㎡の表示丸めより小さく、別々に評価する。
    assert abs(oracle["polygon_opening_area"]-oracle["analytic_opening_area"]) < .0005
    assert abs(oracle["polygon_contact_area"]-oracle["analytic_contact_area"]) < .0005
    assert abs(oracle["polygon_wall_net"]-oracle["analytic_wall_net"]) < .001
    assert oracle["expected_saved_area"] == 23.95
    assert oracle["expected_saved_contact"] == 4.99


async def test_old_and_prism_geometry_match_independent_wall_contact_oracle(async_db_session, test_organization):
    """旧3Dの細片数に依存した3.55㎡も、新経路の3.56㎡も採用せず4.99㎡を控除。"""
    db = async_db_session
    project = Project(id=uuid4(), organization_id=test_organization.id, name="Synthetic contact unit",
                      settings={"edge_face_policy": "include"})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1", width=5, height=3,
                  depth=.2, pos_x=2.5, pos_y=0, pos_z=1.5)
    column = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1", width=2, height=3,
                    depth=1.2, pos_x=1, pos_y=.7, pos_z=1.5)
    opening = Opening(id=uuid4(), member_id=wall.id, type="AW", name="O1", shape="circle",
                      diameter=1.2, width=1.2, height=1.2, area=pi*.6**2, offset_x=2.8, offset_z=.9)
    db.add_all([project, floor, wall, column, opening])
    await db.commit()
    await db.execute(text("SET statement_timeout='90s'"))
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await OpeningProcessingService.ensure_wkt_for_project(db, project.id)
    await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
    await db.execute(sq.CREATE_WALL_OPENING_DIFF_FUNC)
    # 実生成された開口位置を検証し、端点の向きによるoffset解釈をoracleへ混入させない。
    bounds = (await db.execute(text("SELECT ST_XMin(geometry),ST_XMax(geometry),ST_ZMin(geometry),ST_ZMax(geometry) "
                                    "FROM openings WHERE id=:id"), {"id": opening.id})).one()
    assert tuple(bounds) == pytest.approx((1, 2.2, .9, 2.1))
    oracle = circle_contact_oracle()
    results = []
    for expression in (
        "ST_3DDifference(ST_MakeSolid(m.solid_geometry),ST_MakeSolid(o.geometry))",
        "pg_temp.subtract_wall_openings(m.solid_geometry,ARRAY[o.geometry])",
    ):
        await db.execute(text(f"UPDATE members SET net_geometry=(SELECT {expression} FROM members m "
                              "JOIN openings o ON o.member_id=m.id WHERE m.id=:id) WHERE id=:id"), {"id": wall.id})
        areas, breakdown = await Spatial.compute_formwork_breakdown(db, project.id)
        bd = breakdown[str(wall.id)]
        assert areas[wall.id] == oracle["expected_saved_area"]
        assert bd["contact_deduction"] == oracle["expected_saved_contact"]
        assert bd["gross_faces_area"] == _two_places(oracle["polygon_wall_gross"])
        assert bd["bottom_formwork"]["net_area_m2"] == 0
        assert all(c["contact_threshold_unit"] == "wall_plane_same_member" for c in bd["contacts"])
        results.append((areas[wall.id], bd["contact_deduction"], bd["opening_reveal_excluded_area"]))
    assert results[0] == results[1]


async def test_qualified_columns_deduct_union_of_partial_triangle_coverage(async_db_session, test_organization):
    """柱ごとの資格判定後、同じ三角面を覆う領域は重複を除く。"""
    db = async_db_session
    project = Project(id=uuid4(), organization_id=test_organization.id, name="Synthetic wall contact union",
                      settings={"edge_face_policy": "include"})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1", width=5, height=3,
                  depth=.2, pos_x=2.5, pos_y=0, pos_z=1.5)
    columns = [Member(id=uuid4(), floor_id=floor.id, type="COL", name=f"C{index}", width=right-left,
                      height=3, depth=1.2, pos_x=(left+right)/2, pos_y=.7, pos_z=1.5)
               for index, (left, right) in enumerate(((0, 2), (1, 2.5)))]
    opening = Opening(id=uuid4(), member_id=wall.id, type="AW", name="O1", shape="circle",
                      diameter=1.2, width=1.2, height=1.2, area=pi*.6**2, offset_x=2.8, offset_z=.9)
    db.add_all([project, floor, wall, *columns, opening])
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await OpeningProcessingService.ensure_wkt_for_project(db, project.id)
    await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
    await db.execute(sq.CREATE_WALL_OPENING_DIFF_FUNC)
    await db.execute(text("""UPDATE members SET net_geometry=(
        SELECT pg_temp.subtract_wall_openings(m.solid_geometry,ARRAY[o.geometry])
        FROM members m JOIN openings o ON o.member_id=m.id WHERE m.id=:id) WHERE id=:id"""), {"id": wall.id})

    # 製品関数を使用せず、2つの資格済み矩形の和集合から円穴を除く。
    circle = Polygon([(1.6+.6*cos(2*pi*i/128), 1.5+.6*sin(2*pi*i/128)) for i in range(128)])
    first, second = box(0, 0, 2, 3), box(1, 0, 2.5, 3)
    assert first.difference(circle).area > 1
    assert second.difference(circle).area > 1
    expected_contact = first.union(second).difference(circle).area
    expected_net = 31.2-2*circle.area-expected_contact
    assert _two_places(expected_contact) == 6.37
    assert _two_places(expected_net) == 22.57

    areas, breakdown = await Spatial.compute_formwork_breakdown(db, project.id)
    bd = breakdown[str(wall.id)]
    assert bd["contact_deduction"] == _two_places(expected_contact)
    assert areas[wall.id] == _two_places(expected_net)
    assert bd["overlap_removed_amount"] > 0
    # 独立の接触相手の資格は別々に残し、unionを資格判定に混ぜない。
    assert {contact["other_id"] for contact in bd["contacts"]} == {str(column.id) for column in columns}
    assert all(contact["contact_group_area"] > 1 for contact in bd["contacts"])
