"""Synthetic raw SFCGAL diagnostics, only the dedicated geometry test database."""
import asyncio
import json
import os
import time

import asyncpg
from src.db.queries import spatial_queries as sq


async def main():
    url = os.environ["DATABASE_URL"].replace("postgresql+asyncpg", "postgresql")
    assert url.endswith("/formwork_test_geometry")
    conn = await asyncpg.connect(url, server_settings={"statement_timeout": "60000"})
    for helper in [sq.CREATE_PLANAR_FACE_METRICS_FUNC,sq.CREATE_WALL_PLANAR_FACES_FUNC,sq.CREATE_SOLID_COMPONENTS_FUNC,sq.CREATE_ITERATIVE_3D_DIFF_FUNC]:
        await conn.execute(str(helper))
    await conn.execute("""CREATE TEMP TABLE probe (name text, g geometry);
        INSERT INTO probe VALUES
        ('wall',ST_Extrude(ST_GeomFromText('POLYGON Z((-2.5 -.1 0,2.5 -.1 0,2.5 .1 0,-2.5 .1 0,-2.5 -.1 0))'),0,0,3)),
        ('column',ST_Extrude(ST_GeomFromText('POLYGON Z((-.5 -.5 0,.5 -.5 0,.5 .5 0,-.5 .5 0,-.5 -.5 0))'),0,0,3));
        INSERT INTO probe SELECT 'split',ST_3DDifference(w.g,c.g) FROM probe w,probe c WHERE w.name='wall' AND c.name='column';
        INSERT INTO probe SELECT 'empty',ST_3DDifference(g,g) FROM probe WHERE name='wall';
    """)
    output = {}
    checks = {
        "summary": "SELECT name,ST_GeometryType(g) typ,ST_IsEmpty(g) empty,ST_IsSolid(g) solid,left(ST_AsText(g),160) wkt FROM probe",
        "split_dump": "SELECT ST_GeometryType(d.geom) typ,COUNT(*) n FROM probe,LATERAL ST_Dump(g) d WHERE name='split' GROUP BY 1",
        "collection_volume": "SELECT ST_GeometryType(ST_Collect(g,ST_Translate(g,6,0,0))) typ, ST_Volume(ST_Collect(g,ST_Translate(g,6,0,0))) volume FROM probe WHERE name='wall'",
        "collection_solids_volume": "SELECT ST_Volume(ST_Collect(ST_MakeSolid(g),ST_MakeSolid(ST_Translate(g,6,0,0)))) volume FROM probe WHERE name='wall'",
        "make_collection_volume": "SELECT ST_Volume(ST_MakeSolid(ST_Collect(g,ST_Translate(g,6,0,0)))) volume FROM probe WHERE name='wall'",
        "reverse_volume": "SELECT ST_Volume(ST_Reverse(g)) volume FROM probe WHERE name='wall'",
        "tin_native_volume": "SELECT ST_Volume(ST_3DDifference(ST_MakeSolid(ST_Tesselate(ST_Extrude(ST_MakeEnvelope(0,0,5,.2),0,0,3))),ST_MakeSolid(ST_Translate(ST_Extrude(ST_MakeEnvelope(1,-.5,2,.5),0,0,1),0,0,.5)))) volume",
        "tin_normalized_native_volume": "SELECT ST_Volume(ST_3DDifference(pg_temp.solid_components(ST_Tesselate(ST_Extrude(ST_MakeEnvelope(0,0,5,.2),0,0,3))),ST_MakeSolid(ST_Translate(ST_Extrude(ST_MakeEnvelope(1,-.5,2,.5),0,0,1),0,0,.5)))) volume",
        "tess_type": "SELECT GeometryType(ST_Tesselate(g)) typ FROM probe WHERE name='wall'",
        "tin_new_helper": "SELECT ST_Volume(pg_temp.iterative_3d_diff(ST_Tesselate(ST_Extrude(ST_MakeEnvelope(0,0,5,.2),0,0,3)),ARRAY[ST_Translate(ST_Extrude(ST_MakeEnvelope(1,-.5,2,.5),0,0,1),0,0,.5)])) volume",
        "make_solid_difference": "SELECT ST_GeometryType(ST_3DDifference(ST_MakeSolid(w.g),ST_MakeSolid(c.g))) typ FROM probe w,probe c WHERE w.name='wall' AND c.name='column'",
        "volume_split": "SELECT ST_Volume(g) volume FROM probe WHERE name='split'",
        "volume_make_split": "SELECT ST_Volume(ST_MakeSolid(g)) volume FROM probe WHERE name='split'",
        "split_extract_type": "SELECT ST_GeometryType(ST_CollectionExtract(g,3)) typ,ST_IsValid(ST_CollectionExtract(g,3)) valid FROM probe WHERE name='split'",
        "volume_empty": "SELECT ST_Volume(g) volume FROM probe WHERE name='empty'",
        "second_difference": "SELECT ST_GeometryType(ST_3DDifference(s.g,ST_Translate(c.g,1,0,0))) typ,ST_Volume(ST_3DDifference(s.g,ST_Translate(c.g,1,0,0))) volume FROM probe s,probe c WHERE s.name='split' AND c.name='column'",
    }
    for name,sql in checks.items():
        start=time.monotonic()
        try:
            output[name]={"rows":[dict(r) for r in await conn.fetch(sql)]}
        except Exception as exc:
            output[name]={"error":str(exc)[:180]}
        output[name]["seconds"]=time.monotonic()-start
    print(json.dumps(output,indent=2,default=str),flush=True)
    await conn.close()


asyncio.run(main())
