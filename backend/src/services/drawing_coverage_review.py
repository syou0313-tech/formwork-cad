"""図面の拾い漏れ・重複は、部材単体の確認と別に全体照合する。"""
import hashlib
import json
from collections import Counter, defaultdict

from sqlalchemy import select
from src.db.models import Drawing, Floor, Member


def build_drawing_coverage(project, drawings, members):
    counts = Counter((str(m.source_drawing_id), m.source_page) for m in members if not m.is_deleted)
    groups = defaultdict(list)
    for m in members:
        if not m.is_deleted:
            # 同種・同位置・同寸法は候補。別部材の可能性があるので自動削除しない。
            key = (str(m.floor_id), m.type, m.pos_x, m.pos_y, m.pos_z, m.width, m.depth, m.height)
            groups[key].append(str(m.id))
    duplicates = [ids for ids in groups.values() if len(ids) > 1]
    pages = [{"drawing_id": str(d.id), "filename": d.filename, "page": p,
              "member_count": counts[(str(d.id), p)]}
             for d in drawings for p in range(1, (d.page_count or 1) + 1)]
    fields = ("id", "floor_id", "type", "name", "source_drawing_id", "source_page", "source_bbox",
              "pos_x", "pos_y", "pos_z", "width", "depth", "height", "is_deleted")
    snapshot = {"version": 1, "drawings": [(str(d.id), d.content_sha256, d.page_count) for d in drawings],
                "members": [{k: getattr(m, k) for k in fields} for m in members]}
    fingerprint = hashlib.sha256(json.dumps(snapshot, sort_keys=True, default=str,
        separators=(",", ":")).encode()).hexdigest()
    saved = (project.settings or {}).get("drawing_coverage_review") or {}
    required = bool(drawings)
    return {"fingerprint": fingerprint, "required": required,
            "is_confirmed": not required or saved.get("fingerprint") == fingerprint,
            "pages": pages, "possible_duplicates": duplicates,
            "unassigned_count": sum(not m.source_drawing_id and not m.is_deleted for m in members),
            "review": saved if saved.get("fingerprint") == fingerprint else None}


async def project_drawing_coverage(db, project):
    drawings = (await db.execute(select(Drawing).where(Drawing.project_id == project.id)
                                .order_by(Drawing.id))).scalars().all()
    members = (await db.execute(select(Member).join(Floor).where(Floor.project_id == project.id)
                               .order_by(Member.id))).scalars().all()
    return build_drawing_coverage(project, drawings, members)
