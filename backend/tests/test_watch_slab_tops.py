"""梁と床板の上下の見張り（2026-11-13・反省の台帳 12）。わざと作った小さな建物で確かめる（顧客の図面は使わない）。

守りたいこと:
- 梁の天端がすべて床板の下端より下にある床板（浮いた床板）を、区画ごとに「この区画の床板も下がりますか」と聞く。
  推奨は付けない。「梁の天端に合わせて下げる」は浮いた床板だけを直し、区画の境の床板（ほかの梁が受ける）は直さない
- 気づきすぎない: 普通の床（梁の天端＝床板の天端）・床板の厚みの中の梁（b70(-100) の形）・ほかの階の梁・土間
- 床板を下げた後は疑いが消える（境の梁は下げた床板を受ける）
- 床板を受けていない梁（床板はほかの梁が受ける）は聞くだけ（直さない）
- 梁の天端の「直す」が床板を浮かせる数を出す（after_moves）
- 床板が梁の面で止まる描き方（重ならずに接する）でも気づく
"""
from src.services.watches.floor_coverage import boxes_from
from src.services.watches.slab_tops import after_moves, level_text, slab_tops

FLOORS = [{"id": "f-1", "name": "1F", "elevation": 0.0}, {"id": "f-2", "name": "2F", "elevation": 3.5}]
TOP = -0.01          # 2FL-10（梁と床板の普通の天端）
DOWN = -0.5          # 2FL-500（【 】の梁の天端）


def member(mid, kind, name, x0, x1, y0, y1, top, height, floor="f-2"):
    return {"id": mid, "type": kind, "name": name, "floor_id": floor, "pos_x": (x0 + x1) / 2, "pos_y": (y0 + y1) / 2,
            "width": x1 - x0, "depth": y1 - y0, "height": height, "pos_z": top - height / 2}


def grid(lowered=(), floor="f-2", top=TOP, prefix=""):
    """3×2 の升目（6m）の梁。lowered に入れた梁は天端 2FL-500。梁の箱は通り芯から通り芯まで（幅 0.4m・せい 0.7m）"""
    beams = []
    for i, x in enumerate((0, 6, 12, 18)):
        for j, (y0, y1) in enumerate(((0, 6), (6, 12))):
            mid = f"{prefix}gy{i}{j}"
            beams.append(member(mid, "GIR", "G1", x - 0.2, x + 0.2, y0, y1, DOWN if mid in lowered else top, 0.7, floor))
    for j, y in enumerate((0, 6, 12)):
        for i, (x0, x1) in enumerate(((0, 6), (6, 12), (12, 18))):
            mid = f"{prefix}gx{i}{j}"
            beams.append(member(mid, "GIR", "G2", x0, x1, y - 0.2, y + 0.2, DOWN if mid in lowered else top, 0.7, floor))
    return beams


def slabs(tops=None, floor="f-2", inset=0.0, kind="SLB", prefix=""):
    """升目ごとの床板（厚さ 0.15m）。tops で升目ごとの天端を変える。inset > 0 は梁の面で止まる描き方"""
    out = []
    for i, (x0, x1) in enumerate(((0, 6), (6, 12), (12, 18))):
        for j, (y0, y1) in enumerate(((0, 6), (6, 12))):
            mid = f"{prefix}s{i}{j}"
            out.append(member(mid, kind, "S15A", x0 + inset, x1 - inset, y0 + inset, y1 - inset,
                              (tops or {}).get(mid, TOP), 0.15, floor))
    return out


# 真ん中の下の升目（s10: x 6〜12・y 0〜6）を囲む 4 本の梁が 2FL-500（岐阜の 2 階の【 】の区画の形）
MIDDLE = ("gy10", "gy20", "gx10", "gx11")


def run(members):
    return slab_tops(boxes_from(members, FLOORS), members, FLOORS)


def test_floating_slab_region_is_asked_without_recommendation():
    found, checks = run(grid(MIDDLE) + slabs())
    regions = [row for row in found if row.key.startswith("slab_tops:fix:")]
    assert len(regions) == 1 and not [row for row in found if row.key.startswith("slab_tops:ask:")]
    row = regions[0]
    assert row.key == "slab_tops:fix:f-2:s10" and row.recommended is None and row.handling == "ask"
    assert [o.value for o in row.options] == ["fix", "fix_value", "as_is"]
    assert row.options[0].label == "梁の天端に合わせて下げる（2FL-500 1 枚）"
    assert row.fix == {"count": 1, "value": True, "members": [
        {"id": "s10", "name": "S15A", "floor_id": "f-2", "from_m": TOP, "to_m": DOWN, "rule": "2FL-500",
         "because": "床板の天端の質問の答え「梁の天端に合わせて下げる」（2FL-500）"}]}
    # 区画の境の床板（左・右・上の升目）はほかの梁が受けるので下げない（内訳に数だけ出す）
    assert any(line.startswith("区画の境の床板 3 枚") for line in row.details)
    assert any("下に離れた梁 4 本" in line and "離れ 0.34〜0.34m" in line for line in row.details)
    assert row.convention == 18
    assert [c["result"] for c in checks] == ["suspect"]


