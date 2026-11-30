"""梁の端が何にも載らず支えを越えた時、最後に横切った支えで止める（ER-DRW-37・板 T-D2 の (3)）。

形は岐阜の基礎伏図の FB235A（基礎小梁を大文字の B で書いた符号）と同じ種類: 符号の文字が通り芯の間にあり、
両端を符号から決められず、AI の読んだ端が当たる梁 FB2 を越えて隣の区画へ 1.9m 延びた。数は図面ごとの値にしない。
"""

from src.services.beam_end_trim import BEAM_END_SUPPORT_REACH_M, extend_short_ends, trim_dangling_ends
from src.services.slab_bays import Segment


def beam(name, direction, across, start, end, free=(True, True), kind="BEM", type_="FGB"):
    mid = (start + end) / 2
    x, y = (mid, across) if direction == "X" else (across, mid)
    return {"type": type_, "name": name, "_segment": Segment(direction, across, start, end), "_free_ends": free,
            "_kind": kind, "_x": x, "_y": y, "length_m": round(end - start, 2), "input_evidence": {}}


def support(name, direction, across, start, end, type_="FGB"):
    member = beam(name, direction, across, start, end, free=None, type_=type_)
    member.pop("length_m")
    return member


def test_end_past_the_beam_it_meets_stops_at_that_beam():
    # Y 方向の小梁が y=0 の梁から y=8.0 まで読まれ、途中の y=6.1 の梁を越えて何にも載らない
    small = beam("FB235A", "Y", 10.0, 0.0, 8.0, free=(False, True))
    members = [small, support("FB1", "X", 0.0, 0.0, 20.0), support("FB2", "X", 6.1, 0.0, 20.0)]
    trimmed = trim_dangling_ends(members, columns=[])
    assert trimmed == [{"symbol": "FB235A", "end": "end", "read_m": 8.0, "to_m": 6.1}]
    assert small["_segment"].end == 6.1 and small["length_m"] == 6.1 and small["_y"] == 3.05
    assert small["input_evidence"]["end_trimmed"] == {
        "rule": "ER-DRW-37", "ends": [{"end": "end", "read_m": 8.0, "to_m": 6.1}]}, "読んだ端を残す"


def test_end_read_at_the_face_of_a_beam_is_kept():
    # 端は当たる梁の面で読まれる（芯から梁幅の半分）。届く幅の中なら支えがあるとして変えない
    small = beam("b1", "Y", 10.0, 0.0, 6.1 - BEAM_END_SUPPORT_REACH_M + 0.05)
    members = [small, support("G1", "X", 0.0, 0.0, 20.0, "GIR"), support("G2", "X", 6.1, 0.0, 20.0, "GIR")]
    assert trim_dangling_ends(members, columns=[]) == []
    assert "end_trimmed" not in small["input_evidence"]


def test_end_on_a_column_or_a_wall_is_kept():
    small = beam("b1", "X", 5.0, 0.0, 9.0)
    wall = support("W1", "Y", 0.0, 0.0, 10.0, "WAL")
    girder = support("G1", "Y", 6.0, 0.0, 10.0, "GIR")
    assert trim_dangling_ends([small, wall, girder], columns=[{"_x": 9.0, "_y": 5.0}]) == []


def test_end_with_no_crossing_support_is_left_for_the_connectivity_watch():
    # 越えた支えが無い（片側が浮いたまま）。止める先が無いので変えない（見張りがつながっていない端として聞く）
    small = beam("b1", "X", 5.0, 0.0, 9.0, free=(False, True))
    assert trim_dangling_ends([small, support("G1", "Y", 0.0, 0.0, 10.0, "GIR")], columns=[]) == []


def test_cantilever_keeps_its_free_tip():
    # 片持ち梁は先が自由な端。AI の答え CAN・符号 CG／cFb はどちらも変えない
    for member in (beam("CG1", "X", 5.0, 0.0, 9.0, type_="GIR"), beam("cFb101", "X", 5.0, 0.0, 9.0),
                   beam("B9", "X", 5.0, 0.0, 9.0, kind="CAN", type_="BEM")):
        members = [member, support("G1", "Y", 0.0, 0.0, 10.0, "GIR"), support("G2", "Y", 6.0, 0.0, 10.0, "GIR")]
        assert trim_dangling_ends(members, columns=[]) == [], member["name"]


def test_end_on_a_grid_line_is_never_moved():
    # 通り芯に付いた端（_free_ends が偽）は読みのまま。止めるのは通り芯に付かなかった端だけ
    small = beam("b1", "X", 5.0, 0.0, 9.0, free=(False, False))
    members = [small, support("G1", "Y", 0.0, 0.0, 10.0, "GIR"), support("G2", "Y", 6.0, 0.0, 10.0, "GIR")]
    assert trim_dangling_ends(members, columns=[]) == []


def test_both_ends_past_supports_stop_at_the_nearest_crossing_each():
    small = beam("b1", "X", 5.0, -1.5, 11.0)
    members = [small] + [support(f"G{i}", "Y", x, 0.0, 10.0, "GIR") for i, x in enumerate((0.0, 4.0, 8.0))]
    trimmed = trim_dangling_ends(members, columns=[])
    assert [(t["end"], t["to_m"]) for t in trimmed] == [("start", 0.0), ("end", 8.0)]
    assert (small["_segment"].start, small["_segment"].end, small["_x"]) == (0.0, 8.0, 4.0)


