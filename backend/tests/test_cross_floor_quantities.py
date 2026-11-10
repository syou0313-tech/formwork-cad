"""別の階に登録した部材との重なり・接続（2026-11-11）。

立体は絶対座標（pos_z は階内の中心・floors.elevation を足す）なので、高さの違う階の部材とも
実際の形で減算・接触を判定する。基準に階で区切る定めは無い。案件の設定
cross_floor_contacts=false で従来の「同じ階の部材だけ」に戻せる。高さ（elevation）が同じ階
どうしは、全部の階が同じ高さの帯に積み重なる未設定の案件で誤った控除を生むので、設定によらず
互いに相手にせず、確定前の確認（FLOORS_SHARE_ELEVATION）に出す。

期待値は寸法からの手計算。1F は高さ 0、2F は高さ 3.5。
  壁 W1（1F）: x 0..6, y -0.1..0.1, z 0..3.5（階高いっぱいに入力）
  大梁 G1（2F）: x 0..6, y -0.2..0.2, z 2.8..3.5（2F の床の下に下がる梁。pos_z = -0.35）
  壁 W2（1F）: x 0..6, y 9.9..10.1, z 0..3.35（2F の床板の下端まで）
  床板 S1（2F）: x 0..6, y 8..12, z 3.35..3.5（pos_z = -0.075）
"""
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import CalculationMode
from src.services.calculation_scope_review import project_calculation_scope
from src.services.calculation_staleness import mark_stale
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


async def _project(db, organization, user, *, settings=None, upper_elevation=3.5):
    project = Project(id=uuid4(), name="階をまたぐ重なり", organization_id=organization.id,
                      created_by=user.id, settings=settings or {})
    lower = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    upper = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=upper_elevation)
    db.add_all([project, lower, upper])
    await db.flush()
    return project, lower, upper


def _member(floor, kind, width, depth, height, x, y, z, name):
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind,
                  width=width, depth=depth, height=height, pos_x=x, pos_y=y, pos_z=z,
                  is_confirmed=True)


def _wall_under_beam(lower, upper, beam_z=-0.35):
    return (_member(lower, "WAL", 6, .2, 3.5, 3, 0, 1.75, "W1"),
            _member(upper, "GIR", 6, .4, .7, 3, 0, beam_z, "G1"))


def _slab_on_wall(lower, upper):
    return (_member(lower, "WAL", 6, .2, 3.35, 3, 10, 1.675, "W2"),
            _member(upper, "SLB", 6, 4, .15, 3, 10, -0.075, "S1"))


async def _calculate(db, project, members, mode=CalculationMode.STANDARD):
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, mode)


async def _net_volume(db, member_id) -> float:
    return float((await db.execute(text(
        "SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"), {"id": member_id})).scalar_one())


async def test_wall_is_measured_to_the_bottom_of_a_beam_registered_on_the_upper_floor(
    async_db_session, test_organization, test_user,
):
    """壁（1F）は 2F に登録した大梁の下端 2.8 までで、梁の底は壁に載る 6×0.2=1.2㎡ を引く。

    W1 = 両面 6×2.8×2 + 両端 0.2×2.8×2 = 34.72（修正前は 3.5 まで数えて 43.4。差 8.68）
    G1 = 底 6×0.4 − 壁 1.2（1.0㎡ 超・通則(2)1)）+ 両側 6×0.7×2 + 両端 0.4×0.7×2 = 10.16
    体積 W1 = 6×0.2×2.8 = 3.36（元の 4.2 から重なり 0.84 を梁に寄せる）
    """
    db = async_db_session
    project, lower, upper = await _project(db, test_organization, test_user)
    wall, beam = _wall_under_beam(lower, upper)
    areas, breakdown = await _calculate(db, project, [wall, beam])
    assert areas[wall.id] == pytest.approx(34.72)
    assert areas[beam.id] == pytest.approx(10.16)
    assert breakdown[str(beam.id)]["bottom_formwork"]["net_area_m2"] == pytest.approx(1.2)
    assert any(c["other_id"] == str(wall.id) and c["contact_area"] == pytest.approx(1.2) and c["deducted"]
               for c in breakdown[str(beam.id)]["contacts"])
    assert await _net_volume(db, wall.id) == pytest.approx(3.36)
    assert await _net_volume(db, beam.id) == pytest.approx(1.68)
    # 体積の根拠: 相手の梁はその階（2F）の高さで作り直して照合し、10 進の体積を残す
    evidence = (await db.execute(text("""
        SELECT input_values FROM calculation_reasons
        WHERE member_id=:id AND calculation_type='geometry_volume_before_openings'
    """), {"id": wall.id})).scalar_one()
    assert Decimal(evidence["gross_solid_volume_exact_m3"]) == Decimal("4.2")
    assert Decimal(evidence["remaining_volume_before_openings_exact_m3"]) == Decimal("3.36")
    assert Decimal(evidence["exact_coordinate_grid_m"]) == Decimal("0.0005")


