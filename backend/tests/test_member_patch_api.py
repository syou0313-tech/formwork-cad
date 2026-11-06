"""部材の部分更新 PATCH /api/members/{id} の契約（2026-11-05 編集の安定化 B-4）

守りたいこと:
- 送った項目だけが変わる。別の項目は他の人の値のまま残る
- 同じ項目を他の人が変えていたら保存せず、現在値つきの 409 で知らせる
- 寸法なしで作った部材へ、幅・奥行・高さを 1 つずつ入れられる
- 輪郭は保存の応答の時点で新しい寸法の矩形になる（続けて編集できる）
- 変えていない出所の検査で別の編集を止めない

期待値はすべて手計算の定数で、製品の計算結果から作らない。
"""
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from shapely import wkt as shapely_wkt
from sqlalchemy import select, text

from src.core.security import create_access_token
from src.db.models import Drawing, Floor, Grid, Member, OperationLog, Project, User
from src.services.calculation_staleness import clear_stale
from src.services.estimation_service import EstimationService
from src.services.member_change_rules import find_conflicts, merge_properties, values_match
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.utils.jis_round import jis_round


L_SHAPE = "POLYGON((0 0,3 0,3 1,1 1,1 3,0 3,0 0))"  # 外寸 3×3、中心 (1.5, 1.5)


async def _project(db, org, user, *, quantity_basis="shop"):
    project = Project(id=uuid4(), name="部分更新", organization_id=org.id, created_by=user.id,
                      quantity_basis=quantity_basis)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add_all([project, floor])
    await db.commit()
    return project.id, floor.id


async def _member(db, floor_id, **overrides):
    values = dict(id=uuid4(), floor_id=floor_id, type="COL", name="C1", width=0.6, depth=0.6, height=3.0,
                  pos_x=0.0, pos_y=0.0, pos_z=1.5)
    values.update(overrides)
    member = Member(**values)
    db.add(member)
    await db.commit()
    return member.id


async def _get(client, cookies, member_id):
    response = await client.get(f"/api/members/{member_id}", cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()


def _body(current, changes):
    """画面と同じく、変更する項目とその項目の元の値だけを送る"""
    expected = {}
    for field, value in changes.items():
        if field == "properties":
            saved = current.get("properties") or {}
            expected["properties"] = {key: saved.get(key) for key in value}
        else:
            expected[field] = current.get(field)
    return {"changes": changes, "expected": expected}


async def _patch(client, cookies, member_id, changes):
    current = await _get(client, cookies, member_id)
    return await client.patch(f"/api/members/{member_id}", cookies=cookies, json=_body(current, changes))


async def _log_count(db, member_id):
    db.expire_all()
    return len((await db.execute(select(OperationLog).where(OperationLog.target_id == member_id))).scalars().all())


async def _stale_at(db, project_id):
    db.expire_all()
    return (await db.execute(select(Project.calculation_stale_at).where(Project.id == project_id))).scalar_one()


def _bounds(member_json):
    return shapely_wkt.loads(member_json["geometry"]).bounds


@pytest.fixture
async def seeded(async_db_session, test_organization, test_user):
    return await _project(async_db_session, test_organization, test_user)


class TestOtherFieldsSurvive:
    async def test_two_people_edit_different_fields_of_the_same_member(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        project_id, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, width=0.6, height=3.0)
        loaded = await _get(client, auth_cookies, member_id)

        first = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                                   json=_body(loaded, {"height": 3.6}))
        assert first.status_code == 200, first.text
        # B は高さの変更を知らないまま幅だけを送る
        second = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                                    json=_body(loaded, {"width": 0.8}))
        assert second.status_code == 200, second.text

        saved = await _get(client, auth_cookies, member_id)
        assert saved["height"] == 3.6
        assert saved["width"] == 0.8

    async def test_a_stale_screen_does_not_undo_other_fields(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, name="元の名前", formwork_type="NORMAL")
        loaded = await _get(client, auth_cookies, member_id)
        assert (await _patch(client, auth_cookies, member_id, {"name": "他の人の名前"})).status_code == 200
        assert (await client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                                   json=_body(loaded, {"formwork_type": "EXPOSED"}))).status_code == 200
        saved = await _get(client, auth_cookies, member_id)
        assert saved["name"] == "他の人の名前"
        assert saved["formwork_type"] == "EXPOSED"


