"""軸組図の読みから壁の答えの下書きを作る（src/services/elevation_walls.wall_answer_drafts・2026-11-20・拾いこぼしを無くす 3 の 2 段目の (2)）。

下書きは読取の候補（未確認）。人の答え（wall_answers）と同じ形にするが、ここでは保存も計算もしない。
期待値は手計算。記録の縮尺は 2540/72 mm/pt（紙の上の 1mm ＝ 72/25.4 pt → 許容 100mm）、網掛けの横の間隔 20pt（約 706mm）、
角度 45°（網掛けの 1 本が高さ H の帯で横に H だけ進む）。
"""
import pytest

from src.services import elevation_walls as E
from src.services.wall_answers import normalized

from tests.test_elevation_walls import page

MM_PER_PT = 2540 / 72          # 紙の上の 1mm ＝ 100mm
STEP_PT = 20.0                 # 横の間隔 705.6mm
STEP_MM = STEP_PT * MM_PER_PT


def record(pieces_by_bay, *, height=4000, floor="2FL", upper="3FL", name="YA7", version=None, status="ok", angle: float | None = 45.0):
    """compact_record の形の 1 頁（通り芯 XA1・XA2・XA3 が 8,000mm おき）"""
    columns = list(E.PIECE_COLUMNS)
    rows = []
    for bay, pieces in pieces_by_bay.items():
        for lines, from_mm, to_mm, bottom, top in pieces:
            rows.append([bay, lines, from_mm, to_mm, bottom, top])
    pt = 8000 / MM_PER_PT
    measures = {"dimension_mm_per_pt": MM_PER_PT, "hatch_step_pt": STEP_PT}
    if angle is not None:
        measures["hatch_angle_deg"] = angle
    return {"version": E.READER_VERSION if version is None else version, "status": status, "reason": None,
            "measures": measures, "piece_columns": columns,
            "elevations": [{"name": name, "grids": [["XA1", 100.0], ["XA2", 100.0 + pt], ["XA3", 100.0 + 2 * pt]],
                            "floors": {floor: 0, upper: height},
                            "stories": [{"floor": floor, "upper": upper, "height_mm": height, "pieces": rows}]}]}


FACES = {("2FL", "YA7", "XA1", "XA2"): E.BayFaces(upper_mm=3300, clear_mm=7200),
         ("2FL", "YA7", "XA2", "XA3"): E.BayFaces(upper_mm=3300, clear_mm=7200)}


def one(drafts, start="XA1", end="XA2"):
    [row] = [d for d in drafts if (d["start"], d["end"]) == (start, end)]
    return row


def test_koshi_full_tare_and_koshi_tare():
    rec = record({"XA1-XA2": [(5, 400, 7600, 0, 650)],                       # 下に付く → 腰壁 650
                  "XA2-XA3": [(5, 400, 7600, 30, 3280)]})                    # 下と上（3,300）に付く → 全高
    drafts = E.wall_answer_drafts({43: rec}, FACES)
    assert one(drafts)["draft"] == {"kind": "koshi", "koshi_mm": 650, "koshi_from": "floor"}
    assert one(drafts, "XA2", "XA3")["draft"] == {"kind": "full"}
    rec = record({"XA1-XA2": [(5, 400, 7600, 2810, 3300)],                   # 上だけ → 垂壁 3,300 − 2,810 ＝ 490
                  "XA2-XA3": [(5, 400, 7600, 0, 650), (5, 400, 7600, 2810, 3290)]})   # 腰壁＋垂壁
    drafts = E.wall_answer_drafts({43: rec}, FACES)
    assert one(drafts)["draft"] == {"kind": "tare", "tare_mm": 490}
    assert one(drafts, "XA2", "XA3")["draft"] == {"kind": "koshi_tare", "koshi_mm": 650, "koshi_from": "floor",
                                                    "tare_mm": 490}
    # 下書きは人の答えと同じ形（保存の検査を通る）
    for row in drafts:
        key, value = normalized({"floor_id": "f-2", "line": row["line"], "start": row["start"], "end": row["end"],
                                 **row["draft"]})
        assert value["kind"] == row["draft"]["kind"]
    assert all(row["ask"] is None and row["page"] == 43 and row["tolerance_mm"] == 100 for row in drafts)


