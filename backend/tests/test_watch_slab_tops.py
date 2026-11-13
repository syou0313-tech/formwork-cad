"""梁と床板の上下の見張り（2026-11-13・反省の台帳 12）。わざと作った小さな建物で確かめる（顧客の図面は使わない）。

守りたいこと（2026-11-13 壁打ちの決め）:
- 下に離れた梁に載る床板をすべて、区画ごとに 1 つの質問に出す。内訳は「梁がすべて下 N 枚／一部の梁だけ下 M 枚」。
  推奨は付けない。「梁の天端に合わせて下げる」は梁がすべて下の床板だけを直す（一部の梁だけ下の床板はまとめて直さない）
- 一部の梁だけ下の床板は、1 枚ずつ直すか「このまま」と答えるまで疑いに残る。直した床板は疑いから外れる
- 気づきすぎない: 普通の床（梁の天端＝床板の天端）・床板の厚みの中の梁（b70(-100) の形）・ほかの階の梁・土間
- 梁の天端の「直す」が床板と離れる梁を作る数を出す（after_moves）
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


def test_region_lists_every_slab_over_lowered_beams_and_fixes_only_the_floating_ones():
    found, checks = run(grid(MIDDLE) + slabs())
    (row,) = found
    assert row.key == "slab_tops:region:f-2:gx10" and row.recommended is None and row.handling == "ask"
    assert row.title == "梁と床板が上下に離れた区画（2F・床板 4 枚）"
    assert [o.value for o in row.options] == ["fix", "fix_value", "as_is"]
    assert row.options[0].label == "梁がすべて下の床板だけ、梁の天端に合わせて下げる（2FL-500 1 枚）"
    # 直すのは梁がすべて下の s10 だけ（左・右・上の升目は一部の梁だけ下＝まとめて直さない）
    assert row.fix == {"count": 1, "value": True, "floor": "2F", "members": [
        {"id": "s10", "name": "S15A", "floor_id": "f-2", "from_m": TOP, "to_m": DOWN, "rule": "2FL-500",
         "because": "床板の天端の質問の答え「梁の天端に合わせて下げる」（2FL-500）"}]}
    assert row.details[0] == "梁がすべて下の床板 1 枚（S15A 1）: 天端 2FL-10 → 梁の天端 2FL-500 1 枚"
    assert row.details[1].startswith("一部の梁だけ下の床板 3 枚（S15A 3）")
    assert row.details[2] == "下に離れた梁 4 本（G1 2・G2 2）・離れ 0.34〜0.34m"
    assert row.convention == 18
    assert checks[0]["result"] == "suspect" and "梁がすべて下 1 枚・一部の梁だけ下 3 枚" in checks[0]["detail"]


def test_normal_floor_and_slab_thickness_beams_are_not_flagged():
    """普通の床・床板の厚みの中の梁（2FL-100・床板の下端 2FL-160 より上）・1 階の梁（3.35m 下）・土間は気づかない"""
    members = grid() + slabs() + grid(floor="f-1", prefix="lower-")
    members += [member("b70", "BEM", "b70", 3.0, 3.4, 0.0, 6.0, -0.1, 0.7)]       # 2FL-100（b70(-100) の形）
    members += [member("fg", "FGB", "FG1", 6.0, 12.0, 2.8, 3.2, -1.2, 1.0, floor="f-1"),
                member("dom", "DOM", "土間", 6.0, 12.0, 0.0, 6.0, 0.0, 0.15, floor="f-1")]
    found, checks = run(members)
    assert found == []
    assert all(c["result"] == "ok" for c in checks)


def test_partial_slabs_stay_until_each_is_fixed_or_answered():
    """梁がすべて下の床板を下げた後も、一部の梁だけ下の床板は「聞く」の疑いに残る（黙って消さない）。
    1 枚を読取確認で下げると、その床板は疑いから外れる"""
    found, _checks = run(grid(MIDDLE) + slabs({"s10": DOWN}))
    (row,) = found
    assert row.key == "slab_tops:region:f-2:gx11" and row.fix is None and row.recommended is None
    assert [o.value for o in row.options] == ["review", "as_is"]
    assert row.title.endswith("床板 3 枚）") and row.details[0].startswith("一部の梁だけ下の床板 3 枚")
    first = row
    found, _checks = run(grid(MIDDLE) + slabs({"s10": DOWN, "s00": DOWN}))
    (row,) = found
    # 1 枚を直しても、残る梁が同じなら同じ鍵（答えは「古い」になって聞き直す。答えが宙に浮かない）
    assert row.key == first.key and row.fingerprint != first.fingerprint and row.title.endswith("床板 2 枚）")
    # 全部を答えどおりに直すと、疑いは消える
    found, _checks = run(grid(MIDDLE) + slabs({"s10": DOWN, "s00": DOWN, "s20": DOWN, "s11": DOWN}))
    assert found == []


def test_beam_under_a_supported_slab_is_asked_without_fix():
    """床板の真ん中を通る小梁だけが 2FL-500（床板はまわりの梁が受ける）: 聞くだけで「直す」は無い"""
    members = grid() + slabs() + [member("b-low", "BEM", "b70", 0.0, 6.0, 2.8, 3.2, DOWN, 0.5)]
    found, _checks = run(members)
    (row,) = found
    assert row.key == "slab_tops:region:f-2:b-low" and row.fix is None and row.recommended is None
    assert row.details == ("一部の梁だけ下の床板 1 枚（S15A 1）: 下がるかは図面の床板の天端で決まる。"
                           "読取確認で 1 枚ずつ直すか、図面どおりなら「このまま」",
                           "下に離れた梁 1 本（b70 1）・離れ 0.34〜0.34m")


def test_slabs_stopping_at_beam_faces_are_found_too():
    """床板が梁の面で止まる描き方（重ならずに接する）でも、梁がすべて下の床板を直す候補にする"""
    found, _checks = run(grid(MIDDLE) + slabs(inset=0.2))
    (row,) = found
    assert row.key.startswith("slab_tops:region:f-2:") and [m["id"] for m in row.fix["members"]] == ["s10"]


def test_regions_are_split_by_floor_and_joined_by_shared_beams():
    """ほかの階の区画は別の質問。同じ下に離れた梁でつながる床板は 1 つの質問"""
    both = ("gy00", "gy10", "gy20", "gx00", "gx01", "gx10", "gx11")   # s00 と s10 が梁がすべて下（gy10 を共有）
    members = (grid(both) + slabs() + grid(tuple("one-" + mid for mid in MIDDLE), floor="f-1", prefix="one-")
               + slabs(floor="f-1", prefix="one-"))
    found, _checks = run(members)
    assert sorted(row.key for row in found) == ["slab_tops:region:f-1:one-gx10", "slab_tops:region:f-2:gx00"]
    second = next(row for row in found if row.key == "slab_tops:region:f-2:gx00")
    assert [m["id"] for m in second.fix["members"]] == ["s00", "s10"]


def test_slab_held_by_walls_is_not_offered_the_one_click_lowering():
    """壁の構造: 下の階の壁が床板を受け、梁は 1 本だけ 2FL-500 で床板の下を通る。梁がすべて下でも、壁が受けているので
    「下げる」は出さず、聞くだけにする（下の階の壁の上端が床板に届く。上の階の床板の上に立つ壁は受けとみなさない）"""
    slab = member("w-s", "SLB", "S15", 0.0, 6.0, 0.0, 6.0, TOP, 0.15)
    beam = member("w-b", "BEM", "b70", 0.0, 6.0, 2.8, 3.2, DOWN, 0.5)
    lower_wall = member("w-w", "WAL", "W18", 0.0, 0.2, 0.0, 6.0, -0.16, 3.0)      # 下の階の壁（上端が床板の下端）
    upper_wall = member("u-w", "WAL", "W18", 5.8, 6.0, 0.0, 6.0, 3.0, 3.0)        # 床板の上に立つ壁
    (row,), _ = run([slab, beam, lower_wall])
    assert row.fix is None and [o.value for o in row.options] == ["review", "as_is"]
    (row,), _ = run([slab, beam, upper_wall])
    assert row.fix is not None and [m["id"] for m in row.fix["members"]] == ["w-s"]


def test_fingerprint_changes_when_heights_change():
    first = run(grid(MIDDLE) + slabs())[0][0]
    second = run(grid(MIDDLE) + slabs({"s10": -0.2}))[0][0]   # 床板を少し下げた（まだ梁がすべて下）
    assert first.key == second.key and first.fingerprint != second.fingerprint


def test_after_moves_counts_new_separations():
    members = grid() + slabs()
    boxes = boxes_from(members, FLOORS)
    moves = {mid: 3.5 + DOWN for mid in MIDDLE}
    assert after_moves(boxes, moves) == {"separated_beams": 4, "touched_slabs": 4, "floating_slabs": 1}
    # 床板の厚みの中に収まる下げ方（2FL-100）では離れない
    assert after_moves(boxes, {mid: 3.5 - 0.1 for mid in MIDDLE}) == {
        "separated_beams": 0, "touched_slabs": 0, "floating_slabs": 0}


def test_level_text():
    assert level_text({"name": "2F"}, -0.5) == "2FL-500"
    assert level_text({"name": "RF"}, 0.0) == "RFL±0"
    assert level_text({"name": "基礎"}, -0.25) == "基礎の床から -250"
