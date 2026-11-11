"""底盤の印の床板を、区分の順序で基礎として扱う（2026-11-12・計画の追記 5 の確認 F）。

基準 第4編第2章第2節 2)「各部分の計測・計算は、第１章第２節の躯体の区分の順序に従い」、
第1章第2節(1)4) 底盤（基礎スラブ）は基礎の区分。壁式構造の壁は「基礎上面から屋上床板上面までの垂直材」
（第1章第2節(5)・第2章第2節 3)）なので、底盤は壁より先に計る。ラーメン構造では、基礎柱は
「独立基礎上面から基礎梁上面まで」で底盤の厚みを通り、底盤は「柱との取合部分の底盤の欠除はない」
（(1)4)①）ので柱のあと、梁より先。

製品の底盤の印は、床板（SLB・SLA）の底面の扱い bottom_face_policy='exclude'（「底盤として扱う」）。
面の規則（床板の底面・壁式構造の壁と床板の接続など）は部材の種類のまま。

期待値は手計算（各試験の説明文に式を書く。製品のコードを使わない）。照合用の排水処理棟の独立の手計算は
docs/verification/completion-condition-1/handcalc_general.py。
"""
from itertools import product
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import (
    BASE_SLAB_ORDER_KIND,
    PRIORITY_MAP,
    CalculationMode,
    member_cuts,
    member_order_kind,
    member_precedes,
)
from src.services.calculation_scope_review import project_calculation_scope
from src.services.calculation_staleness import mark_stale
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
    ("SLB", "exclude", "BSE"), ("SLA", "exclude", "BSE"),
    ("SLB", None, "SLB"), ("SLB", "include", "SLB"), ("SLA", None, "SLA"),
    # 土間・基礎梁などは底面の扱いを持っても種類のまま（底盤の印は床板だけ）
    ("DOM", "exclude", "DOM"), ("FGB", "exclude", "FGB"), ("FGB", "include", "FGB"), ("WAL", None, "WAL"),
])
def test_member_order_kind(member_type, policy, expected):
    assert member_order_kind(member_type, policy) == expected


async def test_sql_order_kind_matches_python(async_db_session):
    """SQL の順序の区分の式（member_order_kind_sql）は Python と全組で一致する"""
    types = [t for t in PRIORITY_MAP if t != BASE_SLAB_ORDER_KIND]
    policies = (None, "exclude", "include")
    values = ", ".join(f"('{t}', {('NULL' if p is None else repr(p))}::varchar)"
                       for t, p in product(types, policies))
    rows = (await async_db_session.execute(text(f"""
        SELECT m.type, m.bottom_face_policy, {sq.member_order_kind_sql('m')} AS kind
        FROM (VALUES {values}) AS m(type, bottom_face_policy)
    """))).all()
    assert len(rows) == len(types) * len(policies)
    for member_type, policy, kind in rows:
        assert kind == member_order_kind(member_type, policy), (member_type, policy)


def test_base_slab_order_follows_the_standard():
    """壁式構造: 基礎・基礎梁 → 底盤 → 柱 → 壁。ラーメン構造: 柱 → 底盤 → 梁（底盤は柱で切らない）"""
    # 壁式構造: 底盤は壁・柱より先、基礎・基礎梁より後
    assert member_cuts("BSE", "WAL", WALL) and member_cuts("BSE", "HRW", WALL)
    assert not member_precedes("WAL", "BSE", WALL)
    assert member_cuts("BSE", "COL", WALL)
    assert member_cuts("FND", "BSE", WALL) and member_cuts("FGB", "BSE", WALL)
    # ラーメン構造: 柱は底盤より先だが、底盤を切らない（(1)4)①）。底盤は梁・床板・壁より先
    assert member_precedes("COL", "BSE", RAHMEN) and not member_cuts("COL", "BSE", RAHMEN)
    for late in ("GIR", "BEM", "SLB", "SLA", "DOM", "WAL"):
        assert member_cuts("BSE", late, RAHMEN), late
    assert member_cuts("FND", "BSE", RAHMEN) and member_cuts("FGB", "BSE", RAHMEN)
    # 印の無い床板は今までどおり（壁式構造では壁のあと、ラーメン構造では梁のあと）
    assert member_cuts("WAL", "SLB", WALL) and member_cuts("GIR", "SLB", RAHMEN)


@pytest.mark.parametrize("settings", [RAHMEN, WALL])
def test_priority_chain_has_the_base_slab(settings):
    """減算チェーン: 底盤を引く相手と、底盤から引かれる種類"""
    chain = dict(sq.build_priority_chain(settings))
    assert "BSE" in chain["WAL"] and "BSE" in chain["GIR"] and "BSE" in chain["SLB"]
    assert "COL" not in chain["BSE"]  # 底盤は柱で切らない（ラーメン構造。壁式構造では柱が後）
    assert {"FND", "FGB"} <= set(chain["BSE"])
    assert "BSE" in chain["BSE"]  # 底盤どうしは位置の順
    if settings == WALL:
        assert "BSE" in chain["COL"] and not {"WAL", "HRW", "SLB"} & set(chain["BSE"])


# ---------------------------------------------------------------------------------------------
# 形の計算（隔離 DB・本番と同じ生成・減算・面の接触）
# ---------------------------------------------------------------------------------------------
def _wall_on_base_slab(floor, policy="exclude"):
    """底盤 4.0×4.0×0.5（上端 0.5）と、底盤の上端より 0.2 下から立てた壁 2.0×0.2×2.7（z 0.3〜3.0）"""
    return (_member(floor, "SLB", 4, 4, .5, 2, 2, .25, "FS1", policy),
            _member(floor, "WAL", 2, .2, 2.7, 2, 2, 1.65, "W1"))


