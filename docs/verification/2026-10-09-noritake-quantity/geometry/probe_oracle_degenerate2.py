import asyncio, json, os
from fractions import Fraction
import asyncpg
from src.db.queries import spatial_queries as sq


async def main():
    url=os.environ['DATABASE_URL'].replace('postgresql+asyncpg','postgresql')
    assert url.endswith('/formwork_test_quantity_oracle')
    conn=await asyncpg.connect(url,server_settings={'statement_timeout':'60000'})
    for helper in [sq.CREATE_PLANAR_FACE_METRICS_FUNC,sq.CREATE_WALL_PLANAR_FACES_FUNC,sq.CREATE_SOLID_COMPONENTS_FUNC]:
        await conn.execute(str(helper))
    target='636dedfc-c677-4fdc-99d0-6a194488d4dd'
    await conn.execute('CREATE TEMP TABLE probe(g geometry)')
    await conn.execute('INSERT INTO probe SELECT solid_geometry FROM members WHERE id=$1',target)
    candidates=await conn.fetch('''SELECT s.id,s.name FROM members s,members t
        WHERE t.id=$1 AND s.floor_id=t.floor_id AND s.type IN ('FND','FGB','PIT')
        AND s.solid_geometry &&& t.solid_geometry ORDER BY s.id''',target)
    out=[]
    for row in candidates:
        step={'name':row['name']}
        try:
            await conn.execute('''UPDATE probe SET g=ST_3DDifference(ST_MakeSolid(g),ST_MakeSolid(s.solid_geometry))
                FROM members s WHERE s.id=$1''',row['id'])
            await conn.execute('UPDATE probe SET g=pg_temp.solid_components(g)')
            step['volume']=await conn.fetchval('SELECT ST_Volume(g) FROM probe')
        except Exception as exc:
            step['error']=str(exc)[:300]
            faces=await conn.fetch('''SELECT d.path, ST_AsText(d.geom,17) wkt,
              (SELECT jsonb_agg(ARRAY[ST_X(p.geom),ST_Y(p.geom),ST_Z(p.geom)] ORDER BY p.path)
              FROM ST_DumpPoints(d.geom) p) pts FROM probe,LATERAL ST_Dump(g) d''')
            step['degenerate']=[]
            for face in faces:
                pts=[[Fraction(v) for v in p] for p in json.loads(face['pts'])]
                origin=pts[0]
                vectors=[[p[i]-origin[i] for i in range(3)] for p in pts[1:]]
                cross=[(a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]) for a,b in zip(vectors,vectors[1:])]
                if all(all(v==0 for v in c) for c in cross):
                    step['degenerate'].append({'path':face['path'],'wkt':face['wkt'],'distinct':len({tuple(p) for p in pts})})
            step['all_faces']=[{'path':f['path'],'wkt':f['wkt']} for f in faces]
            try:
                await conn.execute('''UPDATE probe SET g=(SELECT ST_MakeSolid(ST_GeomFromText('POLYHEDRALSURFACE Z ('||
                    string_agg(substring(ST_AsText(d.geom,17) FROM 11),',' ORDER BY d.path)||')'))
                    FROM ST_Dump(g) d WHERE ST_NumInteriorRings(d.geom)>0 OR
                    ((SELECT COUNT(DISTINCT ST_AsEWKB(p.geom)) FROM ST_DumpPoints(d.geom) p)>=3 AND
                    (ST_XMin(d.geom)=ST_XMax(d.geom))::int+(ST_YMin(d.geom)=ST_YMax(d.geom))::int+
                    (ST_ZMin(d.geom)=ST_ZMax(d.geom))::int<2))''')
                step['axis_degenerate_repaired_volume']=await conn.fetchval('SELECT ST_Volume(pg_temp.solid_components(g)) FROM probe')
            except Exception as repair_exc: step['axis_repair_error']=str(repair_exc)[:700]
            out.append(step)
            break
        out.append(step)
    print(json.dumps(out,indent=2),flush=True)
    await conn.close()


asyncio.run(main())
