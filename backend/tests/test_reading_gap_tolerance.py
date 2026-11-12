"""読取の誤差のすき間（2mm 以下）に強いか（わざとずらす試験・2026-11-13 計画の追記 10）。顧客の図面を使わない。

AI が読んだ位置は 0.5〜2mm ずれることがあり、本当は接している部材の間にすき間ができる（岐阜薬科大学の照合で
梁の端など 28 部材・7.12㎡ を型枠に数えていた・台帳 10）。計算は、面の外側 2mm 以下のすき間で向き合う相手を
接している所として数える（calculation_constants.CONTACT_GAP_M）。

- わざとずらす: 合成の建物（柱・大梁・小梁・床板・壁）を計算し、大梁を 0.5mm 平行に動かし（西の端に 0.5mm の
  すき間・東の端は柱に 0.5mm 入る）、小梁の両端・床板の辺を 1〜2mm 縮め、壁を 1.5mm 下げた写しを計算する。接続の相手と
  引く・引かないの組がそろい、数量の差は動かした辺の分（縮めた長さ × 面の幅。いちばん大きい床板で 0.001×5.6≒0.006㎡）と
  丸めの 0.01㎡ の範囲に収まる。立体は「中心 ± 1mm に丸めた寸法の半分」を 0.5mm の格子にそろえて作るので、寸法は mm の
  まま動かす（片方の端だけ 0.5mm 縮めた 5.3995m の部材は、丸めで元の形に戻る。読取の部材の寸法も mm）
- 3mm 離すと接していない（梁の端・大梁の底が型枠に戻る）。試験が見分けられることの確かめ
- 経路ごと: 梁と床板の接続（面積によらず引く決まり）・外形の帯を切る部材・別の階の部材（床板の底と下の階の壁の上端）
期待値は矩形の独立の手計算（製品のコードを使わない。各試験の説明に式を書く）。
"""
from uuid import uuid4

import pytest

from src.db.models import Floor, Member, Project
from src.services.calculation_constants import CalculationMode
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


async def _project(db, organization, name, elevations=(0.0,)):
    project = Project(id=uuid4(), name=name, organization_id=organization.id)
    floors = [Floor(id=uuid4(), project_id=project.id, name=f"{i + 1}F", elevation=e)
              for i, e in enumerate(elevations)]
    db.add_all([project, *floors])
    await db.flush()
    return project, floors


def _box(floor, name, kind, x0, x1, y0, y1, z0, z1):
    """外形（m）から部材を作る。位置は中心・高さは階の中の中心の高さ"""
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind,
                  width=round(x1 - x0, 6), depth=round(y1 - y0, 6), height=round(z1 - z0, 6),
                  pos_x=round((x0 + x1) / 2, 6), pos_y=round((y0 + y1) / 2, 6), pos_z=round((z0 + z1) / 2, 6))


async def _calculate(db, project, members):
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)


def _building(floor, *, beam_south=0.0, beam_north=0.0, slab_east=0.0, girder_east=0.0, wall_down=0.0):
    """柱 4 本（6m の升目）・大梁 4 本・中央の小梁 1 本・床板 2 枚・北の大梁の下の壁。引数の分だけ辺を離す
    （girder_east は南の大梁を東へ平行に動かす。ほかは縮める・下げる。どれも寸法は mm のまま）"""
    columns = [_box(floor, f"C{i}", "COL", x - .3, x + .3, y - .3, y + .3, 0, 3.0)
               for i, (x, y) in enumerate(((0, 0), (6, 0), (0, 6), (6, 6)))]
    return columns + [
        _box(floor, "G_S", "GIR", .3 + girder_east, 5.7 + girder_east, -.2, .2, 2.3, 3.0),
        _box(floor, "G_N", "GIR", .3, 5.7, 5.8, 6.2, 2.3, 3.0),
        _box(floor, "G_W", "GIR", -.2, .2, .3, 5.7, 2.3, 3.0),
        _box(floor, "G_E", "GIR", 5.8, 6.2, .3, 5.7, 2.3, 3.0),
        _box(floor, "B_M", "BEM", 2.85, 3.15, .2 + beam_south, 5.8 - beam_north, 2.5, 3.0),
        _box(floor, "S_W", "SLB", .2, 2.85 - slab_east, .2, 5.8, 2.85, 3.0),
        _box(floor, "S_E", "SLB", 3.15, 5.8, .2, 5.8, 2.85, 3.0),
        _box(floor, "W_N", "WAL", .3, 5.7, 5.9, 6.1, -wall_down, 2.3 - wall_down),
    ]


