"""Synthetic-only helpers mounted into disposable acceptance containers."""
import asyncio
import base64
import hashlib
import io
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

PROOF = Path("/proof")


async def seed():
    from PIL import Image, ImageDraw
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from src.config import settings
    from src.core.security import create_access_token, get_password_hash
    from src.db.models import Organization, User, Project, Floor, Drawing
    from src.services.drawing_service import CONTENT_VALIDATION_VERSION
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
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
        org = Organization(id=UUID(os.environ["LOCAL_TRIAL_ENV_ORGANIZATION_ID"]),
                           name="Synthetic CAD acceptance", slug="synthetic-cad-acceptance")
        db.add(org)
        await db.flush()
        user = User(id=uuid4(), organization_id=org.id, email="synthetic@example.invalid",
                    hashed_password=get_password_hash("synthetic-test-password"), role="owner", is_active=True)
        db.add(user)
        await db.flush()
        project = Project(id=uuid4(), organization_id=org.id, created_by=user.id, name="合成図面の局所試験")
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


def worker():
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
    # The production sender, request serialization and result validation still run.
    # Only the external transport is replaced; the Docker network also has no egress.
    httpx.AsyncHTTPTransport = transport
    celery_app.worker_main(["worker", "--pool=solo", "--concurrency=1", "--loglevel=WARNING",
                           "--without-gossip", "--without-mingle", "--without-heartbeat"])


async def inspect_trial(trial_id):
    from sqlalchemy import select, func
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from src.config import settings
    from src.db.models import AIBudget, AIBudgetAttempt, LocalTrialPreparation, Member
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        row = await db.get(LocalTrialPreparation, UUID(trial_id))
        budgets = (await db.scalars(select(AIBudget).where(AIBudget.trial_id == row.id))).all()
        attempts = (await db.scalars(select(AIBudgetAttempt).where(
            AIBudgetAttempt.budget_id.in_([item.id for item in budgets])))).all()
        assert row.status == "review_ready" and len(attempts) == len(row.manifest["calls"])
        assert all(item.state == "estimated" for item in attempts)
        assert await db.scalar(select(func.count()).select_from(Member)) == 0
        return dict(status=row.status, attempt_count=len(attempts),
                    attempt_states=[item.state for item in attempts],
                    committed_usd=str(sum(item.committed for item in budgets)),
                    quantity_adoption=row.result["quantity_adoption"], member_count=0,
                    payload_digests=[item["payload_sha256"] for item in row.manifest["calls"]])


if __name__ == "__main__":
    import sys
    if sys.argv[1] == "seed":
        asyncio.run(seed())
    elif sys.argv[1] == "worker":
        worker()
    elif sys.argv[1] == "inspect":
        print(json.dumps(asyncio.run(inspect_trial(sys.argv[2]))))
    elif sys.argv[1] == "replay":
        from src.tasks.local_trial_tasks import execute_local_trial
        execute_local_trial.apply_async(args=[sys.argv[2]], retry=False)
    else:
        raise SystemExit("unknown synthetic command")
