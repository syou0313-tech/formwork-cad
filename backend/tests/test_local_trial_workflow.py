"""Real HTTP, immutable local files and durable ledger, with provider IO replaced."""
import hashlib
import io
import json
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.config import settings
from src.db.models import (AIBudget, AIBudgetAttempt, Drawing, Floor, LocalTrialPreparation, Project)
from src.services.drawing_service import CONTENT_VALIDATION_VERSION
from src.services.local_trial_workflow import execute_preparation


@pytest.fixture
async def trial_fixture(async_db_session, test_organization, test_user, tmp_path, monkeypatch):
    # Synthetic policy evidence stays current independently of the CI date.
    # Production evidence is never extended by the test.
    now = datetime.now(timezone.utc)
    monkeypatch.setattr("src.services.local_trial_policy.EVIDENCE_CHECKED_AT", (now - timedelta(hours=1)).isoformat())
    monkeypatch.setattr("src.services.local_trial_policy.EVIDENCE_VALID_UNTIL", (now + timedelta(hours=1)).isoformat())
    monkeypatch.setattr("src.services.drawing_service._upload_root", lambda: str(tmp_path))
    monkeypatch.setattr("src.services.local_trial_storage._upload_root", lambda: str(tmp_path))
    monkeypatch.setattr(settings, "LOCAL_TRIAL_LIVE_ENABLED", False)
    project = Project(id=uuid4(), organization_id=test_organization.id, created_by=test_user.id, name="Synthetic trial")
    async_db_session.add(project)
    await async_db_session.flush()
    floor = Floor(id=uuid4(), project_id=project.id, name="Synthetic floor", elevation=0)
    stream = io.BytesIO()
    Image.new("RGB", (200, 160), "white").save(stream, format="PNG")
    content = stream.getvalue()
    path = tmp_path / "synthetic.png"
    path.write_bytes(content)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="synthetic.png", mime="image/png",
        size_bytes=len(content), page_count=1, path=str(path), content_sha256=hashlib.sha256(content).hexdigest(),
        content_validation_version=CONTENT_VALIDATION_VERSION)
    async_db_session.add_all([floor, drawing])
    await async_db_session.commit()
    return {"project": project, "floor": floor, "drawing": drawing, "path": path,
        "base": f"/api/floors/{floor.id}/local-trial-preparations", "request": {
            "mode": "small", "drawing_id": str(drawing.id), "page": 1, "source_sha256": drawing.content_sha256,
            "regions": [[0.1, 0.2, 0.5, 0.6]], "selection_id": str(uuid4())}}


