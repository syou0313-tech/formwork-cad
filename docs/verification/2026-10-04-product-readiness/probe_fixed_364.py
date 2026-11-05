"""Rebuild the fixed dimension fixture in disposable PostGIS; never clone dev DB.

Tests calculation and legacy-bottom repair, not AI recognition or construction net.
Only aggregate outputs are emitted. The source drawing is not opened.
"""
import asyncio
import hashlib
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.db.models import Base, Floor, Member, Organization, Project
from src.services.estimation_service import EstimationService
from src.services.quantity_read_service import QuantityReadService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from src.utils.jis_round import jis_round
from probe_mlit_contacts import SYNTHETIC_DB

FIXTURE_DIR = Path('/repo/docs/verification/2026-08-26-jww-manual-validation')
FIXTURE_SHA = 'f4c0f604be69087d451fa757508847279172cb3056e5f60d326af9ce3d6d3540'


async def saved(db, pid):
    return (await db.execute(text('''
        SELECT m.name, m.formwork_area, m.formwork_area_sfcgal, m.concrete_volume
        FROM members m JOIN floors f ON f.id=m.floor_id
        WHERE f.project_id=:pid ORDER BY m.name
    '''), {'pid': pid})).all()


async def main():
    raw = (FIXTURE_DIR / 'ground-truth.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != FIXTURE_SHA:
        raise RuntimeError('Fixed dimension fixture SHA mismatch')
    truth = json.loads(raw)
    loader = importlib.util.spec_from_file_location('fixed_fixture_builder', FIXTURE_DIR / 'inject_and_validate.py')
    fixture = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(fixture)
    specs = fixture.current_member_specs(truth, uuid4())
    expected = fixture.expected_formula_members(truth, specs)
    if len(specs) != 364:
        raise RuntimeError('Expected exactly 364 fixed members')
    engine = create_async_engine(SYNTHETIC_DB)
    try:
        async with engine.begin() as conn:
            if (await conn.execute(text('SELECT current_database()'))).scalar_one() != 'formwork_test_quantity_oracle':
                raise RuntimeError('Disposable DB guard failed')
            await conn.execute(text('CREATE EXTENSION IF NOT EXISTS postgis'))
            await conn.execute(text('CREATE EXTENSION IF NOT EXISTS postgis_sfcgal'))
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            org = Organization(id=uuid4(), name='Fixed fixture verification', slug=str(uuid4()))
            db.add(org)
            await db.flush()
            project = Project(id=uuid4(), name='Fixed 364 quantity verification',
                              organization_id=org.id, quantity_basis='shop',
                              settings={'edge_face_policy': 'exclude'})
            db.add(project)
            await db.flush()
            floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
            db.add(floor)
            await db.flush()
            keys = ('name', 'type', 'width', 'height', 'depth', 'pos_x', 'pos_y', 'pos_z')
            members = [Member(id=uuid4(), floor_id=floor.id, **{k: s[k] for k in keys}) for s in specs.values()]
            db.add_all(members)
            await db.commit()
            await Spatial.generate_polygons_from_params(db, project.id)
            pipeline = await Spatial.run_optimized_pipeline(db, project.id, force_recalc=True)
            await EstimationService.calculate_project(db, project.id)
            before = await saved(db, project.id)
            mismatches = sum(abs(float(r.formwork_area) - expected[r.name]['formwork_area']) > 1e-8
                             or abs(float(r.concrete_volume) - expected[r.name]['concrete_volume']) > 1e-8 for r in before)
            bottom_before = await QuantityReadService.read_bottom_formwork(db, project.id)
            locked = next(m for m in members if m.type == 'FND')
            # Reproduce legacy missing breakdown + one manual lock only in this new fixture.
            await db.execute(text('UPDATE members SET is_locked=true WHERE id=:mid'), {'mid': locked.id})
            await db.execute(text('''UPDATE calculation_reasons SET input_values=input_values-'bottom_formwork'
                                     WHERE project_id=:pid'''), {'pid': project.id})
            await db.execute(text("UPDATE projects SET calculation_stale_at=now(), calculation_stale_reason='floor_height_changed' WHERE id=:pid"), {'pid': project.id})
            await db.commit()
            missing = await QuantityReadService.read_bottom_formwork(db, project.id, stale=True)
            repaired = await Spatial.run_optimized_pipeline(db, project.id)
            await EstimationService.calculate_project(db, project.id)
            after = await saved(db, project.id)
            bottom_after = await QuantityReadService.read_bottom_formwork(db, project.id)
            lock_retained = (await db.execute(text('SELECT is_locked FROM members WHERE id=:mid'), {'mid': locked.id})).scalar_one()
            total_a = jis_round(sum(float(r.formwork_area) for r in before), 2)
            total_b = jis_round(sum(float(r.formwork_area_sfcgal) for r in before), 2)
            total_volume = jis_round(sum(float(r.concrete_volume) for r in before), 3)
            checks = {
                'pipeline_success': pipeline.get('status') == 'success',
                'fixed_member_count': len(before) == 364,
                'member_formula_and_volume_match': mismatches == 0,
                'fixed_totals_match': (total_a, total_b, total_volume) == (11607.07, 11462.59, 5967.848),
                'all_initial_bottom_available': bottom_before['summary']['unavailable_count'] == 0,
                'legacy_fixture_all_unavailable': missing['summary']['unavailable_count'] == 364,
                'explicit_recalculation_not_skipped': repaired.get('status') == 'success' and not repaired.get('skipped'),
                'manual_lock_preserved': lock_retained is True,
                'only_manual_bottom_unavailable': bottom_after['summary']['unavailable_count'] == 1,
                'uncertain_total_remains_null': bottom_after['summary']['total_area_m2'] is None,
                'saved_quantities_unchanged_by_repair': before == after,
            }
            result = {'checked_at': datetime.now(timezone.utc).isoformat(), 'fixture_sha256': FIXTURE_SHA,
                      'scope': 'Fixed dimensions rebuilt in disposable DB; not live AI, actual dev copy, or construction net guarantee',
                      'member_count': len(before), 'formula_mismatches': mismatches,
                      'totals': {'formula_a_m2': total_a, 'geometry_b_m2': total_b, 'concrete_m3': total_volume},
                      'bottom_before': bottom_before['summary'], 'bottom_after_legacy_repair': bottom_after['summary'],
                      'checks': checks, 'passed': all(checks.values())}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result['passed'] else 1
    finally:
        await engine.dispose()


if __name__ == '__main__':
    raise SystemExit(asyncio.run(main()))
