"""積算式 A の接続の規則（基準 第4編第2章第2節 通則(2)、2026-11-06）。

幾何 B と同じ規則。期待値は寸法からの手計算。B の照合は
docs/verification/2026-11-06-standard-quantities/oracle.py（HTTP 経由、部材別）で行う。
"""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.services.estimation_service import EstimationService as E
from src.services.quantity_validation import (
    STAIR_LANDING_NOT_COUNTED_NOTE,
    STAIR_SIDE_NOT_COUNTED_NOTE,
    quantity_review_notes,
)


def box(kind, w, d, h, x=0.0, y=0.0, z=0.0, policy=None, name=None):
    return SimpleNamespace(id=uuid4(), name=name or kind, type=kind, width=w, depth=d, height=h,
                           pos_x=x, pos_y=y, pos_z=z, bottom_face_policy=policy, properties={})


def column(member, *adjacent):
    return E._calc_column(member, member.width, member.height, member.depth, list(adjacent))


def beam(member, *adjacent):
    return E._calc_beam(member, member.width, member.height, member.depth, list(adjacent))


def wall(member, *adjacent):
    return E._calc_wall(member, member.width, member.height, member.depth, [], adjacent=list(adjacent))


def slab(member, *adjacent):
    return E._calc_slab(member, member.width, member.height, member.depth, [], adjacent=list(adjacent))


@pytest.mark.parametrize("beam_w,beam_h,expected", [(1.0, 1.0, 24.00), (0.85, 1.2, 22.98)])
def test_column_face_with_beam_uses_one_m2(beam_w, beam_h, expected):
    col = box("COL", 2, 2, 3, z=1.5)
    girder = box("GIR", 4, beam_w, beam_h, x=3, z=3 - beam_h / 2)
    assert column(col, girder).net_area == pytest.approx(expected)


def test_column_face_with_wall_is_deducted_regardless_of_order():
    col = box("COL", 1, 1, 3, z=1.5)
    assert column(col, box("WAL", 4, .4, 3, x=2.5, z=1.5)).net_area == pytest.approx(10.8)


def test_column_with_slab_each_face_uses_one_m2():
    col = box("COL", 2, 2, 3, z=1.5)
    assert column(col, box("SLB", 8, 8, .15, z=2.925)).net_area == pytest.approx(24.0)
    assert column(col, box("SLB", 8, 8, .6, z=2.7)).net_area == pytest.approx(19.2)


def test_beam_bottom_with_wall_uses_one_m2():
    girder = box("GIR", 5.4, .4, .7, z=2.65)
    # 底 2.16＋側 7.56＋空いた両端 .56
    assert beam(girder).net_area == pytest.approx(10.28)
    assert beam(girder, box("WAL", 5.4, .2, 2.3, z=1.15)).net_area == pytest.approx(10.28 - 1.08)
    assert beam(girder, box("WAL", 4, .2, 2.3, z=1.15)).net_area == pytest.approx(10.28)


def test_beam_end_counts_only_the_free_part():
    girder = box("GIR", 4, .4, .8, x=2, z=2.6)
    free = .4 * 4 + .8 * 4 * 2 + .4 * .8 * 2
    assert beam(girder).net_area == pytest.approx(free)
    # 右端 .32 のうち細い柱に接する .2×.8 を除く。面積によらず除く
    thin = box("COL", .6, .2, 3, x=4.3, z=1.5)
    assert beam(girder, thin).net_area == pytest.approx(free - .16)


def test_wall_ends_and_stair_exception():
    plain = box("WAL", .2, 5, 3, x=-.7, z=1.5)
    assert wall(plain).net_area == pytest.approx(31.2)
    # 階段は長手の面でも端でも引かない（基準 (5)2)）
    stair = box("STR", 1.2, 3, 1.75, z=.875)
    assert wall(plain, stair).net_area == pytest.approx(31.2)
    # 柱に接する端は拾わない
    sleeve = box("WAL", 2, .2, 3, x=1.3, z=1.5)
    assert wall(sleeve, box("COL", .6, .6, 3, z=1.5)).net_area == pytest.approx(12.6)
    # T 字の通る壁は接続 1.2㎡ を引く
    through = box("WAL", 6, .2, 3, z=1.5)
    assert wall(through, box("WAL", .4, 4, 3, y=2.1, z=1.5)).net_area == pytest.approx(36.0)


def test_slab_is_bottom_only_with_column_one_m2_and_beam_always():
    plate = box("SLB", 5, 5, .15, z=2.925)
    assert slab(plate).net_area == pytest.approx(25)
    assert slab(plate, box("COL", .6, .6, 3, z=1.5)).net_area == pytest.approx(25)
    assert slab(plate, box("COL", 1, 1, 3, z=1.5)).net_area == pytest.approx(25)
    assert slab(box("SLB", 8, 8, .15, z=2.925), box("COL", 2, 2, 3, z=1.5)).net_area == pytest.approx(60)
    # 梁と重なる範囲は面積によらず除く（4.4×.2＝.88）
    overlap = box("GIR", 4.4, .4, .7, x=0, y=-2.5, z=2.65)
    result = slab(box("SLB", 6, 5, .15, z=2.925), overlap)
    assert result.net_area == pytest.approx(30 - .88)
    assert result.bottom_formwork["contact_deduction_m2"] == pytest.approx(.88)


def test_foundation_beam_end_and_specified_bottom():
    footing = box("FND", 2, 2, .8, x=-3, z=.4)
    beam_member = box("FGB", 4, .4, .8, z=.4)
    result = E._calc_foundation_beam(beam_member, 4, .8, .4, [footing, box("FND", 2, 2, .8, x=3, z=.4)])
    assert result.net_area == pytest.approx(6.4)
    specified = box("FGB", 4, .4, .8, z=.4, policy="include")
    result = E._calc_foundation_beam(specified, 4, .8, .4, [footing, box("FND", 2, 2, .8, x=3, z=.4)])
    assert result.net_area == pytest.approx(8.0)


def test_stair_counts_treads_and_notes_uncounted_faces():
    member = SimpleNamespace(id=uuid4(), name="ST", type="STR",
                             properties={"step_count": 10, "riser": 175, "tread": 300})
    result = E._calc_stairs(member, 1.2, 1.75, 3.0)
    assert round(result.net_area, 2) == 9.87
    assert quantity_review_notes(member.properties, "STR") == [
        STAIR_SIDE_NOT_COUNTED_NOTE, STAIR_LANDING_NOT_COUNTED_NOTE]
    full = {**member.properties, "side_depth": 150, "landing_width": 1.2, "landing_depth": 1.5}
    assert quantity_review_notes(full, "STR") == []
