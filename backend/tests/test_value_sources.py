"""部材の値の出どころ（services/value_sources.py・2026-11-24 根拠の計画の段 1）

固定する仕様:
- 値ごとに、記載・答え・途中まで・既定・弱い のどれかと、図面・頁・位置・文字・決まり・人・日時を返す
- わざと根拠を抜くと、その値は必ず弱い（か途中まで）に落ちる。推測で埋めない
- 部材の組は一番弱い値の組。既定は弱いより強い（弱い値を持つ部材を既定に隠さない）
- 天端が既定かどうかは level_source でなく plan_read の文で決める
- 読み・断面リストとの一致は同じ項目どうしで見る
"""
import copy
from datetime import datetime
from uuid import uuid4

from httpx import AsyncClient
import pytest
from sqlalchemy import select

from src.db.models import Drawing, Floor, Member, OperationLog, Project
from src.services.value_sources import GROUPS, KIND_STATES, KINDS, Records, contract_of, manual_note, member_sources, summarize, weakest

DRAWING = "11111111-1111-4111-8111-111111111111"


def reading(field, value, text, bbox=(0.1, 0.1, 0.2, 0.2)):
    return {"field": field, "canonical_value": value, "source_text": text, "bbox_2d": list(bbox) if bbox else None}


def beam(**over):
    """X 方向の基礎梁: 幅 400・せい 750 を読み、長さは通り芯の間、天端は注記"""
    member = {
        "id": "m1", "type": "FGB", "name": "FG1", "width": 9.5, "depth": 0.4, "height": 0.75, "pos_z": -0.575,
        "source_drawing_id": DRAWING, "source_page": 1, "source_bbox": [0.1, 0.1, 0.3, 0.2], "properties": {},
        "ai": {"derived": {"width": 9.5, "depth": 0.4, "height": 0.75, "pos_z": -0.575},
               "level_source": "floor_top", "height_source": "declared", "schedule_evidence": None,
               "plan_evidence": {"level": {"source_text": "梁天端は、1FL-200とする"}},
               "input_evidence": {"source_text": "FG1", "field_readings": [
                   reading("width", 0.4, "400"), reading("depth", 0.75, "150+600")],
                   "placement": {"direction": "X", "from_grid": "X1", "to_grid": "X2", "source_text": "Y1通り"}}},
    }
    member.update(over)
    return member


def kinds(member, records=None):
    return {field: item["kind"] for field, item in member_sources(member, records or Records()).items()}


def log(member_id, new, old=None, action="UPDATE", user="u1", **over):
    return {"id": over.pop("id", uuid4().hex), "target_id": member_id, "action_type": action, "user_id": user,
            "created_at": datetime(2026, 11, 24, 10, 0), "undone_log_id": None, "old": old, "new": new, **over}


