"""梁の線が独立基礎の面で止まり同じ交点に基礎柱がある時、既定（基礎柱の面から面まで）の内法を仮で渡す。"""

from src.services.harness_v2 import s5_stage, s5_tag_beams, s6_stage
from test_harness_v2_pre3_support_geometry import JOB, beam, section
from test_harness_v2_s6 import ring


def footing(number, bounds, grid):
    return s5_stage.record(number, "交点の支え", {"種類": "独立基礎", "外周_mm": ring(*bounds), "通り": grid,
                                                  "探索結果": "一つ"}, "確定", "線", "試験用の支え", JOB)


def pad(number, bounds, grid, *, state="確定", kind="基礎柱", asked=False):
    value = {"種類": "基礎の上の台", "外周_mm": ring(*bounds), "通り": grid, "探索結果": "一つ"}
    if kind:
        value["積算の種類"] = kind
    if asked:
        value["積算の種類の問い"] = "Q-種類"
    return s5_stage.record(number, "交点の支え", value, state, "線", "試験用の台", JOB)


GRID_A, GRID_B = {"X": "A", "Y": "1"}, {"X": "B", "Y": "1"}


def join(*, pads=None, answers=None):
    rows = [footing("左基礎", (-300, -100, 0, 300), GRID_A), footing("右基礎", (1000, -100, 1300, 300), GRID_B),
            *(pads if pads is not None else [pad("左台", (-250, -20, -50, 220), GRID_A),
                                              pad("右台", (1050, -20, 1250, 220), GRID_B)])]
    index = s5_stage.geometry.nearby_index([r for r in rows if r["値"]["種類"] == "独立基礎"])
    source = beam()
    return source, s5_stage._join_beam(source, index, {s5_stage._scope_key(source["値"]): JOB}, answers or {},
                                       pedestals=s5_tag_beams.grid_pedestals(rows))


def test_confirmed_pedestals_give_a_provisional_clear_span_to_the_pedestal_faces():
    _, (row, _) = join()
    value = row["値"]
    assert row["状態"] == "仮"
    assert value["内法の長さ_mm"] == 1100 and value["内法の長さは仮"]
    assert value["両端の支え"] == {"始端": "左台", "終端": "右台"}
    taken = value["端の面の拾い方"]
    assert taken["採った扱い"] == "基礎柱の面まで（既定）"
    assert taken["基礎柱の面までの内法_mm"] == 1100 and taken["独立基礎の面までの内法_mm"] == 1000
    assert value["先に確かめる問い"] or row["問いの番号"]


def test_the_question_about_the_face_stays_open_and_the_beam_is_never_confirmed():
    _, (row, question) = join()
    assert row["状態"] == "仮" and (question or row["問いの番号"])


def test_unknown_pedestal_position_or_unanswered_kind_stay_pending():
    for pads in (
        [pad("左台", (-250, -20, -50, 220), GRID_A, state="仮"), pad("右台", (1050, -20, 1250, 220), GRID_B)],
        [pad("左台", (-250, -20, -50, 220), GRID_A, kind=None, asked=True), pad("右台", (1050, -20, 1250, 220), GRID_B)],
    ):
        _, (row, _) = join(pads=pads)
        assert row["値"]["内法の長さ_mm"] is None and "端の面の拾い方" not in row["値"]
        assert row["状態"] == "仮"


def test_without_pedestals_the_footing_faces_are_used_as_before():
    _, (row, _) = join(pads=[])
    assert row["値"]["内法の長さ_mm"] == 1000 and "端の面の拾い方" not in row["値"]
    assert row["状態"] == "確定"


def test_6_turns_the_provisional_clear_span_into_a_provisional_length():
    source, (row, _) = join()
    footings = [footing("左基礎", (-300, -100, 0, 300), GRID_A), footing("右基礎", (1000, -100, 1300, 300), GRID_B)]
    sec = {"番号": "断面1", "状態": "確定", "値": {"符号": "B1", "断面": {"幅_mm": 190}}}
    out, _ = s6_stage._beam(row, [], footings, JOB, [sec], [], [], None, {})
    assert out["状態"] == "仮"
    assert out["値"]["柱面で切った仮の長さ_mm"] == 1100


def test_a_beam_line_lying_along_a_pedestal_edge_still_finds_the_pedestal_face():
    found = s5_tag_beams.default_pad_face(
        [pad("台", (-250, -20, -50, 190), GRID_A)], [(footing("基礎", (-300, -100, 0, 300), GRID_A), None)],
        [[(0, 0), (1000, 0)], [(0, 190), (1000, 190)]], 0)
    assert found and sorted(found[1]) == [(-50.0, 0.0), (-50.0, 190.0)]