class TestConflict:
    async def test_same_field_changed_by_someone_else_is_refused_with_current_values(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        project_id, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, name="C7", width=0.6)
        loaded = await _get(client, auth_cookies, member_id)
        assert (await _patch(client, auth_cookies, member_id, {"width": 0.7})).status_code == 200
        logs_before = await _log_count(async_db_session, member_id)
        stale_before = await _stale_at(async_db_session, project_id)

        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                                      json={"changes": {"width": 0.8}, "expected": {"width": loaded["width"]}})

        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "MEMBER_CHANGE_CONFLICT"
        assert "保存していません" in error["message"]
        assert error["details"]["conflicts"] == [{
            "member_id": str(member_id), "member_name": "C7", "field": "width", "property_key": None,
            "expected": 0.6, "current": 0.7, "requested": 0.8,
        }]
        assert error["details"]["members"][0]["id"] == str(member_id)
        assert error["details"]["members"][0]["width"] == 0.7
        assert (await _get(client, auth_cookies, member_id))["width"] == 0.7
        assert await _log_count(async_db_session, member_id) == logs_before
        assert await _stale_at(async_db_session, project_id) == stale_before

    async def test_already_the_requested_value_is_not_a_conflict(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        project_id, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, width=0.7)
        logs_before = await _log_count(async_db_session, member_id)
        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                                      json={"changes": {"width": 0.7}, "expected": {"width": 0.6}})
        assert response.status_code == 200, response.text
        assert await _log_count(async_db_session, member_id) == logs_before
        assert await _stale_at(async_db_session, project_id) is None

    async def test_property_keys_conflict_one_by_one(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, type="STR", name="S1", width=1.2, depth=3.0, height=2.0,
                                  properties={"riser": 200, "tread": 300})
        ok = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies, json={
            "changes": {"properties": {"tread": 280}}, "expected": {"properties": {"tread": 300}},
        })
        assert ok.status_code == 200, ok.text
        # 他の人が踏面を変えた後でも、蹴上の編集は通る
        other_key = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies, json={
            "changes": {"properties": {"riser": 180}}, "expected": {"properties": {"riser": 200}},
        })
        assert other_key.status_code == 200, other_key.text
        saved = (await _get(client, auth_cookies, member_id))["properties"]
        assert saved["riser"] == 180
        assert saved["tread"] == 280
        same_key = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies, json={
            "changes": {"properties": {"tread": 260}}, "expected": {"properties": {"tread": 300}},
        })
        assert same_key.status_code == 409
        conflict = same_key.json()["error"]["details"]["conflicts"][0]
        assert conflict["field"] == "properties"
        assert conflict["property_key"] == "tread"
        assert conflict["current"] == 280

    def test_error_body_can_be_read_by_the_screen(self):
        """画面の messageFromErrorBody は error.message を読む（統一形式のまま返す）"""
        from src.api.members import MemberChangeConflict, _member_conflict_response
        import json
        response = _member_conflict_response(MemberChangeConflict([{"field": "width"}], []))
        body = json.loads(response.body)
        assert response.status_code == 409
        assert set(body["error"]) == {"code", "message", "details"}
        assert isinstance(body["error"]["message"], str)
        assert set(body["error"]["details"]) == {"conflicts", "members"}