class TestRead:
    def test_each_value_has_its_own_source(self):
        sources = member_sources(beam(), Records(drawings={DRAWING: "基礎伏図.pdf"}))
        assert {f: s["kind"] for f, s in sources.items()} == {
            "width": "grid_span", "depth": "reading", "height": "reading", "level": "level_text"}
        assert sources["height"]["text"] == "150+600" and sources["height"]["bbox"] == [0.1, 0.1, 0.2, 0.2]
        assert (sources["height"]["drawing_name"], sources["height"]["page"]) == ("基礎伏図.pdf", 1)
        assert sources["width"]["text"] == "X1〜X2"
        assert sources["level"]["text"] == "梁天端は、1FL-200とする"
        assert sources["level"]["value_m"] == pytest.approx(-0.2)
        assert weakest(sources) == "partial"

    def test_dropping_the_reading_falls_to_the_box_then_to_none(self):
        member = beam()
        member["ai"]["input_evidence"]["field_readings"] = []
        assert kinds(member)["height"] == "box_only"
        member["source_bbox"] = None
        assert kinds(member)["height"] == "none"
        assert weakest(member_sources(member, Records())) == "weak"

    def test_dropping_the_position_of_the_reading_leaves_only_the_text(self):
        member = beam()
        member["ai"]["input_evidence"]["field_readings"] = [reading("depth", 0.75, "150+600", bbox=None)]
        assert kinds(member)["height"] == "reading_text"
        member["ai"]["input_evidence"]["field_readings"] = [reading("depth", 0.75, None)]
        assert kinds(member)["height"] == "box_only"

    def test_dropping_the_grid_names_weakens_the_length(self):
        for key in ("from_grid", "to_grid", "direction"):
            member = beam()
            member["ai"]["input_evidence"]["placement"][key] = None
            assert kinds(member)["width"] == "box_only", key

    def test_the_grid_names_prove_only_the_length(self):
        member = beam()
        member["ai"]["input_evidence"]["field_readings"] = []
        assert kinds(member)["width"] == "grid_span"
        assert kinds(member)["depth"] == "box_only"      # 幅 400 は通り芯の間からは出ない
        slab = beam(type="SLB", width=9.5, depth=0.4)
        assert kinds(slab)["width"] == "box_only"        # 床板の大きさは通り芯の間から決めていない

    def test_a_reading_of_another_item_with_the_same_value_is_not_proof(self):
        footing = beam(type="FND", width=1.6, depth=0.8, height=0.45, pos_z=-0.4)
        footing["ai"]["derived"] = {"width": 1.6, "depth": 0.8, "height": 0.45, "pos_z": -0.4}
        footing["ai"]["input_evidence"]["field_readings"] = [reading("width", 0.8, "800（片側）")]
        assert kinds(footing)["depth"] == "box_only"

    def test_schedule_row_is_traced_to_its_page_and_only_for_its_own_item(self):
        member = beam()
        member["ai"]["input_evidence"]["field_readings"] = []
        member["ai"]["schedule_evidence"] = {"symbol": "FG1", "floor_scope": "1F", "source_page": 52, "is_manual": False,
                                             "dimensions_m": {"width": 0.4, "depth": 0.75, "height": None}}
        sources = member_sources(member, Records())
        assert (sources["depth"]["kind"], sources["height"]["kind"]) == ("schedule", "schedule")
        assert sources["height"]["page"] == 52 and sources["height"]["drawing_id"] is None
        assert sources["height"]["text"] == "FG1（1F）"
        member["ai"]["schedule_evidence"]["dimensions_m"] = {"width": 0.75, "depth": 0.4}   # 幅とせいが逆の行
        assert kinds(member)["height"] == "box_only"
        member["ai"]["schedule_evidence"].update(dimensions_m={"width": 0.4, "depth": 0.75}, is_manual=True)
        assert kinds(member)["height"] == "schedule_manual"

    def test_slab_thickness_from_schedule_and_size_from_bay(self):
        slab = beam(type="SLB", width=8.4, depth=7.485, height=0.65, pos_z=-0.325)
        slab["ai"]["derived"] = {"width": 8.4, "depth": 7.485, "height": 0.65, "pos_z": -0.325}
        slab["ai"]["input_evidence"] = {"field_readings": [], "placement": {}, "source_text": "FS65A"}
        slab["ai"]["plan_evidence"] = {"bay": {"region": 26, "source": "beams"},
                                       "level": {"source_text": "既定: 床板の天端は、階の床の高さ"}}
        slab["ai"]["schedule_evidence"] = {"symbol": "FS65A", "source_page": 58, "dimensions_m": {"width": 0.65}}
        assert kinds(slab) == {"width": "beam_bay", "depth": "beam_bay", "height": "schedule", "level": "default"}
        slab["ai"]["plan_evidence"].pop("bay")
        assert kinds(slab)["width"] == "box_only"

    def test_column_height_from_the_storey(self):
        column = beam(type="COL", width=0.6, depth=0.6, height=4.0, pos_z=2.0)
        column["ai"].update(derived={"width": 0.6, "depth": 0.6, "height": 4.0, "pos_z": 2.0}, height_source="floor_elevation")
        assert kinds(column)["height"] == "storey_height"
        column["ai"]["height_source"] = "declared"
        assert kinds(column)["height"] == "box_only"

    def test_an_empty_value_is_weak(self):
        member = beam(width=0.0)
        member["ai"]["derived"]["width"] = 0.0
        assert kinds(member)["width"] == "none"


