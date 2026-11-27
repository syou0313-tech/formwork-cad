"""取込の時の値の契約（services/import_value_contract.py・2026-11-28 読取のハーネス 段 1 の (2)・作業指示書 W4）

固定する仕様:
- 取込の 2 系統とも、部材の properties の value_contract に 4 つの値（縦・横・高さ・天端の高さ）の契約を置く
- 状態は出どころの部品（value_sources）と同じ判定。取込の直後、保存した契約の状態は画面の「値の出どころ」の状態と同じ
- 読めないまま 0 で置いた天端は「不明」。0 を値として持たない
- 採用しなかった読みは候補に残す（同じ値は重ねない）
- AI の答えも画面も、契約を作れない・変えられない・消せない（複製にも引き継がない）
- 列の値・ai_extracted は変えない
"""
import copy
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.db.models import Floor, Member, Project
from src.services.import_pipeline_service import ImportPipelineService
from src.services.import_value_contract import import_contract, stored_contract, with_import_contract
from src.services.member_input_review import human_properties
from src.services.value_contract import VALUE_CONTRACT_KEY
from src.services.value_sources import _MEMBERS_SQL, Records, _plain, member_sources, member_view

DRAWING = "11111111-1111-4111-8111-111111111111"


def reading(field, value, text, bbox=(0.1, 0.1, 0.2, 0.2)):
    return {"field": field, "canonical_value": value, "source_text": text, "bbox_2d": list(bbox) if bbox else None}


def beam(**over):
    """取込が作る形の基礎梁（ai_extracted はそのまま。SQL の絞った形ではない）: 幅 400・せい 750・長さは通り芯の間"""
    member = {
        "type": "FGB", "name": "FG1", "width": 9.5, "depth": 0.4, "height": 0.75, "pos_z": -0.575,
        "source_drawing_id": DRAWING, "source_page": 1, "source_bbox": [0.1, 0.1, 0.3, 0.2], "properties": {"count": 2},
        "ai_extracted": {
            "width": None, "depth": 0.4, "height": 0.75,
            "derived": {"width": 9.5, "depth": 0.4, "height": 0.75, "pos_z": -0.575},
            "level_source": "floor_top", "height_source": "declared", "schedule_evidence": None,
            "plan_read": {"input_evidence": {"level": {"source_text": "梁天端は、1FL-200とする"}}},
            "pdf_text_candidates": [{"text": "FG1"}],
            "input_evidence": {"source_text": "FG1", "unresolved_fields": [], "field_readings": [
                reading("width", 0.4, "400"), reading("depth", 0.75, "150+600"), reading("depth", 0.8, "800", (0.3, 0.3, 0.4, 0.4))],
                "placement": {"direction": "X", "from_grid": "X1", "to_grid": "X2", "source_text": "Y1通り"}}},
    }
    member.update(over)
    return member


class TestContract:
    def test_four_values_with_the_same_states_as_the_sources(self):
        member = beam()
        saved = import_contract(member)
        sources = member_sources(member_view(member), Records())
        assert saved["version"] == 1 and set(saved["fields"]) == {"width", "depth", "height", "level"}
        assert {field: item["state"] for field, item in saved["fields"].items()} == \
            {field: item["state"] for field, item in sources.items()} == \
            {"width": "derived", "depth": "stated", "height": "stated", "level": "stated"}
        height = stored_contract({VALUE_CONTRACT_KEY: saved}, "height")
        assert (height.value, height.unit, height.source.text, height.source.page) == (0.75, "m", "150+600", 1)
        assert height.source.box.space == "page_ratio" and height.source.drawing_id == DRAWING
        level = stored_contract({VALUE_CONTRACT_KEY: saved}, "level")
        assert (level.reference, level.datum) == ("top", "floor") and level.value == pytest.approx(-0.2)

    def test_a_reading_not_adopted_is_kept_as_a_candidate(self):
        height = stored_contract({VALUE_CONTRACT_KEY: import_contract(beam())}, "height")
        assert [(c.value, c.source.text) for c in height.candidates] == [(0.8, "800")]
        assert "採用しなかった読み" in height.candidates[0].note
        assert height.candidates[0].source.box.left == 0.3
        # 採用した値と同じ読み・別の項目の読み（幅 400）は候補にしない
        width = stored_contract({VALUE_CONTRACT_KEY: import_contract(beam())}, "depth")
        assert width.candidates == []

    def test_a_level_placed_at_zero_is_unknown_and_holds_no_value(self):
        member = beam(type="COL", name="C1", width=0.6, depth=0.6, height=0.0, pos_z=0.0)
        member["ai_extracted"].update(level_source="unresolved", derived={"width": 0.6, "depth": 0.6, "height": 0.0, "pos_z": 0.0},
                                      plan_read={"input_evidence": None})
        member["ai_extracted"]["input_evidence"].update(field_readings=[], unresolved_fields=["height", "level.center"])
        saved = import_contract(member)
        level = stored_contract({VALUE_CONTRACT_KEY: saved}, "level")
        assert level.state == "unknown" and level.value is None and level.reasons
        assert saved["fields"]["level"]["state"] == member_sources(member_view(member), Records())["level"]["state"]

    def test_a_reading_adopted_for_another_dimension_is_not_a_candidate(self):
        """壁の長さの項目には厚さの読みも来うるが、厚さに採った読みは長さの候補にしない"""
        wall = beam(type="WAL", name="W1", width=6.0, depth=0.18, height=2.5, pos_z=1.25)
        wall["ai_extracted"].update(derived={"width": 6.0, "depth": 0.18, "height": 2.5, "pos_z": 1.25})
        wall["ai_extracted"]["input_evidence"].update(field_readings=[
            reading("length_m", 6.0, "6000"), reading("width", 0.18, "180"), reading("length_m", 5.9, "5900")])
        saved = import_contract(wall)
        length = stored_contract({VALUE_CONTRACT_KEY: saved}, "width")
        assert [c.value for c in length.candidates] == [5.9]
        assert stored_contract({VALUE_CONTRACT_KEY: saved}, "depth").candidates == []

    def test_odd_shaped_records_are_read_like_the_sql_row(self):
        """配列・文字の ai_extracted は、SQL と同じく中身の無い形。無い（None）は None"""
        assert member_view({"ai_extracted": None})["ai"] is None
        empty = member_view({"ai_extracted": ["x"]})["ai"]
        assert empty == member_view({"ai_extracted": "x"})["ai"] == member_view({"ai_extracted": {}})["ai"]
        assert empty["derived"] is None and empty["input_evidence"] == {
            "field_readings": None, "placement": None, "source_text": None}

    def test_member_without_a_reading_still_gets_a_contract(self):
        member = {"type": "WAL", "name": "W1", "width": 3.0, "depth": 0.2, "height": 2.5, "pos_z": 1.25, "properties": None,
                  "ai_extracted": None}
        saved = with_import_contract(member)
        assert set(saved) == {VALUE_CONTRACT_KEY}
        assert {item["state"] for item in saved[VALUE_CONTRACT_KEY]["fields"].values()} == {"unknown"}

    def test_other_properties_columns_and_evidence_do_not_change(self):
        member = beam()
        before = copy.deepcopy(member)
        saved = with_import_contract(member)
        assert member == before
        assert saved["count"] == 2 and set(saved) == {"count", VALUE_CONTRACT_KEY}

    def test_broken_or_foreign_stored_contracts_are_not_used(self):
        good = import_contract(beam())
        assert stored_contract(None, "height") is None
        assert stored_contract({VALUE_CONTRACT_KEY: {**good, "version": 2}}, "height") is None
        broken = copy.deepcopy(good)
        broken["fields"]["height"]["value"] = "750"
        assert stored_contract({VALUE_CONTRACT_KEY: broken}, "height") is None
        assert stored_contract({VALUE_CONTRACT_KEY: good}, "pos_x") is None


