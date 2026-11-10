"""Independent races at cancellation/transport and durable queue boundaries."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, Mock
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.config import settings
from src.db.models import AIBudgetAttempt, LocalTrialPreparation
from src.services.local_trial_workflow import execute_preparation
from tests.test_local_trial_workflow import trial_fixture, prepare, approval, provider_response


async def queued(client, fixture, cookies, db, monkeypatch):
    row = await prepare(client, fixture, cookies)
    monkeypatch.setattr(settings, "LOCAL_TRIAL_LIVE_ENABLED", True)
    for target in ("src.api.local_trial.resolve_trial_key", "src.services.local_trial_workflow.resolve_trial_key"):
        monkeypatch.setattr(target, AsyncMock(return_value="synthetic-only-key"))
    queue = Mock()
    monkeypatch.setattr("src.tasks.local_trial_tasks.execute_local_trial.apply_async", queue)
    base = fixture["base"] + "/" + row["id"]
    assert (await client.post(base + "/approval", json=approval(row), cookies=cookies)).status_code == 200
    assert (await client.post(base + "/execute", json={"generation": row["generation"],
        "contract_digest": row["contract_digest"]}, cookies=cookies)).status_code == 202
    queue.assert_called_once_with(args=[row["id"]], retry=False)
    await db.rollback()
    return row, base, async_sessionmaker(db.bind, expire_on_commit=False)


async def test_revoke_commits_while_transport_holds_trial_lock_and_prevents_later_calls(
    client, trial_fixture, auth_cookies, async_db_session, monkeypatch,
):
    row, base, factory = await queued(client, trial_fixture, auth_cookies, async_db_session, monkeypatch)
    entered, release = asyncio.Event(), asyncio.Event()
    sent = []
    async def transport(payload, key):
        sent.append(deepcopy(payload))
        entered.set()
        await release.wait()
        return provider_response(payload)
    monkeypatch.setattr("src.services.local_trial_workflow.send_trial_http", transport)
    worker = asyncio.create_task(execute_preparation(factory, UUID(row["id"])))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        # This must commit before the in-flight transport releases its row lock.
        canceled = await asyncio.wait_for(client.post(base + "/revoke",
            json={"generation": row["generation"]}, cookies=auth_cookies), timeout=2)
        assert canceled.status_code == 200 and canceled.json()["status"] == "revoked"
        state = await asyncio.wait_for(client.get(base, cookies=auth_cookies), timeout=2)
        assert state.json()["status"] == "revoked"
    finally:
        release.set()
        await asyncio.wait_for(worker, timeout=5)
    await execute_preparation(factory, UUID(row["id"]))
    assert len(sent) == 1
    await async_db_session.rollback()
    attempts = (await async_db_session.scalars(select(AIBudgetAttempt))).all()
    assert len(attempts) == 1 and attempts[0].state == "estimated"
    assert attempts[0].upper_bound == Decimal("10.4096")


async def test_revoke_during_last_credential_await_prevents_even_first_transport(
    client, trial_fixture, auth_cookies, async_db_session, monkeypatch,
):
    row, base, factory = await queued(client, trial_fixture, auth_cookies, async_db_session, monkeypatch)
    async def resolve(db, organization):
        canceled = await asyncio.wait_for(client.post(base + "/revoke",
            json={"generation": row["generation"]}, cookies=auth_cookies), timeout=2)
        assert canceled.status_code == 200 and canceled.json()["status"] == "revoked"
        return "synthetic-only-key"
    resolver = AsyncMock(side_effect=resolve)
    sender = AsyncMock()
    monkeypatch.setattr("src.services.local_trial_workflow.resolve_trial_key", resolver)
    monkeypatch.setattr("src.services.local_trial_workflow.send_trial_http", sender)
    await asyncio.wait_for(execute_preparation(factory, UUID(row["id"])), timeout=5)
    resolver.assert_awaited_once()
    sender.assert_not_awaited()
    await async_db_session.rollback()
    attempt = (await async_db_session.scalars(select(AIBudgetAttempt))).one()
    assert attempt.state == "unknown" and attempt.upper_bound == Decimal("10.4096")
    assert (await client.get(base, cookies=auth_cookies)).json()["status"] == "revoked"


async def test_parallel_worker_delivery_consumes_only_one_fixed_three_call_plan(
    client, trial_fixture, auth_cookies, async_db_session, monkeypatch,
):
    row, base, factory = await queued(client, trial_fixture, auth_cookies, async_db_session, monkeypatch)
    entered, release = asyncio.Event(), asyncio.Event()
    sent = []
    async def transport(payload, key):
        sent.append(deepcopy(payload))
        if len(sent) == 1:
            entered.set()
            await release.wait()
        return provider_response(payload)
    monkeypatch.setattr("src.services.local_trial_workflow.send_trial_http", transport)
    first = asyncio.create_task(execute_preparation(factory, UUID(row["id"])))
    second = None
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        second = asyncio.create_task(execute_preparation(factory, UUID(row["id"])))
        await asyncio.sleep(0)
    finally:
        release.set()
        await asyncio.wait_for(asyncio.gather(first, *([second] if second else [])), timeout=5)
    await execute_preparation(factory, UUID(row["id"]))
    assert len(sent) == 3
    assert [item["max_tokens"] for item in sent] == [8192, 8192, 2048]
    assert (await client.get(base, cookies=auth_cookies)).json()["status"] == "review_ready"


@pytest.mark.parametrize("queue_age_seconds,worker_started,expected", [
    (0, False, "running"), (301, False, "unknown"), (301, True, "running"),
])
async def test_queue_timeout_is_based_on_dispatch_time_not_image_preparation_time(
    client, trial_fixture, auth_cookies, async_db_session, monkeypatch,
    queue_age_seconds, worker_started, expected,
):
    row, base, factory = await queued(client, trial_fixture, auth_cookies, async_db_session, monkeypatch)
    async with factory() as db, db.begin():
        saved = await db.get(LocalTrialPreparation, UUID(row["id"]))
        now = datetime.now(timezone.utc)
        saved.created_at = now - timedelta(minutes=20)
        saved.queued_at = now - timedelta(seconds=queue_age_seconds)
        saved.worker_started_at = now if worker_started else None
    result = await client.get(base, cookies=auth_cookies)
    assert result.status_code == 200 and result.json()["status"] == expected


async def test_saved_images_and_trial_identity_remain_owner_and_organization_scoped(
    client, trial_fixture, auth_cookies, other_auth_cookies, member_auth_cookies,
):
    row = await prepare(client, trial_fixture, auth_cookies)
    base = trial_fixture["base"] + "/" + row["id"]
    for cookies in (other_auth_cookies, member_auth_cookies):
        assert (await client.get(base, cookies=cookies)).status_code == 404
        assert (await client.get(row["images"][0]["image_url"], cookies=cookies)).status_code == 404
        assert (await client.post(base + "/revoke", json={"generation": 1}, cookies=cookies)).status_code == 404
    assert (await client.get(base, cookies=auth_cookies)).json()["status"] == "prepared"
