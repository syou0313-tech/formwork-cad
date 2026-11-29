"""1 つの部材の値の割れで、その階の全部を見送らない（2026-11-29 板 T-X0・判断表 ER-GEN-17）。

未解決の項目が「値だけが割れている」物（同じ位置・符号の重なり・同じ採用区分の寸法候補の食い違い・値ごとの読取の大きさの
割れ）だけの部材は、置き場所が確か。候補の大きさの広がりまで箱を広げ、それに接する部材だけを待たせる。ほかの未解決が
混じる・広がりが読めない・箱が読めない・値の契約で寸法が不明の時は、今までどおり同じ階の全部を待たせる。
"""
from src.services.calculation_scope_review import holds_whole_floor as scope_rule
from src.services.member_evidence_review import conflict_spread_m
from src.services.quantity_validation import (
    COLUMN_EVIDENCE_PENDING,
    DEPENDENT_EVIDENCE_PENDING,
    FLOOR_EVIDENCE_PENDING,
    MEMBER_EVIDENCE_PENDING,
    evidence_quantity_errors,
    holds_whole_floor,
)
from tests.test_evidence_dependents import FIRST, SECOND, member

DUPLICATE = "member.duplicate_conflict"
SAME_BASIS = "dimensions.same_basis_conflict"


def with_candidates(row, *heights):
    row["ai_extracted"] = {"input_evidence": {"dimension_candidates": [
        {"basis": "design", "height": h} for h in heights]}}
    row["height"] = heights[0]
    return row


def statuses(rows, pending: dict):
    """pending: 部材の id → 未解決の項目の記号の一覧"""
    out = {}
    for row in rows:
        codes = pending.get(row["id"], [])
        out[row["id"]] = {"quantity_blocking": bool(codes), "evidence_review": {"issues": [
            {"code": code, "message": f"未解決: {code}", "resolved": False} for code in codes]}}
    return out


def first_floor():
    # 1 階の土間（0〜10 × 0〜10・厚さ 0.15）。周りの基礎梁は土間に接し、遠くの柱・壁は接しない
    return [
        with_candidates(member("doma", "SLB", FIRST, 0, 10, 0, 10, -0.15, 0), 0.15, 0.20),
        member("fgb-edge", "FGB", FIRST, 10, 10.4, 0, 10, -1.0, 0),
        member("col-on-doma", "COL", FIRST, 4, 4.6, 4, 4.6, 0, 3.5),
        member("far-wall", "WAL", FIRST, 20, 25, 0, 0.2, 0, 3.5),
        member("far-col", "COL", FIRST, 30, 30.6, 30, 30.6, 0, 3.5),
        # 土間の下 40mm（候補の厚さ 0.20 なら届く・0.15 では離れる。今までの 20mm の余裕だけでは拾わない）
        member("under-thicker", "FND", FIRST, 2, 3, 2, 3, -0.6, -0.19),
        member("under-apart", "FND", FIRST, 6, 7, 6, 7, -0.9, -0.3),
        member("upper-beam", "GIR", SECOND, 0, 6, 0, 0.4, 2.8, 3.5),
    ]


def test_spread_of_candidates_is_the_largest_difference():
    row = with_candidates(member("x", "SLB", FIRST, 0, 1, 0, 1, -0.15, 0), 0.15, 0.20)
    assert abs(conflict_spread_m(row) - 0.05) < 1e-9
    assert conflict_spread_m(member("y", "SLB", FIRST, 0, 1, 0, 1, -0.15, 0)) is None


def test_a_split_thickness_holds_only_the_members_touching_the_candidates():
    rows = first_floor()
    errors = evidence_quantity_errors(rows, statuses(rows, {"doma": [SAME_BASIS]}))
    assert errors["doma"][0].startswith(MEMBER_EVIDENCE_PENDING)
    for name in ("fgb-edge", "col-on-doma", "under-thicker"):
        assert errors[name] == [DEPENDENT_EVIDENCE_PENDING + "doma"], name
    # 同じ階でも候補の箱に接しない部材と柱は計算する（前は 1 階の全部が FLOOR_EVIDENCE_PENDING）
    assert not {"far-wall", "far-col", "under-apart", "upper-beam"} & set(errors)
    assert FLOOR_EVIDENCE_PENDING not in sum(errors.values(), [])
    assert COLUMN_EVIDENCE_PENDING not in "".join(sum(errors.values(), []))


