"""建具表の部分読取と平面図の照合についての監査指摘 17〜19。"""

import pytest

from src.services.harness_v2 import s6_stage as stage
from test_harness_v2_pre6b_wall import JOB, measured_wall
from test_harness_v2_s3 import page
from test_harness_v2_s4 import line, mark


@pytest.mark.parametrize("unread_symbol", ["", "???"])
def test_17_replaces_only_the_unread_row_and_preserves_its_cells(unread_symbol):
    raw = page([
        ["記号", "名称", "幅", "高さ", "個数", "姿図"],
        ["AW1", "窓", "1,000", "900", "1個", ""],
        [unread_symbol, "窓", "1,200", "800", "2個", ""],
    ])
    roles = {"pages": [{"page": 1, "図番": "J1", "図名": "建具表"}]}
    truth = {"source_sha256": "a" * 64, "pages": [{"page": 1}]}
    rows, pending = stage._read_joinery({1: raw}, roles, truth)
    assert [row["記号"] for row in rows] == ["AW1"]
    assert len(pending) == 1
    entered, questions, missing = stage._enter_joinery_tables(pending, {})
    assert not entered and len(missing) == 1
    (question,) = questions
    assert question["入力の型"] == "I4"
    assert list(question["見せる図"]["bbox_紙pt"]) == [10, 70, 70, 100]

    answer = {"升目": [{"記号": "AW2", "名称": "窓", "幅": "1,200", "高さ": "800", "個数": "2個"}]}
    entered, questions, missing = stage._enter_joinery_tables(pending, {question["番号"]: answer})
    assert not missing and questions[0]["状態"] == "閉じた"
    assert [row["記号"] for row in [*rows, *entered]] == ["AW1", "AW2"]
    (restored,) = entered
    assert restored["幅_mm"] == 1200 and restored["個数"] == 2
    assert restored["個数の原文"] == "2個"
    assert list(restored["姿図の位置_紙pt"]) == [310, 70, 370, 100]
    assert restored["出どころ"] == "人" and restored["頼った値"] == ["S0-aaaaaaaaaaaa-p1-raw"]


def plan_joinery(code):
    handoff = {"建物の座標": {"軸": {
        axis: {"図の向き": axis.lower(), "向き": 1, "ずらし_mm": 0} for axis in "XY"
    }}, "縮尺_mm_per_紙pt": 10}
    # A label and leader point to a 1000 mm opening interrupting both wall rails.
    segments = [
        line(0, 0, 50, 0), line(150, 0, 300, 0),
        line(0, 20, 50, 20), line(150, 20, 300, 20),
        line(50, 0, 50, 20), line(150, 0, 150, 20),
        line(100, 24, 100, 10),
    ]
    return {**JOB, "土台": handoff, "線": [(i, (*(v * 10 for v in stroke[:4]), *stroke[4:])) for i, stroke in enumerate(segments)],
            "原文": [mark(code, 100, 25), mark("ZX99", 250, 80)],
            "寸法の根拠": [{"端_mm": [(500, 250), (1500, 250)], "寸法_mm": 1000, "記録": "plan-width"}]}


def test_18_reads_only_the_symbol_linked_to_the_opening_without_a_table():
    job = plan_joinery("ZX17")
    marks = stage._raw_opening_marks({"plan": job}, [], [measured_wall()], opening_symbol=())
    assert [m["記号"] for m in marks] == ["ZX17"]
    rows, questions, _, checks = stage._door_ledger([], marks, [measured_wall()], [], None, {})
    assert len(rows) == len(questions) == 1
    assert rows[0]["値"]["平面図の個数"] == 1
    assert rows[0]["値"]["建具表の個数"] is None
    assert rows[0]["値"]["伏図で測った仮の幅_mm"] == 1000
    assert "plan-width" in rows[0]["頼った値"]
    assert checks == [False]


