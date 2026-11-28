"""区分の順序を変える 2 つの案件設定（2026-11-11）: 基礎梁と柱の取り合い・構造の種類。

基礎梁と柱（foundation_beam_column）:
  基準 第4編第1章第2節 基礎梁＝「基礎間、基礎梁間又は柱間をつなぐ横架材の内法部分」、
  基礎柱＝「独立基礎上面から基礎梁上面まで」。柱が基礎梁の高さを通り、基礎梁は柱の面から面まで
  （既定 column_through）。beam_through は従来の製品の扱い（基礎梁が先で、柱を基礎梁で切る）。
  同じ幅の柱と基礎梁は通則(2)2)「同一幅の柱と梁等」として、接続部を面積によらず柱で引く（判断）。
構造の種類（structure_type）:
  壁式構造（wall）は区分が 基礎→壁（壁梁を含む）→小梁→床板→階段 の順。小梁は壁の面から面まで、
  床板は壁の内法、壁は床板を貫く。通則(2)2)「壁式構造における壁と床板の接続部」は面積によらず
  「さきの部分」（壁）で引く。壁と小梁の接続は列挙に無いので 1.0㎡ で判定する。

期待値は独立期待値（docs/verification/2026-11-11-quantity-options/oracle_options.py）の FBA・FBB・
11-06 の FC・WT1・WT2 群と同じ寸法・同じ手計算（各試験の説明文に式を書く）。製品コードを使わない。
"""
from itertools import product
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import (
    ORDER_KIND_PRIORITY_MAP,
    WALL_STRUCTURE_PRIORITY_MAP,
    CalculationMode,
    geometry_option_params,
    member_precedes,
    member_priority_map,
    resolve_foundation_beam_column,
    resolve_structure_type,
)
from src.services.calculation_scope_review import project_calculation_scope
from src.services.calculation_staleness import mark_stale
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

COMBOS = [{"structure_type": structure, "foundation_beam_column": junction}
          for structure, junction in product(("rahmen", "wall"), ("column_through", "beam_through"))]


# ---------------------------------------------------------------------------------------------
# 設定の読み方と順序の表
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw,expected", [
    (None, "rahmen"), ("rahmen", "rahmen"), ("wall", "wall"), ("WALL", "rahmen"),
    ("", "rahmen"), (1, "rahmen"), (["wall"], "rahmen"),
])
def test_resolve_structure_type_defaults_to_rahmen(raw, expected):
    settings = {} if raw is None else {"structure_type": raw}
    assert resolve_structure_type(settings) == expected
    assert resolve_structure_type(None) == "rahmen"


@pytest.mark.parametrize("raw,expected", [
    (None, "column_through"), ("column_through", "column_through"), ("beam_through", "beam_through"),
    ("BEAM_THROUGH", "column_through"), (True, "column_through"), ("", "column_through"),
])
def test_resolve_foundation_beam_column_defaults_to_column_through(raw, expected):
    settings = {} if raw is None else {"foundation_beam_column": raw}
    assert resolve_foundation_beam_column(settings) == expected
    assert resolve_foundation_beam_column(None) == "column_through"


def test_geometry_option_params_carry_all_four_settings():
    assert geometry_option_params(None) == {
        "ns_first": False, "cross_floor": True, "wall_structure": False, "column_through": True}
    assert geometry_option_params({"structure_type": "wall", "foundation_beam_column": "beam_through",
                                   "same_type_order": "ns_first", "cross_floor_contacts": False}) == {
        "ns_first": True, "cross_floor": False, "wall_structure": True, "column_through": False}


def test_member_order_follows_the_standard_and_the_settings():
    """区分の順序（第1章第2節）と、案件の設定で入れ替わる組"""
    rahmen = {}
    beam_through = {"foundation_beam_column": "beam_through"}
    wall = {"structure_type": "wall"}
    # 柱を通す（既定）: 柱が基礎梁の先。ほかの組は区分の順位のまま（ピットは柱の先、基礎梁とは引き合わない）
    assert member_precedes("COL", "FGB", rahmen) and not member_precedes("FGB", "COL", rahmen)
    assert member_precedes("PIT", "COL", rahmen) and not member_precedes("PIT", "FGB", rahmen)
    assert member_precedes("FND", "COL", rahmen) and member_precedes("FND", "FGB", rahmen)
    assert member_precedes("FGB", "GIR", rahmen) and member_precedes("COL", "GIR", rahmen)
    # 基礎梁を通す（従来）
    assert member_precedes("FGB", "COL", beam_through) and not member_precedes("COL", "FGB", beam_through)
    # ラーメン構造: 梁→床板→壁
    assert member_precedes("GIR", "WAL", rahmen) and member_precedes("SLB", "WAL", rahmen)
    assert member_precedes("GIR", "BEM", rahmen) and member_precedes("BEM", "SLB", rahmen)
    # 壁式構造: 壁→小梁（大梁の入力も）→床板。柱・基礎は壁の先、階段・その他はあと
    for late in ("GIR", "BEM", "SLB", "SLA", "DOM", "STR", "PAR"):
        assert member_precedes("WAL", late, wall) and member_precedes("HRW", late, wall), late
    assert member_precedes("GIR", "BEM", wall) and member_precedes("BEM", "SLB", wall)
    assert member_precedes("COL", "WAL", wall) and member_precedes("FGB", "WAL", wall)
    assert not member_precedes("WAL", "HRW", wall) and not member_precedes("HRW", "WAL", wall)
    assert member_priority_map(wall) is WALL_STRUCTURE_PRIORITY_MAP
    assert member_priority_map(rahmen) is ORDER_KIND_PRIORITY_MAP


