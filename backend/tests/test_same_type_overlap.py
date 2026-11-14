"""同じ種類の壁・床板どうしの重なりを、先の部材にだけ数える（2026-11-11）。

基準 第4編第2章第2節 4)「互いに接続する壁の部分は、原則としてさきに計測・計算した部分に属する」。
どちらが先かの定めは基準に無いので、既定は東西方向に長い部材が先（梁と同じ順序キー）、
案件の設定 same_type_order='ns_first' で南北方向に長い部材を先にできる。

期待値は寸法からの手計算（製品コードを使わない）。壁は側面と、空いている端の面を拾う
（基準 (5)2)・通則(2)1)）。接している面は 1 か所（面×相手）1.0㎡ 以下なら引かない。
先の部材に切られてできた面は接続部そのもので、面積によらず拾わない（mlit_cut_face）。
床板は底面だけ（(4)2)）。
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.calculation_constants import (
    CalculationMode,
    SAME_TYPE_ORDERED_TYPES,
    geometry_option_params,
    resolve_cross_floor,
    resolve_same_type_order,
)
from src.services.calculation_scope_review import project_calculation_scope
from src.services.calculation_staleness import QUANTITY_SETTING_KEYS, stale_reason_for_settings
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


async def _project(db, organization, user, settings=None):
    project = Project(id=uuid4(), name="同じ種類の重なり", organization_id=organization.id,
                      created_by=user.id, settings=settings or {})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    return project, floor


def _member(floor, kind, width, depth, height, x, y, z, name=None):
    """width は X（東西）の幅、depth は Y（南北）の幅、pos_z は階内の中心。"""
    return Member(id=uuid4(), floor_id=floor.id, name=name or f"{kind}-{uuid4().hex[:6]}",
                  type=kind, width=width, depth=depth, height=height,
                  pos_x=x, pos_y=y, pos_z=z, is_confirmed=True)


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


def test_walls_and_slabs_are_ordered_with_beams():
    # BSE は底盤の印の床板の順序の区分（2026-11-12）。底盤どうしも位置の順で重なりを先の部材に寄せる
    assert {"WAL", "SLB", "HRW", "SLA", "DOM", "FGB", "GIR", "BEM", "BSE"} == set(SAME_TYPE_ORDERED_TYPES)


@pytest.mark.parametrize("raw,expected", [
    (None, "ew_first"), ("ew_first", "ew_first"), ("ns_first", "ns_first"),
    ("NS_FIRST", "ew_first"), (1, "ew_first"), ("", "ew_first"),
])
def test_resolve_same_type_order_defaults_to_east_west_first(raw, expected):
    settings = {} if raw is None else {"same_type_order": raw}
    assert resolve_same_type_order(settings) == expected
    assert resolve_same_type_order(None) == "ew_first"


@pytest.mark.parametrize("raw,expected", [
    (None, True), (True, True), (False, False), ("false", True), (0, True), ([], True),
])
def test_resolve_cross_floor_is_on_unless_explicitly_false(raw, expected):
    settings = {} if raw is None else {"cross_floor_contacts": raw}
    assert resolve_cross_floor(settings) is expected
    # 2026-11-11 の後の段で構造の種類・基礎梁と柱のバインド変数が加わった（既定はラーメン構造・柱を通す）
    assert geometry_option_params(settings) == {"ns_first": False, "cross_floor": expected,
                                                "wall_structure": False, "column_through": True}


@pytest.mark.parametrize("key,value,label", [
    ("same_type_order", "ns_first", "同じ種類の部材が交わる所の順序"),
    ("cross_floor_contacts", False, "別の階の部材との重なりの判定"),
])
def test_option_change_marks_quantities_stale(key, value, label):
    assert key in QUANTITY_SETTING_KEYS
    assert label in stale_reason_for_settings({}, {key: value})
    assert stale_reason_for_settings({key: value}, {key: value}) is None


async def test_t_junction_overlap_belongs_to_the_east_west_wall(
    async_db_session, test_organization, test_user,
):
    """T 字。南北の壁 W2 を通る壁 W1 の芯（y=0）まで入力した重なり 0.2×0.1×3 を W1 だけが持つ。

    W1: x -3..3, y -0.1..0.1, z 0..3（東西に長い＝先）。W2: x -0.1..0.1, y 0..4, z 0..3。
    W1 = 南 6×3 + 北 6×3 + 両端 0.2×3×2 = 37.2（北面に W2 が 0.2×3=0.6 接するが 1.0㎡ 以下で引かない）
    W2 は y 0.1..4（内法 3.9）: 西 3.9×3 + 東 3.9×3 + 北端 0.6 + 南端（W1 に切られた面）0 = 24.0
      （修正前は W2 も芯まで数えて 4×3×2 + 0.6 = 24.6。差 0.6 = 2 面 × 0.1 × 3）
    体積 W1 = 6×0.2×3 = 3.6、W2 = 0.2×3.9×3 = 2.34
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    w1 = _member(floor, "WAL", 6, .2, 3, 0, 0, 1.5, "W1")
    w2 = _member(floor, "WAL", .2, 4, 3, 0, 2, 1.5, "W2")
    areas, breakdown = await _calculate(db, project, [w1, w2])
    assert areas[w1.id] == pytest.approx(37.2)
    assert areas[w2.id] == pytest.approx(24.0)
    assert await _net_volume(db, w1.id) == pytest.approx(3.6)
    assert await _net_volume(db, w2.id) == pytest.approx(2.34)
    assert any(c["other_id"] == str(w1.id) and c["deduction_rule"] == "mlit_cut_face" and c["deducted"]
               for c in breakdown[str(w2.id)]["contacts"])
    # 確定前の確認: 引いた向き（W2 から W1）だけを内部重複の候補に載せ、同じ順位の未処理には出さない
    await Spatial.calculate_formwork_areas(db, project.id)
    scope = await project_calculation_scope(db, project)
    general = {i["member_id"] for i in scope["issues"] if i["code"] == "GENERAL_BOOLEAN_OVERLAP"}
    assert general == {str(w2.id)}
    assert not any(i["code"] == "SAME_PRIORITY_OVERLAP" for i in scope["issues"])


