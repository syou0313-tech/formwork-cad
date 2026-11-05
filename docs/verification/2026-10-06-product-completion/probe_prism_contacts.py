"""Disposable contract DB only: compare 3D/2D opening surfaces under identical contacts."""
import asyncio
import json
from math import pi
from time import perf_counter
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.config import settings
from src.db.models import Base, Floor, Member, Opening, Organization, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import CalculationMode
from src.services.opening_service import OpeningProcessingService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


async def main():
    url = make_url(settings.DATABASE_URL)
    if url.host != "auditdb" or url.database != "formwork_test_contract_20261006":
        raise RuntimeError("Dedicated synthetic contract DB required")
    engine = create_async_engine(settings.DATABASE_URL)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    output = {"model": "5x3x0.2 WAL + diameter1.2 opening + external COL touching y=0.1", "steps": []}
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        await db.execute(text("SET statement_timeout='75s'"))
        org = Organization(id=uuid4(), name="Synthetic prism contact", slug=f"prism-{uuid4().hex}")
        project = Project(id=uuid4(), name="Synthetic prism contact", organization_id=org.id,
                          settings={"edge_face_policy": "include"})
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
        wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
                      width=5, depth=.2, height=3, pos_x=2.5, pos_y=0, pos_z=1.5)
        column = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                        width=.4, depth=1.2, height=3, pos_x=.2, pos_y=.7, pos_z=1.5)
        opening = Opening(id=uuid4(), member_id=wall.id, type="AW", name="O1", shape="circle",
                          diameter=1.2, width=1.2, height=1.2, area=pi*.6**2, offset_x=2.8, offset_z=.9)
        db.add_all([org, project, floor, wall, column, opening])
        await db.commit()
        await Spatial.generate_polygons_from_params(db, project.id)
        await Spatial.generate_solids(db, project.id)
        await OpeningProcessingService.ensure_wkt_for_project(db, project.id)
        await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
        await db.execute(sq.CREATE_WALL_OPENING_DIFF_FUNC)
        await db.execute(text("CREATE TEMP TABLE prism_variants (name text, geom geometry)"))
        for name, expression in [
            ("reference_3d", "ST_3DDifference(ST_MakeSolid(m.solid_geometry),ST_MakeSolid(o.geometry))"),
            ("prism_2d", "pg_temp.subtract_wall_openings(m.solid_geometry,ARRAY[o.geometry])"),
        ]:
            start = perf_counter()
            await db.execute(text(f"INSERT INTO prism_variants SELECT :name, {expression} "
                                  "FROM members m JOIN openings o ON o.member_id=m.id WHERE m.id=:mid"),
                             {"name": name, "mid": wall.id})
            output["steps"].append({"phase": name, "seconds": round(perf_counter()-start, 3)})
            print(json.dumps(output["steps"][-1]), flush=True)
        output["opening_bbox"] = dict((await db.execute(text(
            "SELECT ST_XMin(geometry) xmin,ST_XMax(geometry) xmax,ST_ZMin(geometry) zmin,ST_ZMax(geometry) zmax "
            "FROM openings WHERE id=:id"), {"id": opening.id})).mappings().one())
        output["surfaces"] = [dict(row) for row in (await db.execute(text(
            "SELECT name,ST_NumGeometries(geom) faces,ST_NPoints(geom) points FROM prism_variants"))).mappings()]
        output["cases"] = []
        for x0, width in [(0, .4), (0, .8), (0, 1.2), (0, 2), (1, .4), (1, .8), (4.5, .5)]:
            await db.execute(text("""UPDATE members SET width=:width,pos_x=:x,
                geometry=ST_MakeEnvelope(:x0,0.1,:x1,1.3,0),
                solid_geometry=ST_Extrude(ST_MakeEnvelope(:x0,0.1,:x1,1.3,0),0,0,3),
                net_geometry=ST_Extrude(ST_MakeEnvelope(:x0,0.1,:x1,1.3,0),0,0,3)
                WHERE id=:id"""), {"width": width, "x": x0+width/2, "x0": x0, "x1": x0+width, "id": column.id})
            case = {"column_x_interval": [x0, x0+width], "nominal_contact": width*3, "variants": {}}
            for variant in ("reference_3d", "prism_2d"):
                await db.execute(text("UPDATE members SET net_geometry=(SELECT geom FROM prism_variants WHERE name=:v) WHERE id=:id"),
                                 {"v": variant, "id": wall.id})
                start = perf_counter()
                areas, breakdown = await Spatial.compute_formwork_breakdown(db, project.id)
                bd = breakdown[str(wall.id)]
                case["variants"][variant] = {
                    "area": areas.get(wall.id), "gross": bd["gross_faces_area"],
                    "deduction": bd["contact_deduction"], "reveal": bd["opening_reveal_excluded_area"],
                    "bottom": bd["bottom_formwork"]["net_area_m2"],
                    "contacts": [{"area": c["contact_area"], "deducted": c["deducted"]} for c in bd["contacts"]],
                    "seconds": round(perf_counter()-start,3),
                }
            output["cases"].append(case)
            print(json.dumps(case), flush=True)
    await engine.dispose()
    print("RESULT_JSON=" + json.dumps(output), flush=True)


asyncio.run(main())
