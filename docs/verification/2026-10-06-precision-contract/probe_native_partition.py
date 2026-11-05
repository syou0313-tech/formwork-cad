"""Isolated synthetic diagnostic, never uses application tables.

Default: current flat implementation. create: recreate synthetic diagnostic table.
legacy-nested: deliberately restore known native-crash reproducer; isolated DB only.
The historical first/flat logs predate that product fix.
"""
import asyncio, os, sys, time
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from src.db.queries import spatial_queries as sq
async def main():
    url=os.environ['DATABASE_URL']
    assert url.endswith('/formwork_test_precision_geometry'), 'Synthetic diagnostic database required'
    e=create_async_engine(url)
    async with e.begin() as c:
        await c.execute(text("SET statement_timeout='45s'"))
        for name in ['CREATE_IS_AXIS_BOX_FUNC','CREATE_WALL_OPENING_DIFF_FUNC','CREATE_PLANAR_FACE_METRICS_FUNC','CREATE_WALL_PLANAR_FACES_FUNC']:
            stmt = str(getattr(sq,name))
            if 'legacy-nested' in sys.argv:
                for expr in ['ST_Collect(regions[group_id],regions[j])','ST_Collect(source_faces[group_id],source_faces[j])','ST_Collect(regions[group_id],projected)','ST_Collect(source_faces[group_id],patch)']:
                    stmt = stmt.replace('ST_CollectionExtract(' + expr + ',3)', expr)
            await c.execute(text(stmt))
        if 'create' in sys.argv:
            await c.execute(text('CREATE TABLE IF NOT EXISTS precision_partition_probe (solid geometry,mesh geometry)'))
            await c.execute(text('TRUNCATE precision_partition_probe'))
            await c.execute(text("""INSERT INTO precision_partition_probe
                WITH shape AS (SELECT ST_Extrude(ST_MakeEnvelope(0,-.1,5,.1,0),0,0,3) wall,
                    ST_Translate(ST_RotateX(ST_Extrude(ST_Buffer(ST_MakePoint(0,0),.03,32),0,0,.4),-pi()/2),2.83,-.2,.93) opening)
                SELECT wall,pg_temp.subtract_wall_openings(wall,ARRAY[opening]) FROM shape"""))
            await c.execute(text("""WITH triangles AS (SELECT d.geom g FROM precision_partition_probe CROSS JOIN LATERAL ST_Dump(mesh) d),
                points AS (SELECT ST_PointN(ST_ExteriorRing(g),1) a,ST_PointN(ST_ExteriorRing(g),2) b,ST_PointN(ST_ExteriorRing(g),3) c FROM triangles),
                centers AS (SELECT *,ST_MakePoint((ST_X(a)+ST_X(b)+ST_X(c))/3,(ST_Y(a)+ST_Y(b)+ST_Y(c))/3,(ST_Z(a)+ST_Z(b)+ST_Z(c))/3) p FROM points),
                split AS (SELECT ST_MakePolygon(ST_MakeLine(ring)) g FROM centers CROSS JOIN LATERAL (VALUES(ARRAY[a,b,p,a]),(ARRAY[b,c,p,b]),(ARRAY[c,a,p,c]))v(ring)),
                merged AS (SELECT ST_MakeSolid(ST_GeomFromText('POLYHEDRALSURFACE Z ('||string_agg(substring(ST_AsText(g,17) from '\\(.*'),',')||')')) g FROM split)
                UPDATE precision_partition_probe SET mesh=merged.g FROM merged"""))
            print('created split mesh',flush=True)
    async with e.begin() as c:
        await c.execute(text("SET statement_timeout='45s'"))
        for name in ['CREATE_PLANAR_FACE_METRICS_FUNC','CREATE_WALL_PLANAR_FACES_FUNC']:
            stmt = str(getattr(sq,name))
            if 'legacy-nested' in sys.argv:
                for expr in ['ST_Collect(regions[group_id],regions[j])','ST_Collect(source_faces[group_id],source_faces[j])','ST_Collect(regions[group_id],projected)','ST_Collect(source_faces[group_id],patch)']:
                    stmt = stmt.replace('ST_CollectionExtract(' + expr + ',3)', expr)
            await c.execute(text(stmt))
        steps=[('dump','SELECT count(*) FROM precision_partition_probe CROSS JOIN LATERAL ST_Dump(mesh)d'),
            ('metrics','SELECT count(*),sum(m.area) FROM precision_partition_probe CROSS JOIN LATERAL ST_Dump(mesh)d CROSS JOIN LATERAL pg_temp.planar_face_metrics(d.geom)m'),
            ('union','SELECT count(*),sum(face_area) FROM precision_partition_probe CROSS JOIN LATERAL pg_temp.wall_planar_faces(mesh,solid)w')]
        for label,sql in steps:
            print('start',label,flush=True); start=time.monotonic()
            r=(await c.execute(text(sql))).all()
            print('done',label,r,round(time.monotonic()-start,3),flush=True)
    await e.dispose()
asyncio.run(main())

