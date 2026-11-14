"""底盤を、区分の順序で基礎として計る（2026-11-12・計画の追記 6 の確認 F2）。

基準 第4編第2章第2節 2)「各部分の計測・計算は、第１章第２節の躯体の区分の順序に従い」、
第1章第2節(1)4) 底盤（基礎スラブ）は基礎の区分。壁式構造の壁は「基礎上面から屋上床板上面までの垂直材」
（第1章第2節(5)・第2章第2節 3)）なので、底盤は壁より先に計る。基礎柱は「独立基礎上面から基礎梁上面まで」で
底盤の厚みを通り、底盤は「柱との取合部分の底盤の欠除はない」（(1)4)①）ので、どちらの構造でも柱のあと。

製品の底盤は、床板（SLB・SLA）の底面の扱い bottom_face_policy='base'（積算準備の「底盤として扱う」）。
「計上しない」（'exclude'）は底面を外すだけで、順序は床板のまま。取込は地盤の上の床（土間・耐圧盤・基礎スラブを
区別しない）すべてに 'exclude' を付けるので、土間を基礎の順序にしない（2026-11-12 のレビューの指摘）。
壁式構造の「壁と床板の接続」（面積によらず引く）は底盤に当てない（底盤は床板ではない。1.0㎡ の判定）。

期待値は手計算（各試験の説明文に式を書く。製品のコードを使わない）。照合用の排水処理棟の独立の手計算は
docs/verification/completion-condition-1/handcalc_general.py。
"""
from itertools import product
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.api import members as members_api
from src.db.models import Floor, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import (
    PRIORITY_MAP,
    CalculationMode,
    member_cuts,
    member_order_kind,
    member_precedes,
)
from src.services.calculation_scope_review import project_calculation_scope
from src.services.calculation_staleness import mark_stale
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

RAHMEN = {}
WALL = {"structure_type": "wall"}


async def _project(db, organization, user, settings=None):
    project = Project(id=uuid4(), name="底盤の順序", organization_id=organization.id,
                      created_by=user.id, settings=settings or {})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    return project, floor


def _member(floor, kind, width, depth, height, x, y, z, name, policy=None):
    """width は X（東西）、depth は Y（南北）、pos_z は階内の中心。policy は底面の扱い"""
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind, width=width, depth=depth,
                  height=height, pos_x=x, pos_y=y, pos_z=z, is_confirmed=True, bottom_face_policy=policy)


async def _calculate(db, project, members, path="batch"):
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    if path == "batch":
        await Spatial.calculate_net_geometries_batch(db, project.id)
    else:
        await Spatial.calculate_net_geometries_optimized(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)


async def _volume(db, member_id) -> float:
    return float((await db.execute(text(
        "SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"), {"id": member_id})).scalar_one())


# ---------------------------------------------------------------------------------------------
# 順序の区分と順序の表
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("member_type,policy,expected", [
    ("SLB", "base", "BSE"), ("SLA", "base", "BSE"),
    # 「計上しない」は底面を外すだけで、順序は床板のまま（取込の地盤の上の床・土間）
    ("SLB", "exclude", "SLB"), ("SLA", "exclude", "SLA"),
    ("SLB", None, "SLB"), ("SLB", "include", "SLB"),
    # 底盤は床板だけ（土間・基礎梁などは種類のまま）
    ("DOM", "base", "DOM"), ("FGB", "base", "FGB"), ("FGB", "include", "FGB"), ("WAL", None, "WAL"),
])
def test_member_order_kind(member_type, policy, expected):
    assert member_order_kind(member_type, policy) == expected


