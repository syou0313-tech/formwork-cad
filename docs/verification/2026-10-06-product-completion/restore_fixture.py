"""Synthetic-only seed and restore comparison; run in the isolated backend image."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
from pathlib import Path
from uuid import UUID

from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.db.models import (
    CalculationReason, Drawing, Floor, Member, Organization, Project, User,
)
from src.services.drawing_service import DrawingService

DATABASES = {
    "source": "formwork_restore_source_20261006",
    "target": "formwork_restore_target_20261006",
}
PROJECT = UUID("00000000-0000-4000-a000-000000006601")
FLOOR = UUID("00000000-0000-4000-a000-000000006602")
ORG = UUID("00000000-0000-4000-a000-000000006603")
USER = UUID("00000000-0000-4000-a000-000000006604")
TABLES = (
    "projects", "floors", "members", "grids", "drawings",
    "calculation_reasons", "snapshots", "operation_logs", "alembic_version",
)


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def drawing_bytes() -> list[tuple[str, bytes]]:
    pdf = io.BytesIO()
    document = canvas.Canvas(pdf, pagesize=(320, 240), invariant=1)
    for page in (1, 2):
        document.drawString(24, 215, f"SYNTHETIC RESTORE FIXTURE - PAGE {page}")
        document.rect(40, 50, 160, 110)
        document.drawString(40, 32, "C1: 0.5m x 0.5m x 3.0m; NOT A REAL DRAWING")
        document.showPage()
    document.save()
    png = io.BytesIO()
    drawing = Image.new("RGB", (320, 240), "white")
    pen = ImageDraw.Draw(drawing)
    pen.rectangle((40, 50, 200, 160), outline="black", width=3)
    pen.text((15, 15), "SYNTHETIC RESTORE - NOT A REAL DRAWING", fill="black")
    drawing.save(png, format="PNG")
    return [("synthetic-restore.pdf", pdf.getvalue()), ("synthetic-restore.png", png.getvalue())]


async def seed(db) -> None:
    count = (await db.execute(text("SELECT count(*) FROM projects"))).scalar_one()
    if count > 1:
        raise RuntimeError("Seed requires an empty disposable source database")
    if count == 0:
        org = Organization(id=ORG, name="Synthetic restore organization", slug="synthetic-restore-20261006")
        user = User(id=USER, organization_id=ORG, email="synthetic-restore@example.invalid",
                    hashed_password="!synthetic-no-login", full_name="Synthetic restore operator",
                    role="admin", is_active=False)
        project = Project(id=PROJECT, organization_id=ORG, created_by=USER,
                          name="SYNTHETIC_RESTORE_20261006", quantity_basis="design",
                          settings={"status": "draft", "safety_factor": 1.0})
        db.add(org)
        await db.flush()
        db.add(user)
        await db.flush()
        db.add(project)
        await db.flush()
        db.add(Floor(id=FLOOR, project_id=PROJECT, name="1F", elevation=0, story_height=3.5))
        await db.commit()
    else:
        project = await db.get(Project, PROJECT)
        user = await db.get(User, USER)
        assert project and project.name == "SYNTHETIC_RESTORE_20261006"
        assert project.organization_id == ORG and project.created_by == USER and user and not user.is_active
        for table in ("drawings", "members", "snapshots"):
            assert (await db.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one() == 0
    drawings = []
    for name, content in drawing_bytes():
        drawings.append(await DrawingService.save_upload(db, PROJECT, name, content))
    for index, (kind, quantity, manual) in enumerate([
        ("COL", 6.0, False), ("BEM", 4.2, False), ("FND", 4.321, True),
    ]):
        member = Member(
            id=UUID(f"00000000-0000-4000-a000-00000000661{index}"), floor_id=FLOOR,
            type=kind, name=f"SYNTHETIC-{kind}", width=0.5, depth=0.5, height=3,
            offset_x=index * 3, offset_y=0, offset_z=0,
            formwork_area=quantity, formwork_area_sfcgal=quantity,
            concrete_volume=0.75, solid_volume=0.75, is_locked=manual,
            source_drawing_id=drawings[index % 2].id, source_page=1,
            source_bbox=[0.1, 0.2, 0.7, 0.8], confidence_score=1.0,
        )
        db.add(member)
        await db.flush()
        db.add(CalculationReason(
            project_id=PROJECT, member_id=member.id, calculation_type="formwork",
            rule_applied="SYNTHETIC_RESTORE_FIXTURE_NOT_A_CALCULATION_ORACLE",
            input_values={"fixture": True, "saved_before_approval": quantity,
                          "bottom_formwork": {"area_m2": 0.25, "source": "synthetic-fixture"}},
            output_value=quantity, reasoning="復元保持だけを検査する合成数量。精度判定用の正解ではない。",
        ))
    await db.commit()
    # Use the current approval path, without a login or an external HTTP request.
    from src.api.projects import ApproveRequest, approve_project
    approved = await approve_project(
        project_id=PROJECT, request=ApproveRequest(safety_factor=1.1, comment="Synthetic restore acceptance"),
        db=db, current_user=user, org_id=ORG,
    )
    assert approved["status"] == "approved" and approved["locked_member_count"] == 3


async def snapshot(db) -> dict:
    projects = (await db.execute(text("SELECT id, settings FROM projects"))).all()
    assert len(projects) == 1 and projects[0].id == PROJECT
    assert projects[0].settings["status"] == "approved"
    tables = {}
    for table in TABLES:  # Constant allowlist: never inspect auth/credential tables.
        rows = (await db.execute(text(f"SELECT to_jsonb(t) FROM {table} AS t"))).scalars().all()
        rows = sorted(rows, key=lambda row: canonical(row))
        tables[table] = {"count": len(rows), "sha256": sha256(canonical(rows))}
    rows = (await db.execute(text(
        "SELECT id::text, formwork_area, formwork_area_sfcgal, concrete_volume, "
        "is_locked, is_locked_by_approval, pre_approval_formwork_area, "
        "pre_approval_formwork_area_sfcgal, source_drawing_id::text, source_page, source_bbox "
        "FROM members ORDER BY id"
    ))).mappings().all()
    assert len(rows) == 3 and sum(row["is_locked"] for row in rows) == 1
    assert all(row["is_locked_by_approval"] for row in rows)
    assert tables["snapshots"]["count"] == 1 and tables["calculation_reasons"]["count"] == 3
    drawings = (await db.execute(select(Drawing).order_by(Drawing.filename))).scalars().all()
    files, pages = [], []
    for drawing in drawings:
        path = Path(drawing.path)
        assert path.is_relative_to(Path("/app/uploads/drawings"))
        content = path.read_bytes()
        assert sha256(content) == drawing.content_sha256
        files.append({"path": str(path.relative_to("/app/uploads")), "sha256": sha256(content)})
        for page in range(1, drawing.page_count + 1):
            png = DrawingService.page_png(drawing, page, content=content)
            assert png.startswith(b"\x89PNG\r\n\x1a\n")
            pages.append({"drawing_id": str(drawing.id), "page": page, "sha256": sha256(png)})
    assert len(files) == 2 and len(pages) == 3
    return {"tables": tables, "members": [dict(row) for row in rows],
            "files": files, "page_images": pages, "approval_status": "approved"}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("seed", "snapshot"))
    parser.add_argument("side", choices=tuple(DATABASES))
    args = parser.parse_args()
    name = DATABASES[args.side]
    if args.phase == "seed" and args.side != "source":
        raise RuntimeError("Only the disposable source may be seeded")
    engine = create_async_engine(f"postgresql+asyncpg://postgres@auditdb:5432/{name}")
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            actual = (await db.execute(text("SELECT current_database()"))).scalar_one()
            if actual != name:
                raise RuntimeError("Disposable database identity mismatch")
            if args.phase == "seed":
                await seed(db)
            result = await snapshot(db)
            destination = Path("/evidence") / f"restore-{args.side}.json"
            destination.write_bytes(canonical(result) + b"\n")
            print(json.dumps({"side": args.side, "snapshot_sha256": sha256(canonical(result)),
                              "members": 3, "original_files": 2, "page_images": 3, "approved": True}))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