@pytest.mark.parametrize("settings", COMBOS)
def test_priority_chain_follows_the_settings(settings):
    """減算チェーン: 各種類の「引く相手」は member_precedes の表と同じ（引かない組は除く）"""
    chain = dict(sq.build_priority_chain(settings))
    column_through = settings["foundation_beam_column"] == "column_through"
    assert ("COL" in chain["FGB"]) is column_through
    assert ("FGB" in chain.get("COL", [])) is (not column_through)
    assert "PIT" in chain["COL"] and "PIT" not in chain["FGB"]
    if settings["structure_type"] == "wall":
        assert {"WAL", "HRW"} <= set(chain["GIR"]) and {"WAL", "HRW"} <= set(chain["SLB"])
        assert not {"GIR", "BEM", "SLB", "SLA", "DOM"} & set(chain["WAL"])
    else:
        assert not {"WAL", "HRW"} & set(chain["GIR"]) and not {"WAL", "HRW"} & set(chain["SLB"])
        assert {"GIR", "BEM", "SLB", "SLA", "DOM"} <= set(chain["WAL"])
    # 床板は柱で切らない（基準 (4)1)「柱との取り合い部分の床板の欠除はないものとする」）
    assert "COL" not in chain["SLB"]
    # 同じ種類にも順序を付ける種類は自分の種類も持つ
    assert "WAL" in chain["WAL"] and "FGB" in chain["FGB"]


def test_build_priority_chain_requires_the_project_settings():
    with pytest.raises(TypeError):
        sq.build_priority_chain()  # 渡し忘れを既定の順序で黙って通さない


async def test_sql_order_matches_the_python_order_for_every_pair(async_db_session):
    """SQL の順位・順序の式（member_rank_sql・type_precedes_sql）は Python の表と全組で一致する"""
    kinds = list(ORDER_KIND_PRIORITY_MAP)  # 部材の種類と順序の区分（底盤 BSE・2026-11-12）
    pairs = [(a, b) for a in kinds for b in kinds]
    values = ", ".join(f"('{a}', '{b}')" for a, b in pairs)
    sql = text(f"""
        SELECT p.a, p.b, {sq.member_rank_sql('p.a')} AS rank_a,
               {sq.type_precedes_sql('p.a', 'p.b')} AS precedes
        FROM (VALUES {values}) AS p(a, b)
    """)
    for settings in COMBOS:
        rows = (await async_db_session.execute(sql, geometry_option_params(settings))).all()
        assert len(rows) == len(pairs)
        ranks = member_priority_map(settings)
        for a, b, rank_a, precedes in rows:
            assert rank_a == ranks[a], (settings, a)
            assert precedes is member_precedes(a, b, settings), (settings, a, b)


def test_face_contact_sql_reads_the_settings_and_has_project_defaults():
    """面の接触の SQL は 2 つの設定をバインド変数で受け、試験・ベンチが直接実行する時は既定値"""
    for query in (sq.CALC_FACE_CONTACTS, sq.CALC_FACE_CONTACTS_ONE_FLOOR):
        assert ":wall_structure" in query.text and ":column_through" in query.text
        assert "pg_temp.get_priority" not in query.text
        defaults = {name: bind.value for name, bind in query._bindparams.items()
                    if name in ("wall_structure", "column_through", "cross_floor")}
        assert defaults == {"wall_structure": False, "column_through": True, "cross_floor": True}
    for rule in sq.WALL_SLAB_RULES:
        assert f"'{rule}'" in sq.CALC_FACE_CONTACTS.text
    assert "pg_temp.get_priority" not in sq.precedes_sql("s", "m")


# ---------------------------------------------------------------------------------------------
# 形の計算（隔離 DB・本番と同じ生成・減算・面の接触）
# ---------------------------------------------------------------------------------------------
async def _project(db, organization, user, settings=None):
    project = Project(id=uuid4(), name="区分の順序の設定", organization_id=organization.id,
                      created_by=user.id, settings=settings or {})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    return project, floor