async def test_sql_order_kind_matches_python(async_db_session):
    """SQL の順序の区分の式（member_order_kind_sql）は Python と全組で一致する"""
    types = list(PRIORITY_MAP)
    policies = (None, "exclude", "include", "base")
    values = ", ".join(f"('{t}', {('NULL' if p is None else repr(p))}::varchar)"
                       for t, p in product(types, policies))
    rows = (await async_db_session.execute(text(f"""
        SELECT m.type, m.bottom_face_policy, {sq.member_order_kind_sql('m')} AS kind
        FROM (VALUES {values}) AS m(type, bottom_face_policy)
    """))).all()
    assert len(rows) == len(types) * len(policies)
    for member_type, policy, kind in rows:
        assert kind == member_order_kind(member_type, policy), (member_type, policy)


@pytest.mark.parametrize("settings", [RAHMEN, WALL])
def test_base_slab_order_follows_the_standard(settings):
    """どちらの構造でも 基礎・基礎梁 → 柱 → 底盤 → 梁・床板（・壁）。底盤は柱で切らず、柱も底盤で切らない"""
    assert member_cuts("FND", "BSE", settings) and member_cuts("FGB", "BSE", settings)
    assert member_precedes("COL", "BSE", settings)
    assert not member_cuts("COL", "BSE", settings)  # 底盤は柱を欠除しない（(1)4)①）
    assert not member_cuts("BSE", "COL", settings)  # 基礎柱は底盤の厚みを通る
    for late in ("GIR", "BEM", "SLB", "SLA", "DOM", "WAL", "HRW"):
        assert member_cuts("BSE", late, settings), late
    # 「計上しない」の床板（種類 SLB のまま）は今までどおり（壁式構造では壁のあと、ラーメン構造では梁のあと）
    if settings == WALL:
        assert member_cuts("WAL", "SLB", settings) and not member_cuts("SLB", "WAL", settings)
    else:
        assert member_cuts("GIR", "SLB", settings) and member_cuts("SLB", "WAL", settings)


@pytest.mark.parametrize("settings", [RAHMEN, WALL])
def test_priority_chain_has_the_base_slab(settings):
    """減算チェーン: 底盤を引く相手と、底盤から引かれる種類"""
    chain = dict(sq.build_priority_chain(settings))
    assert "BSE" in chain["WAL"] and "BSE" in chain["GIR"] and "BSE" in chain["SLB"]
    assert "COL" not in chain["BSE"] and "BSE" not in chain.get("COL", [])
    assert {"FND", "FGB"} <= set(chain["BSE"])
    assert "BSE" in chain["BSE"]  # 底盤どうしは位置の順
    if settings == WALL:
        assert not {"WAL", "HRW", "SLB"} & set(chain["BSE"])


def test_base_slab_policy_refreshes_the_shapes_after_an_edit():
    """底盤を選ぶと隣の壁・梁の切り方が変わるので、編集直後の形の作り直しを予約する"""
    assert "bottom_face_policy" in members_api._SHAPE_INPUT_FIELDS


# ---------------------------------------------------------------------------------------------
# 形の計算（隔離 DB・本番と同じ生成・減算・面の接触）
# ---------------------------------------------------------------------------------------------
def _wall_on_slab(floor, policy):
    """床板 4.0×4.0×0.5（上端 0.5）と、床板の上端より 0.2 下から立てた壁 2.0×0.2×2.7（z 0.3〜3.0）"""
    return (_member(floor, "SLB", 4, 4, .5, 2, 2, .25, "FS1", policy),
            _member(floor, "WAL", 2, .2, 2.7, 2, 2, 1.65, "W1"))