class TestDimensionsAddedOneByOne:
    @pytest.mark.parametrize("member_type,width,depth,height,x,y", [
        ("COL", 0.6, 0.8, 3.0, 10.0, 5.0),
        ("GIR", 5.4, 0.3, 0.7, 10.0, 5.0),
        ("WAL", 5.0, 0.2, 3.0, 10.0, 5.0),
        ("SLB", 5.0, 4.0, 0.15, 10.0, 5.0),
    ])
    @pytest.mark.parametrize("with_grid", [False, True])
    async def test_added_member_accepts_width_depth_height_in_turn(
        self, client, auth_cookies, async_db_session, seeded, member_type, width, depth, height, x, y, with_grid,
    ):
        _, floor_id = seeded
        payload = {"type": member_type, "name": "追加", "pos_x": x, "pos_y": y, "pos_z": 1.0}
        if with_grid:
            grid = Grid(id=uuid4(), floor_id=floor_id, axis_type="X", label="X1", coordinate=x)
            async_db_session.add(grid)
            await async_db_session.commit()
            payload["grid_id_x"] = str(grid.id)
        created = await client.post(f"/api/floors/{floor_id}/members", cookies=auth_cookies, json=payload)
        assert created.status_code == 200, created.text
        member_id = created.json()["id"]

        for field, value in (("width", width), ("depth", depth), ("height", height)):
            response = await _patch(client, auth_cookies, member_id, {field: value})
            assert response.status_code == 200, f"{field}: {response.text}"

        final = response.json()
        assert (final["width"], final["depth"], final["height"]) == (width, depth, height)
        assert _bounds(final) == pytest.approx((x - width / 2, y - depth / 2, x + width / 2, y + depth / 2))
        assert final["input_status"]["missing_fields"] == []

    @pytest.mark.parametrize("order", [
        ("height", "width", "depth"),
        ("depth", "height", "width"),
        (("width", "depth", "height"),),
    ])
    async def test_zero_area_outline_is_rebuilt_whichever_dimension_comes_last(
        self, client, auth_cookies, async_db_session, seeded, order,
    ):
        """最後の寸法が高さ以外でも、3 つを 1 回で送っても、面積 0 の輪郭を矩形へ作り直す"""
        _, floor_id = seeded
        created = await client.post(f"/api/floors/{floor_id}/members", cookies=auth_cookies, json={
            "type": "COL", "name": "追加", "pos_x": 10.0, "pos_y": 5.0, "pos_z": 1.5,
        })
        assert created.status_code == 200, created.text
        assert shapely_wkt.loads(created.json()["geometry"]).area == 0
        member_id = created.json()["id"]
        values = {"width": 0.6, "depth": 0.8, "height": 3.0}
        for step in order:
            fields = step if isinstance(step, tuple) else (step,)
            response = await _patch(client, auth_cookies, member_id, {f: values[f] for f in fields})
            assert response.status_code == 200, response.text
        # 10 ± 0.3、5 ± 0.4（手計算）
        assert _bounds(response.json()) == pytest.approx((9.7, 4.6, 10.3, 5.4))
        area = shapely_wkt.loads(response.json()["geometry"]).area
        assert area == pytest.approx(0.48)

    async def test_outline_of_one_zero_dimension_special_member_is_not_rebuilt(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        """YDS は幅 0 が正当。3 寸法が揃わない部材を矩形へ作り直さない。"""
        _, floor_id = seeded
        created = await client.post(f"/api/floors/{floor_id}/members", cookies=auth_cookies, json={
            "type": "YDS", "name": "特殊", "pos_x": 2.0, "pos_y": 1.0, "pos_z": 0.5, "depth": 1.5,
        })
        assert created.status_code == 200, created.text
        member_id = created.json()["id"]
        response = await _patch(client, auth_cookies, member_id, {"height": 0.4})
        assert response.status_code == 200, response.text
        final = response.json()
        assert final["width"] == 0.0
        area = (await async_db_session.execute(
            text("SELECT ST_Area(geometry) FROM members WHERE id = :id"), {"id": member_id})).scalar_one()
        assert area == 0.0


class TestOutlineFollowsInTheSameResponse:
    async def test_width_then_depth_without_waiting(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, type="SLB", width=6.0, depth=0.3, height=0.2,
                                  pos_x=10.0, pos_y=5.0, pos_z=2.9)
        created = await _patch(client, auth_cookies, member_id, {"width": 5.9})
        assert created.status_code == 200, created.text
        # 10 ± 5.9/2 = 7.05〜12.95
        minx, _, maxx, _ = _bounds(created.json())
        assert (minx, maxx) == pytest.approx((7.05, 12.95))
        again = await _patch(client, auth_cookies, member_id, {"depth": 0.35})
        assert again.status_code == 200, again.text
        # 5 ± 0.35/2 = 4.825〜5.175
        _, miny, _, maxy = _bounds(again.json())
        assert (miny, maxy) == pytest.approx((4.825, 5.175))

    async def test_l_shape_keeps_its_outline(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        created = await client.post(f"/api/floors/{floor_id}/members", cookies=auth_cookies, json={
            "type": "SLB", "name": "L", "width": 3, "depth": 3, "height": 0.2,
            "pos_x": 1.5, "pos_y": 1.5, "pos_z": 0.1, "geometry": L_SHAPE,
        })
        assert created.status_code == 200, created.text
        member_id = created.json()["id"]

        refused = await _patch(client, auth_cookies, member_id, {"width": 2.5})
        assert refused.status_code == 422
        assert "L字" in refused.json()["error"]["message"]

        moved = await _patch(client, auth_cookies, member_id, {"pos_x": 11.5})
        assert moved.status_code == 200, moved.text
        assert _bounds(moved.json()) == pytest.approx((10.0, 0.0, 13.0, 3.0))
        # 平行移動だけで形（穴・切り欠きの面積 5㎡）は変わらない
        assert shapely_wkt.loads(moved.json()["geometry"]).area == pytest.approx(5.0)

        renamed = await _patch(client, auth_cookies, member_id, {"name": "L2"})
        assert renamed.status_code == 200, renamed.text
        assert _bounds(renamed.json()) == pytest.approx((10.0, 0.0, 13.0, 3.0))

    async def test_new_outline_with_matching_dimensions_is_saved(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, type="SLB", width=3.0, depth=3.0, height=0.2,
                                  pos_x=1.5, pos_y=1.5, pos_z=0.1)
        response = await _patch(client, auth_cookies, member_id, {"geometry": L_SHAPE})
        assert response.status_code == 200, response.text
        assert shapely_wkt.loads(response.json()["geometry"]).area == pytest.approx(5.0)

    async def test_null_outline_is_rebuilt_from_dimensions(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        created = await client.post(f"/api/floors/{floor_id}/members", cookies=auth_cookies, json={
            "type": "SLB", "name": "L", "width": 3, "depth": 3, "height": 0.2,
            "pos_x": 1.5, "pos_y": 1.5, "pos_z": 0.1, "geometry": L_SHAPE,
        })
        assert created.status_code == 200, created.text
        response = await _patch(client, auth_cookies, created.json()["id"], {"geometry": None})
        assert response.status_code == 200, response.text
        # 外寸 3×3 の矩形（面積 9㎡）へ戻る
        assert shapely_wkt.loads(response.json()["geometry"]).area == pytest.approx(9.0)

    async def test_outline_outside_the_dimensions_is_refused(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, type="SLB", width=2.0, depth=3.0, height=0.2,
                                  pos_x=1.5, pos_y=1.5, pos_z=0.1)
        response = await _patch(client, auth_cookies, member_id, {"geometry": L_SHAPE})
        assert response.status_code == 422
        assert "輪郭" in response.json()["error"]["message"]

    async def test_zero_area_outline_cannot_be_submitted(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        response = await _patch(client, auth_cookies, member_id, {"geometry": "POLYGON((0 0,0 0,0 0,0 0))"})
        assert response.status_code == 422


class TestSourceIsCheckedOnlyWhenChanged:
    async def test_width_edit_on_member_with_page_but_no_drawing(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, source_drawing_id=None, source_page=3,
                                  source_bbox=[0.1, 0.1, 0.2, 0.2])
        response = await _patch(client, auth_cookies, member_id, {"width": 0.7})
        assert response.status_code == 200, response.text
        saved = response.json()
        assert saved["width"] == 0.7
        assert saved["source_drawing_id"] is None
        assert saved["source_page"] == 3
        assert saved["source_bbox"] == [0.1, 0.1, 0.2, 0.2]

    async def test_page_without_drawing_is_refused_when_changed(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, source_page=3)
        response = await _patch(client, auth_cookies, member_id, {"source_page": 4})
        assert response.status_code == 422

    async def test_drawing_of_another_project_is_not_found(
        self, client, auth_cookies, async_db_session, test_organization, test_user, seeded,
    ):
        _, floor_id = seeded
        other_project_id, _ = await _project(async_db_session, test_organization, test_user)
        drawing = Drawing(id=uuid4(), project_id=other_project_id, filename="他.pdf", mime="application/pdf",
                          size_bytes=1, page_count=2, path="/unused/test.pdf")
        async_db_session.add(drawing)
        await async_db_session.commit()
        member_id = await _member(async_db_session, floor_id)
        response = await _patch(client, auth_cookies, member_id, {"source_drawing_id": str(drawing.id), "source_page": 1})
        assert response.status_code == 404


class TestSideEffects:
    async def test_log_stale_mark_and_human_modified(self, client, auth_cookies, async_db_session, seeded):
        project_id, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, width=0.6)
        response = await _patch(client, auth_cookies, member_id, {"width": 0.7})
        assert response.status_code == 200, response.text
        logs = (await async_db_session.execute(
            select(OperationLog).where(OperationLog.target_id == member_id))).scalars().all()
        assert len(logs) == 1
        assert logs[0].action_type == "UPDATE"
        assert logs[0].old_value["width"] == 0.6
        assert logs[0].new_value["width"] == 0.7
        assert await _stale_at(async_db_session, project_id) is not None
        assert response.json()["properties"]["human_modified"] is True

    async def test_same_value_writes_nothing(self, client, auth_cookies, async_db_session, seeded):
        project_id, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, width=0.6, properties={"note": "x"})
        response = await _patch(client, auth_cookies, member_id, {"width": 0.6, "properties": {"note": "x"}})
        assert response.status_code == 200, response.text
        assert await _log_count(async_db_session, member_id) == 0
        assert await _stale_at(async_db_session, project_id) is None
        assert "human_modified" not in response.json()["properties"]

    async def test_change_of_input_invalidates_confirmation_and_review_is_raised(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        _, floor_id = seeded
        fingerprint_holder = await _member(
            async_db_session, floor_id, type="FND", name="F1", width=2.3, depth=2.7, height=2.4, pos_z=-1.55,
            ai_extracted={"height_source": "declared"}, properties={"input_review": _review()},
        )
        first = await _get(client, auth_cookies, fingerprint_holder)
        confirmed = await client.patch(f"/api/members/{fingerprint_holder}", cookies=auth_cookies, json={
            "changes": {}, "expected": {}, "confirm_input": True,
            "expected_input_fingerprint": first["input_status"]["input_fingerprint"],
        })
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["input_status"]["is_confirmed"] is True

        edited = await _patch(client, auth_cookies, fingerprint_holder, {"width": 2.4})
        assert edited.status_code == 200, edited.text
        assert edited.json()["input_status"]["is_confirmed"] is False
        assert edited.json()["is_confirmed"] is False
        assert edited.json()["needs_review"] is True

    async def test_confirmation_stamp_cannot_be_forged(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, properties={"note": "x"})
        response = await _patch(client, auth_cookies, member_id, {
            "properties": {"input_confirmation": {"fingerprint": "にせ"}, "human_modified": False, "note": "y"},
        })
        assert response.status_code == 200, response.text
        saved = response.json()["properties"]
        assert "input_confirmation" not in saved
        assert saved["human_modified"] is True
        assert saved["note"] == "y"

    async def test_null_removes_a_property_key(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, type="STR", width=1.2, depth=3.0, height=2.0,
                                  properties={"riser": 200, "tread": 300})
        response = await _patch(client, auth_cookies, member_id, {"properties": {"riser": None}})
        assert response.status_code == 200, response.text
        saved = response.json()["properties"]
        assert "riser" not in saved
        assert saved["tread"] == 300

    async def test_null_dimension_is_stored_as_not_entered(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, width=0.6)
        response = await _patch(client, auth_cookies, member_id, {"width": None})
        assert response.status_code == 200, response.text
        assert response.json()["width"] == 0.0
        assert response.json()["input_status"]["missing_fields"] == ["width"]

    async def test_system_review_mark_is_not_turned_into_human(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, needs_review=True, review_reason="システムの注意")
        response = await _patch(client, auth_cookies, member_id, {"width": 0.7})
        assert response.status_code == 200, response.text
        source = (await async_db_session.execute(
            text("SELECT review_source FROM members WHERE id = :id"), {"id": member_id})).scalar_one()
        assert source is None

    async def test_human_review_rules(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        raised = await _patch(client, auth_cookies, member_id, {"needs_review": True, "review_reason": "原図と違う"})
        assert raised.status_code == 200, raised.text
        row = (await async_db_session.execute(text(
            "SELECT needs_review, review_reason, review_source FROM members WHERE id = :id"), {"id": member_id})).one()
        assert tuple(row) == (True, "原図と違う", "human")
        closed = await _patch(client, auth_cookies, member_id, {"needs_review": False})
        assert closed.status_code == 200, closed.text
        row = (await async_db_session.execute(text(
            "SELECT needs_review, review_reason, review_source FROM members WHERE id = :id"), {"id": member_id})).one()
        assert tuple(row) == (False, None, None)

    async def test_soft_delete_and_restore(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        assert (await _patch(client, auth_cookies, member_id, {"is_deleted": True})).json()["is_deleted"] is True
        restored = await _patch(client, auth_cookies, member_id, {"is_deleted": False})
        assert restored.status_code == 200, restored.text
        assert restored.json()["is_deleted"] is False

    async def test_stale_mark_survives_clear_stale_of_a_calculation_started_before_the_edit(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        project_id, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        started = datetime.utcnow() - timedelta(seconds=1)
        assert (await _patch(client, auth_cookies, member_id, {"width": 0.7})).status_code == 200
        assert await clear_stale(async_db_session, project_id, started) is False
        await async_db_session.commit()
        assert await _stale_at(async_db_session, project_id) is not None
        assert await clear_stale(async_db_session, project_id, datetime.utcnow() + timedelta(seconds=1)) is True
        await async_db_session.commit()


def _review(**overrides):
    return {"basis": "shop", "note": "原図で照合", "level_reference": "top", "level_value_m": -0.35,
            "level_datum": "floor", "dimensions_checked": True, "position_checked": True, **overrides}


class TestLevelIsConvertedToCenter:
    async def test_height_edit_moves_the_center(self, client, auth_cookies, async_db_session, seeded):
        """天端 0m・高さ 3.6 → 中心 = 0 − 3.6/2 = −1.8（手計算）"""
        _, floor_id = seeded
        member_id = await _member(
            async_db_session, floor_id, width=0.6, depth=0.6, height=3.0, pos_z=-1.5, offset_z=-1.5,
            properties={"input_review": _review(level_value_m=0.0)},
        )
        response = await _patch(client, auth_cookies, member_id, {"height": 3.6})
        assert response.status_code == 200, response.text
        assert response.json()["pos_z"] == pytest.approx(-1.8)
        assert response.json()["offset_z"] == pytest.approx(-1.8)

    async def test_center_is_kept_when_pos_z_alone_is_changed(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(
            async_db_session, floor_id, height=3.0, pos_z=-1.5, offset_z=-1.5,
            properties={"input_review": _review(level_value_m=0.0)},
        )
        response = await _patch(client, auth_cookies, member_id, {"pos_z": 5.0})
        assert response.status_code == 200, response.text
        assert response.json()["pos_z"] == pytest.approx(-1.5)

    async def test_name_edit_also_runs_the_conversion(self, client, auth_cookies, async_db_session, seeded):
        """今の画面の実効動作（properties が常に送られ換算が毎回走る）を保つ"""
        _, floor_id = seeded
        member_id = await _member(
            async_db_session, floor_id, height=3.0, pos_z=9.0, offset_z=9.0,
            properties={"input_review": _review(level_value_m=0.0)},
        )
        response = await _patch(client, auth_cookies, member_id, {"name": "改名"})
        assert response.status_code == 200, response.text
        assert response.json()["pos_z"] == pytest.approx(-1.5)


class TestLocksAndPermissions:
    async def test_manual_lock_refuses_edit_and_allows_only_unlock(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, is_locked=True)
        refused = await _patch(client, auth_cookies, member_id, {"width": 0.7})
        assert refused.status_code == 403
        also_refused = await _patch(client, auth_cookies, member_id, {"is_locked": False, "width": 0.7})
        assert also_refused.status_code == 403
        assert await _log_count(async_db_session, member_id) == 0

        unlocked = await _patch(client, auth_cookies, member_id, {"is_locked": False})
        assert unlocked.status_code == 200, unlocked.text
        assert unlocked.json()["is_locked"] is False
        assert await _log_count(async_db_session, member_id) == 1

    async def test_locking_an_already_locked_member_is_a_no_op(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, is_locked=True)
        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                                      json={"changes": {"is_locked": True}, "expected": {"is_locked": False}})
        assert response.status_code == 200, response.text
        assert response.json()["is_locked"] is True
        assert await _log_count(async_db_session, member_id) == 0

    async def test_lock_someone_else_set_is_not_released_by_a_stale_screen(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, is_locked=True)
        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                                      json={"changes": {"is_locked": False}, "expected": {"is_locked": False}})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "MEMBER_CHANGE_CONFLICT"
        assert (await _get(client, auth_cookies, member_id))["is_locked"] is True

    async def test_locking_writes_a_log_and_no_geometry_refresh(
        self, client, auth_cookies, async_db_session, seeded, monkeypatch,
    ):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, formwork_area=7.2, concrete_volume=1.08)
        calls = []
        monkeypatch.setattr("src.api.members.schedule_geometry_refresh",
                            lambda tasks, project_id, ids: calls.append(set(ids)))
        response = await _patch(client, auth_cookies, member_id, {"is_locked": True})
        assert response.status_code == 200, response.text
        assert response.json()["is_locked"] is True
        assert calls == []

    async def test_approval_lock_is_conflict(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, is_locked_by_approval=True)
        response = await _patch(client, auth_cookies, member_id, {"width": 0.7})
        assert response.status_code == 409
        assert "承認" in response.json()["error"]["message"]

    async def test_approved_project_is_conflict(self, client, auth_cookies, async_db_session, seeded):
        project_id, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        await async_db_session.execute(
            text("UPDATE projects SET settings = '{\"status\": \"approved\"}' WHERE id = :id"), {"id": project_id})
        await async_db_session.commit()
        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                                      json={"changes": {"width": 0.7}, "expected": {"width": 0.6}})
        assert response.status_code == 409

    async def test_other_organization_is_not_found(self, client, auth_cookies, other_auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        response = await client.patch(f"/api/members/{member_id}", cookies=other_auth_cookies,
                                      json={"changes": {"width": 0.7}, "expected": {"width": 0.6}})
        assert response.status_code == 404

    async def test_viewer_is_forbidden(self, client, async_db_session, test_organization, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        viewer = User(id=uuid4(), organization_id=test_organization.id, email=f"v-{uuid4()}@test.com",
                      hashed_password="x", full_name="閲覧", role="viewer")
        async_db_session.add(viewer)
        await async_db_session.commit()
        token = create_access_token(user_id=viewer.id, organization_id=viewer.organization_id, role=viewer.role)
        response = await client.patch(f"/api/members/{member_id}", cookies={"access_token": token},
                                      json={"changes": {"width": 0.7}, "expected": {"width": 0.6}})
        assert response.status_code == 403
        assert await _log_count(async_db_session, member_id) == 0

    async def test_dimension_above_the_limit_is_refused_before_writing(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, name="C1")
        response = await _patch(client, auth_cookies, member_id, {"name": "途中", "width": 900})
        assert response.status_code == 400
        assert "mm で入力していませんか" in response.json()["error"]["message"]
        saved = await _get(client, auth_cookies, member_id)
        assert (saved["name"], saved["width"]) == ("C1", 0.6)

    async def test_saved_dimensions_do_not_block_other_edits(self, client, auth_cookies, async_db_session, seeded):
        """保存済みの古い値が上限を超えていても、別の項目の編集は止めない"""
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, width=900.0)
        response = await _patch(client, auth_cookies, member_id, {"name": "改名"})
        assert response.status_code == 200, response.text
        assert response.json()["width"] == 900.0
        # 別の寸法の編集でも、変えていない幅の上限超えでは止めない
        other_dimension = await _patch(client, auth_cookies, member_id, {"height": 3.1})
        assert other_dimension.status_code == 200, other_dimension.text
        assert other_dimension.json()["height"] == 3.1
        # 種別を変える時は新しい種別の上限で 3 寸法とも確かめる（幅 900 は梁の上限 200 を超える）
        changed_kind = await _patch(client, auth_cookies, member_id, {"type": "GIR"})
        assert changed_kind.status_code == 400
        assert (await _get(client, auth_cookies, member_id))["type"] == "COL"


class TestRequestValidation:
    @pytest.mark.parametrize("body", [
        {"changes": {"width": 0.7}},
        {"changes": {"width": 0.7}, "expected": {}},
        {"changes": {"properties": {"riser": 150}}, "expected": {"properties": {}}},
        {"changes": {"properties": {"riser": 150}}, "expected": {}},
        {"changes": {"bogus": 1}, "expected": {"bogus": 0}},
        {"changes": {"confirm_input": True}, "expected": {"confirm_input": False}},
        {"changes": {"is_confirmed": True}, "expected": {"is_confirmed": False}},
        {"changes": {"type": None}, "expected": {"type": "COL"}},
        {"changes": {"name": None}, "expected": {"name": "C1"}},
        {"changes": {"name": "  "}, "expected": {"name": "C1"}},
        {"changes": {"formwork_type": None}, "expected": {"formwork_type": "NORMAL"}},
        {"changes": {"location_type": None}, "expected": {"location_type": "ABOVE_GROUND"}},
        {"changes": {"needs_review": None}, "expected": {"needs_review": False}},
        {"changes": {"properties": {"step_count": 0}}, "expected": {"properties": {"step_count": None}}},
        {"changes": {"width": True}, "expected": {"width": 0.6}},
        {"changes": {}, "expected": {}, "confirm_input": True},
        {"changes": {}, "expected": {}, "unknown": 1},
    ])
    async def test_malformed_requests_are_422_in_the_common_format(
        self, client, auth_cookies, async_db_session, seeded, body,
    ):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies, json=body)
        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "VALIDATION_ERROR"
        assert error["message"].startswith("入力内容を確認してください")
        assert "errors" in error["details"]

    async def test_validation_error_does_not_echo_the_submitted_value(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        secret = "送信した値を返さないこと-9f3a"
        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies, json={
            "changes": {"geometry": secret, "bogus": secret}, "expected": {"geometry": secret},
        })
        assert response.status_code == 422
        assert secret not in response.text

    async def test_empty_changes_is_a_no_op(self, client, auth_cookies, async_db_session, seeded):
        project_id, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                                      json={"changes": {}, "expected": {}})
        assert response.status_code == 200, response.text
        assert await _log_count(async_db_session, member_id) == 0
        assert await _stale_at(async_db_session, project_id) is None


class TestInputConfirmation:
    async def _candidate(self, db, floor_id):
        return await _member(db, floor_id, type="FND", name="F1", width=2.3, depth=2.7, height=2.4, pos_z=-1.55,
                             ai_extracted={"height_source": "declared"}, properties={"input_review": _review()})

    async def test_fingerprint_mismatch_is_conflict_and_stays_unconfirmed(
        self, client, auth_cookies, async_db_session, seeded,
    ):
        _, floor_id = seeded
        member_id = await self._candidate(async_db_session, floor_id)
        loaded = await _get(client, auth_cookies, member_id)
        assert (await _patch(client, auth_cookies, member_id, {"depth": 2.8})).status_code == 200

        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies, json={
            "changes": {}, "expected": {}, "confirm_input": True,
            "expected_input_fingerprint": loaded["input_status"]["input_fingerprint"],
        })
        assert response.status_code == 409
        conflict = response.json()["error"]["details"]["conflicts"][0]
        assert conflict["field"] == "input_fingerprint"
        assert conflict["expected"] == loaded["input_status"]["input_fingerprint"]
        assert (await _get(client, auth_cookies, member_id))["input_status"]["is_confirmed"] is False

    async def test_confirm_with_matching_fingerprint(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await self._candidate(async_db_session, floor_id)
        loaded = await _get(client, auth_cookies, member_id)
        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies, json={
            "changes": {"width": 2.4}, "expected": {"width": 2.3}, "confirm_input": True,
            "expected_input_fingerprint": loaded["input_status"]["input_fingerprint"],
        })
        assert response.status_code == 200, response.text
        saved = response.json()
        assert saved["width"] == 2.4
        assert saved["input_status"]["is_confirmed"] is True
        assert saved["properties"]["input_confirmation"]["fingerprint"] == saved["input_status"]["input_fingerprint"]

    async def test_confirm_with_issues_is_422_and_writes_nothing(self, client, auth_cookies, async_db_session, seeded):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, type="FND", width=0.0, depth=2.7, height=2.4,
                                  ai_extracted={"height_source": "declared"}, properties={"input_review": _review()})
        loaded = await _get(client, auth_cookies, member_id)
        response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies, json={
            "changes": {}, "expected": {}, "confirm_input": True,
            "expected_input_fingerprint": loaded["input_status"]["input_fingerprint"],
        })
        assert response.status_code == 422
        assert "入力を確認できません" in response.json()["error"]["message"]
        assert await _log_count(async_db_session, member_id) == 0

    async def test_fingerprint_does_not_change_when_background_refresh_writes_derived_columns(
        self, client, auth_cookies, async_db_session, async_session_factory, seeded,
    ):
        project_id, floor_id = seeded
        member_id = await self._candidate(async_db_session, floor_id)
        edited = await _patch(client, auth_cookies, member_id, {"width": 2.4})
        assert edited.status_code == 200, edited.text
        before = edited.json()["input_status"]["input_fingerprint"]
        async with async_session_factory() as session:
            await SpatialCalculationServiceV2.refresh_cluster_geometry(session, project_id, {member_id})
        solid_exists = (await async_db_session.execute(text(
            "SELECT solid_geometry IS NOT NULL FROM members WHERE id = :id"), {"id": member_id})).scalar_one()
        await async_db_session.commit()
        assert solid_exists is True
        assert (await _get(client, auth_cookies, member_id))["input_status"]["input_fingerprint"] == before

    @pytest.mark.parametrize("route", ["member", "floor", "project"])
    async def test_get_carries_the_fingerprint_and_keeps_other_status_fields(
        self, client, auth_cookies, async_db_session, seeded, route,
    ):
        project_id, floor_id = seeded
        member_id = await self._candidate(async_db_session, floor_id)
        if route == "member":
            status = (await _get(client, auth_cookies, member_id))["input_status"]
        elif route == "floor":
            listed = await client.get(f"/api/floors/{floor_id}/members", cookies=auth_cookies)
            status = listed.json()["members"][0]["input_status"]
        else:
            detail = await client.get(f"/api/projects/{project_id}", cookies=auth_cookies)
            status = detail.json()["floors"][0]["members"][0]["input_status"]
        assert len(status["input_fingerprint"]) == 64
        assert status["required_fields"] == ["width", "depth", "height"]
        assert status["missing_fields"] == []


