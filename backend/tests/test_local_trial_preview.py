"""Manual region HTTP preview: isolated synthetic files, real authorization and SQL."""
import hashlib
import io
import json
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import event

from src.core.security import create_access_token
from src.db.models import Drawing, Floor, Project
from src.services.drawing_service import CONTENT_VALIDATION_VERSION
from src.services.local_trial_preview import LocalTrialPreviewRequest, inspect_local_trial_preview


def request_body(**changes):
    result = {"mode": "small", "drawing_id": str(uuid4()), "page": 1,
              "source_sha256": "a" * 64, "regions": [[0.1, 0.2, 0.3, 0.4]],
              "selection_id": str(uuid4())}
    result.update(changes)
    return result


@pytest.mark.parametrize("change", [
    {"page": True}, {"page": "1"}, {"page": 1.0}, {"page": 0}, {"page": 100001},
    {"mode": "huge"}, {"mode": True}, {"selection_id": "old"}, {"drawing_id": "other"},
    {"source_sha256": "A" * 64}, {"source_sha256": "a" * 63},
    {"approved": True}, {"model": "client-model"}, {"cost_limit": 0},
    {"regions": []}, {"regions": "all"}, {"regions": [[0, 0, 1]]},
    {"regions": [[0, 0, 1, 1, 1]]}, {"regions": [[False, 0, 1, 1]]},
    {"regions": [["0", 0, 1, 1]]}, {"regions": [[None, 0, 1, 1]]},
    {"regions": [[float("nan"), 0, 1, 1]]}, {"regions": [[0, 0, float("inf"), 1]]},
    {"regions": [[10 ** 400, 0, 1, 1]]},
    {"regions": [[-0.1, 0, 1, 1]]}, {"regions": [[0, 0, 1.1, 1]]},
    {"regions": [[0.5, 0, 0.5, 1]]}, {"regions": [[0, 0.5, 1, 0.5]]},
    {"regions": [[0.5, 0, 0.1, 1]]}, {"regions": [[0, 0.5, 1, 0.1]]},
    {"mode": "medium", "regions": [[0, 0, 1, 1], [0, 0, 1, 1]]},
    {"mode": "small", "regions": [[0, 0, 0.5, 1], [0.5, 0, 1, 1]]},
    {"mode": "medium", "regions": [[0, 0, 0.2, 1], [0.2, 0, 0.4, 1], [0.4, 0, 0.6, 1]]},
    {"mode": "large", "regions": [[i / 10, 0, (i + 1) / 10, 1] for i in range(5)]},
])
def test_rejects_ambiguous_unbounded_or_authorizing_input(change):
    with pytest.raises(ValidationError):
        LocalTrialPreviewRequest.model_validate(request_body(**change))


@pytest.mark.parametrize("mode,count", [("small", 1), ("medium", 1), ("medium", 2),
                                        ("large", 1), ("large", 2), ("large", 3), ("large", 4)])
def test_mode_is_a_maximum_and_never_autofills_unselected_regions(mode, count):
    regions = [[i / 4, 0, (i + 1) / 4, 1] for i in range(count)]
    parsed = LocalTrialPreviewRequest.model_validate(request_body(mode=mode, regions=regions))
    assert parsed.regions == tuple(tuple(region) for region in regions)


@pytest.fixture
async def preview_source(async_db_session, test_organization, test_user, tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.drawing_service._upload_root", lambda: str(tmp_path))
    project = Project(id=uuid4(), name="Synthetic manual preview", organization_id=test_organization.id,
                      created_by=test_user.id, settings={"status": "approved"})
    floor = Floor(id=uuid4(), project_id=project.id, name="Synthetic floor", elevation=0)
    stream = io.BytesIO()
    Image.new("RGB", (32, 24), "white").save(stream, format="PNG")
    content = stream.getvalue()
    path = tmp_path / "synthetic.png"
    path.write_bytes(content)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="synthetic.png", mime="image/png",
                      size_bytes=len(content), page_count=1, path=str(path),
                      content_sha256=hashlib.sha256(content).hexdigest(),
                      content_validation_version=CONTENT_VALIDATION_VERSION)
    async_db_session.add(project)
    await async_db_session.flush()
    async_db_session.add_all([floor, drawing])
    await async_db_session.commit()
    return project, floor, drawing


def payload_for(drawing, **changes):
    return request_body(drawing_id=str(drawing.id), source_sha256=drawing.content_sha256, **changes)


async def post_preview(client, source, cookies, **changes):
    _, floor, drawing = source
    return await client.post(f"/api/floors/{floor.id}/local-trial-preview", cookies=cookies,
                             json=payload_for(drawing, **changes))


@pytest.mark.parametrize("role", ["owner", "admin", "member", "viewer"])
async def test_http_authorized_preview_of_approved_project_writes_nothing(
    client, async_db_session, test_user, preview_source, role,
):
    test_user.role = role
    await async_db_session.commit()
    token = create_access_token(user_id=test_user.id, organization_id=test_user.organization_id, role=role)
    project, floor, drawing = preview_source
    path = Path(drawing.path)
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    statements = []
    engine = async_db_session.bind.sync_engine
    def record_sql(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.strip().split()[0].upper())
    event.listen(engine, "before_cursor_execute", record_sql)
    try:
        response = await post_preview(client, preview_source, {"access_token": token}, mode="large")
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["profile"] == "local_trial_preview_only"
    assert body["project_id"] == str(project.id) and body["floor_id"] == str(floor.id)
    assert body["regions"] == [[0.1, 0.2, 0.3, 0.4]]
    assert body["planned_call_count"] == 3  # Large never silently expands to 12 calls.
    assert body["live_attempts_authorized"] == 0 and body["approval_status"] == "missing"
    assert body["estimated_cost"] is None and body["guaranteed_cost_limit"] is None
    assert body["cost_status"] == "unconfirmed"
    assert body["snapshot_retained"] is False and body["render_geometry_verified"] is False
    assert body["dispatch_contract_connected"] is False and body["budget_reserved"] is False
    assert response.headers["cache-control"] == "private, no-store"
    assert len(body["preview_digest"]) == 64
    assert str(path) not in response.text and "observed_source" not in body
    assert statements and set(statements) == {"SELECT"}, statements
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert not async_db_session.new and not async_db_session.dirty and not async_db_session.deleted