@pytest.mark.parametrize("settings,policy,slab_volume,wall_volume", [
    # 底盤: 壁の箱が食い込む所は底盤のもの（壁は基礎上面から）。底盤 4.0×4.0×0.5 = 8.000、壁 2.0×0.2×2.5 = 1.000
    (RAHMEN, "base", 8.0, 1.0),
    (WALL, "base", 8.0, 1.0),
    # 「計上しない」（土間など）: ラーメン構造は今までどおり床板が先（壁 1.000・床板 8.000）
    (RAHMEN, "exclude", 8.0, 1.0),
    # 壁式構造は今までどおり壁が先で、壁が土間を貫く: 壁 2.0×0.2×2.7 = 1.080、土間 8.0 − 2.0×0.2×0.2 = 7.920
    (WALL, "exclude", 7.92, 1.08),
])
@pytest.mark.parametrize("path", ["batch", "full"])
async def test_wall_standing_on_a_slab(
    async_db_session, test_organization, test_user, settings, policy, slab_volume, wall_volume, path,
):
    """壁の型枠はどの組でも 11.00: 床板の上の側面 2.0×2.5×2 = 10.00 と空いた端 0.2×2.5×2 = 1.00。

    床板の厚みの所は、底盤なら切られた面、壁式構造の土間なら壁と床板の接続（面積によらず引く）、
    ラーメン構造なら床板に切られた面で、どれも拾わない。床板の型枠は 0（底面を計上しない・外周の厚みは拾わない）。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, settings)
    slab, wall = _wall_on_slab(floor, policy)
    areas, _ = await _calculate(db, project, [slab, wall], path=path)
    assert await _volume(db, slab.id) == pytest.approx(slab_volume)
    assert await _volume(db, wall.id) == pytest.approx(wall_volume)
    assert areas[wall.id] == pytest.approx(11.0)
    assert areas[slab.id] == pytest.approx(0.0)


async def test_wall_corner_over_the_edge_of_a_base_slab(async_db_session, test_organization, test_user):
    """照合用の排水処理棟と同じ形（壁式構造）。AI の読んだ耐圧盤の端が、壁の端に 17mm 食い込む。

    壁 A（東西）: x 0〜3.7・y 2.425〜2.675・z −2.1〜−0.1。壁 B（南北）: x 3.575〜3.825・y 0〜9.8 で A の東の端と交わる。
    底盤 C: x 3.683〜7.583・y 0.02〜9.82・z −0.3〜0.1。A と x 3.683〜3.7・z −0.3〜−0.1 で重なる。
    底盤は壁より先なので、A の両側面から 0.017×0.2 = 0.0034 ずつ切られる（体積の持ち主は底盤）。
    A は東西なので B より先で、B の芯（x 3.7）まで入る差し込み（v18・2026-11-14）。A の側面は B の面（x 3.575）までの内法で
    数え、B の中の x 3.575〜3.7（底盤に切られた所を含む）は数えない:
      側面 3.575×2.0×2 = 14.30。端: 西 0.25×2.0 = 0.50 は空いている、東は B の中（拾わない）。A = 14.80。
      v17 までは B の中の側面も数えて 15.2932 → 15.29（その前は、壁が底盤より先で 0.0034×2 を数えて 15.30）。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, WALL)
    a = _member(floor, "WAL", 3.7, .25, 2.0, 1.85, 2.55, -1.1, "A")
    b = _member(floor, "WAL", .25, 9.8, 2.0, 3.7, 4.9, -1.1, "B")
    c = _member(floor, "SLB", 3.9, 9.8, .4, 5.633, 4.92, -.1, "C", "base")
    areas, _ = await _calculate(db, project, [a, b, c])
    assert areas[a.id] == pytest.approx(14.80, abs=0.005)
    # A の体積は C との重なり 0.017×0.25×0.2 を除く: 3.7×0.25×2.0 − 0.00085 = 1.84915
    assert await _volume(db, a.id) == pytest.approx(1.84915, abs=1e-6)


