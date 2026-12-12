"""伏図の置き換え単位。部材を移した階と、その部材を読んだ伏図の階を分ける。"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.queries.spatial_queries import MEMBER_WRITABLE_PREDICATE_M


def _rectangles(regions: list[dict] | None) -> tuple[tuple[float, ...], ...]:
    """順序・同じ矩形の重複・整数/浮動小数の違いで別の出所にしない。"""
    rectangles = set()
    for region in regions or ():
        rect = tuple(float(region[key]) or 0.0 for key in ("x1", "y1", "x2", "y2"))
        if not all(map(math.isfinite, rect)) or rect[0] >= rect[2] or rect[1] >= rect[3]:
            raise ValueError("読取範囲の座標が正しくありません")
        rectangles.add(rect)
    return tuple(sorted(rectangles))


def _overlaps(left, right) -> bool:
    if not left or not right:
        return True  # 指定のない側は頁全体
    return any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
               for a in left for b in right)


def import_source_key(drawing_id: UUID | None, page: int, content_sha256: str, rectangles=()) -> str:
    """階は別に記録する。同じ頁を複数の階に使う現場もある。"""
    file_key = str(drawing_id) if drawing_id else content_sha256
    payload = json.dumps([file_key, page, rectangles], separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


@dataclass(frozen=True)
class ImportSource:
    floor_id: UUID
    drawing_id: UUID | None
    page: int
    content_sha256: str
    rectangles: tuple[tuple[float, ...], ...]
    key: str

    @classmethod
    def make(cls, floor_id, drawing_id, page, content_sha256, jww_regions):
        rectangles = _rectangles(jww_regions)
        key = import_source_key(drawing_id, page, content_sha256, rectangles)
        return cls(floor_id, drawing_id, page, content_sha256, rectangles, key)

    def evidence(self) -> dict:
        return {
            "import_floor_id": str(self.floor_id),
            "import_source_key": self.key,
            "jww_regions": [dict(zip(("x1", "y1", "x2", "y2"), r)) for r in self.rectangles],
        }

    async def previous(self, db: AsyncSession, project_id: UUID, *, empty_demo: bool):
        """同じ頁の既存行をロックし、対応する出所だけを抽出。保管していない図面は原本のハッシュで区別する。"""
        # 先に親行をロックする。開口の追加が並行したときは外部キーのロック待ちになるので、
        # 待機中に確定した子行も見えるよう、保護対象は次の SQL で調べる。
        # 階の複製では読取記録を引き継ぐ。印のない旧版でも、他階で対象にするのは
        # 伏図から直下階に移したと明示された柱と壁に限る。
        ids = (await db.execute(text("""
            SELECT m.id FROM members m JOIN floors f ON f.id = m.floor_id
            WHERE f.project_id = :pid
              AND m.properties->>'copied_from_floor_id' IS NULL
              AND COALESCE(m.ai_extracted->>'import_floor_id',
                           m.ai_extracted->>'plan_floor_id', m.floor_id::text) = :floor
              AND CASE WHEN m.ai_extracted->>'plan_vertical' = 'below' THEN
                  m.type IN ('COL', 'WAL') AND m.ai_extracted->>'plan_floor_id' = :floor
                  AND f.id = (
                      SELECT lower_floor.id FROM floors lower_floor
                      JOIN floors plan ON plan.project_id = lower_floor.project_id
                      WHERE plan.project_id = :pid AND plan.id::text = :floor
                        AND lower_floor.elevation < plan.elevation
                      ORDER BY lower_floor.elevation DESC, lower_floor.name LIMIT 1
                  )
                  ELSE m.floor_id::text = :floor END
              AND (m.source_page = :page OR (:demo AND m.source_page IS NULL))
              AND (m.source_drawing_id = CAST(:drawing AS uuid) OR
                   COALESCE(m.ai_extracted #>> '{reading_observation,source,content_sha256}',
                            m.ai_extracted #>> '{reading_observation,content_sha256}',
                            CASE WHEN :demo AND m.source_drawing_id IS NULL THEN :sha END) = :sha)
              AND (:demo OR jsonb_typeof(m.ai_extracted) = 'object')
            ORDER BY m.id FOR UPDATE OF m
        """), {"pid": project_id, "floor": str(self.floor_id), "drawing": self.drawing_id,
               "page": self.page, "sha": self.content_sha256, "demo": empty_demo})).scalars().all()
        if not ids:
            return [], 0
        rows = (await db.execute(text(f"""
            SELECT m.id, m.source_drawing_id, m.name, m.type, m.width, m.depth, m.height, m.pos_x, m.pos_y, m.pos_z,
                   COALESCE(m.ai_extracted->'plan_read', jsonb_build_object(
                       'type', m.type, 'name', m.name, 'relative_x', m.relative_x,
                       'relative_y', m.relative_y, 'bbox_2d', m.source_bbox)) AS original,
                   m.ai_extracted #>> '{{input_evidence,split_from_variable_height,segment_index}}' AS segment,
                   m.ai_extracted->'jww_regions' AS regions,
                   m.ai_extracted->>'import_source_key' AS source_key,
                   ({MEMBER_WRITABLE_PREDICATE_M}
                    AND NOT COALESCE(m.is_confirmed, false)
                    AND COALESCE(m.properties->>'human_modified', 'false') <> 'true'
                    AND COALESCE(m.review_source, '') <> 'human'
                    AND (NOT COALESCE(m.is_deleted, false) OR m.ai_extracted->>'ended_below' = 'true')
                    AND m.parent_member_id IS NULL
                    AND NOT EXISTS (SELECT 1 FROM members child WHERE child.parent_member_id = m.id)
                    AND NOT EXISTS (SELECT 1 FROM openings o WHERE o.member_id = m.id)
                    AND NOT EXISTS (SELECT 1 FROM rebars r WHERE r.member_id = m.id)
                    AND NOT EXISTS (
                        SELECT 1 FROM confirmations c
                        WHERE c.member_id = m.id AND c.answered_at IS NOT NULL
                    )
                   ) AS writable
            FROM members m JOIN floors f ON f.id = m.floor_id
            WHERE f.project_id = :pid AND m.id = ANY(CAST(:ids AS uuid[]))
            ORDER BY m.id
        """), {"pid": project_id, "ids": ids})).all()
        owned = []
        overlapping = 0
        for row in rows:
            # 直接渡された図面と保管した図面など、同じ原本でも別 ID の行は消さずに重なりを知らせる。
            same_area = row.source_key == self.key or (not row.source_key and not self.rectangles)
            if row.source_drawing_id == self.drawing_id and same_area:
                owned.append(row)
            elif _overlaps(self.rectangles, _rectangles(row.regions)):
                overlapping += 1
        return owned, overlapping


def _position(read: dict, segment) -> tuple:
    # 保存した「読取時」の値を使い、手で編集した現在の寸法・位置や階の移動に左右されないようにする。
    x, y = read.get("relative_x"), read.get("relative_y")
    location = (x, y) if x is not None and y is not None else tuple(read.get("bbox_2d") or ())
    return read.get("type"), read.get("name"), location, str(segment)


def keep_protected(rows, candidates: list[dict]) -> tuple[list[dict], int]:
    """同じ位置・符号の部材を保護した本数だけ、取り込み直しでの二重登録を避ける。"""
    previous = Counter(_position(row.original, row.segment) for row in rows if not row.writable and row.original)
    accepted = []
    for candidate in candidates:
        split = (candidate.get("input_evidence") or {}).get("split_from_variable_height") or {}
        position = _position(candidate["_plan_read"], split.get("segment_index"))
        if previous[position]:
            previous[position] -= 1
        else:
            accepted.append(candidate)
    return accepted, len(candidates) - len(accepted)