async def test_slab_on_a_lower_floor_wall_deducts_the_connection_over_one_square_metre(
    async_db_session, test_organization, test_user,
):
    """2F の床板 S1 が 1F の壁 W2 に載る。床板の底は 6×4=24 から壁の上端 6×0.2=1.2㎡ を引いて 22.8。

    W2 = 両面 6×3.35×2 + 両端 0.2×3.35×2 = 41.54（床板とは上端で接するだけ）
    修正前は別の階の壁を見ず、床板は 24。
    """
    db = async_db_session
    project, lower, upper = await _project(db, test_organization, test_user)
    wall, slab = _slab_on_wall(lower, upper)
    areas, breakdown = await _calculate(db, project, [wall, slab])
    assert areas[slab.id] == pytest.approx(22.8)
    assert breakdown[str(slab.id)]["bottom_formwork"]["net_area_m2"] == pytest.approx(22.8)
    assert areas[wall.id] == pytest.approx(41.54)


async def test_cross_floor_contacts_false_restores_the_floor_scoped_result(
    async_db_session, test_organization, test_user,
):
    """設定 cross_floor_contacts=false は従来どおり同じ階だけ: W1 = 6×3.5×2 + 0.2×3.5×2 = 43.4、
    G1 = 2.4 + 8.4 + 0.56 = 11.36、S1 = 24、W1 の体積 4.2。"""
    db = async_db_session
    project, lower, upper = await _project(
        db, test_organization, test_user, settings={"cross_floor_contacts": False})
    wall, beam = _wall_under_beam(lower, upper)
    wall2, slab = _slab_on_wall(lower, upper)
    areas, _ = await _calculate(db, project, [wall, beam, wall2, slab])
    assert areas[wall.id] == pytest.approx(43.4)
    assert areas[beam.id] == pytest.approx(11.36)
    assert areas[slab.id] == pytest.approx(24.0)
    assert await _net_volume(db, wall.id) == pytest.approx(4.2)
    await Spatial.calculate_formwork_areas(db, project.id)
    scope = await project_calculation_scope(db, project)
    assert not any(i["code"] == "FLOORS_SHARE_ELEVATION" for i in scope["issues"])
    assert scope["floors_share_elevation"] == []