def _member(floor, kind, width, depth, height, x, y, z, name):
    """width は X（東西）、depth は Y（南北）、pos_z は階内の中心"""
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind, width=width, depth=depth,
                  height=height, pos_x=x, pos_y=y, pos_z=z, is_confirmed=True)


async def _calculate(db, project, members, path="batch", mode=CalculationMode.STANDARD):
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    if path == "batch":
        await Spatial.calculate_net_geometries_batch(db, project.id)
    else:
        await Spatial.calculate_net_geometries_optimized(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, mode)


async def _volume(db, member_id) -> float:
    return float((await db.execute(text(
        "SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"), {"id": member_id})).scalar_one())


def _foundation_beam_scene(floor, column, beam_width, beam_height, column_height):
    """柱 2 本（中心 x=0 と x=6、上端 0）と、柱芯から柱芯まで入力した基礎梁（上端 0）"""
    return (_member(floor, "COL", column, column, column_height, 0, 0, -column_height / 2, "C1"),
            _member(floor, "COL", column, column, column_height, 6, 0, -column_height / 2, "C2"),
            _member(floor, "FGB", 6, beam_width, beam_height, 3, 0, -beam_height / 2, "FG1"))


@pytest.mark.parametrize("settings,column_area,column_volume,beam_area,beam_volume", [
    # 柱を通す（既定）: 柱 = 周長 (0.8+0.8)×2 × 1.5 = 4.80。基礎梁の端 0.4×1.2 = 0.48㎡ は異幅で 1.0㎡ 以下なので
    #   引かない。体積 0.8×0.8×1.5 = 0.960。基礎梁は柱の面から面まで 6.0−0.4×2 = 5.2: 側面 5.2×1.2×2 = 12.48
    #   （底面は基準 (1)3)② で拾わない。両端は柱に切られた面）。体積 0.4×1.2×5.2 = 2.496
    ({}, 4.80, 0.960, 12.48, 2.496),
    # 基礎梁を通す（従来）: 柱は基礎梁との重なり 0.4×0.4×1.2 を引き、切られた面は拾わない:
    #   4.80 − 0.4×1.2 = 4.32、体積 0.960 − 0.192 = 0.768。基礎梁は全長 6.0×1.2×2 = 14.40
    #   （柱の中の側面 0.4×1.2 = 0.48㎡ は柱に接するが 1.0㎡ 以下）。体積 0.4×1.2×6.0 = 2.880
    ({"foundation_beam_column": "beam_through"}, 4.32, 0.768, 14.40, 2.880),
])
async def test_foundation_beam_between_column_faces(
    async_db_session, test_organization, test_user, settings, column_area, column_volume, beam_area, beam_volume,
):
    """FBA: 柱 0.8 角×1.5 を 2 本、幅 0.4・せい 1.2 の基礎梁を柱芯から柱芯まで（どれも上端 0）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, settings)
    c1, c2, beam = _foundation_beam_scene(floor, .8, .4, 1.2, 1.5)
    areas, breakdown = await _calculate(db, project, [c1, c2, beam])
    for column in (c1, c2):
        assert areas[column.id] == pytest.approx(column_area)
        assert await _volume(db, column.id) == pytest.approx(column_volume)
    assert areas[beam.id] == pytest.approx(beam_area)
    assert await _volume(db, beam.id) == pytest.approx(beam_volume)
    if not settings:
        assert any(c["other_id"] == str(c1.id) and c["deduction_rule"] == "mlit_cut_face"
                   for c in breakdown[str(beam.id)]["contacts"])


@pytest.mark.parametrize("settings,column_volume,beam_area,beam_volume", [
    # 柱を通す: 柱 = 1.0×4×2.0 − 基礎梁の端 0.6×1.8 = 1.08㎡（1.0㎡ 超・通則(2)1)）= 6.92、体積 2.000。
    #   基礎梁は面から面まで 5.0: 側面 5.0×1.8×2 = 18.00、体積 0.6×1.8×5.0 = 5.400
    ({}, 2.000, 18.00, 5.400),
    # 基礎梁を通す: 柱は重なり 0.5×0.6×1.8 を引き、断面 0.6×1.8 は拾わない = 8.0 − 1.08 = 6.92、
    #   体積 2.0 − 0.54 = 1.460。基礎梁は全長 6.0×1.8×2 = 21.60（柱の中の側面 0.5×1.8 = 0.90㎡ は引かない）
    ({"foundation_beam_column": "beam_through"}, 1.460, 21.60, 6.480),
])
async def test_foundation_beam_connection_over_one_square_metre(
    async_db_session, test_organization, test_user, settings, column_volume, beam_area, beam_volume,
):
    """FBB: 柱 1.0 角×2.0、幅 0.6・せい 1.8 の基礎梁（接続 1.08㎡）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, settings)
    c1, c2, beam = _foundation_beam_scene(floor, 1.0, .6, 1.8, 2.0)
    areas, _ = await _calculate(db, project, [c1, c2, beam])
    for column in (c1, c2):
        assert areas[column.id] == pytest.approx(6.92)
        assert await _volume(db, column.id) == pytest.approx(column_volume)
    assert areas[beam.id] == pytest.approx(beam_area)
    assert await _volume(db, beam.id) == pytest.approx(beam_volume)