class TestLevel:
    def test_default_is_decided_by_the_text_not_by_the_level_source(self):
        member = beam()
        member["ai"]["plan_evidence"]["level"]["source_text"] = "既定: 梁の天端は、階の床の高さ"
        source = member_sources(member, Records())["level"]
        assert (source["group"], source["text"]) == ("default", "既定: 梁の天端は、階の床の高さ")

    def test_dropping_the_text_is_weak_even_when_the_level_source_says_top(self):
        member = beam()
        member["ai"]["plan_evidence"] = None
        assert kinds(member)["level"] == "none"

    def test_unresolved_level_needs_a_person(self):
        member = beam()
        member["ai"]["level_source"] = "unresolved"
        assert kinds(member)["level"] == "none"
        member["properties"] = {"input_review": {"note": "読取確認: FG1", "level_reference": "top", "level_value_m": -0.2}}
        assert kinds(member)["level"] == "human_auto"
        member["properties"]["input_review"]["note"] = "断面 A の FL-200 から"
        assert kinds(member)["level"] == "human_reason"
        member["properties"]["input_review"]["level_value_m"] = -0.5       # 今の天端と違う値は根拠にならない
        assert kinds(member)["level"] == "none"

    def test_the_top_stays_proven_when_only_the_height_was_changed(self):
        member = beam(height=0.72, pos_z=-0.56)      # 天端 -0.2 のまま、せいだけ人が直した
        assert kinds(member)["level"] == "level_text"
        assert kinds(member)["height"] == "none"     # 操作の記録が無い変更


class TestPeople:
    def test_a_change_without_a_reason_is_weak_and_with_a_reason_is_an_answer(self):
        member = beam(height=0.82, properties={"input_review": {"note": "読取確認: FG1"}})
        records = Records(logs=[log("m1", {"height": 0.82}, {"height": 0.75})], users={"u1": "担当"})
        assert kinds(member, records)["height"] == "human_auto"
        member["properties"]["input_review"]["note"] = "読取確認: FG1 ／ 断面 B の 150+670"
        source = member_sources(member, records)["height"]
        assert (source["kind"], source["note"]) == ("human_reason", "断面 B の 150+670")
        assert (source["user_name"], source["at"]) == ("担当", "2026-11-24T10:00:00")

    def test_text_added_by_a_watch_is_not_a_persons_reason(self):
        assert manual_note({"note": "読取確認: FG1 ／ 天端は注記「…」による（2026-11-23 見張りで直した）"}) == ""
        assert manual_note({"note": "床の候補の答え（基礎梁で閉じた区画）（見張りの答えで作った）"}) == ""
        assert manual_note({"note": "読取確認: B1／B2"}) == ""
        assert manual_note(None) == ""

    @pytest.mark.parametrize("broken", ["undone", "nobody", "other_value", "same_before", "missing"])
    def test_dropping_the_log_is_weak(self, broken):
        member = beam(height=0.82, properties={"input_review": {"note": "断面 B"}})
        entry = log("m1", {"height": 0.82}, {"height": 0.75}, id="a")
        logs = {"undone": [entry, log("m1", {"height": 0.75}, {"height": 0.82}, action="UNDO", undone_log_id="a")],
                "nobody": [{**entry, "user_id": None}],
                "other_value": [{**entry, "new": {"height": 0.9}}],
                "same_before": [{**entry, "old": {"height": 0.82}}],
                "missing": []}[broken]
        assert kinds(member, Records(logs=logs))["height"] == "none"
        assert kinds(member, Records(logs=[entry]))["height"] == "human_reason"

    def test_a_member_drawn_by_a_person(self):
        member = beam(ai=None, source_bbox=None, properties={"input_review": {"note": "現場の指示 3 番"}})
        new = {key: member[key] for key in ("width", "depth", "height", "pos_z")}
        records = Records(logs=[log("m1", new, action="INSERT")])
        assert set(kinds(member, records).values()) == {"human_reason"}
        member["properties"] = {}
        assert set(kinds(member, records).values()) == {"human_auto"}
        assert set(kinds(member).values()) == {"none"}


