"""専用DB合成壁: φ0.06開口の分割と1e-4㎡面filter境界を比較する。"""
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
    output = {"diameter": .06, "wall": [5, 3, .2], "variants": {}}
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        await db.execute(text("SET statement_timeout='90s'"))
        org = Organization(id=uuid4(), name="Synthetic tiny circle", slug=f"tiny-{uuid4().hex}")
        project = Project(id=uuid4(), name="Synthetic tiny circle", organization_id=org.id,
                          settings={"edge_face_policy": "include"})
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
        wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
                      width=5, depth=.2, height=3, pos_x=2.5, pos_y=0, pos_z=1.5)
        opening = Opening(id=uuid4(), member_id=wall.id, type="AW", name="O1", shape="circle",
                          diameter=.06, width=.06, height=.06, area=pi*.03**2, offset_x=2.8, offset_z=.9)
        db.add_all([org, project, floor, wall, opening])
        await db.commit()
        await Spatial.generate_polygons_from_params(db, project.id)
        await Spatial.generate_solids(db, project.id)
        await OpeningProcessingService.ensure_wkt_for_project(db, project.id)
        await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
        await db.execute(sq.CREATE_WALL_OPENING_DIFF_FUNC)
        for name, expression in (
            ("reference_3d", "ST_3DDifference(ST_MakeSolid(m.solid_geometry),ST_MakeSolid(o.geometry))"),
            ("prism_2d", "pg_temp.subtract_wall_openings(m.solid_geometry,ARRAY[o.geometry])"),
        ):
            start = perf_counter()
            print(json.dumps({"stage": name, "status": "starting"}), flush=True)
            await db.execute(text(f"UPDATE members SET net_geometry=(SELECT {expression} FROM members m "
                                  "JOIN openings o ON o.member_id=m.id WHERE m.id=:id) WHERE id=:id"), {"id": wall.id})
            variant = {"difference_seconds": round(perf_counter()-start,3), "modes": {}}
            for mode in (CalculationMode.STANDARD, CalculationMode.NET):
                areas, breakdown = await Spatial.compute_formwork_breakdown(db, project.id, mode)
                bd = breakdown[str(wall.id)]
                variant["modes"][mode.value] = {"area": areas[wall.id], "gross": bd["gross_faces_area"],
                    "small_opening_addback": bd["small_opening_addback"], "reveal": bd["opening_reveal_excluded_area"],
                    "face_count": bd["face_count"], "bottom": bd["bottom_formwork"]["net_area_m2"]}
            variant["face_filter"] = dict((await db.execute(text("""
                SELECT count(*) all_faces, count(*) FILTER(WHERE area<=0.0001) ignored_faces,
                       SUM(area) FILTER(WHERE area<=0.0001) ignored_area,
                       SUM(area) all_area
                FROM (SELECT pg_temp.calc_3d_polygon_area(d.geom) area FROM members m
                      CROSS JOIN LATERAL ST_Dump(m.net_geometry) d WHERE m.id=:id) faces
            """), {"id": wall.id})).mappings().one())
            output["variants"][name] = variant
            print(json.dumps({name: variant}), flush=True)
    await engine.dispose()
    print("RESULT_JSON=" + json.dumps(output), flush=True)


asyncio.run(main())