async def test_t_junction_north_south_first_moves_the_overlap(
    async_db_session, test_organization, test_user,
):
    """同じ T 字で same_type_order='ns_first'。重なり（体積）は南北の W2 が持ち、W1 に切り欠きができる。

    型枠は v18（差し込み・2026-11-14）で既定の向きと同じ値になる。W2 は W1 の元の外形の中で終わる差し込みなので:
    W1 = 南 18 + 北 18（切り欠き 0.2×3=0.6 は取り合い 1.0㎡ 以下なので面に戻す）+ 両端 1.2
         + 切り欠きの奥と両脇（W2 に切られた面）0 = 37.2（v17 までは切り欠きを引いて 36.6）
    W2 = 西 3.9×3 + 東 3.9×3（W1 の外形の中の 0.1×3×2 は数えない）+ 北端 0.6 + 南端（W1 の中）0 = 24.0（v17 までは 24.6）
    合計は既定の向きと同じ 61.2。体積は変わらない: W1 = 3.6−0.06 = 3.54、W2 = 2.4
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, {"same_type_order": "ns_first"})
    w1 = _member(floor, "WAL", 6, .2, 3, 0, 0, 1.5, "W1")
    w2 = _member(floor, "WAL", .2, 4, 3, 0, 2, 1.5, "W2")
    areas, _ = await _calculate(db, project, [w1, w2])
    assert areas[w1.id] == pytest.approx(37.2)
    assert areas[w2.id] == pytest.approx(24.0)
    assert areas[w1.id] + areas[w2.id] == pytest.approx(37.2 + 24.0)
    assert await _net_volume(db, w1.id) == pytest.approx(3.54)
    assert await _net_volume(db, w2.id) == pytest.approx(2.4)
    await Spatial.calculate_formwork_areas(db, project.id)
    scope = await project_calculation_scope(db, project)
    general = {i["member_id"] for i in scope["issues"] if i["code"] == "GENERAL_BOOLEAN_OVERLAP"}
    assert general == {str(w1.id)}


async def test_l_corner_entered_to_centerlines(async_db_session, test_organization, test_user):
    """L 字。両方の壁を相手の芯まで入力し、重なる 0.1×0.1×3 を東西の W1 だけが持つ。

    W1: x 0..5, y -0.1..0.1。W2: x -0.1..0.1, y 0..5。どちらも高さ 3。
    W1 = 南 15 + 北 15（W2 に 0.1×3=0.3 接する・引かない）+ 東端 0.6
         + 西端 0.6 のうち W2 に接する 0.3 を除いた 0.3 = 30.9
    W2 = 西 5×3=15 + 東 x=0.1 の 4.9×3=14.7 + 北端 0.6 + 南端 x -0.1..0 の 0.1×3=0.3
         + W1 に切られた 2 面（x=0 と y=0.1・各 0.1×3）0 = 30.6（修正前 30.9）
    体積 W2 = 0.2×5×3 − 0.1×0.1×3 = 2.97
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    w1 = _member(floor, "WAL", 5, .2, 3, 2.5, 0, 1.5, "W1")
    w2 = _member(floor, "WAL", .2, 5, 3, 0, 2.5, 1.5, "W2")
    areas, _ = await _calculate(db, project, [w1, w2])
    assert areas[w1.id] == pytest.approx(30.9)
    assert areas[w2.id] == pytest.approx(30.6)
    assert await _net_volume(db, w1.id) == pytest.approx(3.0)
    assert await _net_volume(db, w2.id) == pytest.approx(2.97)