def fix_record(**over):
    return {"id": "f1", "title": "注記と違う梁の天端", "details": ["天端 FL-200 → FL-500"], "at": "2026-11-23T07:09:30+00:00",
            "by": "u1", "members": [], "undone_at": None, **over}


class TestWatch:
    def fixed(self, **entry):
        return Records(settings={"watch_fixes": [fix_record(members=[{"id": "m1", **entry}])]}, users={"u1": "担当"})

    def test_size_height_and_level_fixes(self):
        member = beam(width=0.8, depth=1.6, height=0.9)
        assert kinds(member, self.fixed(after_dims={"width": 0.8, "depth": 1.6}))["depth"] == "watch_fix"
        assert kinds(member, self.fixed(before_height=0.75, after_height=0.9))["height"] == "watch_fix"
        lowered = beam(pos_z=-0.875)                  # 天端 -0.5
        records = self.fixed(before={"level_reference": "top", "level_value_m": -0.2},
                             after={"level_reference": "top", "level_value_m": -0.5}, to_m=-0.5)
        source = member_sources(lowered, records)["level"]
        assert (source["kind"], source["text"], source["rule"]) == ("watch_fix", "天端 FL-200 → FL-500", "注記と違う梁の天端")
        assert (source["user_name"], source["at"]) == ("担当", "2026-11-23T07:09:30+00:00")

    def test_a_height_fix_does_not_prove_the_level(self):
        # せいの「直す」は to_m にせいを持つ（天端の値ではない）
        review = {"level_reference": "top", "level_value_m": -0.2}
        records = self.fixed(before=review, after=dict(review), before_height=0.75, after_height=0.9, to_m=0.9)
        member = beam(height=0.9, pos_z=-0.65)
        member["ai"]["plan_evidence"] = None
        assert kinds(member, records)["level"] == "none"

    def test_undone_or_changed_afterwards_is_not_proof(self):
        records = Records(settings={"watch_fixes": [fix_record(
            members=[{"id": "m1", "after_height": 0.9}], undone_at="2026-11-24T00:00:00")]})
        assert kinds(beam(height=0.9), records)["height"] == "none"
        assert kinds(beam(height=0.95), self.fixed(after_height=0.9))["height"] == "none"

    def test_a_record_without_the_person_is_weak(self):
        records = Records(settings={"watch_fixes": [fix_record(by=None, members=[{"id": "m1", "after_height": 0.9}])]})
        assert kinds(beam(height=0.9), records)["height"] == "none"

    def test_member_made_from_an_answer(self):
        member = beam(ai=None, source_bbox=None, type="SLB", properties={"watch_fill": {"fix": "f1", "key": "k"}})
        snapshot = {key: member[key] for key in ("width", "depth", "height", "pos_z")}
        settings = {"watch_fixes": [fix_record(created=[{"id": "m1", "snapshot": snapshot}])]}
        assert set(kinds(member, Records(settings=settings)).values()) == {"made_from_answer"}
        assert set(kinds(member).values()) == {"made_unrecorded"}          # 答えの記録を抜く
        changed = copy.deepcopy(member) | {"height": 0.9}
        assert kinds(changed, Records(settings=settings))["height"] == "none"   # 作った後の、記録の無い変更

    def test_wall_made_from_an_answer(self):
        member = beam(ai=None, source_bbox=None, type="WAL", source_drawing_id=None, source_page=None, properties={
            "wall_answer": {"key": "k", "drawing_id": DRAWING, "page": 38}})
        answer = {"line": "XA1", "start": "YA5", "end": "YA6", "by": "u1", "at": "2026-11-23T07:11:42+00:00", "reason": "軸組図"}
        sources = member_sources(member, Records(settings={"wall_answers": {"k": answer}}, drawings={DRAWING: "構造図.pdf"}))
        assert {item["kind"] for item in sources.values()} == {"made_from_answer"}
        assert (sources["height"]["drawing_name"], sources["height"]["page"]) == ("構造図.pdf", 38)
        assert (sources["height"]["text"], sources["height"]["note"]) == ("XA1 YA5 YA6", "軸組図")
        for key in ("by", "at"):
            records = Records(settings={"wall_answers": {"k": {**answer, key: None}}})
            assert set(kinds(member, records).values()) == {"made_unrecorded"}
        assert set(kinds(member).values()) == {"made_unrecorded"}