@pytest.mark.parametrize("settings,column_area,column_volume,beam_area,beam_volume", [
    # 柱を通す: 柱は全体 0.6×0.6×0.8。東の面は同じ幅 0.6 の基礎梁の接続 0.6×0.8 = 0.48㎡ で、
    #   「同一幅の柱と梁等」として面積によらず柱で引く: 0.6×0.8×3 = 1.44、体積 0.288。
    #   基礎梁は柱の面 x=0.3 から 3.7m: 側面 3.7×0.8×2 + 先の端 0.6×0.8 = 6.40、体積 0.6×0.8×3.7 = 1.776
    ({}, 1.44, 0.288, 6.40, 1.776),
    # 基礎梁を通す（11-06 の値）: 柱は西の面 0.48 と基礎梁の外の北南 0.3×0.8×2 = 0.96、体積 0.6×0.8×0.3 = 0.144。
    #   基礎梁は全長 4.0×0.8×2 + 先の端 0.48 = 6.88、体積 1.920
    ({"foundation_beam_column": "beam_through"}, 0.96, 0.144, 6.88, 1.920),
])
async def test_same_width_column_and_foundation_beam(
    async_db_session, test_organization, test_user, settings, column_area, column_volume, beam_area, beam_volume,
):
    """11-06 の FC: 柱 0.6 角×0.8（x −0.3..0.3）と、基礎梁 4.0×0.6×0.8（x 0..4）。上端はどちらも 0.8"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, settings)
    column = _member(floor, "COL", .6, .6, .8, 0, 0, .4, "FC-COL")
    beam = _member(floor, "FGB", 4, .6, .8, 2, 0, .4, "FC-FGB")
    areas, breakdown = await _calculate(db, project, [column, beam])
    assert areas[column.id] == pytest.approx(column_area)
    assert await _volume(db, column.id) == pytest.approx(column_volume)
    assert areas[beam.id] == pytest.approx(beam_area)
    assert await _volume(db, beam.id) == pytest.approx(beam_volume)
    rules = {c["deduction_rule"] for c in breakdown[str(column.id)]["contacts"] if c["other_id"] == str(beam.id)}
    if not settings:
        assert rules == {"mlit_equal_width_column_beam_first"}
    else:
        assert "mlit_equal_width_column_beam_first" not in rules


def _wall_building(floor, beam_depth, slab_depth):
    """平行な壁 2 枚（6.0×0.2×3.0、芯 y=0 と 4.0）、梁 幅 0.4・せい 0.6（x=0）、床板 0.15。上端はどれも 3.0"""
    return (_member(floor, "WAL", 6, .2, 3, 0, 0, 1.5, "W-S"),
            _member(floor, "WAL", 6, .2, 3, 0, 4, 1.5, "W-N"),
            _member(floor, "GIR", .4, beam_depth, .6, 0, 2, 2.7, "G1"),
            _member(floor, "SLB", 6, slab_depth, .15, 0, 2, 2.925, "S1"))


@pytest.mark.parametrize("settings,wall_area,wall_volume,beam_area,beam_volume,slab_area,slab_volume", [
    # ラーメン（既定）: 梁→床板→壁。梁は壁芯まで入力し、壁の中で終わる差し込み（v18・2026-11-14）なので、壁の面から面
    #   まで 3.8 で数える: 底 0.4×3.8 + 側面 (3.8×0.6 − 床板 3.8×0.15)×2 = 4.94（v17 までは芯まで 4.0 で 5.20）、
    #   体積は変わらず 0.960（壁の中の分も梁が持つ）。床板は梁の分を引く 6.0×4.0−0.4×4.0 = 22.40（壁の上の帯
    #   5.6×0.1 = 0.56㎡ は 1.0㎡ 以下）、体積 3.360。壁は内側の半分が床板の下まで。梁の当たる所（0.4×0.6 = 0.24㎡）は
    #   取り合い 1.0㎡ 以下なので面に戻す: 外側 6.0×3.0 + 内側 (6.0−0.4)×2.85 + 0.4×3.0 + 両端 (0.1×3.0+0.1×2.85)×2
    #   = 36.33（v17 までは梁の当たる所を引いて 36.09）、体積 3.6 − 0.4×0.1×0.6 − 5.6×0.1×0.15 = 3.492
    ({}, 36.33, 3.492, 4.94, 0.960, 22.40, 3.360),
    # 壁式構造: 壁が先で床板を貫く。内側の面から床板の接続 (6.0−0.4)×0.15 = 0.84㎡ を面積によらず引く
    #   （小梁の端 0.4×0.6 = 0.24㎡ は 1.0㎡ 以下で引かない。床板の接続は小梁の所を除く）:
    #   6.0×3.0×2 − 0.84 + 両端 0.2×3.0×2 = 36.36、体積 3.600。小梁は壁の面から面まで 3.8:
    #   底 0.4×3.8 + 側面 (3.8×0.6 − 3.8×0.15)×2 = 4.94、体積 0.912。床板は壁の内法から小梁を除く
    #   (6.0−0.4)×3.8 = 21.28、体積 3.192
    ({"structure_type": "wall"}, 36.36, 3.600, 4.94, 0.912, 21.28, 3.192),
])
@pytest.mark.parametrize("path", ["batch", "full"])
async def test_wall_structure_slab_and_beam_entered_to_wall_centres(
    async_db_session, test_organization, test_user, settings,
    wall_area, wall_volume, beam_area, beam_volume, slab_area, slab_volume, path,
):
    """WT1: 床板と梁を壁芯まで入力（バッチの減算と全件の減算の両方の経路）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, settings)
    south, north, beam, slab = _wall_building(floor, 4.0, 4.0)
    areas, breakdown = await _calculate(db, project, [south, north, beam, slab], path=path)
    for wall in (south, north):
        assert areas[wall.id] == pytest.approx(wall_area)
        assert await _volume(db, wall.id) == pytest.approx(wall_volume)
    assert areas[beam.id] == pytest.approx(beam_area)
    assert await _volume(db, beam.id) == pytest.approx(beam_volume)
    assert areas[slab.id] == pytest.approx(slab_area)
    assert await _volume(db, slab.id) == pytest.approx(slab_volume)
    if settings:
        first = [c for c in breakdown[str(south.id)]["contacts"] if c["deduction_rule"] == "mlit_wall_slab_first"]
        assert len(first) == 1 and first[0]["deducted"] and first[0]["contact_area"] == pytest.approx(0.84)
        assert first[0]["measured_contact_area"] == pytest.approx(0.9)  # 床板の元の立体 6.0×0.15
        assert first[0]["excluded_earlier_parts"] == ["G1"]
        beam_end = [c for c in breakdown[str(south.id)]["contacts"] if c["other_id"] == str(beam.id)]
        assert beam_end and not any(c["deducted"] for c in beam_end)


