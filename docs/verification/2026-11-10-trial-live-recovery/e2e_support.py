"""Synthetic-only helpers mounted into the disposable fwrecov-e2e containers.

Derived from ../2026-11-10-trial-workflow/acceptance_support.py (left untouched).
Differences: the worker for the local-trial phase uses the prefork pool (concurrency 2)
instead of solo, the provider key is a synthetic organization setting in the disposable
DB (environment AI keys stay empty), and publish helpers for tasks without an HTTP entry.
"""
import asyncio
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import sys
from uuid import UUID, uuid4

PROOF = Path("/proof")


def _engine():
    from sqlalchemy.ext.asyncio import create_async_engine
    from src.config import settings
    return create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"), echo=False)


async def seed():
    from PIL import Image, ImageDraw
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from src.core.security import create_access_token, get_password_hash
    from src.db.models import Organization, User, Project, Floor, Drawing
    from src.services.drawing_service import CONTENT_VALIDATION_VERSION
    engine = _engine()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    picture = Image.new("RGB", (800, 600), "white")
    draw = ImageDraw.Draw(picture)
    draw.rectangle((60, 90, 540, 450), outline="black", width=4)
    draw.text((120, 140), "F1 600 x 600", fill="black", font_size=28)
    blob = io.BytesIO()
    picture.save(blob, format="PNG")
    content = blob.getvalue()
    source = Path("/app/uploads/synthetic.png")
    source.write_bytes(content)
    async with factory() as db, db.begin():
        org = Organization(id=uuid4(), name="Synthetic recovery e2e", slug="synthetic-recovery-e2e")
        db.add(org)
        await db.flush()
        user = User(id=uuid4(), organization_id=org.id, email="synthetic@example.invalid",
                    hashed_password=get_password_hash("synthetic-test-password"), role="owner", is_active=True)
        db.add(user)
        await db.flush()
        project = Project(id=uuid4(), organization_id=org.id, created_by=user.id, name="合成案件 復旧E2E")
        db.add(project)
        await db.flush()
        floor = Floor(id=uuid4(), project_id=project.id, name="合成階", elevation=0)
        drawing = Drawing(id=uuid4(), project_id=project.id, filename="synthetic.png", mime="image/png",
            size_bytes=len(content), page_count=1, path=str(source),
            content_sha256=hashlib.sha256(content).hexdigest(), content_validation_version=CONTENT_VALIDATION_VERSION)
        db.add_all([floor, drawing])
        fixture = dict(organization_id=str(org.id), actor_id=str(user.id), project_id=str(project.id),
            floor_id=str(floor.id), drawing_id=str(drawing.id), source_sha256=drawing.content_sha256,
            cookies={"access_token": create_access_token(user.id, org.id, user.role)})
    destination = PROOF / "fixture-private.json"
    destination.write_text(json.dumps(fixture))
    destination.chmod(0o600)
    await engine.dispose()


async def seed_org_key():
    """Synthetic, non-functional provider key as an organization setting (disposable DB only)."""
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from src.services.settings_service import SettingsService
    fixture = json.loads((PROOF / "fixture-private.json").read_text())
    engine = _engine()
    async with async_sessionmaker(engine, expire_on_commit=False)() as db, db.begin():
        await SettingsService.set_secret(db, UUID(fixture["organization_id"]), "anthropic_api_key",
                                         "synthetic-transport-only", UUID(fixture["actor_id"]))
    await engine.dispose()