def test_tolerance_is_one_paper_millimetre():
    """許容は紙の上の 1mm（縮尺 × 72/25.4 pt）。ちょうどは付く、1mm 外れたら中ほど（聞く）"""
    at = E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 400, 7600, 100, 650)]})}, FACES)
    assert one(at)["draft"] == {"kind": "koshi", "koshi_mm": 650, "koshi_from": "floor"}
    off = E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 400, 7600, 101, 650)]})}, FACES)
    assert one(off)["draft"] is None and one(off)["ask"]["code"] == "middle"
    top = E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 400, 7600, 2800, 3200)]})}, FACES)
    assert one(top)["draft"] == {"kind": "tare", "tare_mm": 500}
    below = E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 400, 7600, 2800, 3199)]})}, FACES)
    assert one(below)["ask"]["code"] == "middle"


def test_partial_width_asks_with_the_hatch_step_allowance():
    """組の幅が区間の柱の面の間（clear_mm）に足りなければ聞く。足りなさの許し＝両端それぞれ
    max(0, 横の間隔 − 高さ ÷ tan 角度)（低い帯は網掛けの線が端まで届かない）＋ 許容"""
    # 高さ 650 の腰壁: 片端の許し 705.6 − 650 ＝ 55.6 ＋ 100 → 幅 7,200 − 2×155.6 ＝ 6,888.9 以上なら区間いっぱい
    ok = E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 456, 7345, 0, 650)]})}, FACES)    # 幅 6,889
    assert one(ok)["draft"]["kind"] == "koshi"
    short = E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 456, 7343, 0, 650)]})}, FACES)  # 幅 6,887
    assert one(short)["draft"] is None and one(short)["ask"]["code"] == "partial"
    # 高い帯（全高 3,300）は線が端まで届く: 許しは許容だけ → 幅 7,000 以上
    tall = E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 500, 7499, 0, 3300)]})}, FACES)  # 幅 6,999
    assert one(tall)["ask"]["code"] == "partial"


# 一部だけの壁の範囲（2026-11-23 第 83 回）: 通り XA1・XA2 の間 8,000、柱の面は各通りから内へ 400（柱の面の間 7,200）。
# 片側の許し＝max(0, 横の間隔 705.6 − 高さ ÷ tan 45°)＋紙の 1mm 100（腰壁 650: 155.6・全高 3,300: 100）
PART_FACES = {("2FL", "YA7", "XA1", "XA2"): E.BayFaces(upper_mm=3300, clear_mm=7200, grid_mm=8000,
                                                        faces_mm={"XA1": 400, "XA2": 400})}


