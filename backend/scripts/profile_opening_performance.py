"""合成壁だけで開口処理を工程別に測定。実案件DBへの接続は拒否する。"""
import argparse
import asyncio
import hashlib
import json
import logging
from collections import defaultdict
from dataclasses import asdict
from math import pi
from time import perf_counter
from uuid import uuid4

from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.config import settings
from src.db.models import Base, Floor, Member, Opening, Organization, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import CalculationMode
from src.services.opening_service import OpeningProcessingService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


def sql_stage(statement: str) -> str:
    if "WITH opening_faces AS MATERIALIZED" in statement:
        return "face_contacts"
    if "UPDATE members SET net_geometry = pg_temp.subtract_wall_openings" in statement:
        return "wall_opening_difference"
    if "WITH targets AS" in statement and "subtrahends AS" in statement:
        return "member_difference"
    if "ST_Buffer(ST_MakePoint" in statement:
        return "circle_solid_generation"
    return statement.lstrip().split(None, 1)[0] if statement.strip() else "empty"


async def profile(shape: str, count: int, reference: bool = False) -> dict:
    url = make_url(settings.DATABASE_URL)
    if url.host != "auditdb" or url.database != "formwork_test_performance_20261006":
        raise RuntimeError("This profiler only accepts the dedicated disposable performance database")
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    if reference:
        # 変更前の開口専用反復を固定。一般部材Boolean/製品SQLを書き換えない。
        sq.CREATE_WALL_OPENING_DIFF_FUNC = text("""
        CREATE OR REPLACE FUNCTION pg_temp.subtract_wall_openings(target geometry, openings geometry[])
        RETURNS geometry AS $$ DECLARE result geometry:=target; opening geometry; difference geometry;
        BEGIN IF openings IS NULL THEN RETURN target; END IF;
        FOREACH opening IN ARRAY openings LOOP
            IF ST_IsEmpty(result) THEN RETURN result; END IF;
            IF opening IS NULL THEN RAISE EXCEPTION 'Wall opening geometry is missing'; END IF;
            difference:=ST_3DDifference(ST_MakeSolid(result),ST_MakeSolid(opening));
            IF difference IS NULL THEN RAISE EXCEPTION 'Wall opening difference returned NULL'; END IF;
            result:=ST_Force3D(difference);
        END LOOP; RETURN result; END; $$ LANGUAGE plpgsql;
        """)
    sql_times: dict = defaultdict(lambda: {"seconds": 0.0, "calls": 0})
    phase = "setup"

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def before(_conn, _cursor, _statement, _parameters, context, _executemany):
        context.profile_started_at = perf_counter()

    @event.listens_for(engine.sync_engine, "after_cursor_execute")
    def after(_conn, _cursor, statement, _parameters, context, _executemany):
        result = sql_times[f"{phase}:{sql_stage(statement)}"]
        result["seconds"] += perf_counter() - context.profile_started_at
        result["calls"] += 1

    phases = {}
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        await db.execute(text("SET statement_timeout='90s'"))
        org = Organization(id=uuid4(), name="Synthetic performance", slug=f"perf-{uuid4().hex}")
        project = Project(id=uuid4(), organization_id=org.id, name="Synthetic opening profile",
                          settings={"edge_face_policy": "include"})
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
        db.add_all([org, project, floor])
        await db.flush()
        for index in range(count):
            wall = Member(id=uuid4(), floor_id=floor.id, name=f"W{index:02}", type="WAL",
                          width=5, depth=.2, height=3, pos_x=2.5+index*10, pos_y=0, pos_z=1.5)
            db.add(wall)
            await db.flush()
            kinds = ("circle", "rect") if shape == "mixed" else (shape,)
            for offset, kind in enumerate(kinds):
                circle = kind == "circle"
                width, height = (1.2, 1.2) if circle else (1, 2)
                db.add(Opening(id=uuid4(), member_id=wall.id, name=f"O{offset}", type="AW",
                               width=width, height=height, offset_x=.5+offset*2.5, offset_z=.5,
                               area=pi*.6**2 if circle else 2,
                               shape=kind, diameter=1.2 if circle else None))
        await db.commit()
        operations = [
            ("polygons", lambda: Spatial.generate_polygons_from_params(db, project.id)),
            ("solids", lambda: Spatial.generate_solids(db, project.id)),
            ("opening_shapes", lambda: OpeningProcessingService.ensure_wkt_for_project(db, project.id)),
            ("net_geometry", lambda: Spatial.calculate_net_geometries_batch(db, project.id)),
            ("verification", lambda: Spatial.verify_calculation(db, project.id)),
            ("standard_area", lambda: Spatial.compute_formwork_breakdown(db, project.id)),
            ("net_area", lambda: Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.NET)),
        ]
        area_results = {}
        for phase, operation in operations:
            if phase == "verification" and reference:
                # 旧SFCGAL体積検証は別の長時間工程。変更前比較は当初測定した差分/面積に限定。
                continue
            started = perf_counter()
            value = await operation()
            phases[phase] = perf_counter() - started
            if phase.endswith("area"):
                area_results[phase] = sorted(value[0].values())
            elif phase == "verification":
                area_results[phase] = asdict(value)
        phase = "shape_verification"
        rows = (await db.execute(text("""
            SELECT m.name, encode(ST_AsEWKB(m.net_geometry), 'hex') AS net_hex,
                   ST_NPoints(m.net_geometry) AS net_points,
                   ST_NumGeometries(o.geometry) AS opening_faces
            FROM members m JOIN openings o ON o.member_id=m.id
            WHERE m.floor_id=:fid ORDER BY m.name, o.name
        """), {"fid": floor.id})).mappings().all()
        geometry = [{"wall": row["name"], "net_sha256": hashlib.sha256(
                        row["net_hex"].encode()).hexdigest(), "net_points": row["net_points"],
                     "opening_faces": row["opening_faces"]} for row in rows]
    await engine.dispose()
    return {"shape": shape, "wall_count": count, "reference_3d": reference, "circle_segments": 128,
            "seconds_by_phase": phases, "sql": dict(sql_times), "areas": area_results,
            "geometry": geometry}


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    parser = argparse.ArgumentParser()
    parser.add_argument("--shape", choices=("circle", "rect", "mixed"), default="circle")
    parser.add_argument("--count", type=int, choices=(1, 10), default=1)
    parser.add_argument("--reference", action="store_true")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(profile(args.shape, args.count, args.reference)), indent=2))
