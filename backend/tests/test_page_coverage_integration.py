"""Persisted synthetic page reviews through the real HTTP and report paths.

Run only against the isolated test database. Quantities are an independent fixture:
a 1 x 1 x 1 m column has 4 m2 of side formwork and 1 m3 of concrete.
No AI, uploaded customer files, calculation mocks, or quantity-derived expectations.
"""

import csv
from copy import deepcopy
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from pypdf import PdfReader
import pytest
import pytest_asyncio
from openpyxl import load_workbook
from sqlalchemy import select, text
from src.db.models import CalculationReason, Drawing, Floor, Member, OperationLog, Project
from src.services.member_input_review import confirm_input


@pytest_asyncio.fixture
async def page_project(async_db_session, test_organization, test_user):
    project = Project(
        id=uuid4(), name="Synthetic page coverage", organization_id=test_organization.id,
        created_by=test_user.id, quantity_basis="design",
        settings={"status": "draft", "preserved_marker": "keep"},
    )
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0, story_height=3)
    plan = Drawing(
        id=uuid4(), project_id=project.id, filename="synthetic-plan.pdf",
        mime="application/pdf", size_bytes=1, page_count=2,
        path="/unused/synthetic-plan.pdf", content_sha256="a" * 64,
        page_roles=[
            {"page": 1, "role": "FLOOR_PLAN", "ok": True},
            {"page": 2, "role": "DETAIL", "ok": False, "error": "Synthetic classification failure"},
        ],
    )
    cover = Drawing(
        id=uuid4(), project_id=project.id, filename="synthetic-cover.pdf",
        mime="application/pdf", size_bytes=1, page_count=1,
        path="/unused/synthetic-cover.pdf", content_sha256="b" * 64,
        page_roles=[{"page": 1, "role": "COVER", "ok": True}],
    )
    member = Member(
        id=uuid4(), floor_id=floor.id, name="SYNTHETIC-C1", type="COL",
        width=1.0, depth=1.0, height=1.0, pos_x=0.0, pos_y=0.0, pos_z=0.5,
        source_drawing_id=plan.id, source_page=1,
        source_bbox=[0.1, 0.1, 0.2, 0.2],
        formwork_area=4.0, formwork_area_sfcgal=4.0, concrete_volume=1.0,
        properties={"input_review": {
            "basis": "design", "note": "Synthetic dimension and level evidence",
            "dimensions_checked": True, "position_checked": True,
            "level_reference": "center", "level_value_m": 0.5, "level_datum": "floor",
        }},
    )
    db = async_db_session
    db.add(project)
    await db.flush()
    db.add_all([floor, plan, cover])
    await db.flush()
    db.add(member)
    await db.flush()
    # This marks input evidence only; it does not calculate the fixed fixture quantities.
    confirm_input(member, test_user.id, "design")
    db.add(CalculationReason(
        id=uuid4(), project_id=project.id, member_id=member.id,
        calculation_type="formwork", rule_applied="Independent synthetic column",
        input_values={"gross_area": 4.0, "deduction": 0.0, "net_area": 4.0},
        output_value=4.0, reasoning="Four 1 m x 1 m sides; volume 1 m x 1 m x 1 m",
    ))
    await db.commit()
    return SimpleNamespace(project=project, floor=floor, plan=plan, cover=cover, member=member)


def _coverage_url(case):
    return f"/api/projects/{case.project.id}/drawing-coverage"


