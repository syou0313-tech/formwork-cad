"""計算の入口が、取込の時に保存した値の契約を読む（2026-11-28・優先表 順 0 の ③・決定 15）。

取込は部材の 4 つの値（縦・横・高さ・天端）を値の契約（properties.value_contract）として保存していた（W4 の (2)）が、
計算の入口（build_input_status → evidence_quantity_errors）は契約を読まず、契約で「不明」の値（形か範囲が契約に
合わない値・既定の名前の無い既定など）も数量に入っていた。今は build_input_status が契約を読み、不明の値が取込の時の
まま（人が直していない・確定していない）の部材を、その部材と依存する部材ごと計算から外す。
「値はあるが出どころが無い」「読めないまま 0 で置いている」「値が入っていない」はここでは数えない（段 2 で根拠を付ける・
操作の記録を見る placed_zero_tops が外す・寸法の不足の検査がその部材だけ外す）。DB を使わない（まねの DB）。
"""
from uuid import uuid4

from test_quantity_safety_gate import member
from test_unknown_top_gate import boxed, estimation, estimation_db  # noqa: F401  (estimation は fixture)

from src.services.import_value_contract import with_import_contract
from src.services.member_input_review import build_input_status, contract_unknowns, input_fingerprint
from src.services.quantity_validation import (
    DEPENDENT_EVIDENCE_PENDING, FLOOR_EVIDENCE_PENDING, VALUE_UNKNOWN_PENDING, evidence_quantity_errors,
)
from src.services.value_contract import CONTRACT_VERSION, VALUE_CONTRACT_KEY, accept

READ = {"input_evidence": {"source_text": "G1"}, "derived": {"width": 6.0, "depth": 0.4, "height": 0.7}}


def imported(**changes):
    """取込の時のまま契約を保存した梁（寸法は読みの記録どおり）"""
    row = member(**{"type": "BEA", "name": "G1", "width": 6.0, "depth": 0.4, "height": 0.7, "pos_z": 2.65,
                    "source_drawing_id": uuid4(), "source_page": 1, "ai_extracted": READ, **changes})
    return put(row, properties=with_import_contract(row))


def put(row, **values):
    """部材の値を変える（積算の SQL の行〈_mapping〉も同じに）"""
    for key, value in values.items():
        setattr(row, key, value)
        row._mapping[key] = value
    return row


def with_field(row, field, payload):
    """契約の 1 項目を差し替える（取込が今は作らない形を作る）"""
    contract = accept({"field": field, "unit": "m", **payload}, strict=False).model_dump(mode="json", exclude_defaults=True)
    saved = row.properties[VALUE_CONTRACT_KEY]
    return put(row, properties={**row.properties, VALUE_CONTRACT_KEY: {**saved, "fields": {**saved["fields"], field: contract}}})


def too_long(**changes):
    """縦が契約の範囲（200m 以下）の外の記載で取り込まれた梁（契約は通らない答えを不明＋候補にする）"""
    row = imported(width=250.0, ai_extracted={**READ, "derived": {**READ["derived"], "width": 250.0}}, **changes)
    return with_field(row, "width", {"state": "stated", "value": 250.0, "source": {"text": "250000"}})


def as_input(row):
    return dict(vars(row))


class TestContractUnknowns:
    def test_an_out_of_range_value_kept_from_the_import_is_unknown(self):
        row = too_long()
        assert row.properties[VALUE_CONTRACT_KEY]["version"] == CONTRACT_VERSION
        found = contract_unknowns(as_input(row))
        assert [item["field"] for item in found] == ["width"]
        assert "200" in found[0]["reasons"][0]
        state = build_input_status(as_input(row))
        assert state["value_blocking"] and state["value_unknowns"] == found
        # 使えない値は、確定では通さない（値を直す）
        assert found[0]["problem"] and not state["can_confirm"]
        assert any(issue.startswith("縦の値が使えません") for issue in state["issues"])

    def test_a_default_without_a_name_is_unknown(self):
        row = with_field(imported(), "level", {"state": "default", "value": 3.0, "reference": "top", "datum": "floor"})
        assert [item["field"] for item in contract_unknowns(as_input(row))] == ["level"]

    def test_a_value_without_a_value_is_unknown_while_it_stays_empty(self):
        row = with_field(imported(), "height", {"state": "unknown", "reasons": ["梁せいが読めていない"]})
        row.height = None                                    # 取込は値を入れていない
        assert [item["field"] for item in contract_unknowns(as_input(row))] == ["height"]
        row.height = 0.9                                     # 人が入れた
        assert contract_unknowns(as_input(row)) == []

    def test_a_value_the_person_changed_is_not_the_imported_unknown(self):
        row = too_long()
        row.width = 25.0
        assert contract_unknowns(as_input(row)) == []

    def test_reasons_handled_elsewhere_are_not_counted(self):
        """出どころの無い値（段 2 で根拠を付ける）と、読めないまま 0 の天端（placed_zero_tops）は数えない"""
        no_source = with_field(imported(), "depth", {"state": "unknown", "reasons": ["値はあるが出どころが無い"],
                                                     "candidates": [{"value": 0.4}]})
        zero_top = with_field(imported(), "level", {"state": "unknown", "reasons": ["読めないまま 0 で置いている"]})
        # 寸法の空きは、寸法の不足の検査がその部材だけを外す（階を止めない）
        empty = put(with_field(imported(), "height", {"state": "unknown", "reasons": ["値が入っていない"]}), height=None)
        assert contract_unknowns(as_input(no_source)) == [] and contract_unknowns(as_input(zero_top)) == []
        assert contract_unknowns(as_input(empty)) == []

    def test_frozen_or_confirmed_members_are_answers(self):
        assert contract_unknowns(as_input(too_long(is_locked=True))) == []
        assert contract_unknowns(as_input(too_long(is_locked_by_approval=True))) == []
        # 名前の無い既定（値は使える形）は、人が原図と照合して確定すると答えになる
        row = with_field(imported(is_confirmed=True), "level",
                         {"state": "default", "value": 3.0, "reference": "top", "datum": "floor"})
        row.properties = {**row.properties, "input_confirmation": {"version": 2, "fingerprint": "x"}}
        row.properties["input_confirmation"]["fingerprint"] = input_fingerprint(as_input(row))
        state = build_input_status(as_input(row))
        assert state["value_unknowns"] and not state["value_blocking"]
        # 使えない値は、確定の印があっても外したまま
        bad = too_long(is_confirmed=True)
        bad.properties = {**bad.properties, "input_confirmation": {"version": 2, "fingerprint": "x"}}
        bad.properties["input_confirmation"]["fingerprint"] = input_fingerprint(as_input(bad))
        assert build_input_status(as_input(bad))["value_blocking"]

    def test_members_without_a_contract_and_plain_imports_are_untouched(self):
        assert contract_unknowns(as_input(member())) == []
        assert contract_unknowns(as_input(imported())) == []
        assert build_input_status(as_input(imported()))["value_blocking"] is False


