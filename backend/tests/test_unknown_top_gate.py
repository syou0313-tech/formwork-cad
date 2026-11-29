"""計算の入口で、天端を読めないまま 0 で置いた部材だけを外す（2026-11-28・読取のハーネスの段 1 の (3)・作業指示書 W4）。

外すのはその部材だけ（同じ階のほかの部材は計算する）。人が天端を入れた・人が 0 に直した・人が数量を固定した部材は外さない。
外した部材は、理由の文を残し、次の一手は読取確認を指す。DB を使わない（まねの DB）。
"""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from test_quantity_safety_gate import member

from src.services.quantity_validation import (
    DEPENDENT_EVIDENCE_PENDING,
    PROVISIONAL_PENDING,
    UNKNOWN_TOP_PENDING,
    skipped_for_unknown_top,
)
from src.services.value_sources import placed_zero_tops

# 読取が天端を決められなかった部材（取込の読みの記録はある・level_source が unresolved・中心 0 のまま）
READ_UNRESOLVED = {"level_source": "unresolved", "input_evidence": {"source_text": "C1"},
                   "derived": {"width": 0.6, "depth": 0.6, "height": 3.0}}


def unknown(**changes):
    return member(**{"type": "COL", "name": "C1", "width": 0.6, "depth": 0.6, "height": 3.0, "pos_z": 0.0,
                     "ai_extracted": dict(READ_UNRESOLVED), **changes})


def logs_db(logs=()):
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(mappings=lambda: list(logs))
    return db


def as_input(row):
    return dict(vars(row))


class TestPlacedZeroTops:
    async def test_only_read_members_left_at_zero(self):
        left = unknown()
        stated = unknown(ai_extracted={**READ_UNRESOLVED, "level_source": "floor_top"})
        raised = unknown(pos_z=1.5)
        typed = member(pos_z=0.0, ai_extracted={})               # 値だけで入れた部材（読みが無い）
        nothing = member(pos_z=0.0, ai_extracted=None)
        found = await placed_zero_tops(logs_db(), uuid4(), {}, [as_input(r) for r in (left, stated, raised, typed, nothing)])
        assert found == {str(left.id)}

    async def test_no_candidates_reads_nothing(self):
        db = logs_db()
        assert await placed_zero_tops(db, uuid4(), {}, [as_input(member(pos_z=0.0)), as_input(unknown(pos_z=1.5))]) == set()
        db.execute.assert_not_called()

    async def test_answers_and_fixed_quantities_are_kept(self):
        answered = unknown(pos_z=-1.5, properties={"input_review": {
            "level_reference": "top", "level_value_m": 0.0, "level_datum": "floor"}})
        typed_top = unknown(properties={"input_review": {"level_reference": "center", "level_value_m": 0.0,
                                                         "level_datum": "floor"},
                                        "input_confirmation": {"user_id": "u1", "confirmed_at": "2026-11-28T01:00:00"}})
        locked = unknown(is_locked=True)
        frozen = unknown(is_locked_by_approval=True)
        rows = [as_input(r) for r in (answered, typed_top, locked, frozen)]
        assert await placed_zero_tops(logs_db(), uuid4(), {}, rows) == set()

    async def test_a_person_who_set_the_top_to_zero_is_an_answer(self):
        row = unknown()
        change = {"id": "l1", "target_id": str(row.id), "action_type": "UPDATE", "user_id": "u1",
                  "created_at": datetime(2026, 11, 28, 1, 0), "undone_log_id": None,
                  "old": {"pos_z": 1.5, "height": 3.0}, "new": {"pos_z": 0.0, "height": 3.0}}
        assert await placed_zero_tops(logs_db([change]), uuid4(), {}, [as_input(row)]) == set()
        # 取り消した操作は人の答えに数えない
        undo = {**change, "id": "l2", "undone_log_id": "l1"}
        assert await placed_zero_tops(logs_db([change, undo]), uuid4(), {}, [as_input(row)]) == {str(row.id)}


@pytest.fixture
def estimation(monkeypatch):
    monkeypatch.setattr("src.services.lowest_column_records.project_decisions",
                        AsyncMock(return_value=({}, "standard", {})))
    import src.services.estimation_service as service

    monkeypatch.setattr(service.OpeningProcessingService, "log_calculation_reason", AsyncMock())
    monkeypatch.setattr(service, "build_summary", AsyncMock(return_value={}))
    return service


def estimation_db(rows):
    db = AsyncMock()

    async def execute(sql, *args, **kwargs):
        query = str(sql)
        if "SELECT m.id, m.name" in query:
            return SimpleNamespace(fetchall=lambda: rows)
        if "SELECT o.member_id" in query:
            return SimpleNamespace(fetchall=lambda: [])
        if "SELECT settings, quantity_basis" in query:
            return SimpleNamespace(fetchone=lambda: SimpleNamespace(settings={}, quantity_basis="design",
                                                                    calculation_stale_at=None))
        if "FROM operation_logs" in query:
            return SimpleNamespace(mappings=lambda: [])
        return SimpleNamespace(scalar=lambda: True, fetchall=lambda: [], fetchone=lambda: None,
                               mappings=lambda: [], scalar_one_or_none=lambda: None)

    db.execute.side_effect = execute
    return db


