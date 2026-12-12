
import logging
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.queries.spatial_queries import MEMBER_WRITABLE_PREDICATE_M

logger = logging.getLogger(__name__)


class CoordinateResolverService:
    """
    アンカーベース座標解決サービス

    設計思想:
    - アンカー柱（南東の柱）を原点 (0, 0) とする
    - 他の全部材はアンカーからの相対距離 (relative_x, relative_y) で位置付ける
    - pos_x/pos_y は「人間が理解するための表示用座標」
    - アンカーが常に(0,0)なので、pos_x = relative_x, pos_y = relative_y

    座標変換:
      pos_x = 0 + relative_x
      pos_y = 0 + relative_y
    """

    @staticmethod
    async def resolve_coordinates(
        db: AsyncSession, project_id: UUID, *,
        member_ids: list[UUID] | None = None, floor_id: UUID | None = None,
    ) -> int:
        """
        明示対象の未確定部材だけ、保存された相対座標から表示座標を解決する。

        1. アンカー部材を特定（is_anchor = TRUE）
        2. アンカーの pos_x/pos_y を (0, 0) に強制設定
        3. 他の部材: pos_x = relative_x + 読めた偏心, pos_y = relative_y + 読めた偏心
        """
        if member_ids == []:
            return 0
        parameters = {"project_id": project_id}
        scope = (
            "m.floor_id IN (SELECT id FROM floors WHERE project_id = :project_id)"
            f" AND {MEMBER_WRITABLE_PREDICATE_M}"
            " AND COALESCE(m.is_confirmed, false) = false"
            " AND COALESCE(m.is_deleted, false) = false"
        )
        if floor_id is not None:
            scope += " AND m.floor_id = :floor_id"
            parameters["floor_id"] = floor_id
        if member_ids is not None:
            scope += " AND m.id = ANY(CAST(:member_ids AS uuid[]))"
            parameters["member_ids"] = member_ids
            # 登録の確定で案件ロックはいったん外れる。再読が ID 順、座標解決が基準点からの順に
            # 同じ部材をロックして相互待ちにならないよう、ここも案件→部材の順にする。
            await db.execute(text("SELECT id FROM projects WHERE id = :pid FOR UPDATE"), {"pid": project_id})

        # 部材位置を推測して再配置せず、同じ階のアンカーを持つ対象だけを扱う。
        await db.execute(text(f"""
            UPDATE members m
            SET pos_x = COALESCE(m.offset_x, 0.0),
                pos_y = COALESCE(m.offset_y, 0.0),
                relative_x = 0.0,
                relative_y = 0.0,
                integrity_status = 'VALID'
            WHERE {scope} AND m.is_anchor = TRUE
        """), parameters)

        # 同じ図面を複数階に使ったり柱を下階に移したりしても、別の伏図の基準点を借りない。
        # 旧行どうしは出所キーが両方 NULL なので従来どおり同じ階で解決する。
        same_plan = """
            anchor.is_anchor = TRUE AND COALESCE(anchor.is_deleted, false) = false
            AND (anchor.properties->>'copied_from_floor_id')
                IS NOT DISTINCT FROM (m.properties->>'copied_from_floor_id')
            AND (anchor.ai_extracted->>'import_source_key')
                IS NOT DISTINCT FROM (m.ai_extracted->>'import_source_key')
            AND COALESCE(anchor.ai_extracted->>'import_floor_id',
                         anchor.ai_extracted->>'plan_floor_id', anchor.floor_id::text)
                = COALESCE(m.ai_extracted->>'import_floor_id',
                           m.ai_extracted->>'plan_floor_id', m.floor_id::text)
        """
        missing_anchor = "同じ図面・頁・範囲の基準点が見つからないため、相対座標を確認してください。"
        parameters["missing_anchor"] = missing_anchor
        if member_ids is not None:
            # 新規行の既定値 VALID を、位置が決まったという判定として残さない。
            await db.execute(text(f"""
                UPDATE members m
                SET integrity_status = 'WARNING', integrity_message = :missing_anchor
                WHERE {scope} AND m.is_anchor = FALSE AND m.integrity_status = 'VALID'
                  AND m.ai_extracted->>'import_source_key' IS NOT NULL
                  AND m.relative_x IS NOT NULL AND m.relative_y IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM members anchor
                      WHERE anchor.floor_id = m.floor_id AND {same_plan}
                  )
            """), parameters)

        # 3. 相対座標を持つ部材の表示用座標を更新
        update_sql = text(f"""
            UPDATE members m
            SET
                pos_x = m.relative_x + COALESCE(m.offset_x, 0.0),
                pos_y = m.relative_y + COALESCE(m.offset_y, 0.0),
                integrity_status = 'VALID',
                integrity_message = NULLIF(m.integrity_message, :missing_anchor)
            WHERE {scope}
              AND m.is_anchor = FALSE
              AND m.relative_x IS NOT NULL AND m.relative_y IS NOT NULL
              AND EXISTS (
                  SELECT 1 FROM members anchor
                  WHERE anchor.floor_id = m.floor_id AND {same_plan}
              )
        """)

        result = await db.execute(update_sql, parameters)
        count = result.rowcount
        await db.commit()

        logger.info(f"Resolved coordinates for {count} requested members in project {project_id}.")
        return count

    @staticmethod
    async def set_anchor(db: AsyncSession, member_id: UUID) -> None:
        """指定された部材をアンカーとして設定する。"""
        proj_sql = text("""
            SELECT f.project_id
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE m.id = :mid
        """)
        res = await db.execute(proj_sql, {"mid": member_id})
        project_id = res.scalar()

        if not project_id:
            raise ValueError(f"Member {member_id} not found or has no project.")

        # プロジェクト内の全アンカーをリセット
        await db.execute(text("""
            UPDATE members
            SET is_anchor = FALSE
            FROM floors f
            WHERE members.floor_id = f.id AND f.project_id = :pid
        """), {"pid": project_id})

        # 新しいアンカーを設定。
        # 直前のリセットと同じ案件の縛りを WHERE に入れる（2026-08-03 段階5）。
        # member_id は引数で外から来るので、縛りが無いと
        # 「A社の案件をリセットして B社の部材をアンカーにする」が書ける形になる
        await db.execute(text("""
            UPDATE members
            SET is_anchor = TRUE,
                relative_x = 0.0,
                relative_y = 0.0,
                pos_x = 0.0,
                pos_y = 0.0,
                integrity_status = 'VALID'
            WHERE id = :mid
              AND floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
        """), {"mid": member_id, "pid": project_id})

        await db.commit()

        # アンカー変更時は全部材の座標を再解決
        await CoordinateResolverService.resolve_coordinates(db, project_id)

    @staticmethod
    async def validate_total_length(db: AsyncSession, project_id: UUID, *,
                                    floor_id: UUID | None = None, source_key: str | None = None) -> dict:
        """取込中は当該の伏図だけ、再計算時は出所ごとに照合し最も大きい食い違いを返す。

        旧版の階・出所がない寸法線は案件全体と比較する。
        """
        if not (await db.execute(text("SELECT to_regclass('public.anchors')"))).scalar():
            return {"status": "SKIPPED", "message": "Anchor data table missing."}

        anchors = (await db.execute(text("""
            SELECT floor_id, source_key, type, length FROM anchors
            WHERE project_id = :pid
              AND (CAST(:floor AS uuid) IS NULL OR floor_id = :floor)
              AND (CAST(:source AS text) IS NULL OR source_key = :source)
            ORDER BY floor_id, source_key, type, length
        """), {"pid": project_id, "floor": floor_id, "source": source_key})).all()
        limits = {}
        for row in anchors:
            kind = row.type.upper()
            axis = "width" if "WIDTH" in kind else "depth" if "DEPTH" in kind else None
            if axis and row.length is not None:
                limits.setdefault((row.floor_id, row.source_key), {})[axis] = row.length
        if not limits:
            return {"status": "SKIPPED", "message": "No Anchor dimensions found."}

        # GROUPING SETS で頁・範囲ごとと旧案件全体の外接矩形を一度に集計する。
        extents = (await db.execute(text("""
            WITH placements AS (
                SELECT COALESCE(m.ai_extracted->>'import_floor_id',
                                m.ai_extracted->>'plan_floor_id', m.floor_id::text) AS plan_floor,
                       m.ai_extracted->>'import_source_key' AS source_key,
                       m.pos_x, m.pos_y, m.width, m.depth
                FROM members m JOIN floors f ON m.floor_id = f.id
                WHERE f.project_id = :pid AND m.is_deleted = FALSE AND m.width IS NOT NULL
                  AND m.properties->>'copied_from_floor_id' IS NULL
                  AND (CAST(:source AS text) IS NULL OR m.ai_extracted->>'import_source_key' = :source)
            )
            SELECT plan_floor, source_key,
                   MIN(pos_x - width/2), MAX(pos_x + width/2),
                   MIN(pos_y - COALESCE(depth, 0)/2), MAX(pos_y + COALESCE(depth, 0)/2)
            FROM placements
            GROUP BY GROUPING SETS ((plan_floor, source_key), ())
        """), {"pid": project_id, "source": source_key})).all()
        bounds = {(row[0], row[1]): row[2:] for row in extents}
        checks = []
        for (floor, key), dims in limits.items():
            extent = bounds.get((str(floor) if floor else None, key))
            if extent and extent[0] is not None:
                checks.append(CoordinateResolverService._compare_extent(
                    extent, dims.get("width"), dims.get("depth")))
        if not checks:
            return {"status": "SKIPPED", "message": "No members with dimensions found."}
        return max(checks, key=lambda row: max(row.get("diff_x", 0), row.get("diff_y", 0)))

    @staticmethod
    def _compare_extent(extent, ai_limit_x, ai_limit_y) -> dict:
        try:
            min_x, max_x, min_y, max_y = [float(v) for v in extent]
            calc_width = max_x - min_x
            calc_depth = max_y - min_y
        except Exception as e:
            return {"status": "ERROR", "message": f"Calculation error: {e}"}

        status = "OK"
        msgs = []
        diff_x = 0.0
        diff_y = 0.0
        TOLERANCE = 0.1

        if ai_limit_x is not None:
            diff_x = abs(calc_width - ai_limit_x)
            if diff_x > TOLERANCE:
                status = "WARNING"
                msgs.append(f"X寸法不整合: AI={ai_limit_x:.3f}m, 計算={calc_width:.3f}m (差={diff_x:.3f}m)")

        if ai_limit_y is not None:
            diff_y = abs(calc_depth - ai_limit_y)
            if diff_y > TOLERANCE:
                status = "WARNING"
                msgs.append(f"Y寸法不整合: AI={ai_limit_y:.3f}m, 計算={calc_depth:.3f}m (差={diff_y:.3f}m)")

        if not msgs:
            msgs.append("建物寸法は許容範囲内です。")

        result = {
            "status": status,
            "diff_x": diff_x,
            "diff_y": diff_y,
            "ai_dimensions": {"width": ai_limit_x, "depth": ai_limit_y},
            "calculated_dimensions": {"width": calc_width, "depth": calc_depth},
            "message": "; ".join(msgs)
        }

        if status == "WARNING":
            logger.warning(f"Length Validation Failed: {result}")
        else:
            logger.info(f"Length Validation Passed: {result}")

        return result