# 端の接続部（拾わない）は、端が相手に接していれば「端の接続部」、相手に少し入って切られていれば「切られてできた面」の
# 印になる。どちらも面積によらず拾わない接続部なので、比べでは同じに扱う（平行に動かした大梁の反対の端が柱に 0.5mm 入る）
_END_RULES = {"mlit_edge_contact": "end", "mlit_cut_face": "end"}


def _by_name(members, areas, breakdown):
    names = {str(m.id): m.name for m in members}
    quantities = {m.name: areas[m.id] for m in members}
    contacts = {(names[mid], names.get(c["other_id"]), bool(c["deducted"]),
                 _END_RULES.get(c.get("deduction_rule"), c.get("deduction_rule")))
                for mid, bd in breakdown.items() if mid in names for c in bd["contacts"]}
    gaps = {(names[mid], names.get(c["other_id"])): c["gap_mm"]
            for mid, bd in breakdown.items() if mid in names for c in bd["contacts"] if c.get("gap_mm")}
    return quantities, contacts, gaps


async def test_reading_gaps_up_to_two_millimetres_do_not_change_the_quantities(async_db_session, test_organization):
    project, (floor,) = await _project(async_db_session, test_organization, "わざとずらす試験（元）")
    original = _building(floor)
    base_q, base_contacts, base_gaps = _by_name(original, *await _calculate(async_db_session, project, original))

    project, (floor,) = await _project(async_db_session, test_organization, "わざとずらす試験（0.5〜2mm 離す）")
    shifted = _building(floor, beam_south=.001, beam_north=.002, slab_east=.001, girder_east=.0005, wall_down=.0015)
    areas, breakdown = await _calculate(async_db_session, project, shifted)
    shifted_q, shifted_contacts, shifted_gaps = _by_name(shifted, areas, breakdown)

    assert base_gaps == {}   # ぴったり接する建物には、すき間の印が付かない
    # 離した所には、すき間の印（mm）が付く（どれも接続のまま）。印は型枠を測る面の側に付くので、両方の面が型枠の
    # 面なら両側に付く（床板の側面・壁の上端は型枠の面でないので、床板・壁の側には付かない）
    assert shifted_gaps == {
        ("G_N", "W_N"): 1.5,   # 大梁の底と壁の上端（高さの向き）
        ("B_M", "G_S"): 1.0, ("G_S", "B_M"): 1.0,   # 小梁の南の端と大梁の面
        ("B_M", "G_N"): 2.0, ("G_N", "B_M"): 2.0,   # 小梁の北の端と大梁の面
        ("G_S", "C0"): 0.5, ("C0", "G_S"): 0.5,     # 大梁の西の端と柱（東の端は柱に 0.5mm 入る＝今までどおりの接続）
        ("B_M", "S_W"): 1.0,   # 小梁の西の面と床板（梁と床板の接続）
    }, shifted_gaps
    # 接続の相手と、引く・引かないの組がそろう
    assert shifted_contacts == base_contacts
    # 数量の差は動かした辺の分（いちばん大きい床板 S_W で 0.001×5.6≒0.006㎡）と丸めの範囲
    for name, value in base_q.items():
        assert shifted_q[name] == pytest.approx(value, abs=0.02), name


async def test_gaps_wider_than_the_reading_tolerance_are_not_contacts(async_db_session, test_organization):
    """3mm 離すと接していない: 大梁の底の壁の接続 5.4×0.2=1.08㎡ と、小梁の南の端 0.3×0.5=0.15㎡ が型枠に戻る"""
    project, (floor,) = await _project(async_db_session, test_organization, "わざとずらす試験（元）")
    original = _building(floor)
    base_q, _, _ = _by_name(original, *await _calculate(async_db_session, project, original))
    project, (floor,) = await _project(async_db_session, test_organization, "わざとずらす試験（3mm 離す）")
    far = _building(floor, beam_south=.003, wall_down=.003)
    far_q, far_contacts, _ = _by_name(far, *await _calculate(async_db_session, project, far))
    assert far_q["G_N"] - base_q["G_N"] == pytest.approx(1.08, abs=0.01)
    assert far_q["B_M"] - base_q["B_M"] > 0.12   # 端 0.15 − 縮んだ側面と底 約 0.004
    assert not any(c[0] == "G_N" and c[1] == "W_N" for c in far_contacts)