@pytest.mark.parametrize("piece, faces_mm, want", [
    # 腰壁が XA1 の柱の面から: 組の左端 456 は面 400 から 56（≤ 155.6）→ 空き 0・長さ 3,000 − 400 ＝ 2,600
    ((5, 456, 3000, 0, 650), None, {"kind": "koshi", "koshi_mm": 650, "koshi_from": "floor",
                                    "length_mm": 2600, "range_from": "XA1", "offset_mm": 0}),
    # 全高が XA2 の柱の面（8,000 − 400 ＝ 7,600）まで: 長さ 7,600 − 4,000 ＝ 3,600
    ((5, 4000, 7600, 0, 3300), None, {"kind": "full", "length_mm": 3600, "range_from": "XA2", "offset_mm": 0}),
    # どちらの面にも付かない: 近い XA1 の面から空き 2,400 − 400 ＝ 2,000・長さ 4,400 − 2,400 ＝ 2,000
    ((5, 2400, 4400, 0, 3300), None, {"kind": "full", "length_mm": 2000, "range_from": "XA1", "offset_mm": 2000}),
    # 端ごとに柱の面の位置が違う（XA1 は 300・XA2 は 500）: XA2 の面 7,500 まで → 長さ 7,500 − 6,000 ＝ 1,500
    ((5, 6000, 7500, 0, 3300), {"XA1": 300, "XA2": 500},
     {"kind": "full", "length_mm": 1500, "range_from": "XA2", "offset_mm": 0}),
    # XA1 に柱が無い（None）: 通り芯（0）から測る → 長さ 2,000
    ((5, 0, 2000, 0, 3300), {"XA1": None, "XA2": 400},
     {"kind": "full", "length_mm": 2000, "range_from": "XA1", "offset_mm": 0}),
])
def test_part_hatch_gives_the_range_of_a_part_wall(piece, faces_mm, want):
    faces = dict(PART_FACES)
    if faces_mm is not None:
        key = ("2FL", "YA7", "XA1", "XA2")
        faces[key] = E.BayFaces(upper_mm=3300, clear_mm=8000 - sum(v or 0 for v in faces_mm.values()),
                                grid_mm=8000, faces_mm=faces_mm)
    drafts = E.wall_answer_drafts({1: record({"XA1-XA2": [piece]})}, faces)
    assert one(drafts)["ask"] is None
    assert one(drafts)["draft"] == want
    # 人の答えと同じ形（保存の検査を通る・どちらの端からは区間の端の通りの名前）
    _key, value = normalized({"floor_id": "f-2", "line": "YA7", "start": "XA1", "end": "XA2", **want})
    assert value["length_mm"] == want["length_mm"] and value["range_from"] == want["range_from"]


def test_part_range_measures_from_the_grid_named_first_in_the_drawing():
    """組の位置は軸組図の区間の左の通りから。区間が「XA2-XA1」の順に描かれていれば、左は XA2"""
    faces = {("2FL", "YA7", "XA1", "XA2"): E.BayFaces(upper_mm=3300, clear_mm=7200, grid_mm=8000,
                                                       faces_mm={"XA1": 300, "XA2": 500})}
    drafts = E.wall_answer_drafts({1: record({"XA2-XA1": [(5, 500, 2500, 0, 3300)]})}, faces)
    assert one(drafts)["draft"] == {"kind": "full", "length_mm": 2000, "range_from": "XA2", "offset_mm": 0}


@pytest.mark.parametrize("pieces, why", [
    # 腰壁と垂壁の組が違う範囲（答えは 1 つの範囲しか持てない）
    ([(5, 456, 3000, 0, 650), (5, 4000, 7600, 2810, 3300)], "組ごとに範囲が違う"),
    # 網掛けが柱の面の外へ（面 400 から 300 外・許し 100）
    ([(5, 100, 3000, 0, 3300)], "外へ出る"),
])
def test_part_range_asks_when_it_cannot_be_decided(pieces, why):
    drafts = E.wall_answer_drafts({1: record({"XA1-XA2": pieces})}, PART_FACES)
    assert one(drafts)["draft"] is None and one(drafts)["ask"]["code"] == "partial"
    assert why in one(drafts)["ask"]["reason"]


def test_part_range_is_not_given_without_the_face_positions():
    """物差しに柱の面の位置が無い（前の形の BayFaces）時は、前のとおり範囲を出さずに聞く"""
    drafts = E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 456, 3000, 0, 650)]})}, FACES)
    assert one(drafts)["draft"] is None and "範囲を出せない" in one(drafts)["ask"]["reason"]


def test_stray_single_lines_ask_as_stair_suspects():
    """網掛けと同じ向きの 1 本だけの線（岐阜の階段の脇・XA6/XA7 の垂壁）が同じ区間にあれば下書きにしない"""
    rec = record({"XA1-XA2": [(4, 550, 4513, -104, 844), (1, 4716, 4919, 997, 1149), (1, 6274, 6477, 2233, 2402)],
                  "XA2-XA3": [(1, 550, 838, 357, 662)]})
    drafts = E.wall_answer_drafts({44: rec}, FACES)
    assert one(drafts)["ask"]["code"] == "stray_lines" and "2 本" in one(drafts)["ask"]["reason"]
    assert one(drafts, "XA2", "XA3")["ask"]["code"] == "no_group"


