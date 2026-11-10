"""Scratch: record the scene values on old (HEAD) and new code. Uses only APIs present in both."""
import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

from src.db.models import Floor, Member, Opening, Project
from src.services.calculation_constants import CalculationMode
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

OUT = Path('/proof/scene-values.json')


def M(floor, kind, w, d, h, x, y, z, name):
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind, width=w, depth=d, height=h,
                  pos_x=x, pos_y=y, pos_z=z, is_confirmed=True)


async def scene(db, org, user, label, build, settings=None, elevations=(0, 3.5), openings=None):
    project = Project(id=uuid4(), name=label, organization_id=org.id, created_by=user.id, settings=settings or {})
    floors = [Floor(id=uuid4(), project_id=project.id, name=f"{i+1}F", elevation=e) for i, e in enumerate(elevations)]
    db.add_all([project, *floors])
    await db.flush()
    members = build(*floors)
    db.add_all(members)
    await db.flush()
    for o in (openings or (lambda ms: []))(members):
        db.add(o)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    from src.services.opening_service import OpeningProcessingService
    await OpeningProcessingService.ensure_wkt_for_project(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    areas, _ = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    out = {}
    for m in members:
        vol = (await db.execute(text("SELECT ST_Volume(net_geometry), ST_ZMax(solid_geometry)::text FROM members WHERE id=:id"), {"id": m.id})).one()
        out[m.name] = {"area": areas.get(m.id), "net_volume": round(float(vol[0]), 6), "solid_zmax": vol[1]}
    return out


async def test_record(async_db_session, test_organization, test_user):
    db, org, user = async_db_session, test_organization, test_user
    res = {}
    res["T_ew"] = await scene(db, org, user, "T", lambda f1, f2: [M(f1, "WAL", 6, .2, 3, 0, 0, 1.5, "W1"), M(f1, "WAL", .2, 4, 3, 0, 2, 1.5, "W2")])
    res["T_ns"] = await scene(db, org, user, "Tns", lambda f1, f2: [M(f1, "WAL", 6, .2, 3, 0, 0, 1.5, "W1"), M(f1, "WAL", .2, 4, 3, 0, 2, 1.5, "W2")], settings={"same_type_order": "ns_first"})
    res["L"] = await scene(db, org, user, "L", lambda f1, f2: [M(f1, "WAL", 5, .2, 3, 2.5, 0, 1.5, "W1"), M(f1, "WAL", .2, 5, 3, 0, 2.5, 1.5, "W2")])
    res["cross"] = await scene(db, org, user, "X", lambda f1, f2: [M(f1, "WAL", 6, .2, 3, 0, 0, 1.5, "W1"), M(f1, "WAL", .2, 6, 3, 0, 0, 1.5, "W2")])
    res["slabs"] = await scene(db, org, user, "S", lambda f1, f2: [M(f1, "SLB", 4, 3, .2, 2, 1.5, 2.9, "S1"), M(f1, "SLB", 4, 3, .2, 5, 1.5, 2.9, "S2")])
    wall_beam = lambda f1, f2: [M(f1, "WAL", 6, .2, 3.5, 3, 0, 1.75, "W1"), M(f2, "GIR", 6, .4, .7, 3, 0, -.35, "G1")]
    slab_wall = lambda f1, f2: [M(f1, "WAL", 6, .2, 3.35, 3, 10, 1.675, "W2"), M(f2, "SLB", 6, 4, .15, 3, 10, -.075, "S1")]
    res["wall_beam"] = await scene(db, org, user, "WB", wall_beam)
    res["slab_on_wall"] = await scene(db, org, user, "SW", slab_wall)
    res["wall_beam_off"] = await scene(db, org, user, "WBoff", wall_beam, settings={"cross_floor_contacts": False})
    res["same_elevation"] = await scene(db, org, user, "SE", lambda f1, f2: [M(f1, "WAL", 6, .2, 3.5, 3, 0, 1.75, "W1"), M(f2, "GIR", 6, .4, .7, 3, 0, 3.15, "G1")], elevations=(0, 0))
    res["sliver"] = await scene(db, org, user, "SL", lambda f1, f2: [M(f1, "SLB", 4, 3, .15, 2, 1.5, .025, "S"), M(f1, "GIR", 3, .3, .7, 2, 1.5, -.25, "G")])
    res["door"] = await scene(db, org, user, "D", lambda f1, f2: [M(f1, "WAL", 4, .2, 3, 0, 0, 1.5, "W")], elevations=(2.8, 6.3),
                              openings=lambda ms: [Opening(id=uuid4(), member_id=ms[0].id, type="WD", name="D-1", shape="rect", width=.9, height=2.0, offset_x=1.0, offset_z=0, area=1.8)])
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str))