@pytest.mark.parametrize("settings", [RAHMEN, WALL])
@pytest.mark.parametrize("path", ["batch", "full"])
async def test_wall_starts_at_the_base_slab_top(async_db_session, test_organization, test_user, settings, path):
    """壁の箱が底盤に食い込む所は底盤のもの（壁式構造の壁は「基礎上面から」）。

    底盤: 体積 4.0×4.0×0.5 = 8.000（壁に切られない）。型枠 0（底面を外す・外周の厚みは拾わない）。
    壁: 底盤の上端 0.5 から 3.0 まで。体積 2.0×0.2×2.5 = 1.000。
        型枠 側面 2.0×2.5×2 = 10.00 ＋ 空いた端 0.2×2.5×2 = 1.00 → 11.00。
    直す前の壁式構造は、壁が先で底盤を切っていた（壁 1.080・底盤 7.920）。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, settings)
    base, wall = _wall_on_base_slab(floor)
    areas, _ = await _calculate(db, project, [base, wall], path=path)
    assert await _volume(db, base.id) == pytest.approx(8.0)
    assert await _volume(db, wall.id) == pytest.approx(1.0)
    assert areas[wall.id] == pytest.approx(11.0)
    assert areas[base.id] == pytest.approx(0.0)


async def test_wall_corner_over_the_edge_of_a_base_slab(async_db_session, test_organization, test_user):
    """照合用の排水処理棟と同じ形（壁式構造）。AI の読んだ耐圧盤の端が、壁の端に 17mm 食い込む。

    壁 A（東西）: x 0〜3.7・y 2.425〜2.675・z −2.1〜−0.1。壁 B（南北）: x 3.575〜3.825・y 0〜9.8 で A の東の端と交わる。
    底盤 C: x 3.683〜7.583・y 0.02〜9.82・z −0.3〜0.1。A と x 3.683〜3.7・z −0.3〜−0.1 で重なる。
    底盤は壁より先なので、A の両側面から 0.017×0.2 = 0.0034 ずつ切られる:
      側面 (3.7×2.0 − 0.0034)×2 = 14.7932。端: 西 0.25×2.0 = 0.50 は空いている、東は B と C に接する（拾わない）。
      A = 15.2932 → 15.29。直す前は、壁が底盤より先で 0.0034×2 を壁の型枠に数えて 15.30 だった。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, WALL)
    a = _member(floor, "WAL", 3.7, .25, 2.0, 1.85, 2.55, -1.1, "A")
    b = _member(floor, "WAL", .25, 9.8, 2.0, 3.7, 4.9, -1.1, "B")
    c = _member(floor, "SLB", 3.9, 9.8, .4, 5.633, 4.92, -.1, "C", "exclude")
    areas, _ = await _calculate(db, project, [a, b, c])
    assert areas[a.id] == pytest.approx(15.2932, abs=0.005)
    # A の体積は C との重なり 0.017×0.25×0.2 を除く: 3.7×0.25×2.0 − 0.00085 = 1.84915
    assert await _volume(db, a.id) == pytest.approx(1.84915, abs=1e-6)


@pytest.mark.parametrize("policy,base_volume,beam_volume", [
    # 底盤の印あり: 底盤は柱で切らず（(1)4)①）、梁より先。体積 4.0×4.0×0.5 = 8.000。
    #   梁は底盤との重なり 4.0×0.4×0.3 = 0.48 を除く: 4.0×0.4×0.6 − 0.48 = 0.480
    ("exclude", 8.0, 0.48),
    # 印の無い床板は今までどおり梁のあと: 床板 8.0 − 0.48 = 7.520、梁 0.960
    (None, 7.52, 0.96),
])
async def test_rahmen_base_slab_with_a_column_and_a_beam(
    async_db_session, test_organization, test_user, policy, base_volume, beam_volume,
):
    """ラーメン構造。柱 0.5×0.5（z −1.0〜3.0）が底盤を通り、梁 4.0×0.4×0.6（z 0.2〜0.8）が底盤の上端に 0.3 食い込む。

    柱はどちらでも切られない: 0.5×0.5×4.0 = 1.000（柱が先・底盤は柱を欠除しない）。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, RAHMEN)
    base = _member(floor, "SLB", 4, 4, .5, 2, 2, .25, "FS1", policy)
    column = _member(floor, "COL", .5, .5, 4.0, 1.75, 1.75, 1.0, "C1")
    beam = _member(floor, "GIR", 4, .4, .6, 2, 3.2, .5, "G1")
    await _calculate(db, project, [base, column, beam])
    assert await _volume(db, base.id) == pytest.approx(base_volume)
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
    base, wall = _wall_on_base_slab(floor)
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
    base, wall = _wall_on_base_slab(floor)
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
    """確定前の確認（内部重複の候補）も同じ順序で「切られた側」を載せる。直す前は底盤が載っていた"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, WALL)
    base, wall = _wall_on_base_slab(floor)
    await _calculate(db, project, [base, wall])
    await Spatial.calculate_formwork_areas(db, project.id)
    scope = await project_calculation_scope(db, project)
    cut = {i["member_id"] for i in scope["issues"] if i["code"] == "GENERAL_BOOLEAN_OVERLAP"}
    assert cut == {str(wall.id)}
    assert not any(i["code"] == "SAME_PRIORITY_OVERLAP" for i in scope["issues"])