class TestState:
    """値の契約の状態（読取のハーネス 段 1 の (1)・services/value_contract.py）"""

    def test_state_goes_with_each_value(self):
        sources = member_sources(beam(), Records())
        assert {f: s["state"] for f, s in sources.items()} == {
            "width": "derived", "depth": "stated", "height": "stated", "level": "stated"}
        assert (sources["height"]["state_label"], sources["height"]["state_reason"]) == ("記載", None)
        assert sources["height"]["gaps"] == []
        assert sources["level"]["gaps"] == ["box"]          # 注記の文までで、位置が無い

    def test_level_left_at_zero_is_unknown_not_zero(self):
        """天端が読めず 0 で置かれた部材（無言の既定）は「不明」。図面に書かれた 0 は「記載」のまま"""
        member = beam(pos_z=0.0)
        member["ai"].update(level_source="unresolved", plan_evidence={})
        member["ai"]["derived"]["pos_z"] = 0.0
        level = member_sources(member, Records())["level"]
        assert (level["state"], level["state_reason"], level["kind"], level["group"]) == (
            "unknown", "placed_zero", "none", "weak")
        stated = beam(height=0.0, pos_z=0.0)
        stated["ai"]["derived"].update(height=0.0, pos_z=0.0)
        stated["ai"]["plan_evidence"]["level"]["source_text"] = "1FL±0"
        assert member_sources(stated, Records())["level"]["state"] == "stated"

    def test_level_answered_by_a_person_is_not_unknown(self):
        member = beam(pos_z=-0.375, properties={
            "input_review": {"level_reference": "top", "level_value_m": 0.0, "note": "基礎リスト 4 頁"},
            "input_confirmation": {"user_id": "u1", "confirmed_at": "2026-11-24T10:00:00"}})
        member["ai"].update(level_source="unresolved", plan_evidence={})
        member["ai"]["derived"]["pos_z"] = 0.0
        assert member_sources(member, Records())["level"]["state"] == "answer"

    def test_member_without_a_reading_left_at_zero(self):
        """読みの無い部材（値だけで入れた部材）の 0 は、不明のまま。ただし「読めないまま置いた 0」ではなく出どころが無い値
        （2026-11-28・W4 の (3)。計算から外すのは読めないまま置いた 0 だけ）。ai_extracted が {} の部材も同じ"""
        for ai in (None, {}):
            from src.services.value_sources import ai_view
            level = member_sources(beam(ai=ai_view(ai), pos_z=0.0), Records())["level"]
            assert (level["state"], level["state_reason"]) == ("unknown", "no_evidence")

    def test_default_keeps_its_name(self):
        member = beam()
        member["ai"]["plan_evidence"]["level"]["source_text"] = "既定: 梁の天端は、階の床の高さ"
        level = member_sources(member, Records())["level"]
        assert (level["state"], level["text"]) == ("default", "既定: 梁の天端は、階の床の高さ")

    def test_value_without_evidence_and_empty_value(self):
        member = beam(depth=0.0)
        member["ai"]["input_evidence"]["field_readings"] = []
        sources = member_sources(member, Records())
        assert (sources["height"]["state"], sources["height"]["state_reason"]) == ("unknown", "no_evidence")
        assert (sources["depth"]["state"], sources["depth"]["state_reason"]) == ("unknown", "empty")
        assert sources["height"]["value_m"] == 0.75         # 今の列の値は消さない（計算の入口で外すのは (3)）

    def test_broken_old_records_lose_their_place_not_their_value(self):
        member = beam()
        member["ai"]["input_evidence"]["field_readings"][1]["bbox_2d"] = [0.9, 0.1, 0.2, 5]
        height = member_sources(member, Records())["height"]
        assert (height["state"], height["gaps"]) == ("stated", ["box"])
        member["source_page"], member["source_drawing_id"] = 0, None
        assert member_sources(member, Records())["height"]["gaps"] == ["drawing_id", "page", "box"]

    def test_value_out_of_range_is_unknown(self):
        member = beam(height=750.0)          # ミリをメートルとして入れた値
        member["ai"]["derived"]["height"] = 750.0
        member["ai"]["input_evidence"]["field_readings"][1]["canonical_value"] = 750.0
        height = member_sources(member, Records())["height"]
        assert (height["state"], height["state_reason"], height["value_m"]) == ("unknown", "invalid", 750.0)
        assert "100 以下ではない" in height["state_notes"][0]       # 合わない中身を残す

    def test_ids_and_times_of_any_type_keep_their_place(self):
        member = beam()
        item = {**member_sources(member, Records())["height"], "drawing_id": uuid4()}
        assert contract_of(member, "height", item).gaps == []
        answer = {**item, "kind": "human_reason", "user_id": uuid4(), "at": datetime(2026, 11, 25, 6, 0)}
        assert contract_of(member, "height", answer).state == "answer"

    def test_the_contract_of_a_value(self):
        member = beam()
        sources = member_sources(member, Records())
        contract = contract_of(member, "height", sources["height"])
        assert (contract.value, contract.source.text, contract.source.box.space) == (0.75, "150+600", "page_ratio")
        assert contract_of(member, "width", sources["width"]).derived_from[0].text == "X1〜X2"
        level = contract_of(member, "level", sources["level"])
        assert (round(level.value, 9), level.reference, level.datum) == (-0.2, "top", "floor")
        member["ai"]["input_evidence"]["field_readings"] = []
        weak = contract_of(member, "height", member_sources(member, Records())["height"])
        assert (weak.value, [item.value for item in weak.candidates]) == (None, [0.75])      # 値は候補に残る
        member.update(pos_z=0.0)
        member["ai"].update(level_source="unresolved", plan_evidence={})
        zero = contract_of(member, "level", member_sources(member, Records())["level"])
        assert (zero.value, zero.candidates) == (None, [])         # 置いただけの 0 は読みではない

    def test_every_kind_has_a_state(self):
        assert set(KIND_STATES) == set(KINDS)
        assert set(KIND_STATES.values()) == {"stated", "derived", "answer", "default", "unknown"}

    def test_summary_counts_states_and_unknowns(self):
        zero = beam(id="m2", pos_z=0.0)
        zero["ai"].update(level_source="unresolved", plan_evidence={})
        zero["ai"]["derived"]["pos_z"] = 0.0
        rows = []
        for member, area in ((beam(), 10.0), (zero, 2.5)):
            sources = member_sources(member, Records())
            rows.append({"id": member["id"], "name": "n", "type": "FGB", "floor_id": "f", "floor_name": "1F",
                         "area_m2": area, "sources": sources, "group": weakest(sources)})
        found = summarize(rows)
        states = {item["state"]: item for item in found["states"]}
        assert [item["state"] for item in found["states"]] == ["stated", "derived", "answer", "default", "unknown"]
        assert (states["unknown"]["label"], states["unknown"]["level"], states["unknown"]["height"]) == ("不明", 1, 0)
        assert (states["stated"]["level"], states["derived"]["width"]) == (1, 2)
        assert found["unknown"] == {"members": 1, "area_m2": 2.5, "values": 1,
                                    "reasons": [{"reason": "empty", "label": "値が入っていない", "values": 0},
                                                {"reason": "placed_zero", "label": "読めないまま 0 で置いている", "values": 1},
                                                {"reason": "no_evidence", "label": "値はあるが出どころが無い", "values": 0},
                                                {"reason": "invalid", "label": "値の形か範囲が契約に合わない", "values": 0}]}


