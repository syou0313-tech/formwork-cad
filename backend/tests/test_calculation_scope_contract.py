"""基準外の明示採用と計算失敗の確定禁止を、合成案件の実APIで確認する。"""
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import CalculationReason, Floor, Member, Opening, Project


async def seed(db, org, user, member_type="OTH", **overrides):
    project = Project(id=uuid4(), name="合成 対応範囲", organization_id=org.id,
                      created_by=user.id, settings={"edge_face_policy": "include"})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    values = dict(id=uuid4(), floor_id=floor.id, name="対象1", type=member_type,
                  width=1, depth=1, height=2, pos_x=0, pos_y=0, pos_z=1,
                  formwork_area=8, concrete_volume=2, confidence_score=1)
    values.update(overrides)
    member = Member(**values)
    db.add_all([project, floor, member])
    await db.commit()
    return project, member


async def floor_columns(db, project):
    """柱 1 本だけの合成の案件で、最下階の柱の見張り（下に基礎梁・基礎が接していない柱を聞く・2026-11-14）の問いを
    出さない（柱は階の床から数える設定）。承認の確かめの項目を、この試験の主題だけにする"""
    project.settings = {**(project.settings or {}), "lowest_column_bottom": "floor"}
    await db.commit()


async def scope(client, pid, cookies):
    response = await client.get(f"/api/projects/{pid}/calculation-scope", cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()


async def test_outside_scope_requires_current_reason_and_preserves_evidence(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project, member = await seed(db, test_organization, test_user)
    report = await scope(client, project.id, auth_cookies)
    assert {i["code"] for i in report["issues"]} == {"GENERIC_FORMULA"}
    assert report["summary"] == dict(blockers=0, reviews=1, can_approve=True, requires_scope_review=True)
    url = f"/api/projects/{project.id}/approve"
    missing = await client.post(url, cookies=auth_cookies, json={"safety_factor": 1.1})
    assert missing.status_code == 422
    for reason in ("", "   "):
        denied = await client.post(url, cookies=auth_cookies, json={"scope_review": {
            "fingerprint": report["fingerprint"], "reason": reason}})
        assert denied.status_code == 422
    assert (await db.execute(text("SELECT count(*) FROM snapshots WHERE project_id=:id"),
                             {"id": project.id})).scalar_one() == 0
    accepted = await client.post(url, cookies=auth_cookies, json={"safety_factor": 1.1,
        "scope_review": {"fingerprint": report["fingerprint"], "reason": "原寸法1×1×2mの側面4面を別途8㎡と検算"}})
    assert accepted.status_code == 200, accepted.text
    record = (await db.execute(text("SELECT settings->'calculation_scope_review' FROM projects WHERE id=:id"),
                               {"id": project.id})).scalar_one()
    frozen = (await db.execute(text("SELECT data->'calculation_scope_review' FROM snapshots WHERE project_id=:id"),
                               {"id": project.id})).scalar_one()
    audited = (await db.execute(text("SELECT new_value->'calculation_scope_review' FROM operation_logs "
                                    "WHERE project_id=:id AND action_type='APPROVE'"),
                               {"id": project.id})).scalar_one()
    assert record == frozen == audited
    assert record["fingerprint"] == report["fingerprint"]
    assert record["reviewed_by"] == str(test_user.id)
    assert record["issues"][0]["member_id"] == str(member.id)
    assert (await db.execute(text("SELECT formwork_area FROM members WHERE id=:id"),
                             {"id": member.id})).scalar_one() == pytest.approx(8.8)


@pytest.mark.parametrize("change", ["quantity", "dimension", "opening", "settings", "confirmed", "generation"])
async def test_review_fingerprint_expires_when_inputs_or_quantity_change(
    client, async_db_session, test_organization, test_user, auth_cookies, change,
):
    db = async_db_session
    project, member = await seed(db, test_organization, test_user)
    old = await scope(client, project.id, auth_cookies)
    if change == "quantity":
        member.formwork_area = 9
    elif change == "dimension":
        member.width = 1.00001
    elif change == "opening":
        db.add(Opening(id=uuid4(), member_id=member.id, type="OTHER", width=.1, height=.1))
    elif change == "settings":
        project.settings = {"small_opening_threshold_m2": 0.3}
    elif change == "confirmed":
        member.is_confirmed = True
    else:
        db.add(CalculationReason(id=uuid4(), project_id=project.id, member_id=member.id,
            calculation_type="formwork", rule_applied="合成", input_values={},
            output_value=8, reasoning="再計算", created_at=datetime.utcnow()))
    await db.commit()
    new = await scope(client, project.id, auth_cookies)
    assert new["fingerprint"] != old["fingerprint"]
    denied = await client.post(f"/api/projects/{project.id}/approve", cookies=auth_cookies,
        json={"scope_review": {"fingerprint": old["fingerprint"], "reason": "変更前の検算根拠"}})
    assert denied.status_code == 409, denied.text
    assert (await db.execute(text("SELECT count(*) FROM snapshots WHERE project_id=:id"),
                             {"id": project.id})).scalar_one() == 0


@pytest.mark.parametrize("case,code", [
    ("error", "CALCULATION_ERROR"), ("input", "INPUT_REVIEW_REQUIRED"),
    ("review", "INPUT_REVIEW_REQUIRED"), ("missing", "QUANTITY_UNAVAILABLE"),
    ("old_hash", "CALCULATION_VERSION_CHANGED"),
    ("missing_volume", "QUANTITY_UNAVAILABLE"),
    ("missing_dimension", "MISSING_REQUIRED_DIMENSIONS"),
])
async def test_hard_problem_cannot_be_waived_with_scope_reason(
    client, async_db_session, test_organization, test_user, auth_cookies, case, code,
):
    db = async_db_session
    kwargs = {"formwork_area_sfcgal": 8}
    if case == "error":
        kwargs.update(needs_review=True, review_reason="計算エラー: 寸法が未確定", formwork_area=0)
    elif case == "input":
        kwargs.update(ai_extracted={"input_review_reason": "幅・奥行きの単位が不明"}, needs_review=False)
    elif case == "review":
        kwargs.update(needs_review=True, review_source="human", review_reason="原図との照合待ち")
    elif case == "missing":
        kwargs.update(formwork_area=None, formwork_area_sfcgal=None)
    elif case == "missing_volume":
        kwargs.update(concrete_volume=None, is_locked=True, is_confirmed=True)
    elif case == "missing_dimension":
        kwargs.update(depth=0, is_locked=True, is_confirmed=True)
    else:
        kwargs.update(geometry_hash="old-version")
    project, _ = await seed(db, test_organization, test_user, "COL", **kwargs)
    report = await scope(client, project.id, auth_cookies)
    assert code in {i["code"] for i in report["issues"]}
    assert not report["summary"]["can_approve"]
    readiness = (await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)).json()
    assert any(i["key"] == "calculation_scope" for i in readiness["items"])
    assert readiness["summary"]["can_calculate"]  # 再計算による修正の出口を塞がない
    denied = await client.post(f"/api/projects/{project.id}/approve", cookies=auth_cookies,
        json={"scope_review": {"fingerprint": report["fingerprint"], "reason": "基準外として採用"}})
    assert denied.status_code == 422, denied.text


@pytest.mark.parametrize("kind", ["unreflected", "precision", "unknown_contact"])
async def test_specific_scope_limit_is_named(
    client, async_db_session, test_organization, test_user, auth_cookies, kind,
):
    db = async_db_session
    project, member = await seed(db, test_organization, test_user, "COL", formwork_area_sfcgal=8)
    if kind == "unreflected":
        db.add(Opening(id=uuid4(), member_id=member.id, type="OTHER", width=.1, height=.1))
        expected = "UNREFLECTED_OPENINGS"
    elif kind == "precision":
        member.width = 1.0001
        expected = "GEOMETRY_INPUT_PRECISION"
    else:
        db.add(CalculationReason(id=uuid4(), project_id=project.id, member_id=member.id,
            calculation_type="formwork_b", rule_applied="合成", input_values={"undetermined_contacts": 1},
            output_value=8, reasoning="接触判定不能"))
        expected = "UNDETERMINED_CONTACT"
    await db.commit()
    report = await scope(client, project.id, auth_cookies)
    assert expected in {i["code"] for i in report["issues"]}
    assert report["summary"]["blockers"] == 0


async def test_saved_b_without_geometry_requires_explicit_review_before_approval(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    project, _ = await seed(async_db_session, test_organization, test_user, "COL", formwork_area_sfcgal=8)
    await floor_columns(async_db_session, project)
    report = await scope(client, project.id, auth_cookies)
    assert {i["code"] for i in report["issues"]} == {"UNVERSIONED_GEOMETRY"}
    assert report["summary"] == dict(blockers=0, reviews=1, can_approve=True, requires_scope_review=True)
    response = await client.post(f"/api/projects/{project.id}/approve", cookies=auth_cookies,
                                json={"safety_factor": 1})
    assert response.status_code == 422, response.text
    response = await client.post(f"/api/projects/{project.id}/approve", cookies=auth_cookies,
        json={"safety_factor": 1, "scope_review": {"fingerprint": report["fingerprint"],
            "reason": "保存Bの計算版と形状は不明。独立に1×1×2mの柱側面4面を8㎡と検算して採用"}})
    assert response.status_code == 200, response.text


async def test_scope_does_not_expose_another_organization(
    client, async_db_session, other_organization, other_user, auth_cookies,
):
    project, _ = await seed(async_db_session, other_organization, other_user)
    response = await client.get(f"/api/projects/{project.id}/calculation-scope", cookies=auth_cookies)
    assert response.status_code == 404


async def test_scope_fingerprint_rejects_quantity_change_even_without_scope_issues(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project, member = await seed(db, test_organization, test_user, "STR", properties={"step_count": 10, "riser": 200, "tread": 300, "side_depth": 150, "landing_width": 1.2, "landing_depth": 1.5})
    before = await scope(client, project.id, auth_cookies)
    assert before["issues"] == []
    member.formwork_area = 9
    await db.commit()
    after = await scope(client, project.id, auth_cookies)
    assert after["issues"] == []
    denied = await client.post(f"/api/projects/{project.id}/approve", cookies=auth_cookies,
        json={"safety_factor": 1, "scope_fingerprint": before["fingerprint"]})
    assert denied.status_code == 409, denied.text
    assert (await db.execute(text("SELECT count(*) FROM snapshots WHERE project_id=:id"),
                             {"id": project.id})).scalar_one() == 0
    accepted = await client.post(f"/api/projects/{project.id}/approve", cookies=auth_cookies,
        json={"safety_factor": 1, "scope_fingerprint": after["fingerprint"]})
    assert accepted.status_code == 200, accepted.text


@pytest.mark.parametrize("key,value", [
    ("status", "approved"), ("approved_by", "forged"), ("approved_at", "2099-01-01"),
    ("calculation_scope_review", {"reason": "forged"}),
])
async def test_settings_cannot_forge_server_approval_evidence(
    client, async_db_session, test_organization, test_user, auth_cookies, key, value,
):
    project, _ = await seed(async_db_session, test_organization, test_user, "COL", formwork_area_sfcgal=8)
    result = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
        json={"name": "変更されてはいけない", "settings": {key: value}})
    assert result.status_code == 422, result.text
    actual = (await async_db_session.execute(text("SELECT name, settings FROM projects WHERE id=:id"),
                                             {"id": project.id})).one()
    assert actual.name == "合成 対応範囲"
    assert actual.settings == {"edge_face_policy": "include"}


async def test_unchanged_approval_metadata_can_roundtrip_after_revoke(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project, _ = await seed(db, test_organization, test_user, "COL", formwork_area_sfcgal=8)
    report = await scope(client, project.id, auth_cookies)
    assert (await client.post(f"/api/projects/{project.id}/approve", cookies=auth_cookies,
        json={"safety_factor": 1, "scope_review": {"fingerprint": report["fingerprint"],
            "reason": "保存Bの版未記録を確認し、1×1×2mの柱側面4面を8㎡と別途検算"}})).status_code == 200
    assert (await client.post(f"/api/projects/{project.id}/revoke-approval", cookies=auth_cookies)).status_code == 200
    settings = (await db.execute(text("SELECT settings FROM projects WHERE id=:id"),
                                {"id": project.id})).scalar_one()
    result = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                             json={"settings": {**settings, "edge_face_policy": "exclude"}})
    assert result.status_code == 200, result.text


@pytest.mark.parametrize("kind,confirmed,expected_level", [
    ("BEM", False, "blocker"), ("GIR", True, "review"), ("STR", False, None),
])
async def test_repetition_requires_positions_and_does_not_confuse_stair_steps(
    client, async_db_session, test_organization, test_user, auth_cookies, kind, confirmed, expected_level,
):
    project, _ = await seed(async_db_session, test_organization, test_user, kind,
        formwork_area_sfcgal=8, properties={"count": 3, "step_count": 10}, is_confirmed=confirmed)
    report = await scope(client, project.id, auth_cookies)
    repeated = [i for i in report["issues"] if i["code"] == "REPEATED_MEMBER_COUNT"]
    assert (repeated[0]["level"] if repeated else None) == expected_level


async def test_circle_approximation_and_off_axis_shape_are_explicit(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project, member = await seed(db, test_organization, test_user, "WAL", formwork_area_sfcgal=8)
    db.add(Opening(id=uuid4(), member_id=member.id, type="OTHER", width=.06, height=.06,
                   diameter=.06, shape="circle"))
    await db.execute(text("UPDATE members SET geometry=ST_GeomFromText("
        "'POLYGON((0 0,1 1,.9 1.1,-.1 .1,0 0))',0) WHERE id=:id"), {"id": member.id})
    await db.commit()
    report = await scope(client, project.id, auth_cookies)
    assert {"CIRCULAR_OPENING_APPROXIMATION", "OUTSIDE_VERIFIED_SHAPE"} <= {i["code"] for i in report["issues"]}


async def test_fingerprint_preserves_polyhedral_geometry_without_geojson_conversion(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project, member = await seed(db, test_organization, test_user, "WAL", formwork_area_sfcgal=8)
    opening = Opening(id=uuid4(), member_id=member.id, type="OTHER", width=.2, height=.2,
                      offset_x=.2, offset_z=.2)
    db.add(opening)
    await db.flush()
    await db.execute(text("UPDATE members SET geometry=ST_MakeEnvelope(-.5,-.5,.5,.5,0), "
        "solid_geometry=ST_Extrude(ST_Force3D(ST_MakeEnvelope(-.5,-.5,.5,.5,0)),0,0,2) WHERE id=:id"),
        {"id": member.id})
    await db.execute(text("UPDATE openings SET geometry=ST_Extrude("
        "ST_Force3D(ST_MakeEnvelope(-.3,-.5,-.1,.5,0)),0,0,.2) WHERE id=:id"), {"id": opening.id})
    await db.commit()
    before = await scope(client, project.id, auth_cookies)
    assert "UNVERSIONED_GEOMETRY" in {i["code"] for i in before["issues"]}
    await db.execute(text("UPDATE openings SET geometry=ST_Translate(geometry,.000001,0,0) WHERE id=:id"),
                     {"id": opening.id})
    await db.commit()
    after = await scope(client, project.id, auth_cookies)
    assert after["fingerprint"] != before["fingerprint"]


async def test_confirmed_human_note_is_not_mistaken_for_a_calculation_error(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    project, _ = await seed(async_db_session, test_organization, test_user, "COL",
        formwork_area_sfcgal=8, needs_review=True, review_source="human", is_confirmed=True,
        review_reason="図面を照合し、計算エラーがないことを確認")
    await floor_columns(async_db_session, project)
    report = await scope(client, project.id, auth_cookies)
    assert {i["code"] for i in report["issues"]} == {"UNVERSIONED_GEOMETRY"}


@pytest.mark.parametrize("flag", ["audit_artificial_partition", "audit_volume_validation_only"])
async def test_volume_validation_does_not_silently_approve_formwork(
    client, async_db_session, test_organization, test_user, auth_cookies, flag,
):
    from src.services.quantity_read_service import QuantityReadService
    from src.services.export_notice import row_review_note
    project, member = await seed(async_db_session, test_organization, test_user,
                                 properties={flag: True})
    report = await scope(client, project.id, auth_cookies)
    assert "PARTITION_FORMWORK_REVIEW" in {i["code"] for i in report["issues"]}
    denied = await client.post(f"/api/projects/{project.id}/approve", cookies=auth_cookies,
                               json={"safety_factor": 1})
    assert denied.status_code == 422
    stored = await QuantityReadService.read_project_quantities(async_db_session, project.id)
    row = next(r for r in stored["results"] if r["member_id"] == str(member.id))
    assert "人工分割" in row_review_note(row)
    assert "型枠" in row_review_note(row)
    assert row["concrete_volume"] == 2  # Keep the independently usable volume.