def boxed(row, elevation=0.0):
    """積算の SQL が返す部材の箱の列（quantity_validation.EXTENT_COLUMNS）を、中心と寸法から付ける（立体は無し）"""
    box = {"ext_gx0": row.pos_x - row.width / 2, "ext_gx1": row.pos_x + row.width / 2,
           "ext_gy0": row.pos_y - row.depth / 2, "ext_gy1": row.pos_y + row.depth / 2,
           "ext_elevation": elevation, "ext_pos_z": row.pos_z, "ext_height": row.height}
    for key, value in box.items():
        setattr(row, key, value)
    row._mapping.update(box)
    return row


async def test_estimation_excludes_only_the_member_left_at_zero(estimation):
    left = boxed(unknown())
    neighbor = boxed(member(name="C2", floor_id=left.floor_id, pos_x=5.0, pos_z=1.5, height=3.0))
    db = estimation_db([left, neighbor])
    result = await estimation.EstimationService.calculate_project(db, uuid4())
    by_name = {r["member_name"]: r for r in result["results"]}
    assert by_name["C1"]["calculation_status"] == "excluded" and by_name["C1"]["has_error"]
    assert any(UNKNOWN_TOP_PENDING in reason for reason in by_name["C1"]["reasons"])
    # 同じ階の接しない部材は止めない（2026-11-28 の (4) から、接する部材だけを待たせる・下の試験）
    assert by_name["C2"]["calculation_status"] != "excluded" and not by_name["C2"]["has_error"]
    assert by_name["C2"]["net_area"] > 0
    assert result["completion"]["excluded_count"] == 1
    # 外した部材の保存値は「未計算」（0 で置かない）
    updates = [str(c.args[0]) for c in db.execute.call_args_list if "UPDATE members SET" in str(c.args[0])]
    assert any("formwork_area = NULL" in sql for sql in updates)


async def test_members_touching_the_unknown_top_are_provisional_and_still_count_as_neighbors(estimation):
    """天端が不明な柱 C1 に接する壁 W1 は待つ（C1 の仮の高さとの控除で少なく出得る）。W1 に突き当たる壁 W2 は C1 に
    接しないので計算し、W1 との接続の控除は C1 の天端が分かった時と同じに引く（待つ部材の形は確かなので隣として使う。
    外すと W2 の端が接続部でなくなり多く出る・2026-11-28 (4)）"""
    def walls(floor_id):
        w1 = boxed(member(type="WAL", name="W1", floor_id=floor_id, width=5.0, depth=0.2, height=3.0,
                          pos_x=2.8, pos_y=0.0, pos_z=1.5))
        w2 = boxed(member(type="WAL", name="W2", floor_id=floor_id, width=0.2, depth=5.0, height=3.0,
                          pos_x=2.8, pos_y=2.6, pos_z=1.5))
        return w1, w2

    def project(top_answered: bool):
        changes = ({"pos_z": -1.5, "properties": {"input_review": {
            "level_reference": "top", "level_value_m": 0.0, "level_datum": "floor"}}} if top_answered else {})
        c1 = boxed(unknown(**changes))
        return [c1, *walls(c1.floor_id)]

    async def by_name(rows):
        result = await estimation.EstimationService.calculate_project(estimation_db(rows), uuid4())
        return result, {r["member_name"]: r for r in result["results"]}

    waiting, waiting_by = await by_name(project(False))
    _known, known_by = await by_name(project(True))
    _alone, alone_by = await by_name([walls(uuid4())[1]])
    _walls, walls_by = await by_name(list(walls(uuid4())))
    # 待つ W1 は、今の値で仮に計算する（2026-11-29 板 T-X0 の (2)）。天端の分からない C1 の形は隣に使わない
    # （値を持たない種類）ので、C1 の無い計算と同じ値。仮の印と見送りの文を残し、確定にしない
    assert waiting_by["W1"]["calculation_status"] == "provisional" and not waiting_by["W1"]["has_error"]
    assert waiting_by["W1"]["reasons"][0].startswith(PROVISIONAL_PENDING)
    assert DEPENDENT_EVIDENCE_PENDING + "C1" in waiting_by["W1"]["reasons"][0]
    assert waiting_by["W1"]["net_area"] == walls_by["W1"]["net_area"] > 0
    assert waiting_by["C1"]["calculation_status"] == "excluded"
    assert known_by["W1"]["calculation_status"] == "calculated"
    assert waiting_by["W2"]["calculation_status"] == "calculated" and not waiting_by["W2"]["has_error"]
    assert waiting_by["W2"]["net_area"] == known_by["W2"]["net_area"] < alone_by["W2"]["net_area"]
    assert waiting["completion"]["excluded_count"] == 1
    assert waiting["completion"]["provisional_count"] == 1 and waiting["completion"]["status"] == "partial"