class TestNoForgery:
    def test_ai_answer_cannot_bring_a_contract(self):
        assert ImportPipelineService._normalize_properties(
            {"count": 2, VALUE_CONTRACT_KEY: {"version": 1, "fields": {}}}) == {"count": 2}

    def test_screen_cannot_create_change_or_delete_it(self):
        saved = with_import_contract(beam())
        forged = {"version": 1, "fields": {"height": {"field": "height", "unit": "m", "state": "answer", "value": 9.0}}}
        # 作る（新しい部材・複製）: 契約は付かない
        assert VALUE_CONTRACT_KEY not in human_properties({"count": 1, VALUE_CONTRACT_KEY: forged})
        # 変える・消す: 保存した契約のまま
        assert human_properties({**saved, VALUE_CONTRACT_KEY: forged}, saved)[VALUE_CONTRACT_KEY] == saved[VALUE_CONTRACT_KEY]
        assert human_properties({**saved, VALUE_CONTRACT_KEY: None}, saved)[VALUE_CONTRACT_KEY] == saved[VALUE_CONTRACT_KEY]
        assert human_properties({"count": 3}, saved)[VALUE_CONTRACT_KEY] == saved[VALUE_CONTRACT_KEY]

    def test_sending_it_back_is_not_a_change_or_a_conflict(self):
        """画面が契約を送っても（違う値・null）変更にも競合にも数えない（見張りの印と同じ）"""
        from src.services.member_change_rules import client_property_changes

        assert client_property_changes({"count": 1, VALUE_CONTRACT_KEY: None}) == {"count": 1}

    def test_evidence_records_are_still_refused(self):
        with pytest.raises(HTTPException):
            human_properties({"input_evidence_resolutions": {"x": 1}}, {})


async def test_the_view_is_the_same_as_the_sql_row(async_db_session, test_organization, test_user):
    """取込の時の判定（DB を経ない形）と、画面の値の出どころ（SQL で絞った形）が同じ物を見る"""
    project = Project(id=uuid4(), organization_id=test_organization.id, name=f"契約_{uuid4().hex[:6]}", created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    source = beam(source_drawing_id=None)
    member = Member(id=uuid4(), floor_id=floor.id, pos_x=0, pos_y=0,
                    properties={**source["properties"], "input_review": {"note": "x"}, "watch_fill": {"part": "upstand"}},
                    **{key: source[key] for key in ("type", "name", "width", "depth", "height", "pos_z", "source_page",
                                                    "source_bbox", "ai_extracted")})
    for rows in ([project], [floor], [member]):
        async_db_session.add_all(rows)
        await async_db_session.flush()
    row = _plain((await async_db_session.execute(_MEMBERS_SQL, {"pid": project.id, "ids": None})).mappings().one(),
                 ("source_bbox", "properties", "ai"))
    view = member_view(member)
    for key in ("id", "type", "name", "width", "depth", "height", "pos_z", "source_drawing_id", "source_page",
                "source_bbox", "properties", "ai"):
        assert view[key] == row[key], key
    assert import_contract(member) == import_contract(row | {"ai_extracted": member.ai_extracted})