@pytest.mark.parametrize("settings,cut_members", [
    # ラーメン: 梁が先。床板は梁に、壁は梁と床板に切られる
    ({}, {"W-S", "W-N", "S1"}),
    # 壁式構造: 壁が先。小梁は壁に、床板は壁と小梁に切られる
    ({"structure_type": "wall"}, {"G1", "S1"}),
])
async def test_scope_review_lists_the_members_cut_in_the_order_of_the_settings(
    async_db_session, test_organization, test_user, settings, cut_members,
):
    """確定前の確認（内部重複の候補）も減算と同じ順序で「切られた側」を載せる（WT1 の形）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, settings)
    members = _wall_building(floor, 4.0, 4.0)
    await _calculate(db, project, list(members))
    await Spatial.calculate_formwork_areas(db, project.id)
    scope = await project_calculation_scope(db, project)
    names = {str(m.id): m.name for m in members}
    general = {names[i["member_id"]] for i in scope["issues"] if i["code"] == "GENERAL_BOOLEAN_OVERLAP"}
    assert general == cut_members
    assert not any(i["code"] == "SAME_PRIORITY_OVERLAP" for i in scope["issues"])


@pytest.mark.parametrize("settings,wall_area", [
    # ラーメン: 内側の面に床板 5.6×0.15 = 0.84㎡ と梁 0.24㎡ が接するが、どちらも 1.0㎡ 以下で引かない
    ({}, 37.20),
    # 壁式構造: 床板の接続 0.84㎡ は面積によらず引く（梁の端 0.24㎡ は引かない）
    ({"structure_type": "wall"}, 36.36),
])
async def test_wall_structure_slab_entered_inside_the_walls(
    async_db_session, test_organization, test_user, settings, wall_area,
):
    """WT2: 床板と梁を壁の内法 3.8 で入力。違いは壁と床板の接続 0.84㎡ だけ。
    梁 = 0.4×3.8 + (3.8×0.6 − 3.8×0.15)×2 = 4.94、床板 = 6.0×3.8 − 0.4×3.8 = 21.28（どちらの構造でも）
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, settings)
    south, north, beam, slab = _wall_building(floor, 3.8, 3.8)
    areas, _ = await _calculate(db, project, [south, north, beam, slab])
    for wall in (south, north):
        assert areas[wall.id] == pytest.approx(wall_area)
        assert await _volume(db, wall.id) == pytest.approx(3.6)
    assert areas[beam.id] == pytest.approx(4.94)
    assert areas[slab.id] == pytest.approx(21.28)


