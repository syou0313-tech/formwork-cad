"""Independent MLIT contact examples, only against a disposable synthetic DB.

Expected areas are rectangular surface arithmetic from MLIT R5, printed p12,
section 4/2/2/1(2)2. No drawing, account, saved quantity or AI input is used.
Exit 1 means a normative discrepancy, not successful product acceptance.
"""
import asyncio
import json
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.db.models import Base, Floor, Member, Organization, Project
from src.services.calculation_constants import CalculationMode
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

# This URL deliberately cannot select the development DB or use its credentials.
SYNTHETIC_DB = "postgresql+asyncpg://postgres@auditdb:5432/formwork_test_quantity_oracle"


def member(floor_id, name, kind, width, depth, height, x, y, z):
    # Synthetic fixture coordinates; no existing rows or DB triggers are changed.
    return Member(id=uuid4(), floor_id=floor_id, name=name, type=kind,
                  width=width, depth=depth, height=height,
                  pos_x=x, pos_y=y, pos_z=z)


async def run_case(db, org, name, kind, thickness=0.2):
    project = Project(id=uuid4(), name=name, organization_id=org.id,
                      settings={"edge_face_policy": "exclude"})
    db.add(project)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add(floor)
    await db.flush()
    if kind == "beam_slab":
        beam_h = max(0.6, thickness + 0.4)
        first = member(floor.id, "G1", "GIR", 2, 0.3, beam_h, 1, 0, beam_h / 2)
        second = member(floor.id, "S1", "SLB", 2, 1, thickness, 1, 0.65,
                        beam_h - thickness / 2)
        gross = (0.3 + 2 * beam_h) * 2
        contact = 2 * thickness
        expected_second = 2.0
        calc_a = EstimationService._calc_beam
    else:
        # A 300-mm-wide beam abuts the same-width column, without penetration.
        first = member(floor.id, "C1", "COL", 0.3, 0.3, 3, 0, 0, 1.5)
        second = member(floor.id, "G1", "GIR", 2, 0.3, 0.6, 1.15, 0, 2.7)
        gross, contact, expected_second = 3.6, 0.18, 3.0
        calc_a = EstimationService._calc_column
    db.add_all([first, second])
    await db.commit()
    a = calc_a(first, first.width, first.height, first.depth, [second])
    await SpatialCalculationServiceV2.generate_polygons_from_params(db, project.id)
    await SpatialCalculationServiceV2.generate_solids(db, project.id)
    # These fixtures have no volumetric overlap or openings. Initialize net through
    # the product Boolean pipeline, rather than manufacturing an expected net.
    await SpatialCalculationServiceV2.calculate_net_geometries_batch(db, project.id)
    areas, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
        db, project.id, CalculationMode.STANDARD)
    expected = round(gross - contact, 2)
    actual = areas[first.id]
    second_actual = areas[second.id]
    return {
        "case": name, "mode": "standard", "edge_face_policy": "exclude",
        "gross_first_m2": round(gross, 2), "connection_m2": round(contact, 2),
        "expected_first_m2": expected, "formula_a_first_m2": round(a.net_area, 2),
        "geometry_b_first_m2": actual, "expected_second_m2": expected_second,
        "geometry_b_second_m2": second_actual,
        "expected_total_m2": round(expected + expected_second, 2),
        "geometry_b_total_m2": round(actual + second_actual, 2),
        "formula_a_has_error": a.has_error,
        "recorded_first_contact_count": len(breakdown[str(first.id)]["contacts"]),
        "passed": (not a.has_error and abs(a.net_area - expected) < 1e-8
                   and abs(actual - expected) < 1e-8
                   and abs(second_actual - expected_second) < 1e-8),
    }


async def main():
    engine = create_async_engine(SYNTHETIC_DB)
    try:
        async with engine.begin() as conn:
            dbname = (await conn.execute(text("SELECT current_database()"))).scalar_one()
            if dbname != "formwork_test_quantity_oracle":
                raise RuntimeError("Disposable DB guard failed")
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis_sfcgal"))
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            org = Organization(id=uuid4(), name="Synthetic normative probe", slug=str(uuid4()))
            db.add(org)
            await db.commit()
            cases = [
                await run_case(db, org, "beam_slab_small_contact", "beam_slab", 0.2),
                await run_case(db, org, "beam_slab_large_contact", "beam_slab", 0.6),
                await run_case(db, org, "equal_width_column_beam", "column_beam"),
            ]
        result = {
            "checked_at": datetime.now(timezone.utc).isoformat(), "synthetic": True,
            "source": "https://www.mlit.go.jp/common/001178206.pdf",
            "source_printed_page": 12, "source_clause": "4/2/2/1(2)2",
            "scope": "Three axis-aligned adjoining solids; not an AI accuracy benchmark",
            "cases": cases, "passed": all(c["passed"] for c in cases),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["passed"] else 1
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