class TestGeometryRefreshIsScheduledOnlyForShapeChanges:
    @pytest.mark.parametrize("changes,scheduled", [
        ({"name": "改名"}, False),
        ({"needs_review": True}, False),
        ({"formwork_type": "EXPOSED"}, False),
        ({"properties": {"note": "x"}}, False),
        ({"width": 0.7}, True),
        ({"pos_z": 2.0}, True),
        ({"is_deleted": True}, True),
    ])
    async def test_schedule(self, client, auth_cookies, async_db_session, seeded, monkeypatch, changes, scheduled):
        project_id, floor_id = seeded
        member_id = await _member(async_db_session, floor_id)
        calls = []
        monkeypatch.setattr("src.api.members.schedule_geometry_refresh",
                            lambda tasks, pid, ids: calls.append((pid, set(ids))))
        response = await _patch(client, auth_cookies, member_id, changes)
        assert response.status_code == 200, response.text
        assert calls == ([(project_id, {member_id})] if scheduled else [])

    async def test_conversion_of_level_counts_as_a_shape_change(
        self, client, auth_cookies, async_db_session, seeded, monkeypatch,
    ):
        _, floor_id = seeded
        member_id = await _member(async_db_session, floor_id, height=3.0, pos_z=0.0,
                                  properties={"input_review": _review(level_value_m=0.0)})
        calls = []
        monkeypatch.setattr("src.api.members.schedule_geometry_refresh",
                            lambda tasks, pid, ids: calls.append(set(ids)))
        assert (await _patch(client, auth_cookies, member_id, {"name": "改名"})).status_code == 200
        assert calls == [{member_id}]


