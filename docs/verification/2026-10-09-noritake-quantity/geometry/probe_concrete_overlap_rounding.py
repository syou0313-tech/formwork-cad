"""Independent decimal boundary probe; dedicated synthetic DB only, no source mutations."""
import asyncio
import hashlib
import json
import time
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.db.models import Base, Floor, Member, Organization, Project
from src.services.estimation_service import EstimationService
from src.services.quantity_read_service import QuantityReadService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

DB_URL = 'postgresql+asyncpg://postgres@formwork-noritake-1009-db:5432/formwork_test_rounding'
REPO = Path('/repo')
SOURCE_FILES = [
    'backend/src/services/estimation_service.py',
    'backend/src/services/calculation_service.py',
    'backend/src/services/quantity_read_service.py',
    'backend/src/services/spatial_calculation_service_v2.py',
    'backend/src/db/queries/spatial_queries.py',
    'backend/src/db/geometry_hash.py',
]


def source_hashes():
    return {name: hashlib.sha256((REPO / name).read_bytes()).hexdigest() for name in SOURCE_FILES}


async def main():
    started = time.monotonic()
    before = source_hashes()
    exact = Decimal('.51') * Decimal('1') * Decimal('.35')
    displayed = exact.quantize(Decimal('.001'), rounding=ROUND_HALF_UP)
    engine = create_async_engine(DB_URL, connect_args={'server_settings': {'statement_timeout': '60000'}})
    out = {'started_at_utc': datetime.now(timezone.utc).isoformat(),
           'synthetic_only': True, 'database': 'formwork_test_rounding',
           'expected': {'formula': '.51 * 1 * .35', 'exact_m3': str(exact), 'display_m3': str(displayed)},
           'source_before': before}
    try:
        async with engine.begin() as conn:
            assert (await conn.execute(text('SELECT current_database()'))).scalar_one() == 'formwork_test_rounding'
            await conn.execute(text('CREATE EXTENSION IF NOT EXISTS postgis'))
            await conn.execute(text('CREATE EXTENSION IF NOT EXISTS postgis_sfcgal'))
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            org = Organization(id=uuid4(), name='Synthetic volume rounding', slug=str(uuid4()))
            project = Project(id=uuid4(), name='Overlap volume boundary', organization_id=org.id,
                              quantity_basis='shop', settings={'edge_face_policy': 'exclude'})
            floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
            wall = Member(id=uuid4(), floor_id=floor.id, type='WAL', name='rounding wall',
                          width=1.51, depth=1, height=.35, pos_x=18.945, pos_y=.5, pos_z=.175)
            column = Member(id=uuid4(), floor_id=floor.id, type='COL', name='overlap column',
                            width=1, depth=1, height=.35, pos_x=18.69, pos_y=.5, pos_z=.175)
            db.add_all([org, project, floor, wall, column])
            await db.commit()
            pid, mid = project.id, wall.id
            await Spatial.generate_polygons_from_params(db, pid)
            out['pipeline'] = await Spatial.run_optimized_pipeline(db, pid, force_recalc=True)
            out['after_geometry'] = dict((await db.execute(text('''
                SELECT ST_Volume(solid_geometry) AS gross_volume_m3,
                       ST_Volume(net_geometry) AS net_volume_m3,
                       ST_AsText(geometry,17) AS plan_wkt,
                       ARRAY[ST_XMin(net_geometry),ST_YMin(net_geometry),ST_ZMin(net_geometry),
                             ST_XMax(net_geometry),ST_YMax(net_geometry),ST_ZMax(net_geometry)] AS net_bounds
                FROM members WHERE id=:mid'''), {'mid': mid})).mappings().one())
            calculated = await EstimationService.calculate_project(db, pid)
            out['estimation'] = next(r for r in calculated['results'] if r['member_id'] == str(mid))
            out['saved_volume_m3'] = (await db.execute(text('SELECT concrete_volume FROM members WHERE id=:mid'), {'mid': mid})).scalar_one()
            report = await QuantityReadService.read_project_quantities(db, pid)
            out['report_volume_m3'] = next(r for r in report['results'] if r['member_id'] == str(mid))['concrete_volume']
            out['reasons'] = [dict(r) for r in (await db.execute(text('''
                SELECT calculation_type,input_values FROM calculation_reasons
                WHERE member_id=:mid AND calculation_type IN ('formwork','formwork_b','geometry_volume_before_openings')
                ORDER BY calculation_type,created_at,id'''), {'mid': mid})).mappings().all()]
            out['passed'] = (out['estimation']['concrete_volume'] == float(displayed)
                             and out['saved_volume_m3'] == float(displayed)
                             and out['report_volume_m3'] == float(displayed)
                             and not out['estimation']['has_error'])
    except Exception as exc:
        out['passed'] = False
        out['exception'] = {'type': type(exc).__name__, 'message': str(exc)}
        raise
    finally:
        await engine.dispose()
        out['source_after'] = source_hashes()
        out['source_unchanged'] = out['source_after'] == before
        out['duration_seconds'] = time.monotonic() - started
        print(json.dumps(out, ensure_ascii=False, indent=2, default=str), flush=True)
    return 0 if out['passed'] and out['source_unchanged'] else 1


if __name__ == '__main__':
    raise SystemExit(asyncio.run(main()))
