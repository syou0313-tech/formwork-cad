"""使い捨て性能 DB の 1 壁で、同じ 128 頂点の押出差分を比較する。"""
import asyncio
import json
from time import perf_counter
from math import fsum,sqrt
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from src.services.calculation_constants import CalculationMode

async def main():
    url = make_url(settings.DATABASE_URL)
    assert url.host == 'auditdb' and url.database == 'formwork_test_performance_20261006'
    engine = create_async_engine(settings.DATABASE_URL)
    async with async_sessionmaker(engine)() as db:
        await db.execute(text("SET statement_timeout='45s'"))
        row = (await db.execute(text("""
            SELECT m.id, f.project_id FROM members m JOIN floors f ON m.floor_id=f.id
            JOIN openings o ON o.member_id=m.id WHERE o.shape='circle'
            ORDER BY o.created_at LIMIT 1
        """))).first()
        old = (await db.execute(text("SELECT ST_AsEWKB(net_geometry) FROM members WHERE id=:mid"), {'mid':row.id})).scalar_one()
        start=perf_counter()
        new = (await db.execute(text("""
            WITH wall AS (SELECT * FROM members WHERE id=:mid),
            cap AS (SELECT ST_Force2D(ST_Affine((d).geom,1,0,0,0,0,1,0,-1,0,0,0,0)) AS geom
                    FROM openings o CROSS JOIN LATERAL ST_Dump(o.geometry) d WHERE o.member_id=:mid
                    AND abs(ST_YMax(Box3D((d).geom))-ST_YMin(Box3D((d).geom)))<1e-9
                    AND abs(ST_YMin(Box3D((d).geom))-ST_YMin(Box3D(o.geometry)))<1e-9),
            diff AS (SELECT ST_Difference(ST_MakeEnvelope(ST_XMin(Box3D(w.solid_geometry)),ST_ZMin(Box3D(w.solid_geometry)),
                       ST_XMax(Box3D(w.solid_geometry)),ST_ZMax(Box3D(w.solid_geometry)),0),
                       (SELECT ST_Union(geom) FROM cap)) AS geom, w.* FROM wall w)
            , extruded AS (SELECT ST_Extrude(
                ST_Translate(ST_Force3D(diff.geom),0,0,-ST_YMax(Box3D(diff.solid_geometry))),
                0,0,ST_YMax(Box3D(diff.solid_geometry))-ST_YMin(Box3D(diff.solid_geometry))) AS shell, diff.id FROM diff),
            faces AS (SELECT e.id, ST_Affine((t).geom,
                1,0,0,0,0,-1,0,1,0,0,0,0)
                AS geom FROM extruded e CROSS JOIN LATERAL ST_Dump(e.shell) d
                CROSS JOIN LATERAL ST_Dump(ST_Tesselate((d).geom)) t),
            shell AS (SELECT id, ST_GeomFromText('POLYHEDRALSURFACE Z (' || string_agg(
                   substring(ST_AsText(geom) from '\\(.*'), ',') || ')',0) AS geom FROM faces GROUP BY id)
            SELECT ST_AsEWKB(shell.geom) FROM shell
        """), {'mid':row.id})).scalar_one()
        elapsed=perf_counter()-start
        print(json.dumps({'phase':'prism_difference','seconds':elapsed}),flush=True)
        checks={}
        for name,blob in [('old',old),('new',new)]:
            faces=(await db.execute(text('SELECT ST_AsGeoJSON((d).geom) FROM ST_Dump(ST_GeomFromEWKB(:g)) d'),{'g':blob})).scalars().all()
            areas=[]; volumes=[]
            for face in faces:
                pts=json.loads(face)['coordinates'][0]
                a=pts[0]
                for b,c in zip(pts[1:-1],pts[2:]):
                    u=[b[i]-a[i] for i in range(3)];v=[c[i]-a[i] for i in range(3)]
                    cross=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]]
                    areas.append(sqrt(sum(x*x for x in cross))/2)
                    volumes.append(sum(a[i]*cross[i] for i in range(3))/6)
            checks[name]={'faces':len(faces),'area':fsum(areas),'signed_volume':fsum(volumes)}
        print(json.dumps({'seconds':elapsed,'checks':checks},indent=2))
        await db.rollback()
    await engine.dispose()

asyncio.run(main())