@pytest.mark.parametrize("settings,slab_area,rule", [
    # ラーメン: 壁の上端に載る床板の底面の接続 4.0×0.2 = 0.80㎡ は 1.0㎡ 以下で引かない = 8.0×6.0 = 48.00
    ({}, 48.00, None),
    # 壁式構造: 床板は壁の内法なので、壁に載る 0.80㎡ も面積によらず底面から除く = 47.20
    ({"structure_type": "wall"}, 47.20, "mlit_wall_slab_inner"),
])
async def test_wall_structure_slab_resting_on_a_wall(
    async_db_session, test_organization, test_user, settings, slab_area, rule,
):
    """壁 4.0×0.2×2.85（上端 2.85）の上に床板 8.0×6.0×0.15（下端 2.85）。壁 = 4.0×2.85×2 + 0.2×2.85×2 = 23.94"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, settings)
    wall = _member(floor, "WAL", 4, .2, 2.85, 0, 0, 1.425, "W1")
    slab = _member(floor, "SLB", 8, 6, .15, 0, 0, 2.925, "S1")
    areas, breakdown = await _calculate(db, project, [wall, slab])
    assert areas[wall.id] == pytest.approx(23.94)
    assert areas[slab.id] == pytest.approx(slab_area)
    assert await _volume(db, slab.id) == pytest.approx(7.2)
    contact = [c for c in breakdown[str(slab.id)]["contacts"] if c["other_id"] == str(wall.id)]
    assert len(contact) == 1 and contact[0]["contact_area"] == pytest.approx(0.8)
    assert contact[0]["deducted"] is (rule is not None)
    assert contact[0]["deduction_rule"] == rule


async def test_settings_are_recorded_in_the_geometry_evidence(async_db_session, test_organization, test_user):
    """根拠（formwork_b の input_values）に、この計算で使った 5 つの設定を残す（最下階の柱と基礎柱は 2026-11-14 に足した）"""
    db = async_db_session
    settings = {"structure_type": "wall", "foundation_beam_column": "beam_through"}
    project, floor = await _project(db, test_organization, test_user, settings)
    south, north, beam, slab = _wall_building(floor, 3.8, 3.8)
    await _calculate(db, project, [south, north, beam, slab])
    await Spatial.calculate_formwork_areas(db, project.id)
    rows = (await db.execute(text("""
        SELECT input_values->'calculation_options' AS options, rule_applied FROM calculation_reasons
        WHERE project_id = :pid AND calculation_type = 'formwork_b'
    """), {"pid": project.id})).all()
    assert len(rows) == 4
    for options, rule_applied in rows:
        assert options == {"structure_type": "wall", "same_type_order": "ew_first",
                           "foundation_beam_column": "beam_through", "cross_floor_contacts": True,
                           "lowest_column_bottom": "standard", "slab_beam_contact": "deduct"}
        assert "壁式構造の壁と床板は先側控除" in rule_applied


async def test_edit_time_refresh_uses_the_structure_type(async_db_session, test_organization, test_user):
    """編集直後の形状の作り直し（refresh_cluster_geometry）も案件の区分の順序で減算する。

    壁式構造の WT1 で床板の厚さを 0.15 → 0.2 に直す（上端 3.0 のまま pos_z 2.9）。床板は壁と小梁に
    切られて (6.0−0.4)×3.8×0.2 = 4.256m³。壁は切られない（6.0×0.2×3.0 = 3.6）。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, {"structure_type": "wall"})
    south, north, beam, slab = _wall_building(floor, 4.0, 4.0)
    await _calculate(db, project, [south, north, beam, slab])
    await db.execute(text("UPDATE members SET height=0.2, pos_z=2.9 WHERE id=:id"), {"id": slab.id})
    await mark_stale(db, project.id, "部材の更新")
    await db.commit()
    result = await Spatial.refresh_cluster_geometry(db, project.id, {slab.id})
    assert result["status"] == "success"
    assert await _volume(db, slab.id) == pytest.approx(4.256)
    assert await _volume(db, south.id) == pytest.approx(3.6)
    assert await _volume(db, beam.id) == pytest.approx(0.912)


async def test_fallback_diff_uses_the_chain_of_the_settings(async_db_session, test_organization, test_user):
    """バッチが失敗した時の個別の再試行（_fallback_diff_by_type）も、渡されたチェーンで同じ形を作る"""
    db = async_db_session
    settings = {"foundation_beam_column": "beam_through"}
    project, floor = await _project(db, test_organization, test_user, settings)
    c1, c2, beam = _foundation_beam_scene(floor, .8, .4, 1.2, 1.5)
    await _calculate(db, project, [c1, c2, beam])
    await db.execute(text("UPDATE members SET net_geometry = solid_geometry WHERE id = ANY(:ids)"),
                     {"ids": [c1.id, c2.id, beam.id]})
    await db.commit()
    chain = dict(sq.build_priority_chain(settings))
    await Spatial._fallback_diff_by_type(db, project.id, "COL", chain["COL"])
    await Spatial._fallback_diff_by_type(db, project.id, "FGB", chain["FGB"])
    assert await _volume(db, c1.id) == pytest.approx(0.768)
    assert await _volume(db, beam.id) == pytest.approx(2.880)


