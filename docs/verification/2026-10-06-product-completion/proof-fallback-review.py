"""Run with dependency image, internal test network, source RO, no settings import."""
import ast
import asyncio
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from src.services.calculation_constants import VerificationResult

ROOT = Path("/app/src")
DATABASE = "formwork_test_performance_checks_20261006"
PROJECT = UUID("00000000-0000-4000-a000-000000006699")


def real_verify_method():
    service = (ROOT / "services/spatial_calculation_service_v2.py").read_bytes()
    queries = ast.parse((ROOT / "db/queries/spatial_queries.py").read_text())
    ddl = next(node.value.value for node in queries.body if isinstance(node, ast.Assign)
               and any(isinstance(target, ast.Name) and target.id == "WALL_PRISM_CACHE_DDL"
                       for target in node.targets))
    tree = ast.parse(service)
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef)
               and node.name == "SpatialCalculationServiceV2")
    method = next(node for node in cls.body if isinstance(node, ast.AsyncFunctionDef)
                  and node.name == "verify_calculation")
    method.decorator_list = []
    namespace = {"UUID": UUID, "AsyncSession": AsyncSession, "text": text,
                 "VerificationResult": VerificationResult,
                 "sq": SimpleNamespace(CREATE_WALL_PRISM_CACHE=text(ddl))}
    exec(compile(ast.Module(body=[method], type_ignores=[]), "<actual-verify-method>", "exec"), namespace)
    return namespace["verify_calculation"], hashlib.sha256(service).hexdigest()


async def main():
    verify, source_hash = real_verify_method()
    engine = create_async_engine(f"postgresql+asyncpg://postgres@auditdb:5432/{DATABASE}")
    async with AsyncSession(engine) as db:
        assert (await db.execute(text("SELECT current_database()"))).scalar_one() == DATABASE
        absent_before = (await db.execute(text("SELECT to_regclass('pg_temp.wall_prism_results') IS NULL"))).scalar_one()
        assert absent_before
        await db.execute(text("SET statement_timeout=5000"))
        # Session-local shadows prevent any public application fixture access.
        await db.execute(text("CREATE TEMP TABLE floors(id uuid,project_id uuid)"))
        await db.execute(text("CREATE TEMP TABLE members(id uuid,floor_id uuid,type text,is_deleted bool,solid_geometry geometry,net_geometry geometry)"))
        await db.execute(text("INSERT INTO pg_temp.floors VALUES (:id,:id)"), {"id": PROJECT})
        await db.execute(text("""INSERT INTO pg_temp.members VALUES (:id,:id,'WAL',false,
            ST_Extrude(ST_Force3D(ST_MakeEnvelope(0,0,5,.2)),0,0,3),
            ST_Extrude(ST_Force3D(ST_MakeEnvelope(0,0,4,.2)),0,0,3))"""), {"id": PROJECT})
        result = await verify(db, PROJECT)
        proof_count = (await db.execute(text("SELECT count(*) FROM pg_temp.wall_prism_results"))).scalar_one()
        assert proof_count == 0
        assert result.is_valid and result.invalid_geometry_count == 0
        assert abs(result.total_solid_volume - 3) < 1e-10
        assert abs(result.total_net_volume - 2.4) < 1e-10
        assert abs(result.volume_difference - .6) < 1e-10
        print(json.dumps({"passed": True, "database": DATABASE, "synthetic_only": True,
                          "public_business_tables_accessed": False, "fresh_session": True,
                          "proof_table_absent_before": absent_before, "proof_count_after": proof_count,
                          "method_source_sha256": source_hash, "result": asdict(result)}, indent=2))
        await db.rollback()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
