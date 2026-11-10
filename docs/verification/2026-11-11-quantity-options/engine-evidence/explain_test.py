"""Scratch: EXPLAIN plans of the cross-floor candidate searches on the 5-floor synthetic frame."""
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

from src.db.models import Floor, Project
from src.db.queries import spatial_queries as sq
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from tests.test_zz_bench_floors import build

OUT = Path('/proof')


async def test_explain(async_db_session, test_organization, test_user):
    db = async_db_session
    project = Project(id=uuid4(), name="explain", organization_id=test_organization.id, created_by=test_user.id)
    floors = [Floor(id=uuid4(), project_id=project.id, name=f"{k+1}F", elevation=3.5*k) for k in range(5)]
    db.add_all([project, *floors]); await db.flush()
    db.add_all(build(project, floors)); await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await db.execute(sq.BATCH_INIT_NET_GEOMETRY, {"project_id": str(project.id)})
    for stmt in (sq.CREATE_PLANAR_FACE_METRICS_FUNC, sq.CREATE_WALL_PLANAR_FACES_FUNC, sq.CREATE_SOLID_COMPONENTS_FUNC,
                 sq.CREATE_IS_AXIS_BOX_FUNC, sq.CREATE_AXIS_BOX_DIFF_FUNC, sq.CREATE_ITERATIVE_3D_DIFF_FUNC,
                 sq.CREATE_CALC_NORMAL_FUNC, sq.CREATE_CALC_AREA_FUNC, sq.CREATE_COPLANAR_OVERLAP_FUNC,
                 sq.CREATE_OUTWARD_NORMAL_FUNC, sq.CREATE_PRIORITY_FUNC, sq.CREATE_CONTACT_AREA_FUNC,
                 sq.CREATE_FAST_CONTACT_FUNC, sq.CREATE_PLANAR_CONTACT_AREA_FUNC):
        await db.execute(stmt)
    await db.execute(text("ANALYZE members")); await db.execute(text("ANALYZE floors"))
    out = []
    chain = dict(sq.build_priority_chain())
    for cross in (True, False):
        for target in ("WAL", "GIR"):
            q = "EXPLAIN " + sq.BATCH_DIFF_BY_TYPE_SAFE.text
            plan = (await db.execute(text(q), {"project_id": str(project.id), "target_type": target,
                    "subtrahend_types": chain[target], "ns_first": False, "cross_floor": cross})).scalars().all()
            out.append(f"### BATCH_DIFF target={target} cross_floor={cross}\n" + "\n".join(plan))
        q = "EXPLAIN " + sq.CALC_FACE_CONTACTS_ONE_FLOOR.text
        plan = (await db.execute(text(q), {"project_id": str(project.id), "floor_id": str(floors[2].id),
                "include_mlit_contacts": True, "cross_floor": cross})).scalars().all()
        out.append(f"### FACE_CONTACTS_ONE_FLOOR floor=3F cross_floor={cross}\n" + "\n".join(plan))
    (OUT / 'explain.txt').write_text("\n\n".join(out))