# ---------------------------------------------------------------------------------------------
# 積算式 A と控除内訳の文
# ---------------------------------------------------------------------------------------------
async def test_formula_a_reads_the_two_new_settings(async_db_session, test_organization, test_user):
    """積算式 A（B が無い時の代わり・参考の A 欄）も同じ設定で接続部を判定する。

    柱 0.6 角×0.8 と同じ幅の基礎梁 4.0×0.6×0.8（柱の面から入力・x 0.3..4.3）。柱を通す（既定）なら
    基礎梁の端 0.6×0.8 = 0.48㎡ は「同一幅の柱と梁等」で柱から引く: 0.6×0.8×4 − 0.48 = 1.44。
    基礎梁を通すなら 1.0㎡ 以下で引かない: 1.92。
    """
    db = async_db_session
    results = {}
    for junction in ("column_through", "beam_through"):
        project, floor = await _project(db, test_organization, test_user, {"foundation_beam_column": junction})
        column = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1", width=.6, depth=.6, height=.8,
                        pos_x=0, pos_y=0, pos_z=.4, is_confirmed=True)
        beam = Member(id=uuid4(), floor_id=floor.id, type="FGB", name="FG1", width=4.0, depth=.6, height=.8,
                      pos_x=2.3, pos_y=0, pos_z=.4, is_confirmed=True)
        db.add_all([column, beam])
        await db.commit()
        await EstimationService.calculate_project(db, project.id)
        results[junction] = (await db.execute(text("SELECT formwork_area FROM members WHERE id=:id"),
                                              {"id": column.id})).scalar_one()
    assert results == {"column_through": pytest.approx(1.44), "beam_through": pytest.approx(1.92)}


def test_deduction_review_names_the_wall_structure_rules():
    """控除内訳（AuditService）の判定の文も、壁式構造の 2 つの規則を名指しする"""
    from src.services.audit_service import contact_rows
    rows = contact_rows({"contacts": [
        {"other_name": "S1", "contact_area": 0.84, "deducted": True, "deduction_rule": "mlit_wall_slab_first"},
        {"other_name": "W1", "contact_area": 0.8, "deducted": True, "deduction_rule": "mlit_wall_slab_inner"},
    ]}, 1.0)
    assert [row["judgement"] for row in rows] == [
        "先側で控除（壁式構造の壁と床板は1㎡免除の対象外）",
        "控除（壁式構造の床板は壁の内法・1㎡免除の対象外）",
    ]


def _box(kind, width, depth, height, x, y, z, name):
    return SimpleNamespace(id=uuid4(), name=name, type=kind, width=width, depth=depth, height=height,
                           pos_x=x, pos_y=y, pos_z=z, bottom_face_policy=None, properties=None)


@pytest.mark.parametrize("wall_structure,expected", [(False, 37.2), (True, 36.3)])
def test_formula_a_wall_counts_the_wall_slab_connection_in_wall_structure(wall_structure, expected):
    """A 式の壁: 床板 6.0×3.8（y 0.1..3.9）が北面に 6.0×0.15 = 0.9㎡ 接する。
    ラーメン構造は 1.0㎡ 以下で引かない: 6.0×3.0×2 + 両端 0.2×3.0×2 = 37.2。
    壁式構造は面積によらず引く: 37.2 − 0.9 = 36.3（A 式は小梁の所を除かない＝入力の箱どうしの接触）
    """
    wall = _box("WAL", 6, .2, 3, 0, 0, 1.5, "W1")
    slab = _box("SLB", 6, 3.8, .15, 0, 2, 2.925, "S1")
    result = EstimationService._calc_wall(wall, 6, 3, .2, [], .5, [wall, slab], wall_structure=wall_structure)
    assert result.net_area == pytest.approx(expected)
    assert any("壁式構造の壁と床板" in reason for reason in result.reasons) is wall_structure


@pytest.mark.parametrize("wall_structure,expected", [(False, 48.0), (True, 47.2)])
def test_formula_a_slab_resting_on_a_wall_in_wall_structure(wall_structure, expected):
    """A 式の床板: 壁 4.0×0.2（上端 2.85）に載る底面 0.8㎡。壁式構造は面積によらず底面から除く"""
    slab = _box("SLB", 8, 6, .15, 0, 0, 2.925, "S1")
    wall = _box("WAL", 4, .2, 2.85, 0, 0, 1.425, "W1")
    result = EstimationService._calc_slab(slab, 8, .15, 6, [], .5, [slab, wall], wall_structure=wall_structure)
    assert result.net_area == pytest.approx(expected)


