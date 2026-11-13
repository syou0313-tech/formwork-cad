"""床板の底に、下の梁・基礎の天端が重ならずに接する所（2026-11-14・反省の台帳 14）。

通則(2)2)「梁と床板…の接続部は面積によらず」と仕様 2.3「梁・基礎と重なる範囲は常に底面から除きます」に、
重ならずに接する形を合わせる。「小梁天端 = スラブ下端」の小梁と、基礎梁と床板の間の増打ち（基礎梁）がこの形で、
今までは「それ以外」の 1.0㎡ の判定に落ち、1 か所 1.0㎡ 以下を床板の底から引いていなかった（岐阜薬科大学の
1 階の床で 95 部材・111.62㎡ 多かった）。柱・壁との接続は今までどおり 1.0㎡ の判定。

期待値は寸法からの手計算（床板は底面だけを数える。1F は高さ 0、基礎の階は -0.4）。床板はどれも 4×2=8㎡・
厚さ 0.15（天端 0・下端 -0.15）で、互いに 10m 離して置く。
  S1 × 小梁 B1（幅 0.35×長さ 2・天端 -0.15＝床板の下端）: 0.7㎡ を面積によらず引く → 8 − 0.7 = 7.3（直す前は 8.0）
  S2 × 増打ち U2（基礎梁 FGB・幅 0.6×長さ 1.5・基礎の階・天端 -0.15）: 0.9㎡ を引く → 7.1（直す前は 8.0）
  S3 × 壁 W3（厚さ 0.2×長さ 4・天端 -0.15）: 0.8㎡ は 1.0㎡ 以下なので引かない → 8.0（今までどおり）
  S4 × 小梁 B4（すき間 1.5mm で下にある・天端 -0.1515）: 2mm 以下のすき間も接している → 7.3
  S5 × 大梁 G5（天端 0＝床板に食い込む今までの形・幅 0.35×長さ 2）: 床板は梁に切られて 7.3（今までどおり）
梁の型枠（底と両側と端）は床板と接する天端を数えないので、どれも変わらない。
"""
from uuid import uuid4

import pytest

from src.db.models import Floor, Member, Project
from src.services.calculation_constants import CalculationMode
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


async def _project(db, organization, user):
    project = Project(id=uuid4(), name="床板の底に接する梁", organization_id=organization.id, created_by=user.id,
                      settings={})
    base = Floor(id=uuid4(), project_id=project.id, name="基礎", elevation=-0.4)
    first = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, base, first])
    await db.flush()
    return project, base, first


def _member(floor, kind, name, x0, x1, y0, y1, z0, z1, elevation):
    """絶対の高さ z0..z1 の箱（pos_z は階の中の中心）"""
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind, width=round(x1 - x0, 4),
                  depth=round(y1 - y0, 4), height=round(z1 - z0, 4), pos_x=(x0 + x1) / 2, pos_y=(y0 + y1) / 2,
                  pos_z=round((z0 + z1) / 2 - elevation, 6), is_confirmed=True)


async def _calculate(db, project, members, mode=CalculationMode.STANDARD):
    """test_cross_floor_quantities と同じ流れ（形 → 立体 → 減算 → 型枠の内訳）"""
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, mode)


def _slab(floor, name, ox):
    return _member(floor, "SLB", name, ox, ox + 4, 0, 2, -0.15, 0.0, 0.0)


def _contacts(breakdown, member, other):
    return [c for c in breakdown[str(member.id)]["contacts"] if c.get("other_id") == str(other.id)]


async def test_slab_bottom_on_a_beam_or_foundation_beam_top_is_deducted_regardless_of_area(
    async_db_session, test_organization, test_user,
):
    db = async_db_session
    project, base, first = await _project(db, test_organization, test_user)
    s1, s2, s3, s4, s5 = (_slab(first, f"S{i}", 10.0 * (i - 1)) for i in range(1, 6))
    b1 = _member(first, "BEM", "b70", 1.0, 1.35, 0, 2, -0.65, -0.15, 0.0)
    u2 = _member(base, "FGB", "増打ち", 13.0, 13.6, 0, 1.5, -0.4, -0.15, -0.4)
    w3 = _member(first, "WAL", "W3", 20.0, 24.0, 0.9, 1.1, -3.0, -0.15, 0.0)
    b4 = _member(first, "BEM", "b70", 31.0, 31.35, 0, 2, -0.6515, -0.1515, 0.0)
    g5 = _member(first, "GIR", "G5", 41.0, 41.35, 0, 2, -0.7, 0.0, 0.0)
    areas, breakdown = await _calculate(db, project, [s1, s2, s3, s4, s5, b1, u2, w3, b4, g5],
                                        CalculationMode.STANDARD)

    assert areas[s1.id] == pytest.approx(7.3)
    assert areas[s2.id] == pytest.approx(7.1)
    assert areas[s3.id] == pytest.approx(8.0)
    assert areas[s4.id] == pytest.approx(7.3)
    assert areas[s5.id] == pytest.approx(7.3)
    for slab, other in ((s1, b1), (s2, u2), (s4, b4)):
        rows = _contacts(breakdown, slab, other)
        assert rows and all(r["deducted"] and r["deduction_rule"] == "mlit_slab_on_beam_top" for r in rows), rows
    wall_rows = _contacts(breakdown, s3, w3)
    assert wall_rows and not any(r["deducted"] for r in wall_rows), wall_rows
    assert not _contacts(breakdown, s5, g5) or all(r["deduction_rule"] != "mlit_slab_on_beam_top"
                                                  for r in _contacts(breakdown, s5, g5))
    # 梁の型枠は変わらない（底 0.35×2 + 両側 2×0.5×2 + 両端 0.35×0.5×2 = 3.05）
    assert areas[b1.id] == pytest.approx(3.05)
    assert areas[b4.id] == pytest.approx(3.05)