def test_overlapping_reads_of_one_slab_hold_what_touches_any_of_them():
    rows = [
        member("s15-a", "SLB", FIRST, 0, 6, 0, 6, -0.15, 0),
        member("s15-b", "SLB", FIRST, 0, 6, 0, 7, -0.18, 0),
        member("beam-a", "GIR", FIRST, 0, 6, 6, 6.4, -0.6, 0),           # 6.0 で a に接する
        member("beam-b", "GIR", FIRST, 0, 6, 7.0, 7.4, -0.6, 0),          # 7.0 で b にだけ接する
        member("far-slab", "SLB", FIRST, 20, 26, 0, 6, -0.15, 0),
    ]
    errors = evidence_quantity_errors(rows, statuses(rows, {"s15-a": [DUPLICATE], "s15-b": [DUPLICATE]}))
    assert errors["beam-a"][0].startswith(DEPENDENT_EVIDENCE_PENDING)
    assert errors["beam-b"] == [DEPENDENT_EVIDENCE_PENDING + "s15-b"]
    assert "far-slab" not in errors


def test_another_unresolved_issue_still_holds_the_whole_floor():
    rows = first_floor()
    for pending in ([SAME_BASIS, "position"], ["field_readings.relative_x.conflict"], ["width"]):
        errors = evidence_quantity_errors(rows, statuses(rows, {"doma": pending}))
        assert errors["far-wall"] == [FLOOR_EVIDENCE_PENDING], pending
        assert errors["far-col"] == [FLOOR_EVIDENCE_PENDING], pending


def test_without_readable_candidates_or_box_the_whole_floor_waits():
    rows = first_floor()
    rows[0].pop("ai_extracted")      # 広がりが読めない（重なりだけの時は重なったそれぞれが候補なので別）
    errors = evidence_quantity_errors(rows, statuses(rows, {"doma": [SAME_BASIS]}))
    assert errors["far-wall"] == [FLOOR_EVIDENCE_PENDING]
    errors = evidence_quantity_errors(rows, statuses(rows, {"doma": [DUPLICATE]}))
    assert "far-wall" not in errors
    blind = {"id": "blind", "name": "blind", "type": "SLB", "floor_id": FIRST}
    rows = [blind, member("far", "WAL", FIRST, 20, 25, 0, 0.2, 0, 3.5)]
    errors = evidence_quantity_errors(rows, statuses(rows, {"blind": [DUPLICATE]}))
    assert errors["far"] == [FLOOR_EVIDENCE_PENDING]


def test_unknown_size_in_the_value_contract_still_holds_the_whole_floor():
    rows = first_floor()
    state = statuses(rows, {"doma": [SAME_BASIS]})
    state["doma"].update({"value_blocking": True, "value_unknowns": [{"field": "height", "label": "高さ", "reasons": ["x"]}]})
    errors = evidence_quantity_errors(rows, state)
    assert errors["far-wall"] == [FLOOR_EVIDENCE_PENDING]


def test_a_split_level_holds_what_overlaps_in_plan_on_any_floor():
    rows = first_floor()
    errors = evidence_quantity_errors(rows, statuses(rows, {"doma": ["field_readings.pos_z.conflict"]}))
    assert errors["upper-beam"] == [DEPENDENT_EVIDENCE_PENDING + "doma"]
    assert errors["under-apart"] == [DEPENDENT_EVIDENCE_PENDING + "doma"]
    assert not {"far-wall", "far-col"} & set(errors)


def test_the_screen_and_the_calculation_use_the_same_floor_rule():
    rows = first_floor()
    for pending, floor in (([SAME_BASIS], False), ([DUPLICATE], False), ([SAME_BASIS, "position"], True)):
        state = statuses(rows, {"doma": pending})["doma"]
        assert holds_whole_floor(rows[0], state) is floor, pending
        assert scope_rule is holds_whole_floor
        errors = evidence_quantity_errors(rows, statuses(rows, {"doma": pending}))
        assert ("far-wall" in errors) is floor, pending
