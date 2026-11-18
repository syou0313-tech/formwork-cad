"""梁の芯と通り芯の離れの見張り（2026-11-18・反省の台帳 27）。

わざと梁を通り芯からずらした試験: 両端が通りに付いた大梁・基礎梁の芯が通り芯から外れていれば階ごとに聞き、
通り芯の上・芯の通りが付いた梁・小梁・人が通り芯を指した梁・寄りの寸法を読んだ梁では気づかない。
"""
from __future__ import annotations

from src.services.watches import summarize, thresholds_from
from src.services.watches.off_grid_beams import off_grid_beams, off_grid_rows

FLOORS = [{"id": "B", "name": "基礎", "elevation": -1.5}, {"id": "2F", "name": "2F", "elevation": 4.0}]
GRIDS = {"2F": {"X": {"X1": 0.0, "X2": 6.0, "X3": 12.0}, "Y": {"Y1": 0.0, "Y2": 7.0}},
         "B": {"X": {"X1": 0.0, "X2": 6.0, "X3": 12.0}, "Y": {"Y1": 0.0, "Y2": 7.0}}}


def beam(mid, type_="GIR", *, floor="2F", direction="X", x=3.0, y=0.0, ends=("X1", "X2"), line=None,
         offset=None, on_grid=False, name=None):
    placement = {"direction": direction, "from_grid": ends[0], "to_grid": ends[1]}
    if line:
        placement["grid_y" if direction == "X" else "grid_x"] = line
    if offset is not None:
        placement["offset_y_m" if direction == "X" else "offset_x_m"] = offset
    return {"id": mid, "floor_id": floor, "type": type_, "name": name or mid, "pos_x": x, "pos_y": y,
            "beam_reading": {"placement": placement, "on_grid": on_grid}}


def test_beams_moved_off_the_grid_line_are_asked_per_floor():
    members = [
        beam("G1", y=0.0),                                   # 通り芯の上（芯の通りは付かなかったが位置は合う）
        beam("G2", y=7.0 - 0.542, name="G2"),                # わざと 542mm 内側へ
        beam("G3", direction="Y", x=12.0 - 0.8, y=3.5, ends=("Y1", "Y2")),
        beam("F1", "FGB", floor="B", y=7.0 + 0.6),
    ]
    suspicions, checks = off_grid_beams(members, FLOORS, GRIDS)
    assert [s.key for s in suspicions] == ["off_grid_beams:B", "off_grid_beams:2F"]   # 低い階から
    upper = suspicions[1]
    assert upper.handling == "ask" and upper.high_m2 is None and upper.recommended is None
    assert "大梁 2 本" in upper.evidence and "542〜800mm" in upper.evidence
    assert "G2（X1〜X2・Y2 通りから 542mm）" in upper.evidence
    assert [d.split("（")[0] for d in upper.details] == ["G3", "G2"]                    # 離れの大きい順
    assert {o.value: o.resolves for o in upper.options} == {"as_is": True, "fix": False}
    assert "基礎梁 1 本" in suspicions[0].evidence
    assert checks == [dict(watch="off_grid_beams", label="梁の芯と通り芯",
                           target="両端が通りに付き芯の通りが付かない大梁・基礎梁 4 本", result="suspect",
                           detail="通り芯から外れた 3 本（2 階・542〜800mm）・通り芯の上 1 本")]


def test_snapped_small_pointed_offset_and_one_end_beams_are_not_asked():
    members = [
        beam("snapped", y=0.5, line="Y1"),                   # 取込が芯の通りを付けた（寄りは取込の判断）
        beam("small", "BEM", y=3.5),                         # 小梁は通り芯の間を走るのが普通
        beam("pointed", y=0.7, on_grid=True),                # 人が通り芯を指した
        beam("offset", y=0.25, offset=0.25),                 # 寄りの寸法を読んだ
        beam("one_end", y=0.7, ends=("X1", "")),             # 片方の端が通りに付いていない
        {"id": "manual", "floor_id": "2F", "type": "GIR", "name": "manual", "pos_x": 3.0, "pos_y": 0.7,
         "beam_reading": None},                              # 取込の記録が無い（手で入れた）
    ]
    suspicions, checks = off_grid_beams(members, FLOORS, GRIDS)
    assert suspicions == []
    assert checks[0]["result"] == "ok"
    assert checks[0]["detail"] == "通り芯の上 0 本・通り芯から外れた物は無い。人が通り芯を指した 1 本、寄りの寸法を読んだ 1 本"


