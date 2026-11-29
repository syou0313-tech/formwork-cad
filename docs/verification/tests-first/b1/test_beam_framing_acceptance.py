"""支えから支えへ架ける梁の受け入れ試験。座標と断面の単位は m。"""
from copy import deepcopy

import pytest

from src.services.import_reading_adoption import apply_span_from_length
from src.services.question_list import build_question_list
from src.services.watches.beam_framing import beam_framing
from src.services.watches.core import summarize, thresholds_from
from src.services.watches.floor_coverage import boxes_from

FLOORS = [{"id": "floor", "name": "試験階", "elevation": 0.0}]
GRIDS = {"floor": {"X": {"X1": 0.0, "X2": 6.0}, "Y": {"Y1": 0.0, "Y2": 6.0}}}
PAGE = 3
REGION = [0.15, 0.20, 0.75, 0.28]
PLAN_LONG_SIDE_M = 30.0


def part(name, kind, x, y, width, depth, height):
    return dict(id=name, name=name, type=kind, floor_id="floor", pos_x=x, pos_y=y,
                pos_z=-0.35, width=width, depth=depth, height=height)


def beam(name="G1", kind="GIR", *, right=5.7, offset=0.0, dimensioned=False):
    return {
        **part(name, kind, (0.3 + right) / 2, offset, 0.4, 0.7, 0.7),
        "direction": "X",
        "length_m": right - 0.3,
        "beam_reading": {"placement": {"direction": "X", **({"offset_y_m": offset} if dimensioned else {})}},
        "source_page": PAGE,
        "bbox_2d": REGION.copy(),
    }


def supports(right_kind="COL"):
    return [
        part("C1", "COL", 0.0, 0.0, 0.6, 0.6, 3.0),
        part("S2", right_kind, 6.0, 0.0, 0.6, 2.0 if right_kind == "WAL" else 0.6, 3.0),
    ]


def adopt_and_review(read_beams, support_members, *, plan_long_side_m):
    # 幹で架かり方を実装したら、この接続点を寸法引当後の補正・質問生成につなぐ。
    members = deepcopy(read_beams)
    for member in members:
        apply_span_from_length(member)
    all_members = [*members, *support_members]
    boxes = boxes_from(all_members, FLOORS)
    suspicions, checks = beam_framing(all_members, FLOORS, boxes, GRIDS, min_span=1.0)
    watch = summarize(suspicions, checks, None, thresholds_from(None))
    questions = build_question_list({}, watch=watch)["questions"]
    return members, [row for row in questions if row["source"] == "watch" and row["member"] == "beam"]


def ends(member):
    half = member["width"] / 2
    return member["pos_x"] - half, member["pos_x"] + half


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="支えの面まで梁を延ばす補正が未実装")
@pytest.mark.parametrize(("kind", "right_support"), [("GIR", "COL"), ("FGB", "WAL")])
def test_short_end_extends_to_support_face(kind, right_support):
    # 端の x=5.20 から支えの近い面 x=6.00−0.30 まで 0.50m。
    (member,), questions = adopt_and_review(
        [beam(kind=kind, right=5.2)], supports(right_support), plan_long_side_m=PLAN_LONG_SIDE_M,
    )

    assert ends(member) == pytest.approx((0.3, 5.7))
    assert (member["depth"], member["height"]) == pytest.approx((0.4, 0.7))
    assert questions == []


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="寸法の根拠がある梁の読取後の芯補正が未実装")
@pytest.mark.parametrize("kind", ["GIR", "FGB"])
def test_undimensioned_axis_inside_snap_width_moves_to_grid(kind):
    # 30m の 0.3% は 0.09m。芯のずれ 0.06m は吸着幅内。
    (member,), questions = adopt_and_review(
        [beam(kind=kind, offset=0.06)], supports(), plan_long_side_m=PLAN_LONG_SIDE_M,
    )

    assert member["pos_y"] == pytest.approx(0.0)
    assert ends(member) == pytest.approx((0.3, 5.7))
    assert questions == []


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="梁ごとの伏図確認と原図への案内が未実装")
def test_only_unrepairable_beam_reaches_plan_review_with_source():
    # 0.12m は吸着幅外。もう一方の梁は同じ階の別スパンにあり、芯を直せる。
    repairable = beam("G2", offset=0.06)
    repairable["pos_y"] += 6.0
    upper_supports = [dict(support, id=f"{support['id']}-2", pos_y=6.0) for support in supports()]
    members, questions = adopt_and_review(
        [beam(offset=0.12), repairable], [*supports(), *upper_supports], plan_long_side_m=PLAN_LONG_SIDE_M,
    )
    assert members[0]["pos_y"] == pytest.approx(0.12)
    assert ends(members[0]) == pytest.approx((0.3, 5.7))

    assert len(questions) == 1
    (question,) = questions
    assert question["stage_title"] == "伏図の読取確認"
    # 梁と原図を結ぶ項目名は幹の質問の契約に合わせる。
    assert question.get("member_id") == "G1"
    assert question.get("location") == {"page": PAGE, "bbox_2d": REGION}


@pytest.mark.parametrize(("kind", "name", "dimensioned"), [
    ("BEM", "B1", False), ("FGB", "Fb1", False), ("GIR", "G1", True),
])
def test_small_beams_and_dimensioned_offsets_remain_as_read(kind, name, dimensioned):
    (member,), questions = adopt_and_review(
        [beam(name, kind, offset=0.06, dimensioned=dimensioned)], supports(), plan_long_side_m=PLAN_LONG_SIDE_M,
    )

    assert member["pos_y"] == pytest.approx(0.06)
    assert ends(member) == pytest.approx((0.3, 5.7))
    assert questions == []