class TestSummary:
    def test_weak_is_never_hidden_behind_default(self):
        member = beam()
        member["ai"]["plan_evidence"]["level"]["source_text"] = "既定: 梁の天端は、階の床の高さ"
        assert weakest(member_sources(member, Records())) == "default"
        member["ai"]["input_evidence"]["field_readings"] = []
        assert weakest(member_sources(member, Records())) == "weak"

    def test_every_kind_belongs_to_a_group_and_totals_match(self):
        assert {group for group, _label in KINDS.values()} == {code for code, _label in GROUPS}
        strong = member_sources(beam(), Records())
        weak = member_sources(beam(ai=None, source_bbox=None), Records())
        base = {"name": "n", "type": "FGB", "floor_id": "f", "floor_name": "1F"}
        rows = [{**base, "id": "a", "area_m2": 10.11, "sources": strong, "group": weakest(strong)},
                {**base, "id": "b", "area_m2": 0.22, "sources": weak, "group": weakest(weak)},
                {**base, "id": "c", "area_m2": None, "sources": weak, "group": weakest(weak)}]
        found = summarize(rows, weak_limit=1)
        assert (found["members"], found["area_m2"], found["without_quantity"]) == (3, 10.33, 1)
        assert sum(group["members"] for group in found["groups"]) == 3
        assert round(sum(group["area_m2"] for group in found["groups"]), 2) == 10.33
        assert (found["weak"]["members"], found["weak"]["area_m2"], found["weak"]["truncated"]) == (2, 0.22, True)
        assert [row["id"] for row in found["weak"]["rows"]] == ["b"]
        assert {item["field"] for item in found["weak"]["rows"][0]["fields"]} == {"width", "depth", "height", "level"}