def test_a_floor_without_grid_positions_is_counted_not_silently_passed():
    members = [beam("G1", floor="3F", y=0.7)]
    suspicions, checks = off_grid_beams(members, FLOORS, GRIDS)
    assert suspicions == []
    assert checks[0]["result"] == "skipped"
    assert "比べられない 1 本" in checks[0]["detail"]
    _, counts = off_grid_rows(members, GRIDS)
    assert counts["no_lines"] == 1 and counts["off_line"] == 0


def test_no_candidates_is_skipped_and_reading_noise_within_a_centimetre_is_on_the_line():
    assert off_grid_beams([], FLOORS, GRIDS)[1][0]["result"] == "skipped"
    suspicions, checks = off_grid_beams([beam("G1", y=7.0 - 0.009)], FLOORS, GRIDS)
    assert suspicions == [] and checks[0]["result"] == "ok"


def test_the_answer_goes_stale_when_a_beam_moves_and_fixing_all_beams_clears_the_question():
    members = [beam("G2", y=7.0 - 0.542), beam("G3", y=7.0 - 0.6, x=9.0, ends=("X2", "X3"))]
    first, _ = off_grid_beams(members, FLOORS, GRIDS)
    settings = {"watch_answers": {first[0].key: {"answer": "as_is", "fingerprint": first[0].fingerprint}}}
    assert summarize(first, [], settings, thresholds_from({}))["suspicions"][0]["state"] == "answered"
    # 読取確認で 1 本を通り芯に直すと、残りの答えは古くなる（答え直し）
    members[0]["pos_y"] = 7.0
    second, _ = off_grid_beams(members, FLOORS, GRIDS)
    assert second[0].fingerprint != first[0].fingerprint
    assert summarize(second, [], settings, thresholds_from({}))["suspicions"][0]["state"] == "stale"
    members[1]["pos_y"] = 7.0
    assert off_grid_beams(members, FLOORS, GRIDS)[0] == []


def test_the_fingerprint_does_not_depend_on_member_order():
    members = [beam("G2", y=7.0 - 0.542), beam("G3", y=7.0 - 0.6, x=9.0, ends=("X2", "X3"))]
    one, _ = off_grid_beams(members, FLOORS, GRIDS)
    two, _ = off_grid_beams(list(reversed(members)), FLOORS, GRIDS)
    assert one[0].fingerprint == two[0].fingerprint and one[0].evidence == two[0].evidence


def test_footing_small_beams_written_with_lowercase_b_are_counted_aside_not_asked():
    """基礎小梁は基礎梁の一覧に載って FGB で取り込まれるが、通り芯の間を走る（描き方の知識 35・計画 §15）。
    符号の梁の字が小文字の b なら外して数え、大文字の B（FB1）は基礎梁として聞き続ける"""
    members = [
        beam("Fb235", "FGB", floor="B", y=7.0 - 4.357, name="Fb235"),     # 区画の真ん中の基礎小梁
        beam("cFb101", "FGB", floor="B", y=7.0 - 2.133, name="cFb101"),
        beam("b1", "GIR", y=3.5, name="２ｂ１"),                          # 全角・階の数字つきの小梁の符号
        beam("FB1", "FGB", floor="B", y=7.0 + 2.415, name="FB1"),         # 大文字の B は基礎梁（外周の外へずれた）
    ]
    suspicions, checks = off_grid_beams(members, FLOORS, GRIDS)
    assert [s.key for s in suspicions] == ["off_grid_beams:B"]
    assert [d.split("（")[0] for d in suspicions[0].details] == ["FB1"]
    _, counts = off_grid_rows(members, GRIDS)
    assert counts["checked"] == 4 and counts["small_beam"] == 3 and counts["off_line"] == 1
    assert checks[0]["detail"].endswith("。符号が小文字の b の基礎小梁・小梁 3 本")


def test_small_beam_symbol_reads_only_the_lowercase_beam_letter():
    from src.services.watches.off_grid_beams import is_small_beam_symbol
    assert all(is_small_beam_symbol(n) for n in ("Fb235", "Fb210A", "cFb102", "b1", "sb12", "2b1", "Ｆｂ２３５"))
    assert not any(is_small_beam_symbol(n) for n in ("FB1", "FB235A", "B1", "G1", "FG4B", "増打ち", "", None, "Fb", "FbX1"))
