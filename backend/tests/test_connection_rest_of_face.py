"""接続の範囲から「ほかの部材の物の所」を除いてから判定・控除する合成の試験（2026-11-21・岐阜の読み直しの不一致 3 部材）。

期待値は基準の読み（docs/verification/completion-condition-1/README.md の読み 1・2 と、差し込みの読み〈v18〉）から手で出した値で、
独立の手計算（handcalc_general.py）と同じ読み。製品のコードを使わない。

1. 差し込み（先の梁 A が後の梁 B の元の外形の中で終わる）の A の面のうち、B の外形の中の所は B との接続（数えない）。
   同じ面のほかの相手との接続の 1.0㎡ の判定は、その所を除いた範囲で行う（取り付く側は相手の面までの内法で測る）。
   岐阜の読み直しの 1F の小梁 b45 2 本（耐圧盤 FS65A の天端に底が載る。底と耐圧盤の接続 1.019㎡ のうち 0.053㎡ が
   b70B の中 → 0.966㎡ で引かない）。
2. 同一幅の柱と梁の接続（面積によらず引く）は、あとの部分（梁）が実際に接している所だけを引く（読み 2）。梁が先の部材
   （同じ種類の順で先の大梁など）に切られて柱の面に届いていない所は、その先の部材との接続（1.0㎡ の判定）。
   岐阜の読み直しの 3F の柱 C1C 1 本（同一幅の G2 1.1㎡ のうち 0.0965㎡ を先の B1 が占める）。
"""
from uuid import uuid4

from src.db.models import Floor, Member, Project
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


async def _project(db, organization, user):
    project = Project(id=uuid4(), name="接続の範囲の合成", organization_id=organization.id, created_by=user.id,
                      settings={})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add_all([project, floor])
    await db.flush()
    return project, floor


def _member(floor, kind, width, depth, height, x, y, z, name):
    """width は X（東西）の幅、depth は Y（南北）の幅、pos_z は階内の中心"""
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind, width=width, depth=depth, height=height,
                  pos_x=x, pos_y=y, pos_z=z, is_confirmed=True)


async def _calculate(db, project, members):
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    areas, breakdown = await Spatial.compute_formwork_breakdown(db, project.id)
    return {m.name: round(float(areas[m.id]), 2) for m in members}, {m.name: breakdown.get(str(m.id), {}) for m in members}


async def test_inserted_beam_bottom_on_a_slab_is_judged_without_the_part_inside_the_other_beam(
        async_db_session, test_organization, test_user):
    """東西の小梁 A（先・既定の同じ種類の順）が南北の小梁 B の中で終わり、A の底が下の床板の天端に載る。

    A: x 0〜3.4・y ±0.15・z -0.5〜0。B: x 3.2〜3.55・y ±2・z -0.5〜0（A の端 0.2m が B の中）。床板: 天端 z -0.5。
    A の底 3.4×0.3＝1.02㎡ のうち B の中 0.2×0.3＝0.06㎡ は B との接続（数えない）。床板との接続は 0.96㎡ ≤ 1.0㎡ で引かない。
    A ＝ 側面 2×(3.2×0.5) 3.2 ＋ 底 0.96 ＋ 空いた端 0.3×0.5 0.15 ＝ 4.31（今の製品は床板との接続を 1.02㎡ と見て引き 3.35）
    """
    project, floor = await _project(async_db_session, test_organization, test_user)
    members = [
        _member(floor, "BEM", 3.4, 0.3, 0.5, 1.7, 0.0, -0.25, "A"),
        _member(floor, "BEM", 0.35, 4.0, 0.5, 3.375, 0.0, -0.25, "B"),
        _member(floor, "SLB", 6.0, 6.0, 0.15, 2.0, 0.0, -0.575, "S"),
    ]
    areas, breakdown = await _calculate(async_db_session, project, members)
    assert areas["A"] == 4.31
    slab = [c for c in breakdown["A"].get("contacts", []) if c.get("other_name") == "S" and c.get("contact_area")]
    assert slab and not any(c["deducted"] for c in slab)


async def test_equal_width_beam_cut_by_an_earlier_girder_is_not_deducted_from_the_column(
        async_db_session, test_organization, test_user):
    """柱 C の北の面の前を東西の大梁 B1（先・既定の同じ種類の順）が通り、同じ幅で面のそろう南北の大梁 G2 が B1 に取り付く。

    C: 0.6×0.6・z 0〜3。B1: x ±3・y 0.3〜0.7・z 2.2〜3.0。G2: x ±0.3・y 0.3〜4.3・z 2.2〜3.0（B1 の中の所は B1 の物）。
    柱の北の面の前は全部 B1 の物で、G2 は柱に接していない。B1 との接続 0.6×0.8＝0.48㎡ ≤ 1.0㎡ で引かない。
    C ＝ 4×0.6×3 ＝ 7.2（今の製品は G2 の元の箱で同一幅の 0.48㎡ を引き 6.72）
    """
    project, floor = await _project(async_db_session, test_organization, test_user)
    members = [
        _member(floor, "COL", 0.6, 0.6, 3.0, 0.0, 0.0, 1.5, "C"),
        _member(floor, "GIR", 6.0, 0.4, 0.8, 0.0, 0.5, 2.6, "B1"),
        _member(floor, "GIR", 0.6, 4.0, 0.8, 0.0, 2.3, 2.6, "G2"),
    ]
    areas, breakdown = await _calculate(async_db_session, project, members)
    assert areas["C"] == 7.2
    assert sum(c["contact_area"] or 0 for c in breakdown["C"].get("contacts", [])
               if c.get("other_name") == "G2" and c["deducted"]) == 0


async def test_equal_width_beam_framing_into_the_column_is_still_deducted(
        async_db_session, test_organization, test_user):
    """守り: 先の部材が間に無い同一幅の取り合いは、今までどおり面積によらず引く。

    C: 0.6×0.6・z 0〜3。G2: x ±0.3・y 0.3〜4.3・z 2.2〜3.0。C ＝ 7.2 − 0.6×0.8 ＝ 6.72
    """
    project, floor = await _project(async_db_session, test_organization, test_user)
    members = [
        _member(floor, "COL", 0.6, 0.6, 3.0, 0.0, 0.0, 1.5, "C"),
        _member(floor, "GIR", 0.6, 4.0, 0.8, 0.0, 2.3, 2.6, "G2"),
    ]
    areas, _ = await _calculate(async_db_session, project, members)
    assert areas["C"] == 6.72