@pytest.mark.parametrize("policy,wall_area", [
    # 底盤は床板ではないので、壁の面と底盤の端の接続 1.6×0.5 = 0.80㎡ は 1.0㎡ の判定で引かない:
    #   側面 1.6×3.5×2 = 11.20 ＋ 空いた端 0.2×3.5×2 = 1.40 → 12.60
    ("base", 12.6),
    # 床板（印なし・計上しない）は「壁式構造における壁と床板の接続」で面積によらず引く: 12.60 − 0.80 = 11.80
    ("exclude", 11.8),
    (None, 11.8),
])
async def test_wall_structure_wall_beside_the_edge_of_a_slab(
    async_db_session, test_organization, test_user, policy, wall_area,
):
    """壁式構造。床板 4.0×4.0×0.5（z 0〜0.5）の東の端に、壁 0.2×1.6×3.5（x 4.0〜4.2・y 1.2〜2.8・z −0.5〜3.0）が接する"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, WALL)
    slab = _member(floor, "SLB", 4, 4, .5, 2, 2, .25, "S1", policy)
    wall = _member(floor, "WAL", .2, 1.6, 3.5, 4.1, 2.0, 1.25, "W2")
    areas, _ = await _calculate(db, project, [slab, wall])
    assert areas[wall.id] == pytest.approx(wall_area)


@pytest.mark.parametrize("policy,beam_area", [
    # 大梁と底盤の接続は「梁と床板」ではない（1.0㎡ の判定）: 梁の南の面に底盤の端 4.0×0.2 = 0.80㎡ が接するが引かない。
    #   側面 4.0×0.6×2 = 4.80 ＋ 底面 4.0×0.4 = 1.60 ＋ 空いた端 0.4×0.6×2 = 0.48 → 6.88
    ("base", 6.88),
    # 床板（印なし・計上しない）は「梁と床板の接続」で、梁（さきの部分）から面積によらず引く: 6.88 − 0.80 = 6.08
    (None, 6.08),
    ("exclude", 6.08),
])
async def test_rahmen_beam_beside_the_edge_of_a_slab(async_db_session, test_organization, test_user, policy, beam_area):
    """ラーメン構造。床板 4.0×4.0×0.2（y 0〜4.0・z 0〜0.2）の北の端に、大梁 4.0×0.4×0.6（y 4.0〜4.4・z −0.4〜0.2）が接する"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, RAHMEN)
    slab = _member(floor, "SLB", 4, 4, .2, 2, 2, .1, "S1", policy)
    beam = _member(floor, "GIR", 4, .4, .6, 2, 4.2, -.1, "G1")
    areas, _ = await _calculate(db, project, [slab, beam])
    assert areas[beam.id] == pytest.approx(beam_area)


def _box(kind, width, depth, height, x, y, z, name, policy=None):
    return SimpleNamespace(id=uuid4(), name=name, type=kind, width=width, depth=depth, height=height,
                           pos_x=x, pos_y=y, pos_z=z, bottom_face_policy=policy, properties=None)


@pytest.mark.parametrize("policy,expected", [("base", 37.2), (None, 36.3), ("exclude", 36.3)])
def test_formula_a_wall_does_not_take_a_base_slab_as_a_floor_slab(policy, expected):
    """積算式 A の壁（壁式構造）: 床板 6.0×3.8 が北面に 6.0×0.15 = 0.9㎡ 接する。
    底盤は床板ではないので 1.0㎡ の判定で引かない: 6.0×3.0×2 ＋ 両端 0.2×3.0×2 = 37.2。
    床板（印なし・計上しない）は面積によらず引く: 37.2 − 0.9 = 36.3（幾何 B と同じ扱い）
    """
    wall = _box("WAL", 6, .2, 3, 0, 0, 1.5, "W1")
    slab = _box("SLB", 6, 3.8, .15, 0, 2, 2.925, "S1", policy)
    result = EstimationService._calc_wall(wall, 6, 3, .2, [], .5, [wall, slab], wall_structure=True)
    assert result.net_area == pytest.approx(expected)