@pytest.mark.parametrize("code", ["AW3", "AD3"])
def test_18_reads_a_named_provisional_height_and_keeps_the_question_open(code):
    job = plan_joinery(code)
    # Keep the known symbol on the wall; the other word is unrelated to the opening.
    job["原文"][0] = mark(code, 100, 10)
    job["寸法の根拠"][0]["端_mm"] = [(500, 100), (1500, 100)]
    wall = measured_wall()
    wall["値"]["上に接する部材"] = "beam"
    wall["値"]["上端_mm"] = 2450
    wall["頼った値"].append("beam")
    marks = stage._raw_opening_marks({"plan": job}, [], [wall], opening_symbol=(),
                                     window_default={"高さ_mm": 900, "根拠": "試験用判断表"})
    assert len(marks) == 1
    rows, questions, _, checks = stage._door_ledger([], marks, [wall], [], None, {})
    (row,) = rows
    assert row["値"]["伏図で測った仮の幅_mm"] == 1000
    height = row["値"]["仮の高さ_mm"]
    assert type(height) in (int, float) and height > 0
    if code == "AD3":
        assert height == 2450
        assert "beam" in row["頼った値"]
    else:
        assert row["値"]["仮の高さの根拠"]
    assert row["状態"] == "仮" and checks == [False]
    assert len(questions) == 1 and questions[0]["状態"] == "開いている"


def ledger_parts():
    table = [{"記号": "ZX17", "幅_mm": None, "高さ_mm": 800, "個数": 2, "幅の原文": "1,?00",
              "高さの原文": "800", "個数の原文": "1個", "切り出し": {"頁": 2, "bbox_紙pt": [0, 0, 50, 20]},
              "頼った値": ["table-row"]}]
    marks = [{"記号": "ZX17", "壁": "wall", "図の情報": JOB}]
    return table, marks


def test_19_corrects_table_dimensions_and_count_before_closing_and_saving_meaning():
    table, marks = ledger_parts()
    walls = [measured_wall()]
    original, questions, _, checks = stage._door_ledger(table, marks, walls, [], None, {})
    assert checks == [False] and original[0]["状態"] == "仮"
    (question,) = questions
    selection_only = {question["番号"]: {"選んだ": "窓"}}
    _, unanswered, _, _ = stage._door_ledger(table, marks, walls, [], None, selection_only)
    assert unanswered[0]["状態"] == "開いている"

    answer = {question["番号"]: {
        "選んだ": "窓", "幅": "1,200", "高さ": "800", "個数": "1個",
        "根拠": {"頁": 2, "bbox_紙pt": [0, 0, 50, 20], "記録": "table-row"},
    }}
    rows, answered, dictionary, checks = stage._door_ledger(table, marks, walls, [], None, answer)
    assert checks == [True]
    (row,) = rows
    assert row["状態"] == "確定"
    assert row["値"]["幅_mm"] == 1200 and row["値"]["高さ_mm"] == 800
    assert row["値"]["平面図の個数"] == row["値"]["建具表の個数"] == 1
    assert row["差し替え"] and {"table-row", "wall"} <= set(row["頼った値"])
    assert answered[0]["状態"] == "閉じた"
    (meaning,) = dictionary
    assert (meaning["言い回し"], meaning["意味"], meaning["状態"], meaning["根拠の記録"]) == (
        "ZX", "窓", "確定", row["番号"],
    )


def test_19_uses_a_confirmed_dictionary_row_and_holds_a_conflict():
    table, marks = ledger_parts()
    table[0].update({"幅_mm": 1200, "幅の原文": "1,200", "個数": 1})
    meanings = [{"種類": "建具", "言い回し": "ZX", "意味": "窓", "状態": "確定", "根拠の記録": "prior"}]
    rows, questions, _, checks = stage._door_ledger(table, marks, [measured_wall()], meanings, None, {})
    assert checks == [True] and not questions and rows[0]["状態"] == "確定"
    table[0]["名称"] = "扉"
    rows, questions, _, checks = stage._door_ledger(table, marks, [measured_wall()], meanings, None, {})
    assert checks == [True] and len(questions) == 1
    assert rows[0]["状態"] == "仮" and questions[0]["状態"] == "開いている"


