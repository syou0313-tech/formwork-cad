"""拾いの照合表。部材は現在の所属階に一度だけ載せ、出所のない部材も残す。"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select

from src.db.models import Floor
from src.services.drawing_coverage_review import project_drawing_coverage
from src.services.reading_overlaps import find_overlaps
from src.services.reading_sources import ReviewSource


def _summary(rows, details, outside, overlapping):
    ids = {str(item["id"]) for item in rows}
    included = [details[mid] for mid in ids if mid not in outside]
    counted = [d for d in included if d["calculation_status"] != "excluded"]
    # 採用値は工区按分・部材ごとの丸めを終えた値。全て除外なら、計算済みのゼロと区別する。
    def total(key):
        return float(sum(Decimal(str(item[key])) for item in counted)) if counted else None

    return {
        "member_count": len(ids),
        "counted": len(counted),
        "excluded": len(included) - len(counted),
        "outside": len(ids & outside),
        "provisional": sum(d["calculation_status"] == "provisional" for d in counted),
        "unconfirmed": sum(bool(d["input_status"]["confirmation_required"])
                           and not d["input_status"]["is_confirmed"] for d in included),
        "overlapping": len(ids & overlapping),
        "area": total("formwork_area"),
        "volume": total("concrete_volume"),
    }


def _source_note(origin, page):
    if origin is None:
        return None
    if origin.invalid or not page:
        return "取込元の頁・範囲を特定できません"
    if page["status"] == "excluded":
        return "対象外の頁に部材があります"
    if page["status"] == "failed":
        return "頁の分類に失敗しています"
    if not origin.digest or not page.get("content_sha256"):
        return "取込時と同じ原図か未確認です"
    if origin.digest != page["content_sha256"].lower():
        return "取込時から原図が変わっています"
    return None


def build_takeoff_review(floors, inputs, calculation, coverage, *, stale):
    """原図×頁×取込範囲ごとに比較する。図面の全頁確認・承認とは独立した読み出し。"""
    details = {item["id"]: item for item in calculation["details"]}
    outside = set((calculation.get("work_zone") or {}).get("outside_ids") or [])
    overlapping = {mid for match in find_overlaps(inputs) for mid in match["member_ids"]}
    pages = {(p["drawing_id"], p["page"]): p for p in coverage["pages"]}
    filenames = {p["drawing_id"]: p["filename"] for p in coverage["pages"]}
    groups = defaultdict(lambda: defaultdict(list))
    for row in inputs:
        groups[str(row["floor_id"])][ReviewSource.for_member(row)].append(row)

    sources = []
    for fid, name in floors:
        fid = str(fid)
        # まだ部材を取り込んでいない階も表示する。出所のない手入力は独立した行に置く。
        by_origin = groups.get(fid) or {None: []}
        def order(origin):
            page = pages.get((origin.drawing_id, origin.page)) if origin else None
            return (not origin, page["filename"] if page else "",
                    origin.page if origin else 0, origin.id if origin else "")

        for origin in sorted(by_origin, key=order):
            page = pages.get((origin.drawing_id, origin.page)) if origin else None
            sources.append({
                "floor_id": fid, "floor_name": name,
                "source_id": origin.id if origin else None,
                "filename": filenames.get(origin.drawing_id) if origin else None,
                "page": page["page"] if page else None,
                "page_status": page["status"] if page else None,
                "region_count": len(origin.rectangles) if origin else 0,
                "moved": bool(origin and origin.plan_floor_id != fid),
                "note": _source_note(origin, page),
                **_summary(by_origin[origin], details, outside, overlapping),
            })

    return {
        "stale": stale or any(row.get("calculation_stale_at") is not None for row in inputs),
        "zone_issues": bool((calculation.get("work_zone") or {}).get("errors")),
        "totals": _summary(inputs, details, outside, overlapping),
        "sources": sources,
        "page_count": len(pages),
        "unresolved_page_count": coverage["summary"]["unresolved_page_count"],
        "empty_pages": [
            {"drawing_id": page["drawing_id"], "filename": page["filename"],
             "page": page["page"], "status": page["status"]}
            for page in pages.values() if page["member_count"] == 0
        ],
        "coverage_issues": coverage["inventory_issues"],
    }


async def read_takeoff_review(db, project, inputs, calculation):
    floors = (await db.execute(select(Floor.id, Floor.name).where(
        Floor.project_id == project.id).order_by(Floor.elevation, Floor.id))).all()
    coverage = await project_drawing_coverage(db, project)
    return await run_in_threadpool(build_takeoff_review, floors, inputs, calculation, coverage,
                                   stale=project.calculation_stale_at is not None)