def worker_synthetic_prefork():
    import httpx
    from src.celery_app import celery_app

    async def synthetic_response(request):
        assert str(request.url) == "https://api.anthropic.com/v1/messages" and request.method == "POST"
        body = json.loads(request.content)
        assert body["service_tier"] == "standard_only" and body["inference_geo"] == "global"
        assert len(body["messages"]) == 1 and len(body["messages"][0]["content"]) == 2
        image = body["messages"][0]["content"][0]
        assert image["transformations"] == {"oversized_image": "error"}
        png = base64.b64decode(image["source"]["data"], validate=True)
        record = {"endpoint": str(request.url), "model": body["model"], "max_tokens": body["max_tokens"],
                  "pid": os.getpid(), "ppid": os.getppid(),
                  "image_sha256": hashlib.sha256(png).hexdigest(),
                  "payload_sha256": hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode()).hexdigest()}
        with (PROOF / "requests.jsonl").open("a") as stream:
            stream.write(json.dumps(record) + "\n")
        result = {"classification": "foundation", "warnings": [],
                  "observations": [{"text": "F1 600 x 600", "bbox_px": [0, 0, 40, 20], "uncertain": False}]}
        return httpx.Response(200, json={"model": body["model"], "stop_reason": "end_turn",
            "usage": {"input_tokens": 256, "output_tokens": 128, "service_tier": "standard", "inference_geo": "global"},
            "content": [{"type": "text", "text": json.dumps(result)}]})

    def transport(*args, **kwargs):
        assert not args and kwargs == {"retries": 0}
        return httpx.MockTransport(synthetic_response)
    # Only the external transport is replaced (inherited by the forked pool children);
    # the Docker network is --internal and has no egress either.
    httpx.AsyncHTTPTransport = transport
    celery_app.worker_main(["worker", "--pool=prefork", "--concurrency=2", "--loglevel=INFO"])


async def inspect_trial(trial_id):
    from sqlalchemy import select, func
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from src.db.models import AIBudget, AIBudgetAttempt, LocalTrialPreparation, Member
    engine = _engine()
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        row = await db.get(LocalTrialPreparation, UUID(trial_id))
        budgets = (await db.scalars(select(AIBudget).where(AIBudget.trial_id == row.id))).all()
        attempts = (await db.scalars(select(AIBudgetAttempt).where(
            AIBudgetAttempt.budget_id.in_([item.id for item in budgets])))).all()
        return dict(status=row.status, attempt_count=len(attempts), manifest_calls=len(row.manifest["calls"]),
                    attempt_states=[item.state for item in attempts],
                    committed_usd=str(sum(item.committed for item in budgets)),
                    quantity_adoption=row.result["quantity_adoption"] if row.result else None,
                    member_count=await db.scalar(select(func.count()).select_from(Member)),
                    payload_digests=[item["payload_sha256"] for item in row.manifest["calls"]])


def publish_export(project_id):
    """Known pre-existing defect: this task has no HTTP caller and its body references
    attributes that do not exist in the source. Published only to observe that a failing
    registered task does not take the prefork pool down. Reading the result must not raise here."""
    from src.tasks.calculation_tasks import export_project_excel
    handle = export_project_excel.apply_async(args=[project_id, "/tmp/fwrecov-e2e-export.xlsx"])
    out = {"task": "export_project_excel", "celery_task_id": handle.id}
    try:
        out["return"] = handle.get(timeout=90, disable_sync_subtasks=False)
    except Exception as exc:  # noqa: BLE001 - the failure itself is the evidence
        out["exception_type"] = type(exc).__name__
        out["exception"] = str(exc)[:300]
    try:
        out["state"] = handle.state
    except Exception as exc:  # noqa: BLE001
        out["state_read_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    print(json.dumps(out, ensure_ascii=False))


def publish_trial_noop():
    from src.tasks.local_trial_tasks import execute_local_trial
    handle = execute_local_trial.apply_async(args=[str(uuid4())], retry=False)
    print(json.dumps({"task": "local_trial.execute", "celery_task_id": handle.id}))


def replay(trial_id):
    from src.tasks.local_trial_tasks import execute_local_trial
    execute_local_trial.apply_async(args=[trial_id], retry=False)


def versions():
    from importlib.metadata import version
    print(json.dumps({name: version(name) for name in
                      ("celery", "kombu", "billiard", "amqp", "redis", "vine", "sqlalchemy", "asyncpg", "fastapi")}))


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "seed":
        asyncio.run(seed())
    elif command == "seed-org-key":
        asyncio.run(seed_org_key())
    elif command == "worker-synthetic-prefork":
        worker_synthetic_prefork()
    elif command == "inspect":
        print(json.dumps(asyncio.run(inspect_trial(sys.argv[2]))))
    elif command == "publish-export":
        publish_export(sys.argv[2])
    elif command == "publish-trial-noop":
        publish_trial_noop()
    elif command == "replay":
        replay(sys.argv[2])
    elif command == "versions":
        versions()
    else:
        raise SystemExit("unknown synthetic command")
