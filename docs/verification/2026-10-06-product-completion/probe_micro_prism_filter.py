"""Diagnostic only: in-memory SQL variants; final product sources stay unchanged."""
import asyncio
import json
from math import pi, sin, cos
from time import perf_counter
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from src.config import settings
from src.db.models import Floor, Member, Opening, Organization, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import CalculationMode
from src.services.opening_service import OpeningProcessingService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

async def main():
    url=make_url(settings.DATABASE_URL)
    assert url.host=='auditdb' and url.database=='formwork_test_performance_20261006'
    engine=create_async_engine(settings.DATABASE_URL)
    original_contacts=sq.CALC_FACE_CONTACTS_ONE_FLOOR
    source_func=str(sq.CREATE_WALL_OPENING_DIFF_FUNC)
    assert source_func.count('ST_Length((edge).geom)*thickness/4 <= 0.0001')==1
    diagnostic_func=source_func.replace('ST_Length((edge).geom)*thickness/4 <= 0.0001','ST_Length((edge).geom)*thickness/4 <= 1e-12')
    contact_sql=str(original_contacts)
    assert contact_sql.count('m.solid_geometry as solid')==1
    contact_sql=contact_sql.replace('m.solid_geometry as solid', '''m.solid_geometry as solid,
        (m.type='WAL' AND EXISTS (SELECT 1 FROM pg_temp.wall_prism_results proof
            WHERE proof.geometry_hash=md5(ST_AsEWKB(m.net_geometry)::text)
              AND proof.geometry_wkb=ST_AsEWKB(m.net_geometry))) AS is_proven''')
    assert contact_sql.count('        fd.solid,')==1
    contact_sql=contact_sql.replace('        fd.solid,','        fd.solid, fd.is_proven,')
    contact_sql=contact_sql.replace('pg_temp.calc_3d_polygon_area(fd.face_geom) > 0.0001',
        'pg_temp.calc_3d_polygon_area(fd.face_geom) > CASE WHEN fd.is_proven THEN 1e-10 ELSE 0.0001 END')
    contact_sql=contact_sql.replace('WHERE face_area > 0.0001',
        'WHERE face_area > CASE WHEN fp.is_proven THEN 1e-10 ELSE 0.0001 END')
    sq.CALC_FACE_CONTACTS_ONE_FLOOR=text(contact_sql).bindparams(include_mlit_contacts=True)
    results=[]; saved=[]
    async with engine.connect() as connection:
      async with async_sessionmaker(bind=connection,expire_on_commit=False)() as db:
        await db.execute(text("SET statement_timeout='30s'"))
        for diameter in (.06,.03,.01,.001):
            org=Organization(id=uuid4(),name='Synthetic micro filter',slug=f'micro-{uuid4().hex}')
            project=Project(id=uuid4(),name='Synthetic micro filter',organization_id=org.id,settings={'edge_face_policy':'include'})
            floor=Floor(id=uuid4(),project_id=project.id,name='1F',elevation=0)
            wall=Member(id=uuid4(),floor_id=floor.id,type='WAL',name='W',width=5,depth=.2,height=3,pos_x=2.5,pos_y=0,pos_z=1.5)
            opening=Opening(id=uuid4(),member_id=wall.id,type='AW',name='O',shape='circle',diameter=diameter,width=diameter,height=diameter,area=pi*(diameter/2)**2,offset_x=2.8,offset_z=.9)
            db.add_all([org,project,floor,wall,opening]); await db.commit()
            await Spatial.generate_polygons_from_params(db,project.id)
            await Spatial.generate_solids(db,project.id)
            await OpeningProcessingService.ensure_wkt_for_project(db,project.id)
            await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
            await db.execute(text(diagnostic_func))
            await db.execute(sq.CREATE_WALL_PRISM_CACHE)
            await db.execute(sq.RESET_WALL_PRISM_CACHE)
            started=perf_counter()
            await db.execute(text('''UPDATE members SET net_geometry=(SELECT pg_temp.subtract_wall_openings(m.solid_geometry,ARRAY[o.geometry]) FROM members m JOIN openings o ON o.member_id=m.id WHERE m.id=:id) WHERE id=:id'''),{'id':wall.id})
            elapsed=perf_counter()-started
            saved.append((diameter,project.id,wall.id,floor.id))
            row_pid=int((await db.execute(text('SELECT pg_backend_pid()'))).scalar_one())
            n=128; r=diameter/2
            area=n*r*r*sin(2*pi/n)/2
            perimeter=2*n*r*sin(pi/n)
            selected_sides=sum(abs(sin((i+.5)*2*pi/n))<.9 for i in range(n))
            row={'diameter':diameter,'prism_seconds':elapsed,'source_pid':row_pid,'oracle_128':{'opening_area':area,'perimeter':perimeter,'full_reveal_NET':31.2-2*area+.2*perimeter,'existing_orientation_NET':31.2-2*area+.2*perimeter*selected_sides/n,'selected_reveal_sides':selected_sides},'modes':{}}
            for proof in (True,False):
                if not proof: await db.execute(sq.RESET_WALL_PRISM_CACHE)
                row['proof_present' if proof else 'proof_absent']=int((await db.execute(text('SELECT count(*) FROM pg_temp.wall_prism_results'))).scalar_one())
                for mode in (CalculationMode.NET,CalculationMode.STANDARD):
                    areas,breakdown=await Spatial.compute_formwork_breakdown(db,project.id,mode)
                    bd=breakdown[str(wall.id)]
                    row['modes'][f'{mode.value}_proof_{proof}']={'area':areas[wall.id],'gross':bd['gross_faces_area'],'face_count':bd['face_count'],'reveal':bd['opening_reveal_excluded_area']}
                    if mode==CalculationMode.NET:
                        face_rows=(await db.execute(sq.CALC_FACE_CONTACTS_ONE_FLOOR,{'project_id':str(project.id),'floor_id':str(floor.id),'include_mlit_contacts':False})).mappings().all()
                        row['modes'][f'{mode.value}_proof_{proof}']['raw_face_area']=sum(x['face_area'] for x in face_rows)
            row['faces']=dict((await db.execute(text('''SELECT count(*) face_count,
              count(*) FILTER(WHERE area<=1e-4) small_count,
              sum(area) FILTER(WHERE area<=1e-4) small_area,
              count(*) FILTER(WHERE ST_X(normal)*ST_X(normal)+ST_Y(normal)*ST_Y(normal)+ST_Z(normal)*ST_Z(normal)=0) zero_normal_count,
              sum(area) FILTER(WHERE abs(ST_Z(normal))>=.9) horizontalish_area,
              min(area) min_area
              FROM (SELECT pg_temp.calc_3d_polygon_area(d.geom) area,pg_temp.calc_polygon_normal(d.geom) normal
                FROM members m CROSS JOIN LATERAL ST_Dump(m.net_geometry) d WHERE m.id=:id) faces'''),{'id':wall.id})).mappings().one())
            results.append(row)
            print(json.dumps({'case_finished':row}),flush=True)
    await engine.dispose()
    fresh_engine=create_async_engine(settings.DATABASE_URL)
    fresh_results=[]
    async with async_sessionmaker(fresh_engine,expire_on_commit=False)() as fresh:
        await fresh.execute(text("SET statement_timeout='30s'"))
        pid=int((await fresh.execute(text('SELECT pg_backend_pid()'))).scalar_one())
        missing=(await fresh.execute(text("SELECT to_regclass('pg_temp.wall_prism_results') IS NULL"))).scalar_one()
        await fresh.execute(sq.CREATE_WALL_PRISM_CACHE)
        for diameter,project_id,wall_id,floor_id in saved:
            areas,_=await Spatial.compute_formwork_breakdown(fresh,project_id,CalculationMode.NET)
            face_rows=(await fresh.execute(sq.CALC_FACE_CONTACTS_ONE_FLOOR,{'project_id':str(project_id),'floor_id':str(floor_id),'include_mlit_contacts':False})).mappings().all()
            fresh_results.append({'diameter':diameter,'target_pid':pid,'proof_table_initially_absent':bool(missing),'area':areas[wall_id],'raw_face_area':sum(x['face_area'] for x in face_rows)})
    await fresh_engine.dispose()
    print('FRESH_JSON='+json.dumps(fresh_results),flush=True)
    print('RESULT_JSON='+json.dumps({'diagnostic_only':True,'filter_floor':1e-10,'product_micro_guard_unchanged':True,'results':results,'fresh_connection':fresh_results}),flush=True)
asyncio.run(main())