# 梁と床板（面積によらず梁の側で引く・通則(2)2)）が 1mm 離れていても、接続として引く。
#   梁 GIR 2×0.3×0.6（x 0..2 / y -0.15..0.15 / z 0..0.6）、床板 2×1×0.2（y 0.151..1.151 / z 0.4..0.6）
#   底 2×0.3=0.6 ＋ 側面 2×0.6×2=2.4 ＋ 空いた両端 0.3×0.6×2=0.36 − 接続 2×0.2=0.4 → 2.96（ぴったり接する時と同じ）
async def test_beam_and_slab_one_millimetre_apart_still_deduct_the_slab_thickness(async_db_session, test_organization):
    project, (floor,) = await _project(async_db_session, test_organization, "梁と床板のすき間")
    beam = _box(floor, "G1", "GIR", 0, 2, -.15, .15, 0, .6)
    slab = _box(floor, "S1", "SLB", 0, 2, .151, 1.151, .4, .6)
    areas, breakdown = await _calculate(async_db_session, project, [beam, slab])
    assert areas[beam.id] == pytest.approx(2.96)
    assert areas[slab.id] == pytest.approx(2.0)
    bd = breakdown[str(beam.id)]
    assert bd["undetermined_contacts"] == 0
    slab_contacts = [c for c in bd["contacts"] if c["other_id"] == str(slab.id)]
    assert [(c["deduction_rule"], c["deducted"], c.get("gap_mm")) for c in slab_contacts] == [
        ("mlit_beam_slab_first", True, 1.0)]


# 外形の帯を切る先の部材が梁の面から 1mm 離れていても、切る部材として扱う（床板の届き方と同じ判定）。
#   大梁 B（東西）x 0..6 / y 0..0.5 / z 0..1、直交する大梁 P x -0.325..0.325 / y -5..-0.001（B の面の 1mm 手前）、
#   床板 S x -3..0.3 / y -3..-0.001 / z 0.82..1（B の面の 1mm 手前。B にかかる x 0..0.3 は P の中）。
#   床板は B の面の外側 2mm 以内にあるので梁と床板の組の候補になるが、B にかかる所は全部 P に切られているので
#   梁と床板の接続ではない（切る部材の判定が床板と同じ届き方でないと、帯 0.3×0.18=0.054 を引いて 15.95 になる）。
#   B: 底 6×0.5=3.0 ＋ 側面 6×1 が 2 面（-y の面の P 0.325×1・S 0.3×0.18 は 1.0㎡ 以下で引かない）
#      ＋ 両端 0.5×1 が 2 面（P・S は端の面と重ならない）→ 16.0
async def test_a_cutting_member_one_millimetre_from_the_beam_still_cuts_the_slab_band(
        async_db_session, test_organization):
    project, (floor,) = await _project(async_db_session, test_organization, "外形の帯を切る部材のすき間")
    beam = _box(floor, "B", "GIR", 0, 6, 0, .5, 0, 1)
    crossing = _box(floor, "P", "GIR", -.325, .325, -5, -.001, 0, 1)
    slab = _box(floor, "S", "SLB", -3, .3, -3, -.001, .82, 1)
    areas, breakdown = await _calculate(async_db_session, project, [beam, crossing, slab])
    assert areas[beam.id] == pytest.approx(16.0)
    bd = breakdown[str(beam.id)]
    assert bd["undetermined_contacts"] == 0
    assert not any(c["other_id"] == str(slab.id) and c["deducted"] for c in bd["contacts"])


# 別の階の部材とも、2mm 以下のすき間なら接している（上の階の床板の底と、下の階の壁の上端が 1mm 離れている）。
#   1 階（高さ 0）の壁 6×0.2×3.0（z 0..3.0）、2 階（高さ 3.0）の床板 6×2×0.2（z 3.001..3.201）。
#   床板の底 6×2=12 − 壁の接続 6×0.2=1.2（1.0㎡ を超えるので引く）→ 10.8（離れていると見ると 12.0）
async def test_a_slab_one_millimetre_above_a_wall_on_the_floor_below_is_supported_by_it(
        async_db_session, test_organization):
    project, (lower, upper) = await _project(async_db_session, test_organization, "別の階のすき間", (0.0, 3.0))
    wall = _box(lower, "W1", "WAL", 0, 6, -.1, .1, 0, 3.0)
    slab = _box(upper, "S1", "SLB", 0, 6, -1, 1, .001, .201)
    areas, breakdown = await _calculate(async_db_session, project, [wall, slab])
    assert areas[slab.id] == pytest.approx(10.8)
    contacts = [c for c in breakdown[str(slab.id)]["contacts"] if c["other_id"] == str(wall.id)]
    assert [(c["deducted"], c.get("gap_mm")) for c in contacts] == [(True, 1.0)]
