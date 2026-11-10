"""Synthetic-only helpers mounted into the disposable fwrecov-import-* containers.

Used by run_mock_import_e2e.py. Nothing here talks to a real AI provider:
- "seed" / "seed-org-key" write synthetic rows into the disposable DB only.
- "make-pdf" draws a 4-page synthetic PDF with reportlab (no customer drawing).
- "worker-synthetic-prefork" starts the same Celery app on the prefork pool (concurrency 2)
  after replacing the outbound httpx transport with an in-process synthetic responder.
  The Docker network is --internal as well, so there is no egress even without the replacement.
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
# Page marker: a filled square in the top-left corner whose gray level identifies the page.
MARKER_LEVELS = {1: 40, 2: 100, 3: 160, 4: 220}
PAGE_KIND = {1: "SCHEDULE", 2: "FLOOR_PLAN", 3: "FLOOR_PLAN", 4: "COVER_OR_NOTES"}
PAGE_TITLE = {1: "SYNTHETIC SCHEDULE", 2: "SYNTHETIC 1F PLAN", 3: "SYNTHETIC 2F PLAN", 4: "SYNTHETIC COVER"}
PAGE_FLOOR = {1: None, 2: "1F", 3: "2F", 4: None}


def _engine():
    from sqlalchemy.ext.asyncio import create_async_engine
    from src.config import settings
    return create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"), echo=False)


async def seed():
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from src.core.security import create_access_token, get_password_hash
    from src.db.models import Organization, User, Project, Floor
    engine = _engine()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db, db.begin():
        org = Organization(id=uuid4(), name="Synthetic import e2e", slug="synthetic-import-e2e")
        db.add(org)
        await db.flush()
        user = User(id=uuid4(), organization_id=org.id, email="synthetic-import@example.invalid",
                    hashed_password=get_password_hash("synthetic-test-password"), role="owner", is_active=True)
        db.add(user)
        await db.flush()
        project_a = Project(id=uuid4(), organization_id=org.id, created_by=user.id, name="synthetic import A")
        project_b = Project(id=uuid4(), organization_id=org.id, created_by=user.id, name="synthetic import B")
        db.add_all([project_a, project_b])
        await db.flush()
        floor_a = Floor(id=uuid4(), project_id=project_a.id, name="1F", elevation=0)
        floor_b1 = Floor(id=uuid4(), project_id=project_b.id, name="1F", elevation=0)
        floor_b2 = Floor(id=uuid4(), project_id=project_b.id, name="2F", elevation=3.5)
        db.add_all([floor_a, floor_b1, floor_b2])
        fixture = dict(organization_id=str(org.id), actor_id=str(user.id),
                       project_a=str(project_a.id), floor_a=str(floor_a.id),
                       project_b=str(project_b.id), floor_b1=str(floor_b1.id), floor_b2=str(floor_b2.id),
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
        await SettingsService.set_secret(db, UUID(fixture["organization_id"]), SettingsService.ai_setting_keys()[0],
                                         "synthetic-transport-only", UUID(fixture["actor_id"]))
    await engine.dispose()
    print(json.dumps({"setting_key": SettingsService.ai_setting_keys()[0]}))


def make_pdf():
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas
    width, height = landscape(A4)
    blob = io.BytesIO()
    pdf = canvas.Canvas(blob, pagesize=(width, height))
    for page in (1, 2, 3, 4):
        level = MARKER_LEVELS[page] / 255
        pdf.setFillColorRGB(level, level, level)
        pdf.rect(0, height * 0.88, width * 0.12, height * 0.12, stroke=0, fill=1)
        pdf.setFillColorRGB(0, 0, 0)
        pdf.setFont("Helvetica", 16)
        pdf.drawString(width * 0.2, height * 0.93, PAGE_TITLE[page])
        if PAGE_KIND[page] == "FLOOR_PLAN":
            x0, y0, x1, y1 = width * 0.27, height * 0.35, width * 0.73, height * 0.75
            pdf.setLineWidth(1)
            pdf.rect(x0, y0, x1 - x0, y1 - y0, stroke=1, fill=0)
            for x, label in ((x0, "X1"), (x1, "X2")):
                pdf.drawString(x - 8, y0 - 24, label)
            for y, label in ((y0, "Y1"), (y1, "Y2")):
                pdf.drawString(x0 - 40, y - 5, label)
            pdf.drawString((x0 + x1) / 2 - 20, y0 - 44, "7000")
            pdf.drawString(x0 - 80, (y0 + y1) / 2, "6000")
            for x, y, name in ((x1, y0, "C1"), (x0, y0, "C2"), (x1, y1, "C3"), (x0, y1, "C4")):
                pdf.rect(x - 8, y - 8, 16, 16, stroke=1, fill=0)
                pdf.drawString(x + 12, y + 12, name)
            pdf.drawString((x0 + x1) / 2, y0 + 6, "G1")
            pdf.drawString((x0 + x1) / 2, y1 + 6, "G2")
            pdf.drawString((x0 + x1) / 2, (y0 + y1) / 2, "S1 t=150  W1 t=180")
        elif PAGE_KIND[page] == "SCHEDULE":
            for row, line in enumerate(("C1  600 x 600", "C2  600 x 600", "C3  600 x 600", "C4  600 x 600",
                                        "G1  300 x 800", "G2  300 x 800", "W1  t=180", "S1  t=150")):
                pdf.drawString(width * 0.2, height * 0.8 - row * 26, line)
        else:
            pdf.drawString(width * 0.2, height * 0.6, "SYNTHETIC DOCUMENT - NO CUSTOMER CONTENT")
        pdf.showPage()
    pdf.save()
    content = blob.getvalue()
    (PROOF / "synthetic-4p.pdf").write_bytes(content)
    print(json.dumps({"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(), "pages": 4}))


def _page_from_image(data: bytes):
    from PIL import Image
    with Image.open(io.BytesIO(data)) as image:
        gray = image.convert("L")
        size = gray.size
        value = gray.getpixel((int(size[0] * 0.06), int(size[1] * 0.06)))
    page = min(MARKER_LEVELS, key=lambda key: abs(MARKER_LEVELS[key] - value))
    return page, value, size


def _layout_answer(page: int) -> dict:
    from src.services.ai_vision_service import AIVisionService
    if PAGE_KIND[page] != "FLOOR_PLAN":
        return {"members": [], "building_dimensions": {"width": 0, "depth": 0},
                "page_type": PAGE_KIND[page], "page_type_reason": "synthetic: not a plan page"}
    answer = AIVisionService.mock_extraction(None)
    answer.pop("success", None)
    answer["page_type"] = "FLOOR_PLAN"
    answer["building_dimensions"]["grid_labels_x"] = [{"label": "X1", "position": 0.0}, {"label": "X2", "position": 7.0}]
    answer["building_dimensions"]["grid_labels_y"] = [{"label": "Y1", "position": 0.0}, {"label": "Y2", "position": 6.0}]
    return answer


def _schedule_answer() -> dict:
    rows = [("C1", "COL", 600, 600, "600x600"), ("C2", "COL", 600, 600, "600x600"),
            ("C3", "COL", 600, 600, "600x600"), ("C4", "COL", 600, 600, "600x600"),
            ("G1", "GIR", 300, 800, "300x800"), ("G2", "GIR", 300, 800, "300x800"),
            ("W1", "WAL", 180, None, "t=180"), ("S1", "SLB", 150, None, "t=150")]
    return {"schedules": [dict(symbol=s, member_type=t, width_mm=w, depth_mm=d, remarks=r, confidence=0.9)
                          for s, t, w, d, r in rows]}


def worker_synthetic_prefork():
    import httpx
    from src.celery_app import celery_app

    async def synthetic_response(request):
        assert str(request.url) == "https://api.anthropic.com/v1/messages" and request.method == "POST"
        body = json.loads(request.content)
        content = body["messages"][0]["content"]
        source = content[0]["source"]
        raw = base64.b64decode(source["data"], validate=True)
        page, marker_value, size = _page_from_image(raw)
        system = body.get("system") or ""
        if "どの種類のページか" in system:
            kind = "classify_page"
            answer = {"page_type": PAGE_KIND[page], "title": PAGE_TITLE[page],
                      "floor_label": PAGE_FLOOR[page], "confidence": 0.9}
        elif "断面リスト" in system and "対応表" in system:
            kind = "extract_member_schedule"
            answer = _schedule_answer()
        elif "アンカー基準方式" in system:
            kind = "extract_anchor_layout"
            answer = _layout_answer(page)
        else:
            kind = "unknown"
            answer = {}
        output_config = body.get("output_config") or {}
        text_prompt = content[-1].get("text", "")
        record = {
            "kind": kind, "page_detected": page, "marker_value": marker_value, "image_size": list(size),
            "endpoint": str(request.url), "pid": os.getpid(), "ppid": os.getppid(),
            "header_names": sorted(name for name in request.headers.keys()
                                   if name.startswith(("x-", "anthropic")) or name == "content-type"),
            "anthropic_version": request.headers.get("anthropic-version"),
            "api_key_is_synthetic": request.headers.get("x-api-key") == "synthetic-transport-only",
            "top_level_keys": sorted(body.keys()), "model": body.get("model"),
            "max_tokens": body.get("max_tokens"), "stream": body.get("stream"),
            "output_config_keys": sorted(output_config.keys()), "effort": output_config.get("effort"),
            "format_type": (output_config.get("format") or {}).get("type"),
            "format_schema_sha256": hashlib.sha256(json.dumps((output_config.get("format") or {}).get("schema"),
                                                              sort_keys=True).encode()).hexdigest()
            if output_config.get("format") else None,
            "schema_embedded_in_prompt": "このJSON Schemaに従ってください" in text_prompt,
            "content_block_types": [block.get("type") for block in content],
            "media_type": source.get("media_type"), "image_bytes": len(raw),
            "system_chars": len(system), "user_text_chars": len(text_prompt),
            "pdf_text_evidence_in_prompt": "PDF埋込文字候補" in text_prompt,
            "payload_sha256": hashlib.sha256(request.content).hexdigest(),
        }
        with (PROOF / "requests.jsonl").open("a") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        text = json.dumps(answer, ensure_ascii=False)
        half = len(text) // 2
        events = [
            {"type": "message_start", "message": {"model": body.get("model"), "role": "assistant", "content": []}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text[:half]}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text[half:]}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}},
            {"type": "message_stop"},
        ]
        stream_body = "".join(f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                              for event in events)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=stream_body.encode())

    original_client = httpx.AsyncClient

    class SyntheticAsyncClient(original_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(synthetic_response)
            kwargs.pop("mounts", None)
            kwargs["trust_env"] = False
            super().__init__(*args, **kwargs)

    def refuse(*args, **kwargs):
        raise RuntimeError("real HTTP transport is disabled in the synthetic worker")

    # Only the outbound transport is replaced (inherited by the forked pool children).
    httpx.AsyncClient = SyntheticAsyncClient
    httpx.AsyncHTTPTransport = refuse
    httpx.HTTPTransport = refuse
    import httpx._client as client_module
    client_module.AsyncHTTPTransport = refuse
    client_module.HTTPTransport = refuse
    celery_app.worker_main(["worker", "--pool=prefork", "--concurrency=2", "--loglevel=INFO"])


def versions():
    from importlib.metadata import version
    print(json.dumps({name: version(name) for name in
                      ("celery", "kombu", "billiard", "amqp", "redis", "vine", "sqlalchemy", "asyncpg",
                       "fastapi", "httpx", "reportlab", "pdf2image", "pillow")}))


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "seed":
        asyncio.run(seed())
    elif command == "seed-org-key":
        asyncio.run(seed_org_key())
    elif command == "make-pdf":
        make_pdf()
    elif command == "worker-synthetic-prefork":
        worker_synthetic_prefork()
    elif command == "versions":
        versions()
    else:
        raise SystemExit("unknown synthetic command")