async def prepare(client, fixture, cookies):
    check = await client.post(f"/api/floors/{fixture['floor'].id}/local-trial-preview", json=fixture["request"], cookies=cookies)
    assert check.status_code == 200, check.text
    response = await client.post(fixture["base"], json={**fixture["request"], "preview_digest": check.json()["preview_digest"]}, cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()


def approval(row):
    return {"generation": row["generation"], "contract_digest": row["contract_digest"],
            "api_subtotal_limit_usd": row["api_subtotal_upper_bound_usd"], "consent": True}


def provider_response(payload):
    return {"model": payload["model"], "stop_reason": "end_turn", "usage": {"input_tokens": 100, "output_tokens": 100},
        "content": [{"type": "text", "text": json.dumps({"classification": "foundation", "warnings": [],
            "observations": [{"text": "F1 600", "bbox_px": [0, 0, 20, 10], "uncertain": False}]})}]}


async def test_http_prepare_retains_exact_crops_with_no_execution_or_consent(client, trial_fixture, auth_cookies, async_db_session):
    before = trial_fixture["path"].read_bytes()
    row = await prepare(client, trial_fixture, auth_cookies)
    assert row["status"] == "prepared" and row["approval_status"] == "missing" and row["live_enabled"] is False
    assert row["planned_call_count"] == 3 and row["api_subtotal_upper_bound_usd"] == "22.83968"
    response = await client.get(row["images"][0]["image_url"], cookies=auth_cookies)
    assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
    image = Image.open(io.BytesIO(response.content))
    assert image.size == (80, 64) and image.getpixel((0, 0)) == (255, 255, 255)
    assert hashlib.sha256(response.content).hexdigest() == row["images"][0]["sha256"]
    assert before == trial_fixture["path"].read_bytes()
    assert await async_db_session.scalar(select(func.count()).select_from(AIBudget)) == 0
    denied = await client.post(trial_fixture["base"] + f"/{row['id']}/approval", json=approval(row), cookies=auth_cookies)
    assert denied.status_code == 409


async def test_new_preparation_permanently_revokes_old_same_selection(client, trial_fixture, auth_cookies):
    first = await prepare(client, trial_fixture, auth_cookies)
    second = await prepare(client, trial_fixture, auth_cookies)
    assert first["id"] != second["id"] and first["contract_digest"] != second["contract_digest"]
    old = await client.get(trial_fixture["base"] + f"/{first['id']}", cookies=auth_cookies)
    assert old.json()["status"] == "revoked" and old.json()["generation"] == 2


@pytest.mark.parametrize("change", ["source", "source_restore", "floor", "floor_restore", "snapshot"])
async def test_original_or_input_change_invalidates_saved_selection(client, trial_fixture, auth_cookies, async_db_session, change):
    row = await prepare(client, trial_fixture, auth_cookies)
    if change.startswith("source"):
        before = trial_fixture["path"].read_bytes()
        trial_fixture["path"].write_bytes(b"x" + before[1:])
        if change == "source_restore":
            trial_fixture["path"].write_bytes(before)
    elif change.startswith("floor"):
        trial_fixture["floor"].elevation = 1
        await async_db_session.commit()
        if change == "floor_restore":
            trial_fixture["floor"].elevation = 0
            await async_db_session.commit()
    else:
        image = trial_fixture["path"].parent / ".local-trials" / row["id"] / "region-0.png"
        image.chmod(0o600)
        image.write_bytes(b"changed")
    response = await client.get(trial_fixture["base"] + f"/{row['id']}", cookies=auth_cookies)
    assert response.json()["status"] == "invalidated", response.text


async def test_approved_flow_queues_worker_preserves_three_independent_calls_and_no_quantity_adoption(
    client, trial_fixture, auth_cookies, async_db_session, monkeypatch,
):
    row = await prepare(client, trial_fixture, auth_cookies)
    monkeypatch.setattr(settings, "LOCAL_TRIAL_LIVE_ENABLED", True)
    monkeypatch.setattr("src.services.local_trial_workflow.resolve_trial_key", AsyncMock(return_value="synthetic-key"))
    monkeypatch.setattr("src.api.local_trial.resolve_trial_key", AsyncMock(return_value="synthetic-key"))
    sent = []
    async def send(payload, key):
        sent.append(deepcopy(payload))
        return provider_response(payload)
    monkeypatch.setattr("src.services.local_trial_workflow.send_trial_http", send)
    approved = await client.post(trial_fixture["base"] + f"/{row['id']}/approval", json=approval(row), cookies=auth_cookies)
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    from unittest.mock import Mock
    queue = Mock()
    monkeypatch.setattr("src.tasks.local_trial_tasks.execute_local_trial.apply_async", queue)
    execute = await client.post(trial_fixture["base"] + f"/{row['id']}/execute",
        json={"generation": 1, "contract_digest": row["contract_digest"]}, cookies=auth_cookies)
    assert execute.status_code == 202, execute.text
    queue.assert_called_once_with(args=[row["id"]], retry=False)
    await async_db_session.rollback()
    factory = async_sessionmaker(async_db_session.bind, expire_on_commit=False)
    from uuid import UUID
    await execute_preparation(factory, UUID(row["id"]))
    await execute_preparation(factory, UUID(row["id"]))
    assert len(sent) == 3
    assert all(len(p["messages"]) == 1 and "F1 600" not in json.dumps(p) for p in sent)
    result = await client.get(trial_fixture["base"] + f"/{row['id']}", cookies=auth_cookies)
    assert result.json()["status"] == "review_ready", result.text
    assert result.json()["result"]["quantity_adoption"] is False
    attempts = (await async_db_session.scalars(select(AIBudgetAttempt))).all()
    assert len(attempts) == 3 and all(a.state == "estimated" for a in attempts)
    assert sum((b.committed for b in (await async_db_session.scalars(select(AIBudget))).all()), Decimal(0)) == Decimal("22.83968")


async def test_timeout_keeps_reservation_and_does_not_retry(client, trial_fixture, auth_cookies, async_db_session, monkeypatch):
    row = await prepare(client, trial_fixture, auth_cookies)
    monkeypatch.setattr(settings, "LOCAL_TRIAL_LIVE_ENABLED", True)
    for target in ("src.api.local_trial.resolve_trial_key", "src.services.local_trial_workflow.resolve_trial_key"):
        monkeypatch.setattr(target, AsyncMock(return_value="synthetic-key"))
    sender = AsyncMock(side_effect=TimeoutError())
    monkeypatch.setattr("src.services.local_trial_workflow.send_trial_http", sender)
    assert (await client.post(trial_fixture["base"] + f"/{row['id']}/approval", json=approval(row), cookies=auth_cookies)).status_code == 200
    from unittest.mock import Mock
    monkeypatch.setattr("src.tasks.local_trial_tasks.execute_local_trial.apply_async", Mock())
    assert (await client.post(trial_fixture["base"] + f"/{row['id']}/execute", json={"generation": 1,
        "contract_digest": row["contract_digest"]}, cookies=auth_cookies)).status_code == 202
    await async_db_session.rollback()
    factory = async_sessionmaker(async_db_session.bind, expire_on_commit=False)
    from uuid import UUID
    await execute_preparation(factory, UUID(row["id"]))
    await execute_preparation(factory, UUID(row["id"]))
    sender.assert_awaited_once()
    state = (await client.get(trial_fixture["base"] + f"/{row['id']}", cookies=auth_cookies)).json()
    assert state["status"] == "unknown"
    attempt = (await async_db_session.scalars(select(AIBudgetAttempt))).one()
    assert attempt.state == "unknown" and attempt.upper_bound == Decimal("10.4096")


async def test_prepare_preview_digest_stale_no_files(client, trial_fixture, auth_cookies):
    response = await client.post(trial_fixture["base"], json={**trial_fixture["request"], "preview_digest": "0" * 64}, cookies=auth_cookies)
    assert response.status_code == 409
    assert not (trial_fixture["path"].parent / ".local-trials").exists()


async def test_displayed_consent_deadline_never_exceeds_policy_evidence_deadline(
    client, trial_fixture, auth_cookies, monkeypatch,
):
    deadline = datetime.now(timezone.utc) + timedelta(minutes=10)
    monkeypatch.setattr("src.services.local_trial_policy.EVIDENCE_VALID_UNTIL", deadline.isoformat())
    row = await prepare(client, trial_fixture, auth_cookies)
    assert datetime.fromisoformat(row["expires_at"]) == deadline


@pytest.mark.parametrize("changed_directory,expected", [("container", "prepared"), ("shared_upload", "invalidated")])
async def test_source_identity_compares_shared_storage_across_container_namespaces(
    client, trial_fixture, auth_cookies, monkeypatch, changed_directory, expected,
):
    from dataclasses import replace
    from src.services.linked_source_snapshot import LinkedSourceSnapshotVerifier
    row = await prepare(client, trial_fixture, auth_cookies)
    capture = LinkedSourceSnapshotVerifier.capture
    async def from_another_namespace(verifier, *args):
        snapshot = await capture(verifier, *args)
        file = snapshot.files[0]
        chain = list(file.directory_identity)
        index = 0 if changed_directory == "container" else len(trial_fixture["path"].parent.parts) - 1
        device, inode, mode = chain[index]
        chain[index] = (device + 1, inode + 1, mode)
        return replace(snapshot, files=(replace(file, directory_identity=tuple(chain)),))
    monkeypatch.setattr(LinkedSourceSnapshotVerifier, "capture", from_another_namespace)
    response = await client.get(trial_fixture["base"] + f"/{row['id']}", cookies=auth_cookies)
    assert response.status_code == 200 and response.json()["status"] == expected


@pytest.mark.parametrize("parent", ["project", "floor", "drawing"])
async def test_deleting_original_scope_keeps_evidence_and_prevents_worker_send(
    client, trial_fixture, auth_cookies, async_db_session, monkeypatch, parent,
):
    from unittest.mock import Mock
    from uuid import UUID
    if parent == "floor":
        async_db_session.add(Floor(id=uuid4(), project_id=trial_fixture["project"].id,
                                  name="Remaining floor", elevation=3))
        await async_db_session.commit()
    row = await prepare(client, trial_fixture, auth_cookies)
    monkeypatch.setattr(settings, "LOCAL_TRIAL_LIVE_ENABLED", True)
    for target in ("src.api.local_trial.resolve_trial_key", "src.services.local_trial_workflow.resolve_trial_key"):
        monkeypatch.setattr(target, AsyncMock(return_value="synthetic-key"))
    sender = AsyncMock()
    monkeypatch.setattr("src.services.local_trial_workflow.send_trial_http", sender)
    monkeypatch.setattr("src.tasks.local_trial_tasks.execute_local_trial.apply_async", Mock())
    assert (await client.post(trial_fixture["base"] + f"/{row['id']}/approval",
                              json=approval(row), cookies=auth_cookies)).status_code == 200
    assert (await client.post(trial_fixture["base"] + f"/{row['id']}/execute",
        json={"generation": row["generation"], "contract_digest": row["contract_digest"]},
        cookies=auth_cookies)).status_code == 202
    paths = {"project": f"/api/projects/{trial_fixture['project'].id}",
             "floor": f"/api/floors/{trial_fixture['floor'].id}",
             "drawing": f"/api/projects/{trial_fixture['project'].id}/drawings/{trial_fixture['drawing'].id}"}
    removed = await client.delete(paths[parent], cookies=auth_cookies)
    assert removed.status_code in {200, 204}, removed.text
    await async_db_session.rollback()
    await execute_preparation(async_sessionmaker(async_db_session.bind, expire_on_commit=False), UUID(row["id"]))
    sender.assert_not_awaited()
    saved = await async_db_session.get(LocalTrialPreparation, UUID(row["id"]), populate_existing=True)
    assert saved is not None and saved.status == "unknown"
    frozen = trial_fixture["path"].parent / ".local-trials" / row["id"] / "source"
    assert hashlib.sha256(frozen.read_bytes()).hexdigest() == row["source_sha256"]