def test_normal_floor_and_slab_thickness_beams_are_not_flagged():
    """普通の床・床板の厚みの中の梁（2FL-100・床板の下端 2FL-160 より上）・1 階の梁（3.35m 下）・土間は気づかない"""
    members = grid() + slabs() + grid(floor="f-1", prefix="lower-")
    members += [member("b70", "BEM", "b70", 3.0, 3.4, 0.0, 6.0, -0.1, 0.7)]       # 2FL-100（b70(-100) の形）
    members += [member("fg", "FGB", "FG1", 6.0, 12.0, 2.8, 3.2, -1.2, 1.0, floor="f-1"),
                member("dom", "DOM", "土間", 6.0, 12.0, 0.0, 6.0, 0.0, 0.15, floor="f-1")]
    found, checks = run(members)
    assert found == []
    assert all(c["result"] == "ok" for c in checks)


def test_lowered_slab_clears_the_question():
    """床板を梁の天端に合わせて下げた後は、疑いが消える（境の梁は下げた床板を受ける・境の床板はほかの梁が受ける）"""
    found, _checks = run(grid(MIDDLE) + slabs({"s10": DOWN}))
    assert found == []


def test_beam_that_supports_no_slab_is_asked_without_fix():
    """床板の真ん中を通る小梁だけが 2FL-500（床板はまわりの梁が受ける）: 聞くだけで「直す」は無い"""
    members = grid() + slabs() + [member("b-low", "BEM", "b70", 0.0, 6.0, 2.8, 3.2, DOWN, 0.5)]
    found, _checks = run(members)
    assert [row.key for row in found] == ["slab_tops:ask:f-2"]
    row = found[0]
    assert row.fix is None and row.recommended == "review"
    assert row.details == ("b70: 天端 2FL-500・上の床板の下端 2FL-160（床板 1 枚）",)


def test_slabs_stopping_at_beam_faces_are_found_too():
    """床板が梁の面で止まる描き方（重ならずに接する）でも、梁がすべて下なら浮いた床板として聞く"""
    found, _checks = run(grid(MIDDLE) + slabs(inset=0.2))
    assert [row.key for row in found] == ["slab_tops:fix:f-2:s10"]


def test_two_separate_regions_are_two_questions_and_whole_region_is_one():
    """離れた 2 か所は別の質問。つながった浮いた床板（同じ梁に重なる）は 1 つの質問"""
    left = ("gy00", "gy10", "gx00", "gx01")            # s00
    right = ("gy20", "gy30", "gx20", "gx21")           # s20
    found, _checks = run(grid(left + right) + slabs())
    assert sorted(row.key for row in found) == ["slab_tops:fix:f-2:s00", "slab_tops:fix:f-2:s20"]
    both = ("gy00", "gy10", "gy20", "gx00", "gx01", "gx10", "gx11")   # s00 と s10（gy10 を共有）
    found, _checks = run(grid(both) + slabs())
    assert [row.key for row in found] == ["slab_tops:fix:f-2:s00"] and found[0].fix["count"] == 2


def test_fingerprint_changes_when_heights_change():
    first = run(grid(MIDDLE) + slabs())[0][0]
    second = run(grid(MIDDLE) + slabs({"s10": -0.2}))[0][0]   # 床板を少し下げた（まだ浮いている）
    assert first.key == second.key and first.fingerprint != second.fingerprint


def test_after_moves_counts_floating_slabs_and_beams_losing_support():
    members = grid() + slabs()
    boxes = boxes_from(members, FLOORS)
    moves = {mid: 3.5 + DOWN for mid in MIDDLE}
    assert after_moves(boxes, moves) == {"floating_slabs": 1, "separated_beams": 4}
    # 床板の厚みの中に収まる下げ方（2FL-100）では浮かない
    assert after_moves(boxes, {mid: 3.5 - 0.1 for mid in MIDDLE}) == {"floating_slabs": 0, "separated_beams": 0}


def test_level_text():
    assert level_text({"name": "2F"}, -0.5) == "2FL-500"
    assert level_text({"name": "RF"}, 0.0) == "RFL±0"
    assert level_text({"name": "基礎"}, -0.25) == "基礎の床から -250"
