"""Scratch benchmark (not committed): synthetic N-floor frame, timing of the production pipeline.

Per floor (floor height 3.5 m, elevations 0, 3.5, 7.0, ...):
  columns 6x5 grid (6 m spacing) 0.6x0.6, z 0..3.5 (floor-relative)
  beams on every grid line between columns, 0.4x0.7, registered on the floor ABOVE's level:
     here registered on this floor with pos_z = -0.35 (hanging below this floor's FL -> overlaps the lower floor's columns)
  slabs 5x4 bays 6x6x0.15 at this floor's FL (pos_z = -0.075)
  perimeter walls 0.2 thick between columns, z 0..3.5
Floors 2..N carry beams/slabs (floor 1 has none below its FL).
"""
import json, time
from pathlib import Path
from uuid import uuid4

from src.db.models import Floor, Member, Project
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

OUT = Path('/proof')


def build(project, floors):
    ms = []
    for i, f in enumerate(floors):
        for cx in range(6):
            for cy in range(5):
                ms.append(Member(id=uuid4(), floor_id=f.id, name=f"C{i}-{cx}-{cy}", type="COL", width=.6, depth=.6, height=3.5,
                                 pos_x=cx*6, pos_y=cy*6, pos_z=1.75))
        for cy in range(5):
            for cx in range(5):
                ms.append(Member(id=uuid4(), floor_id=f.id, name=f"WX{i}-{cx}-{cy}", type="WAL", width=6, depth=.2, height=3.5,
                                 pos_x=cx*6+3, pos_y=cy*6, pos_z=1.75)) if cy in (0, 4) else None
        for cx in (0, 5):
            for cy in range(4):
                ms.append(Member(id=uuid4(), floor_id=f.id, name=f"WY{i}-{cx}-{cy}", type="WAL", width=.2, depth=6, height=3.5,
                                 pos_x=cx*6, pos_y=cy*6+3, pos_z=1.75))
        if i == 0:
            continue
        for cy in range(5):
            for cx in range(5):
                ms.append(Member(id=uuid4(), floor_id=f.id, name=f"GX{i}-{cx}-{cy}", type="GIR", width=6, depth=.4, height=.7,
                                 pos_x=cx*6+3, pos_y=cy*6, pos_z=-.35))
        for cx in range(6):
            for cy in range(4):
                ms.append(Member(id=uuid4(), floor_id=f.id, name=f"GY{i}-{cx}-{cy}", type="GIR", width=.4, depth=6, height=.7,
                                 pos_x=cx*6, pos_y=cy*6+3, pos_z=-.35))
        for cx in range(5):
            for cy in range(4):
                ms.append(Member(id=uuid4(), floor_id=f.id, name=f"S{i}-{cx}-{cy}", type="SLB", width=6, depth=6, height=.15,
                                 pos_x=cx*6+3, pos_y=cy*6+3, pos_z=-.075))
    return ms


async def test_bench(async_db_session, test_organization, test_user):
    db = async_db_session
    results = {}
    for n in (1, 3, 5):
        for label, settings in (("cross_on", {}), ("cross_off", {"cross_floor_contacts": False})):
            project = Project(id=uuid4(), name=f"bench{n}{label}", organization_id=test_organization.id,
                              created_by=test_user.id, settings=settings)
            floors = [Floor(id=uuid4(), project_id=project.id, name=f"{k+1}F", elevation=3.5*k) for k in range(n)]
            db.add_all([project, *floors]); await db.flush()
            ms = build(project, floors); db.add_all(ms); await db.commit()
            await Spatial.generate_polygons_from_params(db, project.id)
            t0 = time.monotonic()
            res = await Spatial.run_optimized_pipeline(db, project.id, force_recalc=True)
            total = time.monotonic() - t0
            t1 = time.monotonic()
            areas, _ = await Spatial.compute_formwork_breakdown(db, project.id)
            faces = time.monotonic() - t1
            results[f"{n}F-{label}"] = {"members": len(ms), "pipeline_s": round(total, 2), "face_contacts_s": round(faces, 2),
                                        "sum_area": round(sum(areas.values()), 2), "status": res.get("status")}
            print(results[f"{n}F-{label}"], flush=True)
    (OUT / 'bench.json').write_text(json.dumps(results, indent=1))
