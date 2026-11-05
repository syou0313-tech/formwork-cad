"""Read synthetic oracle members; diagnostics use temporary geometries only."""
import asyncio
import json
import os
import time
import asyncpg


async def main():
    url=os.environ['DATABASE_URL'].replace('postgresql+asyncpg','postgresql')
    assert url.endswith('/formwork_test_quantity_oracle')
    conn=await asyncpg.connect(url,server_settings={'statement_timeout':'60000'})
    await conn.execute('''CREATE TEMP TABLE probe(name text,g geometry);
        INSERT INTO probe SELECT 'target',solid_geometry FROM members WHERE name='COL-C1A-BP1@X1-Y1';
        INSERT INTO probe SELECT 'saved_net',net_geometry FROM members WHERE name='COL-C1A-BP1@X1-Y1';
        INSERT INTO probe SELECT 'cut',solid_geometry FROM members WHERE name='FGB-FG11@X1-Y1:X2-Y1';
        INSERT INTO probe SELECT 'difference',ST_3DDifference(ST_MakeSolid(t.g),ST_MakeSolid(c.g))
            FROM probe t,probe c WHERE t.name='target' AND c.name='cut';
        INSERT INTO probe SELECT 'net_difference',ST_3DDifference(ST_MakeSolid(t.g),ST_MakeSolid(c.g))
            FROM probe t,probe c WHERE t.name='saved_net' AND c.name='cut';
    ''')
    out={}
    for name in ['target','saved_net','cut','difference','net_difference']:
        result={}
        for key,query in {
            'volume':'SELECT ST_Volume(ST_MakeSolid(g)) volume FROM probe WHERE name=$1',
            'area_stats':'''SELECT COUNT(*) faces,MIN(ST_3DArea(d.geom)) min_area,
                COUNT(*) FILTER(WHERE ST_3DArea(d.geom)=0) zero_faces,
                SUM(ST_3DArea(d.geom)) area FROM probe,LATERAL ST_Dump(g) d WHERE name=$1''',
            'duplicate_faces':'''SELECT ST_AsText(d.geom,17) face FROM probe,LATERAL ST_Dump(g) d
                WHERE name=$1 AND (SELECT COUNT(DISTINCT ST_AsEWKB(p.geom)) FROM ST_DumpPoints(d.geom) p)<3''',
            'remove_exact_degenerate':'''SELECT ST_Volume(ST_MakeSolid(ST_GeomFromText('POLYHEDRALSURFACE Z ('||
                string_agg(substring(ST_AsText(d.geom,17) FROM 11),',')||')'))) volume
                FROM probe,LATERAL ST_Dump(g) d WHERE name=$1 AND ST_3DArea(d.geom)>0''',
        }.items():
            start=time.monotonic()
            try: result[key]={'rows':[dict(row) for row in await conn.fetch(query,name)]}
            except Exception as exc: result[key]={'error':str(exc)[:700]}
            result[key]['seconds']=time.monotonic()-start
        out[name]=result
    await conn.execute("INSERT INTO probe SELECT 'iterated',g FROM probe WHERE name='target'")
    candidates=await conn.fetch('''SELECT s.id,s.name FROM members s,members t
        WHERE t.name='COL-C1A-BP1@X1-Y1' AND s.floor_id=t.floor_id AND s.type IN ('FND','FGB','PIT')
        AND s.solid_geometry &&& t.solid_geometry ORDER BY s.id''')
    out['sequence']=[]
    for candidate in candidates:
        step={'name':candidate['name']}
        try:
            await conn.execute('''UPDATE probe SET g=ST_3DDifference(ST_MakeSolid(g),ST_MakeSolid(s.solid_geometry))
                FROM members s WHERE probe.name='iterated' AND s.id=$1''',candidate['id'])
            step['volume']=await conn.fetchval("SELECT ST_Volume(ST_MakeSolid(g)) FROM probe WHERE name='iterated'")
        except Exception as exc:
            step['error']=str(exc)[:500]
            step['degenerate_faces']=[dict(r) for r in await conn.fetch('''SELECT ST_AsText(d.geom,17) face
                FROM probe,LATERAL ST_Dump(g) d WHERE name='iterated'
                AND ST_NumInteriorRings(d.geom)=0 AND
                (SELECT COUNT(DISTINCT ST_AsEWKB(p.geom)) FROM ST_DumpPoints(d.geom) p)<3''')]
            try:
                await conn.execute('''UPDATE probe SET g=(SELECT ST_MakeSolid(ST_GeomFromText('POLYHEDRALSURFACE Z ('||
                    string_agg(substring(ST_AsText(d.geom,17) FROM 11),',' ORDER BY d.path)||')'))
                    FROM ST_Dump(g) d WHERE ST_NumInteriorRings(d.geom)>0 OR
                    (SELECT COUNT(DISTINCT ST_AsEWKB(p.geom)) FROM ST_DumpPoints(d.geom) p)>=3)
                    WHERE name='iterated' ''')
                step['repaired_volume']=await conn.fetchval("SELECT ST_Volume(ST_MakeSolid(g)) FROM probe WHERE name='iterated'")
            except Exception as repair_exc: step['repair_error']=str(repair_exc)[:500]
        out['sequence'].append(step)
        if 'repair_error' in step: break
    print(json.dumps(out,indent=2),flush=True)
    await conn.close()


asyncio.run(main())