async def test_cross_junction_splits_the_later_wall(async_db_session, test_organization, test_user):
    """十字。交わる 0.2×0.2×3 を東西の W1 が持ち、南北の W2 は 2 本に分かれる。

    W1: x -3..3, y -0.1..0.1。W2: x -0.1..0.1, y -3..3。どちらも高さ 3。
    W1 = 南 18 + 北 18（W2 に各 0.2×3=0.6 接する・引かない）+ 両端 1.2 = 37.2
    W2 = 2 本 × (西 2.9×3 + 東 2.9×3 + 外の端 0.6 + W1 に切られた端 0) = 36.0（修正前 37.2）
    体積 W2 = 2×0.2×2.9×3 = 3.48
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    w1 = _member(floor, "WAL", 6, .2, 3, 0, 0, 1.5, "W1")
    w2 = _member(floor, "WAL", .2, 6, 3, 0, 0, 1.5, "W2")
    areas, _ = await _calculate(db, project, [w1, w2])
    assert areas[w1.id] == pytest.approx(37.2)
    assert areas[w2.id] == pytest.approx(36.0)
    assert await _net_volume(db, w2.id) == pytest.approx(3.48)


async def test_overlapping_slabs_count_the_overlap_once(async_db_session, test_organization, test_user):
    """床板どうしが x 3..4 で重なる。重なりは西の S1 に属し、底面の合計は外形の 7×3=21。

    S1: x 0..4, y 0..3, 厚さ 0.2。S2: x 3..7, y 0..3（どちらも東西に長い。南の位置が同じなので
    西の S1 が先）。S1 = 4×3 = 12、S2 = 3×3 = 9（修正前は 12＋12＝24）。体積 S2 = 3×3×0.2 = 1.8
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    s1 = _member(floor, "SLB", 4, 3, .2, 2, 1.5, 2.9, "S1")
    s2 = _member(floor, "SLB", 4, 3, .2, 5, 1.5, 2.9, "S2")
    areas, breakdown = await _calculate(db, project, [s1, s2])
    assert areas[s1.id] == pytest.approx(12.0)
    assert areas[s2.id] == pytest.approx(9.0)
    assert breakdown[str(s2.id)]["bottom_formwork"]["net_area_m2"] == pytest.approx(9.0)
    assert await _net_volume(db, s1.id) == pytest.approx(2.4)
    assert await _net_volume(db, s2.id) == pytest.approx(1.8)


async def test_slab_and_earth_slab_keep_the_explicit_review(async_db_session, test_organization, test_user):
    """種類が違う同じ順位の組（床板×土間）は順序を付けず、確定前の確認に出す（従来どおり）。"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    slab = _member(floor, "SLB", 4, 3, .2, 2, 1.5, 2.9, "S1")
    earth = _member(floor, "DOM", 4, 3, .2, 5, 1.5, 2.9, "D1")
    await _calculate(db, project, [slab, earth])
    assert await _net_volume(db, slab.id) == pytest.approx(2.4)
    assert await _net_volume(db, earth.id) == pytest.approx(2.4)
    await Spatial.calculate_formwork_areas(db, project.id)
    scope = await project_calculation_scope(db, project)
    same = {i["member_id"] for i in scope["issues"] if i["code"] == "SAME_PRIORITY_OVERLAP"}
    assert same == {str(slab.id), str(earth.id)}