async def _seed(db, org, user):
    project = Project(id=uuid4(), organization_id=org.id, name=f"出どころ_{uuid4().hex[:6]}", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="基礎伏図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=1, path="x")
    base = beam()
    ai = {**base["ai"], "plan_read": {"input_evidence": base["ai"]["plan_evidence"]}}
    ai.pop("plan_evidence")
    read = Member(id=uuid4(), floor_id=floor.id, type="FGB", name="FG1", width=9.5, depth=0.4, height=0.75, pos_x=0, pos_y=0,
                  pos_z=-0.575, offset_z=-0.575, formwork_area=14.25, formwork_area_sfcgal=13.5, concrete_volume=2.85, source_drawing_id=drawing.id,
                  source_page=1, source_bbox=[0.1, 0.1, 0.3, 0.2], ai_extracted=ai)
    bare = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1", width=3.0, depth=0.2, height=2.5, pos_x=0, pos_y=0,
                  pos_z=1.25, offset_z=1.25, formwork_area=15.0, concrete_volume=1.5)
    gone = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W9", width=3.0, depth=0.2, height=2.5, pos_x=0, pos_y=0,
                  pos_z=1.25, formwork_area=15.0, is_deleted=True)
    for rows in ([project], [floor, drawing], [read, bare, gone]):
        db.add_all(rows)
        await db.flush()
    db.add(OperationLog(user_id=user.id, project_id=project.id, action_type="UPDATE", target_table="members", target_id=bare.id,
                        target_name="W1", old_value={"height": 2.0, "width": 3.0, "depth": 0.2, "pos_z": 1.0},
                        new_value={"height": 2.5, "width": 3.0, "depth": 0.2, "pos_z": 1.25}))
    await db.commit()
    return project, read, bare


