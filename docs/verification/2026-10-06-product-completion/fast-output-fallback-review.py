"""Persist real fastpath output, then verify it on a different proof-free connection."""
import ast
import asyncio
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import runpy
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

DATABASE = "formwork_test_performance_checks_20261006"
URL = f"postgresql+asyncpg://postgres@auditdb:5432/{DATABASE}"
SQL_SOURCE = Path("/app/src/db/queries/spatial_queries.py")
TABLE = "review_fastproof_20261006.saved_geometry"


def live_sql():
    source = SQL_SOURCE.read_bytes()
    tree = ast.parse(source)
    names = {"WALL_PRISM_CACHE_DDL", "CREATE_WALL_OPENING_DIFF_FUNC", "CREATE_IS_AXIS_BOX_FUNC"}
    nodes = [node for node in tree.body if isinstance(node, ast.Assign)
             and any(isinstance(target, ast.Name) and target.id in names for target in node.targets)]
    namespace = {"text": lambda value: value}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SQL_SOURCE), "exec"), namespace)
    return namespace, hashlib.sha256(source).hexdigest()


async def check_database(db):
    assert (await db.execute(text("SELECT current_database()"))).scalar_one() == DATABASE
    await db.execute(text("SET statement_timeout=10000"))


async def main():
    prior = runpy.run_path(str(Path(__file__).with_name("proof-fallback-review.py")))
    verify, method_hash = prior["real_verify_method"]()
    sql, sql_hash = live_sql()
    run_id = uuid4()
    source_engine = create_async_engine(URL)
    async with AsyncSession(source_engine) as db:
        await check_database(db)
        source_pid = (await db.execute(text("SELECT pg_backend_pid()"))).scalar_one()
        await db.execute(text("CREATE SCHEMA IF NOT EXISTS review_fastproof_20261006"))
        await db.execute(text(f"CREATE TABLE IF NOT EXISTS {TABLE} (run_id uuid PRIMARY KEY,solid geometry NOT NULL,net geometry NOT NULL)"))
        await db.execute(text(sql["CREATE_IS_AXIS_BOX_FUNC"]))
        await db.execute(text(sql["CREATE_WALL_OPENING_DIFF_FUNC"]))
        # Independent oracle: 5*.2*3 - 2*1*.2 = 2.6 m3.
        await db.execute(text(f"""WITH fixture AS (
            SELECT ST_Extrude(ST_Force3D(ST_MakeEnvelope(0,0,5,.2)),0,0,3) AS wall,
                   ST_Extrude(ST_Translate(ST_Force3D(ST_MakeEnvelope(1,-.5,3,.7)),0,0,1),0,0,1) AS opening)
            INSERT INTO {TABLE}(run_id,solid,net)
            SELECT :id,wall,pg_temp.subtract_wall_openings(wall,ARRAY[opening]) FROM fixture"""), {"id": run_id})
        source = (await db.execute(text(f"""SELECT ST_Volume(net) AS volume,
            md5(ST_AsEWKB(net)::text) AS geometry_hash,
            (SELECT count(*) FROM pg_temp.wall_prism_results) AS proof_count
            FROM {TABLE} WHERE run_id=:id"""), {"id": run_id})).mappings().one()
        assert source["proof_count"] == 1 and abs(source["volume"] - 2.6) < 1e-10, dict(source)
        source = dict(source)
        await db.commit()
    await source_engine.dispose()

    # A new engine forces a new PostgreSQL connection; no generation proof survives.
    target_engine = create_async_engine(URL)
    async with AsyncSession(target_engine) as db:
        await check_database(db)
        target_pid = (await db.execute(text("SELECT pg_backend_pid()"))).scalar_one()
        assert target_pid != source_pid
        absent_before = (await db.execute(text("SELECT to_regclass('pg_temp.wall_prism_results') IS NULL"))).scalar_one()
        assert absent_before
        await db.execute(text("CREATE TEMP TABLE floors(id uuid,project_id uuid)"))
        await db.execute(text("CREATE TEMP TABLE members(id uuid,floor_id uuid,type text,is_deleted bool,solid_geometry geometry,net_geometry geometry)"))
        await db.execute(text("INSERT INTO pg_temp.floors VALUES (:id,:id)"), {"id": run_id})
        await db.execute(text(f"""INSERT INTO pg_temp.members
            SELECT run_id,run_id,'WAL',false,solid,net FROM {TABLE} WHERE run_id=:id"""), {"id": run_id})
        saved_hash = (await db.execute(text("SELECT md5(ST_AsEWKB(net_geometry)::text) FROM pg_temp.members"))).scalar_one()
        assert saved_hash == source["geometry_hash"]
        result = await verify(db, run_id)
        proof_count = (await db.execute(text("SELECT count(*) FROM pg_temp.wall_prism_results"))).scalar_one()
        assert proof_count == 0
        assert result.is_valid and result.invalid_geometry_count == 0
        assert abs(result.total_solid_volume - 3) < 1e-10
        assert abs(result.total_net_volume - 2.6) < 1e-10
        assert abs(result.volume_difference - .4) < 1e-10
        await db.rollback()
    await target_engine.dispose()
    assert hashlib.sha256(SQL_SOURCE.read_bytes()).hexdigest() == sql_hash
    print(json.dumps({"passed": True, "synthetic_only": True, "database": DATABASE,
                      "public_business_tables_accessed": False, "saved_fixture_table": TABLE,
                      "run_id": str(run_id), "source_pid": source_pid, "target_pid": target_pid,
                      "different_connection": True, "proof_table_absent_before": absent_before,
                      "proof_count_after": proof_count, "source_fast_output": source,
                      "method_source_sha256": method_hash, "sql_source_sha256": sql_hash,
                      "result": asdict(result)}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
