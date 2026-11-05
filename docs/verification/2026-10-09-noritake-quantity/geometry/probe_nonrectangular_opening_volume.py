"""Synthetic real-pipeline check for nonrectangular opening volume safety."""
import asyncio
import json
import time
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.db.models import Base, Floor, Member, Opening, Organization, Project
from src.services.estimation_service import EstimationService
from src.services.quantity_read_service import QuantityReadService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from probe_concrete_overlap_rounding import DB_URL, source_hashes

CASES = [
    dict(name='trapezoid-wall-large-opening', kind='WAL', w=4, d=.4, h=3, x=2, y=.2, z=1.5,
         plan='POLYGON((0 0,4 0,3 .4,1 .4,0 0))', ow=1, oh=1, ox=.25, oz=1,
         expected_excluded=True, gross='3.6', void='0.2875', net='3.3125',
         formula='((4+2)/2*.4)*3 - (.4/2*(1**2-.25**2)+.25*.4)*1'),
    dict(name='L-slab-partly-outside-opening', kind='SLB', w=3, d=3, h=.2, x=1.5, y=1.5, z=.1,
         plan='POLYGON((0 0,3 0,3 1,1 1,1 3,0 3,0 0))', ow=1, oh=1, ox=.5, oz=1.5,
         expected_excluded=True, gross='1.0', void='0.1', net='0.9',
         formula='(3*1+1*2)*.2 - .5*1*.2; opening plan x=.5..1.5, y=1.5..2.5'),
    dict(name='trapezoid-wall-small-opening', kind='WAL', w=4, d=.4, h=3, x=2, y=.2, z=1.5,
         plan='POLYGON((0 0,4 0,3 .4,1 .4,0 0))', ow=.5, oh=.5, ox=1.5, oz=1,
         expected_excluded=False, gross='3.6', void='0', net='3.6',
         formula='((4+2)/2*.4)*3; single opening .25 m2 <= .5, standard volume deduction zero'),
]


async def run_case(db, org_id, spec):
    project=Project(id=uuid4(), name=spec['name'], organization_id=org_id,
                    quantity_basis='shop', settings={'edge_face_policy':'exclude'})
    floor=Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
    member=Member(id=uuid4(), floor_id=floor.id, type=spec['kind'], name=spec['name'],
                  width=spec['w'], depth=spec['d'], height=spec['h'],
                  pos_x=spec['x'], pos_y=spec['y'], pos_z=spec['z'], geometry=spec['plan'])
    opening=Opening(id=uuid4(), member_id=member.id, type='OTHER', name='synthetic opening', shape='rect',
                    width=spec['ow'], height=spec['oh'], offset_x=spec['ox'], offset_z=spec['oz'],
                    area=spec['ow']*spec['oh'])
    db.add_all([project,floor,member,opening])
    await db.commit()
    pid,mid,oid=project.id,member.id,opening.id
    out={'case':spec['name'],'input':spec,'independent_volume_m3':spec['net']}
    try:
        out['pipeline']=await Spatial.run_optimized_pipeline(db,pid,force_recalc=True)
        out['geometry']=dict((await db.execute(text('''
            SELECT ST_Volume(m.solid_geometry) gross_m3,ST_Volume(m.net_geometry) net_m3,
                   ST_AsText(m.geometry,17) plan_wkt, ST_AsText(o.geometry,17) opening_wkt
            FROM members m JOIN openings o ON o.member_id=m.id WHERE m.id=:mid'''),{'mid':mid})).mappings().one())
        estimation=await EstimationService.calculate_project(db,pid)
        out['estimation']=next(r for r in estimation['results'] if r['member_id']==str(mid))
        out['saved']=dict((await db.execute(text('''
            SELECT concrete_volume,needs_review,review_reason,formwork_area_sfcgal
            FROM members WHERE id=:mid'''),{'mid':mid})).mappings().one())
        report=await QuantityReadService.read_project_quantities(db,pid)
        out['report']=next(r for r in report['results'] if r['member_id']==str(mid))
        if spec['expected_excluded']:
            out['passed']=(out['estimation']['has_error'] and out['estimation']['calculation_status']=='excluded'
                and out['saved']['concrete_volume']==0 and out['saved']['needs_review']
                and out['report']['concrete_volume']==0 and out['report']['calculation_status']=='excluded'
                and any('矩形でない' in reason or '非矩形' in reason for reason in out['estimation']['reasons']))
        else:
            expected=float(Decimal(spec['net']))
            out['passed']=(not out['estimation']['has_error']
                and out['estimation']['concrete_volume']==expected
                and out['saved']['concrete_volume']==expected
                and out['report']['concrete_volume']==expected)
    except Exception as exc:
        await db.rollback()
        out['passed']=False
        out['exception']={'type':type(exc).__name__,'message':str(exc)}
    return out


async def main():
    before=source_hashes()
    started=time.monotonic()
    engine=create_async_engine(DB_URL,connect_args={'server_settings':{'statement_timeout':'60000'}})
    out={'started_at_utc':datetime.now(timezone.utc).isoformat(),'synthetic_only':True,
         'database':'formwork_test_rounding','source_before':before}
    try:
        async with engine.begin() as conn:
            assert (await conn.execute(text('SELECT current_database()'))).scalar_one()=='formwork_test_rounding'
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine,expire_on_commit=False)() as db:
            org=Organization(id=uuid4(),name='Synthetic outline opening audit',slug=str(uuid4()))
            db.add(org)
            await db.commit()
            org_id=org.id
            out['cases']=[await run_case(db,org_id,spec) for spec in CASES]
    finally:
        await engine.dispose()
    out['source_after']=source_hashes()
    out['source_unchanged']=out['source_after']==before
    out['duration_seconds']=time.monotonic()-started
    out['passed']=out['source_unchanged'] and all(c['passed'] for c in out['cases'])
    print(json.dumps(out,ensure_ascii=False,indent=2,default=str),flush=True)
    return 0 if out['passed'] else 1


if __name__=='__main__':
    raise SystemExit(asyncio.run(main()))


