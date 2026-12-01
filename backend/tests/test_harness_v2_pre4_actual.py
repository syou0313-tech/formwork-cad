"""決定 C-024 の合成図面による回帰試験。実図面と外部照会は使わない。"""

import pytest

from src.services.harness_v2 import s0_intake as intake
from src.services.harness_v2 import s2_foundation as foundation
from src.services.harness_v2 import s2_grid as grid
from src.services.harness_v2 import s2_spacing as spacing
from tests.test_harness_v2_s2_spacing import deferred, dim_h, dim_v, run, with_dims


DENOMINATOR = 100
MM_PER_PT = DENOMINATOR * intake.PT_MM
GRID_DIMENSIONS = (
    (dim_h, 50, 70, 130, 2000),
    (dim_h, 70, 90, 130, 2000),
    (dim_v, 80, 110, 24, 3000),
    (dim_v, 50, 80, 24, 3000),
)


def plan_with_checks(*, grid_dimensions=GRID_DIMENSIONS, bad_local=3, good_local=0, decided=False):
    dimensions = [make(a, b, row, number) for make, a, b, row, number in grid_dimensions]
    dimensions.extend(
        dim_h(118, 128, 22 + 13 * i, 1300 if i < bad_local else 1000)
        for i in range(bad_local + good_local)
    )
    return with_dims(dimensions, decided=decided, scale=DENOMINATOR)


def actual_check(figure):
    pairs = intake.dimension_pairs(grid.figure_raw(figure))
    return intake.check_actual(pairs, MM_PER_PT)


def redecide(figure):
    deferred(figure)
    grids, spans = run(figure, "p1")
    return spacing.redecide_figure(figure, grids, spans, {}, "p1")


def test_redeciding_marks_only_three_non_grid_mismatches():
    figure = plan_with_checks(grid_dimensions=GRID_DIMENSIONS[:3], good_local=1)
    before = actual_check(figure)
    assert (before["checked"], before["mismatched"]) == (7, 3)

    chosen = redecide(figure)

    assert chosen["結果"] == "決まった"
    decided = chosen["figure"]
    assert decided["state"] == "確定"
    assert decided["scale_on_page"] == DENOMINATOR
    assert decided["deferred"] is None
    assert decided["check"]["result"] == "印"
    marks = decided["check"]["marks"]
    assert [mark["line"] for mark in marks] == [row["line"] for row in before["合わない線"]]
    assert all(mark["value"] == 1300 and mark["actual_mm"] == 1000 for mark in marks)
    record = next(row for row in chosen["records"] if row["番号"].endswith("-actual-2-4b"))
    assert record["状態"] == "確定"
    assert record["値"]["印を付けた寸法線"] == marks


@pytest.mark.parametrize(
    ("grid_dimensions", "bad_local", "good_local", "checked", "mismatched", "back"),
    [
        pytest.param(GRID_DIMENSIONS, 4, 0, 8, 4, True, id="exactly-half"),
        pytest.param((*GRID_DIMENSIONS[:3], (dim_v, 50, 80, 24, 3300)), 2, 1, 7, 3, False,
                     id="one-grid-mismatch"),
        pytest.param(GRID_DIMENSIONS[:2], 3, 2, 7, 3, False, id="only-two-grid-dimensions"),
    ],
)
def test_unverified_grid_or_half_mismatches_keeps_the_scale_question(
    grid_dimensions, bad_local, good_local, checked, mismatched, back,
):
    figure = plan_with_checks(grid_dimensions=grid_dimensions, bad_local=bad_local, good_local=good_local)
    before = actual_check(figure)
    assert (before["checked"], before["mismatched"], before["back_to_question"]) == (checked, mismatched, back)

    chosen = redecide(figure)

    assert chosen["結果"] == "人に聞く"
    assert "figure" not in chosen
    assert not any(row["状態"] == "確定" for row in chosen["records"])


def test_two_non_grid_mismatches_keep_the_existing_marks_route():
    figure = plan_with_checks(bad_local=2)
    before = actual_check(figure)
    assert (before["checked"], before["mismatched"]) == (6, 2)

    chosen = redecide(figure)

    assert chosen["結果"] == "決まった"
    assert len(chosen["figure"]["check"]["marks"]) == len(before["合わない線"]) == 2


def stage_input():
    figure = plan_with_checks(decided=True)
    figure["bbox_pt"] = [0, 0, 400, 400]
    figure["scale_on_page"] = DENOMINATOR
    check = actual_check(figure)
    assert (check["checked"], check["mismatched"]) == (7, 3)
    # 受付から来る現行形式の保留記録を、土台で判定し直す。
    figure["check"] = {**check, "result": "保留", "held": True, "marks": [], "保留": check["合わない線"]}
    role = {"number": "S1-test-p1-f1", "s0": figure["number"], "読む": True, "役目": "床伏図・梁伏図",
            "役目の状態": "確定", "階": ["2階"], "階の状態": "確定", "支える柱": ["1階"]}
    raw = grid.figure_raw(figure)
    raw.page, raw.size = 1, (400, 400)
    truth = {"pages": [{"page": 1, "figures": [figure]}]}
    pages = {"pages": [{"page": 1, "使う": True, "図": [role]}]}
    return figure, truth, pages, raw


def test_foundation_keeps_non_grid_marks_pending_without_a_scale_question():
    figure, truth, pages, raw = stage_input()
    result = foundation.run_foundation(truth, pages, raw_pages={1: raw})

    number = figure["number"]
    assert not any(q["番号"] == f"Q-{number}-actual-recheck" for q in result["questions"])
    assert dict(result["gate"]["後で詰める"])["印を付けた寸法線"] == 3
    assert any(
        row["状態"] == "確定"
        and isinstance(row["値"], dict)
        and [mark["line"] for mark in row["値"].get("印を付けた寸法線", [])]
        == [mark["line"] for mark in figure["check"]["合わない線"]]
        for row in result["records"]
    )