class TestStairBlankField:
    """階段の空欄: キーなしと 0 はどちらも未入力として同じ数量になる（_positive が同じ扱い）

    手計算: 幅 1.2、水平 3.0、高さ 2.0、斜長 √13。
      底板 1.2×3.60555=4.32666、ささら 3.60555×0.3×2=2.16333、踊り場 1.2×1.5=1.80 → 8.29㎡
      蹴上まで入れば 0.2×1.2×10=2.40 が足されて 10.69㎡
      体積 1.2×3.0×2.0/2=3.600m³
    """
    BASE = {"step_count": 10, "tread": 300, "side_depth": 300, "landing_width": 1.2, "landing_depth": 1.5}

    def _result(self, properties):
        member = SimpleNamespace(id="m", name="S", properties=properties)
        return EstimationService._calc_stairs(member, 1.2, 2.0, 3.0)

    @pytest.mark.parametrize("riser", ["missing", 0, None])
    def test_blank_riser_gives_the_same_quantity_as_a_missing_key(self, riser):
        properties = dict(self.BASE)
        if riser != "missing":
            properties["riser"] = riser
        result = self._result(properties)
        assert jis_round(result.net_area, 2) == 8.29
        assert jis_round(result.concrete_volume, 3) == 3.6
        assert any("段数未入力" in reason for reason in result.reasons)

    def test_entered_riser_adds_the_risers(self):
        result = self._result({**self.BASE, "riser": 200})
        # 底面 8.29 に 蹴上 0.2×1.2×10＝2.4 と 踏面 0.3×1.2×10＝3.6 を足す
        assert jis_round(result.net_area, 2) == 14.29