class TestEvidenceQuantityErrors:
    def test_an_unknown_dimension_holds_its_floor(self):
        bad = boxed(too_long())
        same_floor = boxed(member(name="C2", floor_id=bad.floor_id, pos_x=500.0, pos_y=500.0))
        rows = [as_input(bad), as_input(same_floor)]
        errors = evidence_quantity_errors(rows, {str(r["id"]): build_input_status(r) for r in rows})
        assert errors[str(bad.id)][0].startswith(VALUE_UNKNOWN_PENDING) and "縦" in errors[str(bad.id)][0]
        assert errors[str(same_floor.id)] == [FLOOR_EVIDENCE_PENDING]

    def test_an_unknown_top_only_holds_what_overlaps_in_plan(self):
        bad = boxed(with_field(imported(pos_x=0.0, pos_y=0.0), "level",
                               {"state": "default", "value": 3.0, "reference": "top", "datum": "floor"}))
        below = boxed(member(name="C1", floor_id=bad.floor_id, pos_x=0.0, pos_y=0.0, pos_z=-5.0))
        away = boxed(member(name="C2", floor_id=bad.floor_id, pos_x=50.0, pos_y=50.0))
        rows = [as_input(bad), as_input(below), as_input(away)]
        errors = evidence_quantity_errors(rows, {str(r["id"]): build_input_status(r) for r in rows})
        assert errors[str(bad.id)][0].startswith(VALUE_UNKNOWN_PENDING) and "天端の高さ" in errors[str(bad.id)][0]
        assert errors[str(below.id)][0].startswith(DEPENDENT_EVIDENCE_PENDING)
        assert str(away.id) not in errors


async def test_estimation_leaves_the_unknown_value_out(estimation):  # noqa: F811
    bad = boxed(too_long())
    fine = boxed(imported(name="G2", floor_id=uuid4(), pos_x=40.0, pos_y=40.0))
    db = estimation_db([bad, fine])
    result = await estimation.EstimationService.calculate_project(db, uuid4())
    by_name = {r["member_name"]: r for r in result["results"]}
    assert by_name["G1"]["calculation_status"] == "excluded" and by_name["G1"]["has_error"]
    assert any(VALUE_UNKNOWN_PENDING in reason for reason in by_name["G1"]["reasons"])
    assert by_name["G2"]["calculation_status"] != "excluded" and by_name["G2"]["net_area"] > 0
    updates = [str(c.args[0]) for c in db.execute.call_args_list if "UPDATE members SET" in str(c.args[0])]
    assert any("formwork_area = NULL" in sql for sql in updates)


def test_next_step_points_at_the_member_with_an_unknown_value():
    """積算のやり直しが要る間も、今も不明のままの部材は直す所に数え、寸法の不明は階を止めると案内する"""
    from src.services.calculation_scope_review import _not_in_total

    def row(mid, source):
        base = dict(vars(source))
        base.update(id=mid, name=mid, floor_id="f", floor_name="1F", elevation=0.0, a_reason_type="error",
                    a_reason="計算スキップ: " + VALUE_UNKNOWN_PENDING, b_error_reason=None, formwork_area=None,
                    concrete_volume=None)
        return base

    still = row("B", too_long())
    changed = too_long()
    changed.width = 25.0                                     # 人が直した（積算はまだ）
    fixed = row("A", changed)
    statuses = {r["id"]: build_input_status(r) for r in (still, fixed)}
    found = _not_in_total([fixed, still], statuses, set(), stale=True)
    assert (found["to_fix"], found["names"], found["blocks_floor"]) == (1, ["B"], True)