async def test_floors_with_the_same_elevation_never_interact_and_are_reported(
    async_db_session, test_organization, test_user,
):
    """高さが未設定（どちらも 0）の 2 階。2F の梁を絶対の高さ（pos_z 3.15 → z 2.8..3.5）で入れると
    壁と重なるが、高さが同じ階どうしは判定しない（積み重なった階で誤って引かない）。
    W1 = 43.4・G1 = 11.36（同じ階だけの結果と同じ）。確定前の確認に FLOORS_SHARE_ELEVATION を出す。
    """
    db = async_db_session
    project, lower, upper = await _project(db, test_organization, test_user, upper_elevation=0)
    wall, beam = _wall_under_beam(lower, upper, beam_z=3.15)
    areas, _ = await _calculate(db, project, [wall, beam])
    assert areas[wall.id] == pytest.approx(43.4)
    assert areas[beam.id] == pytest.approx(11.36)
    assert await _net_volume(db, wall.id) == pytest.approx(4.2)
    await Spatial.calculate_formwork_areas(db, project.id)
    scope = await project_calculation_scope(db, project)
    issues = [i for i in scope["issues"] if i["code"] == "FLOORS_SHARE_ELEVATION"]
    assert len(issues) == 1
    assert issues[0]["level"] == "review" and issues[0]["member_id"] is None
    assert issues[0]["message_ja"] == "階の高さが同じ階があります。これらの階どうしは重なりの判定から外しました"
    assert "1F・2F（高さ 0.000m）" in issues[0]["hint_ja"]
    assert scope["summary"]["requires_scope_review"] is True
    # 積算準備の「高さが同じ階があります」と同じ判定の一覧（指紋の外）
    assert scope["floors_share_elevation"] == [
        {"id": str(lower.id), "name": "1F", "elevation": 0.0},
        {"id": str(upper.id), "name": "2F", "elevation": 0.0}]


async def test_one_floor_queries_join_to_the_whole_project_query(
    async_db_session, test_organization, test_user,
):
    """階ごとの面の接触（積算の経路）を全部の階について連結すると、案件まるごとの版と行として一致する。

    別の階の相手（梁・壁・床板）は scope_members が持ち、梁と床板の先側の規則に要る相手の面も作る。
    """
    db = async_db_session
    project, lower, upper = await _project(db, test_organization, test_user)
    members = [*_wall_under_beam(lower, upper), *_slab_on_wall(lower, upper),
               _member(upper, "GIR", .4, 4, .7, .2, 10, -0.35, "G2")]
    await _calculate(db, project, members)

    def key(row):
        return (str(row.member_id), row.face_kind, round(float(row.face_area), 9),
                str(row.other_id), None if row.contact_area is None else round(float(row.contact_area), 9),
                row.deduction_rule, row.is_edge_face, row.is_excluded_bottom, row.contact_method)

    whole = sorted(map(key, (await db.execute(sq.CALC_FACE_CONTACTS, {
        "project_id": str(project.id), "cross_floor": True})).all()))
    joined = []
    for floor in (lower, upper):
        joined += map(key, (await db.execute(sq.CALC_FACE_CONTACTS_ONE_FLOOR, {
            "project_id": str(project.id), "floor_id": str(floor.id),
            "include_mlit_contacts": True, "cross_floor": True})).all())
    assert whole and sorted(joined) == whole
    assert any(r[0] == str(members[1].id) and r[3] == str(members[0].id) for r in whole), \
        "別の階の壁が梁の底の相手に出ていない（試験が空振りしている）"


async def test_background_refresh_follows_the_upper_floor_beam(
    async_db_session, test_organization, test_user,
):
    """編集直後の形状の作り直し（refresh_cluster_geometry）も別の階の相手を見る。

    梁の高さを 0.7 → 0.5 に直すと下端は 3.0。壁の形は 6×0.2×3.0 = 3.6m³ になる。
    """
    db = async_db_session
    project, lower, upper = await _project(db, test_organization, test_user)
    wall, beam = _wall_under_beam(lower, upper)
    await _calculate(db, project, [wall, beam])
    assert await _net_volume(db, wall.id) == pytest.approx(3.36)
    await db.execute(text("UPDATE members SET height=0.5, pos_z=-0.25 WHERE id=:id"), {"id": beam.id})
    await mark_stale(db, project.id, "部材の更新")
    await db.commit()
    result = await Spatial.refresh_cluster_geometry(db, project.id, {beam.id})
    assert result["status"] == "success"
    assert await _net_volume(db, wall.id) == pytest.approx(3.6)