async def _get_json(client, cookies, url):
    response = await client.get(url, cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()


async def _coverage(client, cookies, case):
    return await _get_json(client, cookies, _coverage_url(case))


def _body(coverage, case, *, checked=True):
    return {
        "fingerprint": coverage["fingerprint"], "checked": checked,
        "note": "All synthetic pages checked for omissions, repeat views and scope",
        "pages": [{
            "drawing_id": row["drawing_id"], "page": row["page"],
            "status": "excluded" if row["drawing_id"] == str(case.cover.id) else "reviewed",
            "note": ("Cover only; no quantity-bearing content"
                     if row["drawing_id"] == str(case.cover.id)
                     else "Entire original page checked against the member inventory"),
        } for row in coverage["pages"]],
    }


async def _save(client, cookies, case, body, expected=200):
    response = await client.post(_coverage_url(case), cookies=cookies, json=body)
    assert response.status_code == expected, response.text
    return response.json()


async def _state(db, project_id):
    """Capture physical row versions too, so idempotent hidden writes fail the test."""
    result = await db.execute(text("""
        SELECT
          (SELECT to_jsonb(p) || jsonb_build_object('_xmin', p.xmin::text)
             FROM projects p WHERE p.id=:pid) AS project,
          (SELECT COALESCE(jsonb_agg(to_jsonb(m) ||
                     jsonb_build_object('_xmin', m.xmin::text) ORDER BY m.id), '[]'::jsonb)
             FROM members m JOIN floors f ON f.id=m.floor_id
             WHERE f.project_id=:pid) AS members,
          (SELECT COALESCE(jsonb_agg(to_jsonb(d) ||
                     jsonb_build_object('_xmin', d.xmin::text) ORDER BY d.id), '[]'::jsonb)
             FROM drawings d WHERE d.project_id=:pid) AS drawings,
          (SELECT COALESCE(jsonb_agg(to_jsonb(r) ORDER BY r.id), '[]'::jsonb)
             FROM calculation_reasons r WHERE r.project_id=:pid) AS reasons,
          (SELECT COALESCE(jsonb_agg(to_jsonb(h) ORDER BY h.id), '[]'::jsonb)
             FROM calculation_histories h WHERE h.project_id=:pid) AS histories,
          (SELECT COALESCE(jsonb_agg(to_jsonb(l) ORDER BY l.seq), '[]'::jsonb)
             FROM operation_logs l WHERE l.project_id=:pid) AS logs
    """), {"pid": project_id})
    return dict(result.mappings().one())


def _assert_completion(completion, *, status, pending=0, failed=0, reviewed=0, excluded=0):
    assert completion["status"] == status
    assert completion["calculated_count"] == 1
    assert completion["excluded_count"] == 0
    assert completion["unconfirmed_count"] == 0
    coverage = completion["drawing_coverage"]
    assert coverage["status"] == status
    assert coverage["total_page_count"] == 3
    assert coverage["pending_page_count"] == pending
    assert coverage["failed_page_count"] == failed
    assert coverage["reviewed_page_count"] == reviewed
    assert coverage["excluded_page_count"] == excluded
    assert coverage["unresolved_page_count"] == pending + failed


async def _read_surfaces(client, cookies, case):
    base = f"/api/projects/{case.project.id}"
    detail = await _get_json(client, cookies, f"{base}/calculation")
    listing = await _get_json(client, cookies, "/api/projects")
    listed = next(row for row in listing["projects"] if row["id"] == str(case.project.id))
    preview = await _get_json(client, cookies, f"{base}/export/internal-breakdown/rows")
    assert detail["total_formwork_area"] == listed["total_formwork_area"] == 4.0
    assert detail["total_concrete_volume"] == listed["total_concrete_volume"] == 1.0
    assert preview["total_formwork"] == 4.0
    assert len(detail["details"]) == 1
    assert detail["details"][0]["calculation_status"] == "calculated"
    assert detail["completion"] == listed["completion"] == preview["completion"]
    return detail, listed, preview


async def test_completion_stays_partial_until_every_page_and_overall_scope_are_checked(
    client, auth_cookies, page_project, async_db_session,
):
    case = page_project
    before = await _state(async_db_session, case.project.id)
    coverage = await _coverage(client, auth_cookies, case)
    assert coverage["version"] == 2 and coverage["review_state"] == "none"
    assert coverage["required"] and not coverage["is_confirmed"]
    assert coverage["summary"] == {
        "total_page_count": 3, "reviewed_page_count": 0, "excluded_page_count": 0,
        "pending_page_count": 2, "failed_page_count": 1, "unresolved_page_count": 3,
    }
    assert len({(row["drawing_id"], row["page"]) for row in coverage["pages"]}) == 3
    plan_page = next(row for row in coverage["pages"]
                     if row["drawing_id"] == str(case.plan.id) and row["page"] == 1)
    assert plan_page["member_count"] == 1 and plan_page["status"] == "pending"
    assert plan_page["classification_role"] == "FLOOR_PLAN"
    detail, listed, preview = await _read_surfaces(client, auth_cookies, case)
    _assert_completion(detail["completion"], status="partial", pending=2, failed=1)
    assert listed["calculation_status"] == "partial"
    assert "計算済み小計" in preview["report_notice"]["label"]
    assert "図面照合: 未確認 2頁・処理失敗 1頁" in preview["report_notice"]["notice"]
    bottom_before = await _get_json(
        client, auth_cookies, f"/api/projects/{case.project.id}/quantities/bottom-formwork",
    )
    assert bottom_before["drawing_coverage"] == detail["completion"]["drawing_coverage"]
    assert bottom_before["summary"]["total_area_m2"] is None
    assert all(row["total_area_m2"] is None for row in bottom_before["by_floor"])
    assert await _state(async_db_session, case.project.id) == before

    # All page decisions alone are insufficient without the separate overall check.
    draft = await _save(client, auth_cookies, case, _body(coverage, case, checked=False))
    assert draft["review_state"] == "current" and not draft["is_confirmed"]
    detail, listed, preview = await _read_surfaces(client, auth_cookies, case)
    _assert_completion(detail["completion"], status="partial", reviewed=2, excluded=1)
    assert "全体照合が未完了" in preview["report_notice"]["notice"]

    final = await _save(client, auth_cookies, case, _body(draft, case))
    assert final["is_confirmed"] and final["issues"] == []
    detail, listed, preview = await _read_surfaces(client, auth_cookies, case)
    _assert_completion(detail["completion"], status="complete", reviewed=2, excluded=1)
    assert listed["calculation_status"] == "calculated"
    assert not preview["report_notice"]["is_partial"]
    bottom_after = await _get_json(
        client, auth_cookies, f"/api/projects/{case.project.id}/quantities/bottom-formwork",
    )
    assert bottom_after["drawing_coverage"] == detail["completion"]["drawing_coverage"]
    assert bottom_after["summary"]["known_area_m2"] == bottom_before["summary"]["known_area_m2"]
    # This fixture has no saved bottom breakdown. Page review must not invent one.
    assert bottom_after["summary"]["total_area_m2"] is None
    # Page verification does not silently approve a project.
    assert preview["report_status"] == "draft" and preview["report_notice"]["is_draft"]
    project = await _get_json(client, auth_cookies, f"/api/projects/{case.project.id}")
    assert project["settings"]["drawing_coverage_review"] == final["review"]
    assert project["settings"]["preserved_marker"] == "keep"
    assert project["floors"][0]["members"][0]["input_status"]["is_confirmed"]
    after = await _state(async_db_session, case.project.id)
    for key in ("members", "drawings", "reasons", "histories"):
        assert after[key] == before[key]
    assert after["project"]["calculation_stale_at"] is None


async def test_estimation_response_retains_page_gate_with_saved_locked_quantities(
    client, auth_cookies, page_project, async_db_session,
):
    case = page_project
    case.member.is_locked = True
    await async_db_session.commit()
    before = await _state(async_db_session, case.project.id)
    url = f"/api/projects/{case.project.id}/estimation/calculate"
    response = await client.post(url, cookies=auth_cookies)
    assert response.status_code == 200, response.text
    data = response.json()
    _assert_completion(data["completion"], status="partial", pending=2, failed=1)
    assert data["summary"]["total_formwork"] == 4.0
    assert data["summary"]["total_concrete"] == 1.0
    assert data["results"][0]["area_source"] == "locked"
    assert await _state(async_db_session, case.project.id) == before
    coverage = await _coverage(client, auth_cookies, case)
    await _save(client, auth_cookies, case, _body(coverage, case))
    response = await client.post(url, cookies=auth_cookies)
    assert response.status_code == 200, response.text
    _assert_completion(response.json()["completion"], status="complete", reviewed=2, excluded=1)


async def test_partial_draft_commits_all_page_states_and_audit_without_claiming_complete(
    client, auth_cookies, page_project, async_db_session, async_session_factory, test_user,
):
    case = page_project
    initial = await _coverage(client, auth_cookies, case)
    body = _body(initial, case, checked=False)
    body["note"] = "  Partial review saved  "
    for row in body["pages"]:
        if row["drawing_id"] == str(case.cover.id):
            row.update(status="pending", note="")
        elif row["page"] == 2:
            row.update(status="failed", note="Original detail is illegible; replacement required")
    saved = await _save(client, auth_cookies, case, body)
    assert not saved["is_confirmed"] and saved["review_state"] == "current"
    assert saved["summary"]["reviewed_page_count"] == 1
    assert saved["summary"]["pending_page_count"] == saved["summary"]["failed_page_count"] == 1
    async with async_session_factory() as fresh:
        project = await fresh.get(Project, case.project.id)
        assert project.settings["drawing_coverage_review"] == saved["review"]
        assert project.settings["preserved_marker"] == "keep"
        assert project.settings["drawing_coverage_review"]["reviewed_by"] == str(test_user.id)
        assert project.settings["drawing_coverage_review"]["note"] == "Partial review saved"
        assert project.settings["drawing_coverage_review"]["checked"] is False
        logs = (await fresh.execute(select(OperationLog).where(
            OperationLog.project_id == case.project.id,
            OperationLog.action_type == "DRAWING_COVERAGE_REVIEW",
        ))).scalars().all()
        assert len(logs) == 1
        assert logs[0].old_value == {"drawing_coverage_review": None}
        assert logs[0].new_value == {"drawing_coverage_review": saved["review"]}
    reloaded = await _coverage(client, auth_cookies, case)
    assert reloaded["pages"] == saved["pages"]
    before = await _state(async_db_session, case.project.id)
    body.update(fingerprint=reloaded["fingerprint"], checked=True)
    await _save(client, auth_cookies, case, body, expected=422)
    assert await _state(async_db_session, case.project.id) == before


async def test_member_source_page_cannot_be_excluded(
    client, auth_cookies, page_project, async_db_session,
):
    case = page_project
    coverage = await _coverage(client, auth_cookies, case)
    body = _body(coverage, case)
    next(row for row in body["pages"] if row["drawing_id"] == str(case.plan.id)
         and row["page"] == 1).update(status="excluded", note="Incorrectly called reference only")
    before = await _state(async_db_session, case.project.id)
    error = await _save(client, auth_cookies, case, body, expected=422)
    assert "部材が紐付く頁" in error["error"]["message"]
    assert await _state(async_db_session, case.project.id) == before


async def test_invalid_or_legacy_request_bodies_cannot_mutate_saved_review(
    client, auth_cookies, page_project, async_db_session,
):
    case = page_project
    foreign = Project(id=uuid4(), name="Other synthetic project",
                      organization_id=case.project.organization_id,
                      created_by=case.project.created_by)
    async_db_session.add(foreign)
    await async_db_session.flush()
    foreign_drawing = Drawing(
        id=uuid4(), project_id=foreign.id, filename="other.pdf", mime="application/pdf",
        size_bytes=1, page_count=1, path="/unused/other.pdf", content_sha256="c" * 64,
    )
    async_db_session.add(foreign_drawing)
    await async_db_session.commit()
    coverage = await _coverage(client, auth_cookies, case)
    valid = _body(coverage, case)
    invalid = {}
    invalid["old body without pages"] = {
        key: value for key, value in valid.items() if key != "pages"
    }
    invalid["duplicate page"] = deepcopy(valid)
    invalid["duplicate page"]["pages"].append(deepcopy(valid["pages"][0]))
    invalid["other project's drawing"] = deepcopy(valid)
    invalid["other project's drawing"]["pages"][0]["drawing_id"] = str(foreign_drawing.id)
    invalid["out-of-range page"] = deepcopy(valid)
    invalid["out-of-range page"]["pages"][0]["page"] = 99
    invalid["missing page"] = deepcopy(valid)
    invalid["missing page"]["pages"].pop()
    invalid["boolean page"] = deepcopy(valid)
    invalid["boolean page"]["pages"][0]["page"] = True
    invalid["missing page reason"] = deepcopy(valid)
    invalid["missing page reason"]["pages"][0]["note"] = "  "
    invalid["missing overall reason"] = deepcopy(valid)
    invalid["missing overall reason"]["note"] = "  "
    before = await _state(async_db_session, case.project.id)
    for label, body in invalid.items():
        response = await client.post(_coverage_url(case), cookies=auth_cookies, json=body)
        assert response.status_code == 422, (label, response.text)
        assert await _state(async_db_session, case.project.id) == before, label
    assert (await _coverage(client, auth_cookies, case))["fingerprint"] == coverage["fingerprint"]


async def test_second_reviewer_cannot_overwrite_a_concurrently_saved_draft(
    client, auth_cookies, page_project, async_db_session,
):
    case = page_project
    first = await _coverage(client, auth_cookies, case)
    second = await _coverage(client, auth_cookies, case)
    assert first["fingerprint"] == second["fingerprint"]
    body = _body(first, case, checked=False)
    body["note"] = "First reviewer's saved draft"
    saved = await _save(client, auth_cookies, case, body)
    assert saved["source_fingerprint"] == first["source_fingerprint"]
    assert saved["fingerprint"] != first["fingerprint"]
    before = await _state(async_db_session, case.project.id)
    error = await _save(client, auth_cookies, case, _body(second, case), expected=409)
    assert "確認記録が変わりました" in error["error"]["message"]
    assert await _state(async_db_session, case.project.id) == before
    assert (await _coverage(client, auth_cookies, case))["review"] == saved["review"]


async def test_changed_drawing_content_invalidates_review_without_rewriting_quantities(
    client, auth_cookies, page_project, async_db_session,
):
    case = page_project
    initial = await _coverage(client, auth_cookies, case)
    saved = await _save(client, auth_cookies, case, _body(initial, case))
    case.plan.content_sha256 = "d" * 64
    await async_db_session.commit()
    before = await _state(async_db_session, case.project.id)
    coverage = await _coverage(client, auth_cookies, case)
    assert coverage["review_state"] == "stale" and not coverage["is_confirmed"]
    assert coverage["source_fingerprint"] != saved["source_fingerprint"]
    detail, _, preview = await _read_surfaces(client, auth_cookies, case)
    _assert_completion(detail["completion"], status="partial", pending=2, failed=1)
    assert "変更されたため" in preview["report_notice"]["notice"]
    await _save(client, auth_cookies, case, _body(saved, case), expected=409)
    assert await _state(async_db_session, case.project.id) == before


async def test_legacy_approved_record_remains_read_only_and_cannot_mask_partial_coverage(
    client, auth_cookies, page_project, async_db_session, test_user,
):
    case = page_project
    legacy = {"version": 1, "fingerprint": "legacy-review", "checked": True,
              "note": "Legacy whole-project attestation", "reviewed_by": str(test_user.id)}
    case.project.settings = {
        **case.project.settings, "status": "approved", "approved_by": str(test_user.id),
        "approved_at": "2026-11-01T00:00:00Z", "drawing_coverage_review": legacy,
    }
    case.member.is_locked = True
    case.member.is_locked_by_approval = True
    await async_db_session.commit()
    before = await _state(async_db_session, case.project.id)
    coverage = await _coverage(client, auth_cookies, case)
    assert coverage["review_state"] == "legacy" and coverage["review"] == legacy
    assert not coverage["is_confirmed"]
    detail, listed, preview = await _read_surfaces(client, auth_cookies, case)
    _assert_completion(detail["completion"], status="partial", pending=2, failed=1)
    assert listed["calculation_status"] == "partial"
    assert preview["report_status"] == "approved"
    assert preview["report_notice"]["label"] == "未確定／計算済み小計"
    assert "旧方式" in preview["report_notice"]["notice"]
    project = await _get_json(client, auth_cookies, f"/api/projects/{case.project.id}")
    assert project["settings"] == before["project"]["settings"]
    await _save(client, auth_cookies, case, _body(coverage, case), expected=409)
    assert await _state(async_db_session, case.project.id) == before


@pytest.mark.parametrize("unknown", ["content_hash", "page_count"])
async def test_unknown_drawing_identity_or_page_count_cannot_be_confirmed(
    client, auth_cookies, page_project, async_db_session, unknown,
):
    case = page_project
    if unknown == "content_hash":
        case.cover.content_sha256 = None
    else:
        # The physical column is NOT NULL; zero models a legacy unknown page count.
        case.cover.page_count = 0
    await async_db_session.commit()
    before = await _state(async_db_session, case.project.id)
    coverage = await _coverage(client, auth_cookies, case)
    assert coverage["inventory_issues"] and not coverage["is_confirmed"]
    await _save(client, auth_cookies, case, _body(coverage, case), expected=422)
    assert await _state(async_db_session, case.project.id) == before


async def test_downloaded_csv_excel_and_pdf_show_page_notice_until_review_is_complete(
    client, auth_cookies, page_project, async_db_session,
):
    case = page_project
    for confirmed in (False, True):
        if confirmed:
            coverage = await _coverage(client, auth_cookies, case)
            await _save(client, auth_cookies, case, _body(coverage, case))
        before = await _state(async_db_session, case.project.id)
        for kind in ("csv", "excel", "pdf"):
            response = await client.get(
                f"/api/projects/{case.project.id}/export/{kind}", cookies=auth_cookies,
            )
            assert response.status_code == 200, response.text
            if kind == "csv":
                rows = list(csv.DictReader(StringIO(response.content.decode("utf-8-sig"))))
                assert len(rows) == 1 and rows[0]["name"] == "SYNTHETIC-C1"
                assert float(rows[0]["formwork_area"]) == 4.0
                assert float(rows[0]["concrete_volume"]) == 1.0
                content = "\n".join(rows[0].values())
            elif kind == "excel":
                book = load_workbook(BytesIO(response.content), data_only=True)
                content = "\n".join(str(value) for sheet in book for row in sheet.values
                                    for value in row if value is not None)
                assert book["Summary"]["B2"].value == 4.0
                assert book["Summary"]["B3"].value == 1.0
            else:
                assert response.content.startswith(b"%PDF-")
                document = PdfReader(BytesIO(response.content))
                content = "\n".join(page.extract_text() for page in document.pages)
            normalized = "".join(content.split())
            expected = ("図面照合:未確認0頁・処理失敗0頁・対象外確認1頁" if confirmed else
                        "図面照合:未確認2頁・処理失敗1頁")
            assert expected in normalized, (kind, content)
            assert ("計算済み小計" in content) is not confirmed, (kind, content)
            assert await _state(async_db_session, case.project.id) == before, kind


@pytest.mark.parametrize("source_page", [None, 99])
async def test_unlocatable_member_source_blocks_whole_drawing_confirmation(
    client, auth_cookies, page_project, async_db_session, source_page,
):
    case = page_project
    case.member.source_page = source_page
    await async_db_session.commit()
    before = await _state(async_db_session, case.project.id)
    coverage = await _coverage(client, auth_cookies, case)
    assert coverage["inventory_issues"] and not coverage["is_confirmed"]
    body = _body(coverage, case)
    for page in body["pages"]:
        page.update(status="excluded", note="No linked members are counted on this page")
    await _save(client, auth_cookies, case, body, expected=422)
    detail = await _get_json(client, auth_cookies, f"/api/projects/{case.project.id}/calculation")
    assert detail["completion"]["status"] == "partial"
    assert detail["completion"]["drawing_coverage"]["status"] == "partial"
    assert detail["total_formwork_area"] == 4.0 and detail["total_concrete_volume"] == 1.0
    assert await _state(async_db_session, case.project.id) == before


async def test_removing_last_reviewed_drawing_never_turns_old_review_into_complete(
    client, auth_cookies, page_project, async_db_session,
):
    case = page_project
    initial = await _coverage(client, auth_cookies, case)
    saved = await _save(client, auth_cookies, case, _body(initial, case))
    await async_db_session.delete(case.cover)
    await async_db_session.delete(case.plan)
    await async_db_session.flush()
    await async_db_session.commit()
    before = await _state(async_db_session, case.project.id)
    coverage = await _coverage(client, auth_cookies, case)
    assert coverage["pages"] == [] and coverage["required"]
    assert coverage["review_state"] == "stale" and not coverage["is_confirmed"]
    assert coverage["issues"]
    assert coverage["review"] == saved["review"]
    detail = await _get_json(client, auth_cookies, f"/api/projects/{case.project.id}/calculation")
    assert detail["completion"]["status"] == "partial"
    assert detail["completion"]["drawing_coverage"]["status"] == "partial"
    assert detail["total_formwork_area"] == 4.0 and detail["total_concrete_volume"] == 1.0
    assert await _state(async_db_session, case.project.id) == before


async def test_delete_api_preserves_legacy_ai_provenance_when_last_source_link_is_cleared(
    client, auth_cookies, page_project, async_db_session, async_session_factory,
):
    case = page_project
    # Model a legacy import with no page metadata or previous coverage review.
    # The real delete route must not encounter any actual original or preview files.
    assert case.plan.path == "/unused/synthetic-plan.pdf"
    assert not Path(case.plan.path).exists()
    assert not Path(case.plan.path).parent.exists()
    await async_db_session.delete(case.cover)
    case.project.settings = {}
    case.member.source_page = None
    case.member.source_bbox = None
    case.member.ai_extracted = {"name": "SYNTHETIC-C1", "legacy_import": True}
    case.member.is_locked = True
    await async_db_session.commit()
    before = await _state(async_db_session, case.project.id)
    assert len(before["drawings"]) == 1
    assert before["project"]["settings"] == {}
    assert before["members"][0]["source_drawing_id"] == str(case.plan.id)

    response = await client.delete(
        f"/api/projects/{case.project.id}/drawings/{case.plan.id}", cookies=auth_cookies,
    )
    assert response.status_code == 200, response.text
    async with async_session_factory() as fresh:
        project = await fresh.get(Project, case.project.id)
        member = await fresh.get(Member, case.member.id)
        assert await fresh.get(Drawing, case.plan.id) is None
        assert member.source_drawing_id is None  # The actual FK ON DELETE SET NULL ran.
        assert member.source_page is None and member.source_bbox is None
        assert member.ai_extracted == before["members"][0]["ai_extracted"]
        marker = deepcopy(project.settings["drawing_coverage_review"])
        assert marker["checked"] is False
        assert "削除" in marker["invalidated_reason"] and marker["invalidated_at"]

    after = await _state(async_db_session, case.project.id)
    assert after["drawings"] == []
    for field in (
        "formwork_area", "formwork_area_sfcgal", "concrete_volume", "effective_area",
        "is_locked", "is_locked_by_approval", "is_confirmed",
        "pre_approval_formwork_area", "pre_approval_formwork_area_sfcgal",
    ):
        assert after["members"][0][field] == before["members"][0][field], field
    for field in ("status", "approved_by", "approved_at"):
        assert after["project"]["settings"].get(field) == before["project"]["settings"].get(field)
    assert after["project"]["settings"] == {"drawing_coverage_review": marker}
    assert after["reasons"] == before["reasons"]
    assert after["histories"] == before["histories"]

    coverage = await _coverage(client, auth_cookies, case)
    assert coverage["required"] and not coverage["is_confirmed"]
    assert coverage["pages"] == [] and coverage["invalid_source_count"] == 1
    assert coverage["inventory_issues"] and coverage["review"] == marker
    detail, listed, preview = await _read_surfaces(client, auth_cookies, case)
    assert detail["completion"]["status"] == "partial"
    assert detail["completion"]["drawing_coverage"]["status"] == "partial"
    assert listed["calculation_status"] == "partial"
    assert preview["report_notice"]["is_partial"]
    await _save(client, auth_cookies, case, _body(coverage, case), expected=422)
    assert await _state(async_db_session, case.project.id) == after
    assert not Path(case.plan.path).exists()


async def test_takeoff_review_reconciles_saved_quantities_without_a_write(
        page_project, async_db_session, client, auth_cookies):
    from src.db.models import CalculationHistory
    case = page_project
    db = async_db_session
    empty = Floor(id=uuid4(), project_id=case.project.id, name="2F", elevation=3, story_height=3)
    db.add(empty)
    await db.commit()
    url = f"/api/projects/{case.project.id}/takeoff-review"
    response = await client.get(url, cookies=auth_cookies)
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    data = response.json()
    assert data["totals"] == {
        "area": 4.0, "volume": 1.0, "member_count": 1, "counted": 1, "outside": 0,
        "unconfirmed": 0, "excluded": 0, "overlapping": 0, "provisional": 0,
    }
    assert data["page_count"] == data["unresolved_page_count"] == 3
    assert {(p["filename"], p["page"], p["status"]) for p in data["empty_pages"]} == {
        (case.plan.filename, 2, "failed"), (case.cover.filename, 1, "pending"),
    }
    first, second = data["sources"]
    assert first["floor_id"] == str(case.floor.id)
    assert first["filename"] == case.plan.filename and first["page"] == 1 and first["source_id"]
    assert second["floor_id"] == str(empty.id) and second["member_count"] == 0
    assert second["area"] is None and second["volume"] is None
    assert "source_bbox" not in response.text and "/unused/" not in response.text
    assert not (await db.execute(select(CalculationHistory))).scalars().all()
    assert not (await db.execute(select(OperationLog))).scalars().all()
    await db.refresh(case.project)
    assert "drawing_coverage_review" not in case.project.settings


async def test_takeoff_review_counts_duplicate_members_once_and_never_fills_missing_with_zero(
        page_project, async_db_session, client, auth_cookies):
    case = page_project
    db = async_db_session
    params = dict(floor_id=case.floor.id, name=case.member.name, type="COL", width=1, depth=1, height=1,
                  pos_x=0, pos_y=0, pos_z=0.5, source_drawing_id=case.plan.id, source_page=2)
    db.add_all([Member(id=uuid4(), **params), Member(id=uuid4(), **params),
                Member(id=uuid4(), is_deleted=True, **params)])
    await db.commit()
    data = await _get_json(client, auth_cookies, f"/api/projects/{case.project.id}/takeoff-review")
    assert data["totals"]["member_count"] == data["totals"]["overlapping"] == 3
    assert len(data["sources"]) == 2
    assert sum(item["overlapping"] for item in data["sources"]) == 3
    page = next(row for row in data["sources"] if row["page"] == 2)
    assert page["excluded"] == 2 and page["counted"] == 0
    assert page["area"] is page["volume"] is None
    assert page["page_status"] == "failed" and page["note"]
    assert len(data["empty_pages"]) == 1