@pytest.mark.parametrize("policy,slab_volume,beam_volume", [
    # 底盤: 柱で切らず（(1)4)①）、梁より先。体積 4.0×4.0×0.5 = 8.000。
    #   梁は底盤との重なり 4.0×0.4×0.3 = 0.48 を除く: 4.0×0.4×0.6 − 0.48 = 0.480
    ("base", 8.0, 0.48),
    # 印の無い床板と「計上しない」の床板は今までどおり梁のあと: 床板 8.0 − 0.48 = 7.520、梁 0.960
    (None, 7.52, 0.96),
    ("exclude", 7.52, 0.96),
])
async def test_rahmen_base_slab_with_a_column_and_a_beam(
    async_db_session, test_organization, test_user, policy, slab_volume, beam_volume,
):
    """ラーメン構造。柱 0.5×0.5（z −1.0〜3.0）が床板を通り、梁 4.0×0.4×0.6（z 0.2〜0.8）が床板の上端に 0.3 食い込む。

    柱はどれでも切られない: 0.5×0.5×4.0 = 1.000（柱が先・床板と底盤は柱を欠除しない）。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, RAHMEN)
    slab = _member(floor, "SLB", 4, 4, .5, 2, 2, .25, "FS1", policy)
    column = _member(floor, "COL", .5, .5, 4.0, 1.75, 1.75, 1.0, "C1")
    beam = _member(floor, "GIR", 4, .4, .6, 2, 3.2, .5, "G1")
    await _calculate(db, project, [slab, column, beam])
    assert await _volume(db, slab.id) == pytest.approx(slab_volume)
    assert await _volume(db, column.id) == pytest.approx(1.0)
    assert await _volume(db, beam.id) == pytest.approx(beam_volume)


# ---------------------------------------------------------------------------------------------
# ほかの経路（編集直後の作り直し・個別の再試行・確定前の確認）
# ---------------------------------------------------------------------------------------------
async def test_edit_time_refresh_cuts_the_wall_by_the_base_slab(async_db_session, test_organization, test_user):
    """編集直後の形の作り直し（refresh_cluster_geometry）も同じ順序。

    壁の高さを 2.7 → 2.8 に直す（下端 0.3 のまま pos_z 1.7・上端 3.1）。壁は底盤の上端 0.5 から:
    2.0×0.2×2.6 = 1.040。底盤は 8.000 のまま。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, WALL)
    base, wall = _wall_on_slab(floor, "base")
    await _calculate(db, project, [base, wall])
    await db.execute(text("UPDATE members SET height=2.8, pos_z=1.7 WHERE id=:id"), {"id": wall.id})
    await mark_stale(db, project.id, "部材の更新")
    await db.commit()
    result = await Spatial.refresh_cluster_geometry(db, project.id, {wall.id})
    assert result["status"] == "success"
    assert await _volume(db, wall.id) == pytest.approx(1.04)
    assert await _volume(db, base.id) == pytest.approx(8.0)


async def test_fallback_diff_cuts_the_wall_by_the_base_slab(async_db_session, test_organization, test_user):
    """バッチが失敗した時の個別の再試行（_fallback_diff_by_type）も、順序の区分で相手を選ぶ"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, WALL)
    base, wall = _wall_on_slab(floor, "base")
    await _calculate(db, project, [base, wall])
    await db.execute(text("UPDATE members SET net_geometry = solid_geometry WHERE id = ANY(:ids)"),
                     {"ids": [base.id, wall.id]})
    await db.commit()
    chain = dict(sq.build_priority_chain(WALL))
    await Spatial._fallback_diff_by_type(db, project.id, "BSE", chain["BSE"])
    await Spatial._fallback_diff_by_type(db, project.id, "WAL", chain["WAL"])
    assert await _volume(db, wall.id) == pytest.approx(1.0)
    assert await _volume(db, base.id) == pytest.approx(8.0)


async def test_scope_review_lists_the_wall_as_cut_by_the_base_slab(async_db_session, test_organization, test_user):
    """確定前の確認（内部重複の候補）も同じ順序で「切られた側」を載せる。印の無い時は床板が載る"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, WALL)
    base, wall = _wall_on_slab(floor, "base")
    await _calculate(db, project, [base, wall])
    await Spatial.calculate_formwork_areas(db, project.id)
    scope = await project_calculation_scope(db, project)
    cut = {i["member_id"] for i in scope["issues"] if i["code"] == "GENERAL_BOOLEAN_OVERLAP"}
    assert cut == {str(wall.id)}
    assert not any(i["code"] == "SAME_PRIORITY_OVERLAP" for i in scope["issues"])