async def test_estimation_keeps_a_member_whose_top_was_answered(estimation):
    answered = unknown(pos_z=-1.5, properties={"input_review": {
        "level_reference": "top", "level_value_m": 0.0, "level_datum": "floor"}})
    result = await estimation.EstimationService.calculate_project(estimation_db([answered]), uuid4())
    assert result["results"][0]["calculation_status"] != "excluded"


def test_next_step_for_an_unknown_top_is_the_reading_review():
    """外した部材の次の一手は読取確認（天端を入れる所）。その部材自身の計算の失敗として部材の欄へ送らない"""
    from src.services.calculation_scope_review import _not_in_total

    row = {"id": "m", "name": "C1", "type": "COL", "floor_id": "f", "floor_name": "1F", "elevation": 0.0,
           "is_locked": False, "is_locked_by_approval": False, "a_reason_type": "error",
           "a_reason": "計算スキップ: " + UNKNOWN_TOP_PENDING, "b_error_reason": None, "formwork_area": None,
           "concrete_volume": None, "source_drawing_id": "d", "source_page": 1}
    found = _not_in_total([row], {"m": {"quantity_blocking": False, "evidence_review": {"issues": []}}}, set())
    assert found["target"] == "review" and found["to_fix"] == 1 and found["names"] == ["C1"]
    assert skipped_for_unknown_top(row)
    assert not skipped_for_unknown_top({**row, "is_locked": True})
    # ほかの計算の失敗は今までどおり部材の欄
    other = {**row, "a_reason": "計算エラー"}
    assert _not_in_total([other], {"m": {"quantity_blocking": False, "evidence_review": {"issues": []}}}, set())["target"] == "member"


def test_waiting_for_recalculation_still_points_at_members_left_at_zero():
    """要再計算の間も、天端が今も 0 のままの部材は直す所に数える（ほかの部材を直しただけで「積算するだけ」にしない）。
    読取確認で天端を入れた部材は、前の積算の理由が残っていても直す所に数えない（2026-11-28 レビュー）"""
    from src.services.calculation_scope_review import _not_in_total

    def row(mid, **changes):
        base = dict(vars(unknown(id=mid)))
        base.update(name=mid, floor_id="f", floor_name="1F", elevation=0.0, a_reason_type="error",
                    a_reason="計算スキップ: " + UNKNOWN_TOP_PENDING, b_error_reason=None, formwork_area=None,
                    concrete_volume=None, source_drawing_id="d", source_page=1, **changes)
        return base

    still = row("B")
    fixed = row("A", pos_z=-1.5, properties={"input_review": {"level_reference": "top", "level_value_m": 0.0,
                                                               "level_datum": "floor"}})
    statuses = {mid: {"quantity_blocking": False, "evidence_review": {"issues": []}} for mid in ("A", "B")}
    found = _not_in_total([fixed, still], statuses, set(), stale=True)
    assert (found["to_fix"], found["names"], found["target"]) == (1, ["B"], "review")
    assert _not_in_total([fixed], {"A": statuses["A"]}, set(), stale=True)["target"] == "calculate"


def test_geometry_failure_goes_to_the_member_panel():
    """形の計算も失敗している部材は、天端を入れても入らないので部材の欄へ（2026-11-28 レビュー）"""
    row = {"is_locked": False, "a_reason_type": "error", "a_reason": "計算スキップ: " + UNKNOWN_TOP_PENDING,
           "b_error_reason": "立体の計算に失敗"}
    assert not skipped_for_unknown_top(row)


async def test_bottom_formwork_reason_is_not_the_floor_evidence_code(estimation):
    """外した部材の下面の理由は「原図との対応根拠が未解決（同じ階の控除影響を含む）」ではない（2026-11-28 レビュー）"""
    await estimation.EstimationService.calculate_project(estimation_db([unknown()]), uuid4())
    logged = estimation.OpeningProcessingService.log_calculation_reason.call_args_list
    assert logged and all(call.kwargs["input_values"]["bottom_formwork"]["reason_codes"] == ["CALCULATION_ERROR"]
                          for call in logged)


@pytest.fixture(autouse=True)
def _no_work_zone(monkeypatch):
    """偽の DB は現場の決めごとの表を読めないので、工区を分けない案件として流す（板 T-K0・工区の試験は test_work_zones）"""
    monkeypatch.setattr("src.services.work_zones.load_selection", AsyncMock(return_value=(None, None)))
