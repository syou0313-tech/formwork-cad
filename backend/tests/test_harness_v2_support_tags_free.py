"""通り芯の交点に結べない符号は、断面が分かる時だけ符号の位置を探索の中心にして四角を探す。"""
import pytest

from src.services.harness_v2 import support_tags
from test_harness_v2_support_tags import edges, job, link, shape

FAR = (9000, 9000)
SECTION = {"幅_mm": 360, "せい_mm": 480}


def far_job(*contours):
    return job(lines=[e for c in contours for e in edges(c)])


def test_far_tag_with_section_and_one_rectangle_is_placed_without_a_crossing():
    box = shape(9000, 9000)
    result = support_tags.build_support_tags(far_job(box), [link(xy=FAR, kind="基礎", section=SECTION)])
    row, = result["候補"]
    value = row["値"]
    assert not result["交点待ち"]
    assert row["状態"] == "確定" and value["位置_mm"] == pytest.approx([9000, 9000])
    assert value["交点"] is None and value["通り"] is None
    assert value["探索の中心"] == "符号の位置" and value["交点に結べない"] is True
    assert "通り芯の交点には結べていない" in row["理由"]
    assert sorted(n for side in value["四辺の原線"] for n in side) == [0, 1, 2, 3]


def test_two_rectangles_stay_unknown_and_not_placed():
    a, b = shape(9000, 9000), shape(9300, 9000)
    result = support_tags.build_support_tags(far_job(a, b), [link(xy=FAR, kind="基礎", section=SECTION)])
    row, = result["候補"]
    assert row["状態"] == "不明" and row["値"]["位置_mm"] is None and row["値"]["外周_mm"] is None
    assert row["値"]["探索結果"] == "複数" and len(row["値"]["位置の選択肢"]) == 2


def test_no_rectangle_stays_waiting_for_a_crossing():
    result = support_tags.build_support_tags(far_job(), [link(xy=FAR, kind="基礎", section=SECTION)])
    row, = result["交点待ち"]
    assert not result["候補"] and row["状態"] == "不明" and row["値"]["探索結果"] == "交点待ち"
    assert row["値"]["位置_mm"] is None


def test_far_tag_without_section_and_far_column_are_as_before(monkeypatch):
    box = shape(9000, 9000)
    result = support_tags.build_support_tags(
        far_job(box), [link("F1", xy=FAR, kind="基礎"), link("C1", xy=FAR, kind="柱", section=SECTION)])
    assert not result["候補"] and len(result["交点待ち"]) == 2
    assert all(r["値"]["探索結果"] == "交点待ち" and r["値"]["外周_mm"] is None for r in result["交点待ち"])


def test_tag_on_a_crossing_is_unchanged():
    box = shape(60, 35)
    result = support_tags.build_support_tags(job(lines=edges(box)), [link(section=SECTION)])
    row, = result["候補"]
    assert row["値"]["交点"] is not None and "探索の中心" not in row["値"] and row["状態"] == "確定"


def test_partner_narrows_two_far_rectangles_for_the_pad():
    footing, other = shape(9000, 9000, 800, 800), shape(9000, 9800, 800, 800)
    pad = shape(9000, 9000, 750, 750)
    j = far_job(footing, other, pad)
    tags = [link("F1", xy=(9000, 9000), kind="基礎", section={"幅_mm": 800, "せい_mm": 800}),
            link("FP1", xy=(9100, 9100), kind="基礎の上の台", section={"幅_mm": 750, "せい_mm": 750})]
    rows = support_tags.build_support_tags(j, tags)["候補"]
    by = {r["値"]["符号"]: r for r in rows}
    assert by["FP1"]["状態"] == "確定"
    # 近くの、同じく交点に結べない独立基礎の外周の中にある台だけが残る。
    ring = by["FP1"]["値"]["外周_mm"]
    assert all(abs(x - 9000) <= 375 + 1 and abs(y - 9000) <= 375 + 1 for x, y in ring)


def test_human_point_places_a_tag_whose_own_position_is_too_far(monkeypatch):
    box = shape(9000, 9000)
    j = far_job(box)
    row = link(xy=(12000, 9000), kind="基礎", section=SECTION)
    monkeypatch.setattr(support_tags, "_point_answer", lambda job, answer: tuple(answer["点"]) if answer else None)
    found = support_tags.build_support_tags(j, [row])
    assert not found["候補"] and len(found["交点待ち"]) == 1
    qid = "Q-mark-F73-link-S5-support-grid"
    pending, questions = support_tags._confirm_grid(j, [row], found, {qid: {"点": [9020, 9010]}}, 1500.0)
    placed, = found["候補"]
    assert not pending and placed["状態"] == "確定" and placed["値"]["交点"] is None
    assert placed["値"]["探索の中心"] == "人が指した点" and placed["値"]["交点の出どころ"] == "人"
    assert questions[0]["状態"] == "閉じた"

    found = support_tags.build_support_tags(j, [row])
    pending, questions = support_tags._confirm_grid(j, [row], found, {qid: {"点": [5000, 5000]}}, 1500.0)
    assert len(pending) == 1 and not found["候補"] and "受けなかった答え" in questions[0]


def test_downstream_beam_helpers_accept_supports_without_a_crossing():
    from src.services.harness_v2 import s5_tag_beams as beams

    def row(number, kind, w):
        ring = shape(0, 0, w, w)["外周_mm"]
        return {"番号": number, "状態": "確定", "値": {"種類": kind, "通り": None, "交点": None, "外周_mm": ring,
                                                 "探索結果": "一つ", "積算の種類": "基礎柱"}}
    footing, pad = row("f", "独立基礎", 800), row("p", "基礎の上の台", 750)
    assert beams._nested_footings([footing, pad]) == {}
    assert beams.grid_pedestals([footing, pad]) == {}
    rails = [((-2000, -100), (2000, -100)), ((-2000, 100), (2000, 100))]
    assert beams.pending_pedestals([(footing, 0)], {}, rails) == []
    beams.default_pad_face([pad], [(footing, 0)], rails, 0)  # 落ちないこと