@pytest.mark.parametrize("pieces, code", [
    ([(5, 400, 7600, 0, 650), (5, 400, 7600, 0, 650)], "mixed"),               # 同じ種類の組が 2 つ（横に分かれる）
    ([(5, 400, 7600, 0, 3290), (5, 400, 7600, 2810, 3290)], "mixed"),          # 全高とほかの種類
    ([(5, 400, 7600, 0, 650), (5, 400, 7600, 1000, 2000), (5, 400, 7600, 2810, 3300)], "middle"),
])
def test_groups_that_do_not_make_one_kind_ask(pieces, code):
    drafts = E.wall_answer_drafts({1: record({"XA1-XA2": pieces})}, FACES)
    assert one(drafts)["draft"] is None and one(drafts)["ask"]["code"] == code


def test_missing_faces_and_unread_records():
    """柱の面・上の部材の下端が分からない区間は聞く。読みの版の古い記録・読めなかった頁は使わない"""
    drafts = E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 400, 7600, 0, 650)]})}, {})
    assert one(drafts)["ask"]["code"] == "no_faces"
    assert E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 400, 7600, 0, 650)]}, version=0)}, FACES) == []
    assert E.wall_answer_drafts({1: record({"XA1-XA2": [(5, 400, 7600, 0, 650)]}, status="no_scale")}, FACES) == []
    assert E.wall_answer_drafts({1: None, 2: "x"}, FACES) == []


def test_record_without_angle_assumes_45_degrees():
    rec = record({"XA1-XA2": [(5, 456, 7345, 0, 650)]}, angle=None)
    assert one(E.wall_answer_drafts({1: rec}, FACES))["draft"]["kind"] == "koshi"


def test_same_bay_on_two_pages_must_agree():
    same = record({"XA1-XA2": [(5, 400, 7600, 0, 650)]})
    drafts = E.wall_answer_drafts({1: same, 2: same}, FACES)
    assert one(drafts)["draft"]["kind"] == "koshi" and one(drafts)["pages"] == [1, 2]
    other = record({"XA1-XA2": [(5, 400, 7600, 0, 750)]})
    drafts = E.wall_answer_drafts({1: same, 2: other}, FACES)
    assert one(drafts)["draft"] is None and one(drafts)["ask"]["code"] == "conflict"


def test_bay_names_are_sorted_like_answer_keys():
    rec = record({"XA2-XA1": [(5, 400, 7600, 0, 650)]})
    [row] = E.wall_answer_drafts({1: rec}, FACES)
    assert (row["floor"], row["line"], row["start"], row["end"]) == ("2FL", "YA7", "XA1", "XA2")


def test_from_the_synthetic_page_through_the_record():
    """合成の軸組図（test_elevation_walls.py の図・80mm/pt・横の間隔 3pt＝240mm）を読み、記録の形から下書きにする"""
    lines, words = page()
    result = E.elevation_walls_from_lines(lines, words)
    assert result["measures"]["hatch_angle_deg"] == 45.0
    rec = E.compact_record(result)
    faces = {("1FL", "Y1", "X1", "X2"): E.BayFaces(upper_mm=3400, clear_mm=6170),
             ("1FL", "Y1", "X2", "X3"): E.BayFaces(upper_mm=3600, clear_mm=5920)}
    drafts = E.wall_answer_drafts({45: rec}, faces)
    assert one(drafts, "X1", "X2")["draft"] == {"kind": "koshi", "koshi_mm": 650, "koshi_from": "floor"}
    assert one(drafts, "X2", "X3")["draft"] == {"kind": "tare", "tare_mm": 400}