@pytest.mark.parametrize("column_through", [True, False])
@pytest.mark.parametrize("column,beam_width,beam_height,column_height,expected", [
    # 柱 0.8 角×1.5 に幅 0.4・せい 1.2 の基礎梁: 接続 0.48㎡ は 1.0㎡ 以下で引かない = 0.8×4×1.5 = 4.80
    (.8, .4, 1.2, 1.5, 4.80),
    # 柱 1.0 角×2.0 に幅 0.6・せい 1.8 の基礎梁: 接続 1.08㎡ は 1.0㎡ 超で引く = 8.00 − 1.08 = 6.92
    (1.0, .6, 1.8, 2.0, 6.92),
])
def test_formula_a_column_keeps_the_threshold_for_a_foundation_beam_of_another_width(
    column_through, column, beam_width, beam_height, column_height, expected,
):
    """A 式の柱: 幅の違う基礎梁は、柱を通す時も基礎梁を通す時も従来どおり 1.0㎡ で判定する（独立期待値 FBA・FBB と同じ）"""
    col = _box("COL", column, column, column_height, 0, 0, -column_height / 2, "C1")
    beam = _box("FGB", 5.0, beam_width, beam_height, column / 2 + 2.5, 0, -beam_height / 2, "FG1")
    result = EstimationService._calc_column(col, column, column_height, column, [col, beam],
                                            column_through=column_through)
    assert result.net_area == pytest.approx(expected)


# ---------------------------------------------------------------------------------------------
# 区分の順序の末尾: 階段 → その他（2026-11-28・決定 15 の ⑤）
#   基準 第4編第1章第2節「躯体は、積算上一般に基礎、柱、梁、床板、壁、階段及びその他の各部分に区分する。
#   ただし、壁式構造の場合は、基礎、壁（壁梁を含む）、小梁、床板、階段及びその他の各部分に区分」。
#   庇・パラペットは「その他」。それまでの製品は パラペット・庇 → 階段 の順で、重なりが庇の側に属していた。
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("settings", COMBOS)
def test_stairs_precede_the_other_parts(settings):
    """どちらの構造でも、階段は壁のあと・パラペットと庇（その他）の先。パラペットと庇は同じ区分"""
    for other in ("PAR", "EVE"):
        assert member_precedes("STR", other, settings) and not member_precedes(other, "STR", settings), other
        assert member_precedes("WAL", other, settings) and member_precedes("HRW", other, settings), other
    assert member_precedes("WAL", "STR", settings) and member_precedes("SLB", "STR", settings)
    assert not member_precedes("PAR", "EVE", settings) and not member_precedes("EVE", "PAR", settings)
    chain = dict(sq.build_priority_chain(settings))
    assert "STR" in chain["PAR"] and "STR" in chain["EVE"]
    assert not {"PAR", "EVE"} & set(chain.get("STR", []))


async def test_stair_overlap_belongs_to_the_stair_and_its_box_is_not_a_contact(
    async_db_session, test_organization, test_user,
):
    """階段 1.2（東西）×3.0（南北）×高さ 1.5（x −0.6〜0.6・y −1.5〜1.5・z 0〜1.5）、
    東に庇 1.0×1.0×厚さ 0.15（x 0.4〜1.4・y −0.5〜0.5・z 1.35〜1.5。階段に 0.2 食い込む）、
    西にパラペット 0.2×3.0×高さ 1.0（x −0.8〜−0.6・z 0〜1.0。階段の西の面に 3.0×1.0 = 3.0㎡ で接する）。

    体積: 重なり 0.2×1.0×0.15 = 0.030 は、さきの部分の階段に属する。
      階段 1.2×3.0×1.5 = 5.400（引かない）、庇 1.0×1.0×0.15 − 0.030 = 0.120、パラペット 0.2×3.0×1.0 = 0.600。
    パラペットの面積（形の計算の採用値）: 両面 3.0×1.0×2 + 両端 0.2×1.0×2 = 6.40。階段の箱は実際の階段の形でないので、
      さきの部分でも面の接触の相手にしない（接する 3.0㎡ を引かない。引くと箱の面の分だけ拾い漏れる）。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    stair = _member(floor, "STR", 1.2, 3.0, 1.5, 0, 0, 0.75, "S1")
    eave = _member(floor, "EVE", 1.0, 1.0, 0.15, 0.9, 0, 1.425, "E1")
    parapet = _member(floor, "PAR", 0.2, 3.0, 1.0, -0.7, 0, 0.5, "P1")
    areas, breakdown = await _calculate(db, project, [stair, eave, parapet])
    assert await _volume(db, stair.id) == pytest.approx(5.400)
    assert await _volume(db, eave.id) == pytest.approx(0.120)
    assert await _volume(db, parapet.id) == pytest.approx(0.600)
    assert areas[parapet.id] == pytest.approx(6.40)
    for member in (eave, parapet):
        assert not [c for c in breakdown[str(member.id)]["contacts"] if c["other_id"] == str(stair.id)], member.name