# ---------------------------------------------------------------------------------------------
# API: 底盤は床板だけに選べる
# ---------------------------------------------------------------------------------------------
async def test_base_slab_policy_only_for_slabs_through_the_api(
    client, auth_cookies, async_db_session, test_organization, test_user,
):
    """梁などに「底盤」が付くと底面を外してしまうので、床板（SLB・SLA）以外は 422（部分更新・一括変更とも）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, RAHMEN)
    slab = _member(floor, "SLB", 4, 4, .2, 2, 2, -.1, "S1")
    beam = _member(floor, "GIR", 4, .4, .6, 2, 5, -.3, "G1")
    db.add_all([slab, beam])
    await db.commit()
    # 要求の失敗で同じセッションが巻き戻ると、部材の値を読み直せない。id を先に控える
    slab_id, beam_id, floor_id = str(slab.id), str(beam.id), str(floor.id)

    response = await client.patch(f"/api/members/{beam_id}", cookies=auth_cookies, json={
        "changes": {"bottom_face_policy": "base"}, "expected": {"bottom_face_policy": None}})
    assert response.status_code == 422, response.text
    response = await client.patch(f"/api/floors/{floor_id}/members/bulk-update", cookies=auth_cookies, json={
        "member_ids": [slab_id, beam_id], "updates": {"bottom_face_policy": "base"}})
    assert response.status_code == 422, response.text

    response = await client.patch(f"/api/members/{slab_id}", cookies=auth_cookies, json={
        "changes": {"bottom_face_policy": "base"}, "expected": {"bottom_face_policy": None}})
    assert response.status_code == 200, response.text
    assert response.json()["bottom_face_policy"] == "base"
    # 旧い全体更新（PUT）で種類だけを梁に変えても、保存済みの「底盤」が梁に残らない
    response = await client.put(f"/api/members/{slab_id}", cookies=auth_cookies, json={
        "type": "GIR", "name": "S1", "width": 4, "depth": 4, "height": .2, "pos_x": 2, "pos_y": 2, "pos_z": -.1})
    assert response.status_code == 422, response.text
    response = await client.patch(f"/api/floors/{floor_id}/members/bulk-update", cookies=auth_cookies, json={
        "member_ids": [slab_id], "updates": {"bottom_face_policy": None}})
    assert response.status_code == 200, response.text


async def test_bulk_update_of_the_base_slab_schedules_the_shape_refresh(
    client, auth_cookies, async_db_session, test_organization, test_user, monkeypatch,
):
    """積算準備・読取確認の「底盤として扱う」は一括変更を通る。隣の壁・梁の切り方が変わるので形の作り直しを予約する"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, WALL)
    slab = _member(floor, "SLB", 4, 4, .5, 2, 2, .25, "FS1")
    db.add(slab)
    await db.commit()
    slab_id, floor_id, project_id = str(slab.id), str(floor.id), project.id
    scheduled = []
    monkeypatch.setattr(members_api, "schedule_geometry_refresh",
                        lambda tasks, pid, ids: scheduled.append((pid, {str(i) for i in ids})))
    response = await client.patch(f"/api/floors/{floor_id}/members/bulk-update", cookies=auth_cookies, json={
        "member_ids": [slab_id], "updates": {"bottom_face_policy": "base"}})
    assert response.status_code == 200, response.text
    assert scheduled == [(project_id, {slab_id})]
    # 底面の扱い以外だけの一括変更では予約しない
    response = await client.patch(f"/api/floors/{floor_id}/members/bulk-update", cookies=auth_cookies, json={
        "member_ids": [slab_id], "updates": {"formwork_type": "EXPOSED"}})
    assert response.status_code == 200, response.text
    assert len(scheduled) == 1