def test_raw_door_opening_boundary_references_both_jambs_and_wall():
    job = {**plan_joinery("AD3"), "番号": "plan-ground"}
    job["原文"][0] = mark("AD3", 100, 10)
    job["寸法の根拠"][0]["端_mm"] = [(500, 100), (1500, 100)]
    wall = measured_wall()
    wall["値"].update({"上に接する部材": "beam", "上端_mm": 2450, "下に接する部材": "floor",
                      "面の線_mm": [[[0, 0], [3000, 0]], [[0, 200], [3000, 200]]]})
    wall["頼った値"].extend(("beam", "floor"))
    marks = stage._raw_opening_marks({"plan": job}, [], [wall], opening_symbol=())
    mark_info, = marks
    assert mark_info["壁の端からの距離_mm"] == 500
    assert mark_info["仮の高さ_mm"] == 2450
    assert stage._joinery_checks({"幅_mm": 1000, "高さ_mm": 2100}, marks, [1, 1]) == (True, [])
    contour = mark_info["開口輪郭の根拠"]
    assert contour["壁"] == wall["番号"] and contour["図"] == job["図"]
    assert contour["輪郭_mm"] == [[500, 0], [1500, 0], [1500, 2450], [500, 2450]]
    assert set(contour["原線"]) == {4, 5}
    record, = stage._opening_outline_records(marks)
    assert record["番号"] == contour["記録"]
    assert {"beam", "floor", "wall", "plan-width"} <= set(record["頼った値"])
    ledger = [stage.make_record(
        "table", "6-8a", "建具の台帳", {"記号": "AD3", "種類": "ドア・出入口", "幅_mm": 1000, "高さ_mm": 2450},
        "確定", "リスト", "合成建具表の内法", job,
    )]
    openings, questions = stage._wall_openings(ledger, marks, [wall], opening_limit_mm2=500_000)
    assert not questions
    assert openings[0]["値"]["控除する面積_mm2"] == 4_900_000
    assert record["番号"] in openings[0]["頼った値"]
    job["線"] = [item for item in job["線"] if item[0] != 5]
    incomplete, = stage._raw_opening_marks({"plan": job}, [], [wall], opening_symbol=())
    assert incomplete.get("開口輪郭の根拠") is None


def test_joinery_answer_remeasures_only_the_symbol_with_the_changed_answer(monkeypatch):
    from src.services.harness_v2.stage_parts import StageParts

    table, marks = ledger_parts()
    table = [*table, {**table[0], "記号": "ZX18", "頼った値": ["other-table-row"]}]
    marks = [*marks, {**marks[0], "記号": "ZX18"}]
    measured = []
    original = stage._joinery_checks
    def check(entry, *args):
        measured.append(entry["記号"])
        return original(entry, *args)
    monkeypatch.setattr(stage, "_joinery_checks", check)
    records = [{"番号": n} for n in ("table-row", "other-table-row")]
    first = StageParts(records, "test", "S6", "mock", {}, {})
    _, questions, _, _ = stage._door_ledger(table, marks, [measured_wall()], [], None, {}, parts=first)
    assert measured == ["ZX17", "ZX18"]
    answer = {questions[0]["番号"]: {
        "選んだ": "窓", "高さ": "800", "幅": "1000", "個数": "1個",
        "根拠": {"頁": 2, "bbox_紙pt": [0, 0, 50, 20], "記録": "table-row"},
    }}
    second = StageParts(records, "test", "S6", "mock", first.output, answer)
    measured.clear()
    rows, _, _, _ = stage._door_ledger(table, marks, [measured_wall()], [], None, answer, parts=second)
    assert set(measured) == {"ZX17"}
    assert (rows[0]["状態"], rows[1]["状態"]) == ("確定", "仮")