async def test_http_missing_auth_cannot_inspect_source(client, preview_source):
    response = await post_preview(client, preview_source, {})
    assert response.status_code == 401


async def test_http_unknown_role_is_denied(client, async_db_session, preview_source, test_user):
    test_user.role = "unknown"
    await async_db_session.commit()
    token = create_access_token(user_id=test_user.id, organization_id=test_user.organization_id, role="unknown")
    response = await post_preview(client, preview_source, {"access_token": token})
    assert response.status_code == 403


async def test_http_other_organization_cannot_probe_floor(client, preview_source, other_auth_cookies):
    response = await post_preview(client, preview_source, other_auth_cookies)
    assert response.status_code == 404


async def test_http_same_org_other_project_drawing_is_hidden(
    client, async_db_session, preview_source, auth_cookies, test_organization, test_user,
):
    _, floor, drawing = preview_source
    project = Project(id=uuid4(), name="Other synthetic project", organization_id=test_organization.id,
                      created_by=test_user.id)
    async_db_session.add(project)
    await async_db_session.flush()
    drawing.project_id = project.id
    await async_db_session.commit()
    response = await post_preview(client, preview_source, auth_cookies)
    assert response.status_code == 404


@pytest.mark.parametrize("failure", ["stale_sha", "changed_bytes", "missing", "old_metadata",
                                      "no_page_count", "invalid_page", "wrong_size", "symlink"])
async def test_http_unverified_or_changed_source_rejected_without_refresh(
    client, async_db_session, preview_source, auth_cookies, failure,
):
    _, _, drawing = preview_source
    path = Path(drawing.path)
    changes = {}
    if failure == "stale_sha":
        changes["source_sha256"] = "0" * 64
    elif failure == "changed_bytes":
        content = path.read_bytes()
        path.write_bytes(b"x" + content[1:])
    elif failure == "missing":
        path.unlink()
    elif failure == "old_metadata":
        drawing.content_validation_version = None
    elif failure == "no_page_count":
        drawing.page_count = 0
    elif failure == "invalid_page":
        changes["page"] = 2
    elif failure == "wrong_size":
        drawing.size_bytes += 1
    elif failure == "symlink":
        target = path.with_suffix(".target")
        path.rename(target)
        path.symlink_to(target)
    await async_db_session.commit()
    original = (drawing.content_sha256, drawing.size_bytes, drawing.content_validation_version)
    # Avoid duplicate kwargs when overriding the fingerprint intentionally.
    payload = payload_for(drawing)
    payload.update(changes)
    response = await client.post(f"/api/floors/{preview_source[1].id}/local-trial-preview",
                                 cookies=auth_cookies, json=payload)
    assert response.status_code == 409, response.text
    assert str(path) not in response.text
    assert (drawing.content_sha256, drawing.size_bytes, drawing.content_validation_version) == original
    assert not async_db_session.dirty


async def test_http_schema_rejection_and_unknown_drawing(client, preview_source, auth_cookies):
    bad = await post_preview(client, preview_source, auth_cookies, regions=[[False, 0, 1, 1]])
    assert bad.status_code == 422
    payload = payload_for(preview_source[2])
    payload["drawing_id"] = str(uuid4())
    missing = await client.post(f"/api/floors/{preview_source[1].id}/local-trial-preview",
                                cookies=auth_cookies, json=payload)
    assert missing.status_code == 404


@pytest.mark.parametrize("coordinate", [10 ** 400, float("nan"), float("inf")])
async def test_http_extreme_numbers_return_validation_error(
    client, preview_source, auth_cookies, coordinate,
):
    payload = payload_for(preview_source[2], regions=[[coordinate, 0, 1, 1]])
    response = await client.post(f"/api/floors/{preview_source[1].id}/local-trial-preview",
                                 cookies=auth_cookies, content=json.dumps(payload),
                                 headers={"Content-Type": "application/json"})
    assert response.status_code == 422, response.text


async def test_digest_binds_identity_selection_and_nonce_but_is_not_approval(
    preview_source, test_user, test_organization,
):
    project, floor, drawing = preview_source
    common = dict(drawing=drawing, project_id=project.id, floor_id=floor.id,
                  organization_id=test_organization.id, actor_id=test_user.id)
    payload = payload_for(drawing)
    parsed = LocalTrialPreviewRequest.model_validate(payload)
    first = await inspect_local_trial_preview(parsed, **common)
    same = await inspect_local_trial_preview(parsed, **common)
    assert first == same  # No server approval history is implied by a nonce.
    for change in ({"mode": "large"}, {"selection_id": str(uuid4())},
                   {"regions": [[0.2, 0.2, 0.3, 0.4]]}):
        updated = await inspect_local_trial_preview(
            LocalTrialPreviewRequest.model_validate({**payload, **change}), **common)
        assert updated["preview_digest"] != first["preview_digest"]
        assert updated["approval_status"] == "missing" and updated["live_attempts_authorized"] == 0
    other_actor = await inspect_local_trial_preview(parsed, **{**common, "actor_id": uuid4()})
    assert other_actor["preview_digest"] != first["preview_digest"]