class TestChangeRules:
    @pytest.mark.parametrize("field,a,b,same", [
        ("width", 0.6, 0.6 + 5e-10, True),
        ("width", 0.6, 0.6 + 2e-9, False),
        ("width", 0, None, False),
        ("width", None, None, True),
        ("is_locked", True, 1, False),
        ("grid_id_x", "00000000-0000-0000-0000-000000000001", uuid4(), False),
        ("geometry", "POLYGON((0 0,1 0,1 1,0 1,0 0))", "POLYGON((0.0005 0,1 0,1 1,0 1,0.0005 0))", True),
        ("geometry", "POLYGON((0 0,1 0,1 1,0 1,0 0))", "POLYGON((0.01 0,1 0,1 1,0 1,0.01 0))", False),
        ("geometry", "POLYGON((0 0,1 0,1 1,0 1,0 0))", "POLYGON((1 0,1 1,0 1,0 0,1 0))", True),
        ("source_bbox", [0.1, 0.1, 0.2, 0.2], [0.1, 0.1, 0.2, 0.2], True),
    ])
    def test_values_match(self, field, a, b, same):
        assert values_match(field, a, b) is same

    def test_merge_properties_removes_null_and_overwrites(self):
        assert merge_properties({"a": 1, "b": 2}, {"a": None, "b": 3, "c": 4}) == {"b": 3, "c": 4}

    def test_find_conflicts_ignores_stamps_and_requested_equal_current(self):
        member = SimpleNamespace(width=0.7, height=3.0, properties={"human_modified": True, "riser": 200})
        conflicts = find_conflicts(
            member,
            {"width": 0.7, "height": 3.6, "properties": {"human_modified": False, "riser": 180}},
            {"width": 0.6, "height": 3.0, "properties": {"human_modified": True, "riser": 150}},
        )
        assert conflicts == [{"field": "properties", "property_key": "riser",
                              "expected": 150, "current": 200, "requested": 180}]


class TestPutStaysAsItWas:
    def test_put_is_marked_deprecated(self):
        from src.api.members import router
        put = [r for r in router.routes if getattr(r, "path", "") == "/members/{member_id}" and "PUT" in r.methods]
        assert len(put) == 1
        assert put[0].deprecated is True