class TestApi:
    async def test_summary_and_members(self, client: AsyncClient, async_db_session, test_organization, test_user, auth_cookies):
        project, read, bare = await _seed(async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        body = (await client.get(f"/api/projects/{project.id}/value-sources")).json()
        assert body["members"] == []
        assert (body["summary"]["members"], body["summary"]["area_m2"]) == (2, 28.5)      # 基礎梁は形の計算 B の 13.5
        assert body["summary"]["weak"]["members"] == 1
        assert [row["id"] for row in body["summary"]["weak"]["rows"]] == [str(bare.id)]
        body = (await client.get(f"/api/projects/{project.id}/value-sources", params={"all_members": True})).json()
        by_id = {row["id"]: row for row in body["members"]}
        assert {field: item["kind"] for field, item in by_id[str(read.id)]["sources"].items()} == {
            "width": "grid_span", "depth": "reading", "height": "reading", "level": "level_text"}
        assert by_id[str(read.id)]["sources"]["depth"]["drawing_name"] == "基礎伏図.pdf"
        assert by_id[str(bare.id)]["sources"]["height"]["kind"] == "human_auto"
        assert by_id[str(bare.id)]["sources"]["height"]["user_id"] == str(test_user.id)
        assert by_id[str(bare.id)]["sources"]["width"]["kind"] == "none"

    async def test_one_member(self, client: AsyncClient, async_db_session, test_organization, test_user, auth_cookies):
        project, read, bare = await _seed(async_db_session, test_organization, test_user)
        client.cookies.update(auth_cookies)
        url = f"/api/projects/{project.id}/value-sources"
        body = (await client.get(url, params={"member_id": str(bare.id)})).json()
        assert body["summary"] is None and [row["id"] for row in body["members"]] == [str(bare.id)]
        assert body["members"][0]["sources"]["height"]["kind"] == "human_auto"      # 選んだ部材の操作の記録も読む
        assert (await client.get(url, params={"member_id": str(uuid4())})).status_code == 404

    async def test_it_changes_nothing(self, client: AsyncClient, async_db_session, test_organization, test_user, auth_cookies):
        project, read, _bare = await _seed(async_db_session, test_organization, test_user)
        before = copy.deepcopy(read.ai_extracted)
        client.cookies.update(auth_cookies)
        await client.get(f"/api/projects/{project.id}/value-sources", params={"all_members": True})
        saved = (await async_db_session.execute(select(Member).where(Member.id == read.id).execution_options(
            populate_existing=True))).scalar_one()
        assert (saved.ai_extracted, saved.formwork_area, saved.formwork_area_sfcgal) == (before, 14.25, 13.5)
        logs = (await async_db_session.execute(select(OperationLog).where(OperationLog.project_id == project.id))).scalars().all()
        assert len(logs) == 1

    async def test_other_organization_and_anonymous(self, client: AsyncClient, async_db_session, test_organization, test_user,
                                                    other_auth_cookies):
        project, _read, _bare = await _seed(async_db_session, test_organization, test_user)
        url = f"/api/projects/{project.id}/value-sources"
        assert (await client.get(url)).status_code == 401
        client.cookies.update(other_auth_cookies)
        assert (await client.get(url)).status_code == 404
