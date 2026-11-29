"""位置を読めないまま仮に置いた部材を計算に入れない（2026-11-28・優先表 順 0 の ②・決定 15）。

取込は、通り芯でも AI の読みでも位置（アンカーからの相対の位置）が決まらなかった部材を、原点（または通り芯の座標系の
中心）に仮に置いて保存していた（import_pipeline_service の pos_x=_num(..., 0.0)）。計算はその仮の位置の箱で接触・重複の
控除を測り、数量に入れていた。今は、取込が「どの向きの位置が読めなかったか」と仮の位置を ai_extracted に残し、
計算の入口がその部材を外す（原図との対応が未解決の部材と同じく、同じ階の全部と、仮の箱に接する部材を見送る。
本当の位置が分からないので、どの部材に接するかも分からない）。人が部材を動かした向きは解決する。
外した部材は帳票で「未計算（小計対象外）」と理由の文が出る（export_notice）。DB を使わない（まねの DB）。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from test_quantity_safety_gate import member
from test_unknown_top_gate import boxed, estimation, estimation_db, logs_db  # noqa: F401  (estimation は fixture)

from src.services.import_reading_adoption import unplaced_mark
from src.services.quantity_validation import (
    FLOOR_EVIDENCE_PENDING,
    PROVISIONAL_PENDING,
    UNPLACED_PENDING,
    skipped_for_unplaced,
)
from src.services.value_sources import unplaced_now, unplaced_positions

READ = {"input_evidence": {"source_text": "G1"}, "derived": {"width": 6.0, "depth": 0.4, "height": 0.7}}


def unplaced(axes=("x", "y"), **changes):
    """位置を読めずに原点へ仮に置いた梁（取込の印つき）"""
    mark = {"axes": list(axes), "pos_x": 0.0, "pos_y": 0.0}
    return member(**{"type": "BEA", "name": "G1", "width": 6.0, "depth": 0.4, "height": 0.7, "pos_z": 2.65,
                     "relative_x": None if "x" in axes else 3.0, "relative_y": None if "y" in axes else 0.0,
                     "is_anchor": False, "ai_extracted": {**READ, "position_unresolved": mark}, **changes})


def as_input(row):
    return dict(vars(row))


def moved(row, field, old, new, undone=None):
    return {"id": str(uuid4()), "target_id": str(row.id), "action_type": "UPDATE", "user_id": str(uuid4()),
            "created_at": None, "undone_log_id": undone, "old": {field: old}, "new": {field: new}}


class TestUnplacedMark:
    def test_records_the_axes_that_were_not_read_and_the_placeholder(self):
        mark = unplaced_mark({"relative_x": None, "relative_y": 4.5}, 0.0, 4.5)
        assert mark == {"axes": ["x"], "pos_x": 0.0, "pos_y": 4.5}

    def test_no_mark_when_both_are_read_or_for_the_anchor(self):
        assert unplaced_mark({"relative_x": 1.0, "relative_y": 0.0}, 1.0, 0.0) is None
        assert unplaced_mark({"is_anchor": True, "relative_x": None, "relative_y": None}, 0.0, 0.0) is None


class TestUnplacedPositions:
    async def test_only_marked_members_with_an_unread_axis(self):
        left = unplaced()
        one_axis = unplaced(axes=("y",))
        # 印が無い（値だけで入れた・人が作った）部材は、相対の位置が無くても外さない
        typed = member(name="H1", relative_x=None, relative_y=None)
        # 取込の後で相対の位置が決まった（通り芯の結び付け）部材は外さない
        settled = unplaced(relative_x=-3.0, relative_y=6.0)
        locked = unplaced(is_locked=True)
        approved = unplaced(is_locked_by_approval=True)
        anchor = unplaced(is_anchor=True)
        rows = [as_input(r) for r in (left, one_axis, typed, settled, locked, approved, anchor)]
        assert await unplaced_positions(logs_db(), uuid4(), {}, rows) == {str(left.id), str(one_axis.id)}

    async def test_a_person_moving_every_unread_axis_settles_it(self):
        row = unplaced()
        only_x = [moved(row, "pos_x", 0.0, 12.0)]
        assert await unplaced_positions(logs_db(only_x), uuid4(), {}, [as_input(row)]) == {str(row.id)}
        both = only_x + [moved(row, "pos_y", 0.0, 6.0)]
        assert await unplaced_positions(logs_db(both), uuid4(), {}, [as_input(row)]) == set()

    async def test_an_undone_move_does_not_settle_it(self):
        row = unplaced(axes=("x",))
        change = moved(row, "pos_x", 0.0, 12.0)
        undo = {**moved(row, "pos_x", 12.0, 0.0), "undone_log_id": change["id"]}
        assert await unplaced_positions(logs_db([change, undo]), uuid4(), {}, [as_input(row)]) == {str(row.id)}

    async def test_no_db_read_without_candidates(self):
        db = AsyncMock()
        assert await unplaced_positions(db, uuid4(), {}, [as_input(member())]) == set()
        db.execute.assert_not_called()

    def test_now_without_records_looks_at_the_placeholder(self):
        """積算のやり直しの前の案内（操作の記録を読まない）: 仮の位置のままなら外す側、動いていれば外さない側"""
        assert unplaced_now(as_input(unplaced()))
        assert not unplaced_now(as_input(unplaced(pos_x=12.0, pos_y=6.0)))
        assert unplaced_now(as_input(unplaced(pos_x=12.0)))        # y がまだ仮の位置
        assert not unplaced_now(as_input(member()))


async def test_estimation_excludes_the_unplaced_member_and_its_floor_is_provisional(estimation):  # noqa: F811
    left = boxed(unplaced())
    same_floor = boxed(member(name="C2", floor_id=left.floor_id, pos_x=20.0, pos_y=20.0, pos_z=1.5, height=3.0))
    other_floor = boxed(member(type="WAL", name="W9", width=5.0, depth=0.2, pos_x=40.0, pos_y=40.0, pos_z=1.5,
                                height=3.0), elevation=10.0)
    db = estimation_db([left, same_floor, other_floor])
    result = await estimation.EstimationService.calculate_project(db, uuid4())
    by_name = {r["member_name"]: r for r in result["results"]}
    assert by_name["G1"]["calculation_status"] == "excluded" and by_name["G1"]["has_error"]
    assert any(UNPLACED_PENDING in reason for reason in by_name["G1"]["reasons"])
    # 本当の位置が分からないので、同じ階の部材は接触・重複の控除を確定できない（原図との対応が未解決と同じ）。
    # 今の値で仮に計算し、仮の印と見送りの文を残して確定にしない（2026-11-29 板 T-X0 の (2)）
    assert by_name["C2"]["calculation_status"] == "provisional" and not by_name["C2"]["has_error"]
    assert by_name["C2"]["reasons"][0].startswith(PROVISIONAL_PENDING + FLOOR_EVIDENCE_PENDING)
    assert by_name["C2"]["net_area"] > 0
    # 別の階の接しない部材は止めない（柱なら、梁が柱の下端を決め得るので待つ・quantity_validation の 3.）
    assert by_name["W9"]["calculation_status"] == "calculated" and by_name["W9"]["net_area"] > 0
    assert result["completion"]["excluded_count"] == 1
    assert result["completion"]["provisional_count"] == 1 and result["completion"]["status"] == "partial"
    # 外した部材の保存値は「未計算」（0 で置かない）
    updates = [str(c.args[0]) for c in db.execute.call_args_list if "UPDATE members SET" in str(c.args[0])]
    assert any("formwork_area = NULL" in sql for sql in updates)


async def test_estimation_keeps_a_member_the_person_moved(estimation):  # noqa: F811
    row = boxed(unplaced(pos_x=12.0, pos_y=6.0))
    db = estimation_db([row])
    logs = [moved(row, "pos_x", 0.0, 12.0), moved(row, "pos_y", 0.0, 6.0)]
    inner = db.execute.side_effect

    async def execute(sql, *args, **kwargs):
        if "FROM operation_logs" in str(sql):
            return SimpleNamespace(mappings=lambda: logs)
        return await inner(sql, *args, **kwargs)

    db.execute.side_effect = execute
    result = await estimation.EstimationService.calculate_project(db, uuid4())
    assert result["results"][0]["calculation_status"] != "excluded"


def test_report_shows_the_unplaced_member_as_left_out():
    from src.services.export_notice import row_review_note

    note = row_review_note({"calculation_status": "excluded", "has_error": True,
                            "calculation_errors": ["計算スキップ: " + UNPLACED_PENDING]})
    assert note.startswith("未計算（小計対象外）") and UNPLACED_PENDING in note


def test_next_step_points_at_the_unplaced_member_even_while_waiting_for_recalculation():
    """積算のやり直しが要る間も、仮の位置のままの部材は直す所に数える。動かした部材は数えない"""
    from src.services.calculation_scope_review import _not_in_total

    def row(mid, **changes):
        base = dict(vars(unplaced(id=mid, **changes)))
        base.update(name=mid, floor_id="f", floor_name="1F", elevation=0.0, a_reason_type="error",
                    a_reason="計算スキップ: " + UNPLACED_PENDING, b_error_reason=None, formwork_area=None,
                    concrete_volume=None, source_drawing_id="d", source_page=1)
        return base

    still, fixed = row("B"), row("A", pos_x=12.0, pos_y=6.0)
    statuses = {mid: {"quantity_blocking": False, "evidence_review": {"issues": []}} for mid in ("A", "B")}
    found = _not_in_total([fixed, still], statuses, set(), stale=True)
    assert (found["to_fix"], found["names"]) == (1, ["B"])
    assert _not_in_total([fixed], {"A": statuses["A"]}, set(), stale=True)["target"] == "calculate"
    assert skipped_for_unplaced(still) and not skipped_for_unplaced({**still, "is_locked": True})


@pytest.mark.parametrize("field", ["pos_x", "pos_y"])
def test_logs_carry_the_plan_position(field):
    """人が動かしたかを見るため、操作の記録の読み出しに平面の位置が入っている"""
    from src.services.value_sources import _LOGS_SQL

    assert f"'{field}', old_value -> '{field}'" in str(_LOGS_SQL) and f"'{field}', new_value -> '{field}'" in str(_LOGS_SQL)


@pytest.fixture(autouse=True)
def _no_work_zone(monkeypatch):
    """偽の DB は現場の決めごとの表を読めないので、工区を分けない案件として流す（板 T-K0・工区の試験は test_work_zones）"""
    monkeypatch.setattr("src.services.work_zones.load_selection", AsyncMock(return_value=(None, None)))