def test_beam_that_does_not_reach_across_the_support_is_not_a_crossing():
    # 直交する梁の区間が小梁の芯の位置まで届かなければ、横切った支えにしない
    small = beam("b1", "Y", 10.0, 0.0, 8.0, free=(False, True))
    members = [small, support("FB2", "X", 6.1, 0.0, 5.0)]
    assert trim_dangling_ends(members, columns=[]) == []


# --- 支えに届かない端（ER-DRW-38・板 T-D2 の (4)） ---
# 形は岐阜の基礎伏図の Fb210A（エレベーターのピットの脇・通り芯の間の基礎小梁）と同じ種類: 図では両側の基礎梁 FB2 の
# 面から面まで描かれるが、AI が読んだ端は支えの手前 1〜2m で止まり、FB2 との接続（端の断面 1.26㎡）の欠除が出なかった。
GRID = {"X": [0.0, 8.4, 16.8], "Y": [0.0, 8.4]}


def test_end_short_of_the_beam_it_meets_is_extended_to_that_beam():
    small = beam("Fb210A", "Y", 4.0, 1.67, 7.14)
    members = [small, support("FB2", "X", 0.0, 0.0, 16.8), support("FB2", "X", 8.4, 0.0, 16.8)]
    assert trim_dangling_ends(members, columns=[]) == [], "越えた支えは無い（止める側ではない）"
    extended = extend_short_ends(members, columns=[], grid=GRID)
    assert extended == [{"symbol": "Fb210A", "end": "start", "read_m": 1.67, "to_m": 0.0},
                        {"symbol": "Fb210A", "end": "end", "read_m": 7.14, "to_m": 8.4}]
    assert (small["_segment"].start, small["_segment"].end, small["length_m"], small["_y"]) == (0.0, 8.4, 8.4, 4.2)
    assert small["input_evidence"]["end_extended"]["rule"] == "ER-DRW-38", "読んだ端を残す"


def test_support_beyond_the_next_grid_line_is_not_reached():
    # 端（y=2.0）から次の通り芯 y=8.4 までに支えが無く、支えは通り芯の先 y=12.0 にある。区画をまたいでは延ばさない
    small = beam("b1", "Y", 4.0, 0.0, 2.0, free=(False, True))
    members = [small, support("G1", "X", 12.0, 0.0, 16.8, "GIR")]
    assert extend_short_ends(members, columns=[], grid={"X": GRID["X"], "Y": [0.0, 8.4, 16.8]}) == []
    assert small["_segment"].end == 2.0 and "end_extended" not in small["input_evidence"]


def test_end_is_extended_only_to_the_nearest_support_ahead():
    # 端 y=3.0 の先に小梁 b2（y=5.0）と大梁（y=8.4）。一番近い b2 で止める
    small = beam("b1", "Y", 4.0, 0.0, 3.0, free=(False, True), type_="BEM")
    members = [small, support("b2", "X", 5.0, 0.0, 8.4, "BEM"), support("G1", "X", 8.4, 0.0, 16.8, "GIR")]
    assert [e["to_m"] for e in extend_short_ends(members, columns=[], grid=GRID)] == [5.0]


def test_end_reaching_a_column_ahead_is_extended_to_the_column():
    small = beam("b1", "X", 0.0, 0.0, 6.5, free=(False, True), type_="BEM")
    extended = extend_short_ends([small], columns=[{"_x": 8.4, "_y": 0.0}], grid=GRID)
    assert [e["to_m"] for e in extended] == [8.4]


def test_short_end_is_kept_without_grid_lines_or_on_a_cantilever_or_near_a_support():
    for member in (beam("CG1", "Y", 4.0, 0.0, 6.0, free=(False, True), type_="GIR"),
                   beam("FCG1", "Y", 4.0, 0.0, 6.0, free=(False, True)),
                   beam("b9", "Y", 4.0, 0.0, 6.0, free=(False, True), kind="CAN", type_="BEM"),
                   beam("b1", "Y", 4.0, 0.0, 8.4 - BEAM_END_SUPPORT_REACH_M + 0.05, free=(False, True), type_="BEM")):
        members = [member, support("G1", "X", 8.4, 0.0, 16.8, "GIR")]
        assert extend_short_ends(members, columns=[], grid=GRID) == [], member["name"]
    small = beam("b1", "Y", 4.0, 0.0, 6.0, free=(False, True), type_="BEM")
    assert extend_short_ends([small, support("G1", "X", 8.4, 0.0, 16.8, "GIR")], columns=[], grid={}) == []


def test_end_past_a_support_is_left_to_the_trim():
    # 越えた支えがある梁は trim_dangling_ends の受け持ち。止めた後は端が支えに付くので延ばさない
    small = beam("FB235A", "Y", 10.0, 0.0, 8.0, free=(False, True))
    members = [small, support("FB1", "X", 0.0, 0.0, 20.0), support("FB2", "X", 6.1, 0.0, 20.0),
               support("FB3", "X", 9.0, 0.0, 20.0)]
    assert extend_short_ends(members, columns=[], grid={"Y": [0.0, 6.1, 12.0]}) == []
    trim_dangling_ends(members, columns=[])
    assert extend_short_ends(members, columns=[], grid={"Y": [0.0, 6.1, 12.0]}) == []
    assert small["_segment"].end == 6.1