def test_plan_jambs_use_the_printed_opening_height_instead_of_wall_height():
    raw = page([
        ["記号", "名称", "幅", "高さ", "個数", "姿図"],
        ["AD3", "扉", "1,000", "2,100", "1個", ""],
    ])
    roles = {"pages": [{"page": 1, "図番": "J1", "図名": "建具表"}]}
    table, missing = stage._read_joinery({1: raw}, roles, {"source_sha256": "a" * 64, "pages": [{"page": 1}]})
    assert not missing
    job = {**plan_joinery("AD3"), "番号": "plan-ground"}
    job["原文"][0] = mark("AD3", 100, 10)
    job["寸法の根拠"][0]["端_mm"] = [(500, 100), (1500, 100)]
    wall = measured_wall()
    wall["値"].update({"上に接する部材": "beam", "上端_mm": 3000, "下に接する部材": "floor",
                      "面の線_mm": [[[0, 0], [3000, 0]], [[0, 200], [3000, 200]]]})
    wall["頼った値"].extend(("beam", "floor"))
    marks = stage._raw_opening_marks({"plan": job}, table, [wall], opening_symbol=())
    ledger, _, _, checks = stage._door_ledger(table, marks, [wall], [], None, {})
    assert checks == [True]
    openings, questions = stage._wall_openings(ledger, marks, [wall], opening_limit_mm2=500_000)
    assert not questions
    assert openings[0]["値"]["控除する面積_mm2"] == 4_200_000
    proof, = stage._opening_outline_records(marks)
    assert proof["値"]["輪郭_mm"][2][1] == 2100
    assert set(table[0]["頼った値"]) <= set(proof["頼った値"])


def test_opening_and_deduction_replay_only_the_revised_wall(monkeypatch):
    from copy import deepcopy
    from src.services.harness_v2.stage_parts import StageParts

    wall = measured_wall()
    other = deepcopy(wall)
    other["番号"] = "other-wall"
    other["値"]["図"] = "other"
    entries, openings = [], []
    for code, member in zip(("AD3", "AD4"), (wall, other)):
        entries.append(stage.make_record(
            code, "6-8a", "建具の台帳", {"記号": code, "種類": "ドア・出入口", "幅_mm": 1000, "高さ_mm": 2100},
            "確定", "文字", "合成", member["値"],
        ))
        openings.append({"記号": code, "壁": member["番号"], "壁の端からの距離_mm": 500, "床からの開口下端_mm": 0})
    for member in (wall, other):
        member["値"]["両面の外形の面積_mm2"] = 15_000_000
    measured = []
    original = stage._wall_openings

    def measure(ledger, marks, walls, **kwargs):
        measured.append([r["番号"] for r in walls])
        return original(ledger, marks, walls, **kwargs)

    monkeypatch.setattr(stage, "_wall_openings", measure)
    first = StageParts([wall, other, *entries], "test", "S6", "mock", {}, {})
    initial_walls = [deepcopy(wall), deepcopy(other)]
    initial, _ = stage._wall_opening_parts(entries, openings, initial_walls, {}, first, 500_000)
    assert len(measured) == 2
    revised = deepcopy(entries)
    revised[0]["値"]["幅_mm"] = 1200
    second = StageParts([wall, other, *revised], "test", "S6", "mock", first.output, {})
    measured.clear()
    revised_walls = [deepcopy(wall), deepcopy(other)]
    current, _ = stage._wall_opening_parts(revised, openings, revised_walls, {}, second, 500_000)
    assert measured == [["wall"]]
    from src.services.harness_v2.stage_parts import fingerprint
    assert fingerprint(current[1]) == fingerprint(initial[1])
    assert fingerprint(initial_walls[1]) == fingerprint(revised_walls[1])
    assert revised_walls[0]["値"]["開口控除後の両面の面積_mm2"] != initial_walls[0]["値"]["開口控除後の両面の面積_mm2"]
    assert current[0]["値"]["控除する面積_mm2"] != initial[0]["値"]["控除する面積_mm2"]
