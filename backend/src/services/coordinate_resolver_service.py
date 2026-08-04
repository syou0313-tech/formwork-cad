
import logging
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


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
    async def resolve_coordinates(db: AsyncSession, project_id: UUID) -> int:
        """
        プロジェクト内の全部材の表示用座標を再計算する。

        1. アンカー部材を特定（is_anchor = TRUE）
        2. アンカーの pos_x/pos_y を (0, 0) に強制設定
        3. 他の部材: pos_x = relative_x, pos_y = relative_y
        """
        logger.info(f"Resolving coordinates for project {project_id}...")

        # 1. アンカー部材の特定（同一pickup_orderの場合は左下優先）
        anchor_sql = text("""
            SELECT id, pos_x, pos_y
            FROM members
            WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :project_id)
              AND is_anchor = TRUE
            ORDER BY pickup_order ASC NULLS LAST,
                     pos_y ASC,
                     pos_x ASC
            LIMIT 1
        """)
        anchor_res = await db.execute(anchor_sql, {"project_id": project_id})
        anchor = anchor_res.fetchone()

        if not anchor:
            logger.warning(f"No Anchor found for project {project_id}. Skipping resolution.")
            return 0

        anchor_id = anchor.id
        logger.info(f"Anchor found: {anchor_id}")

        # 2. アンカーを原点 (0, 0) に強制設定
        await db.execute(text("""
            UPDATE members
            SET pos_x = 0.0,
                pos_y = 0.0,
                relative_x = 0.0,
                relative_y = 0.0,
                integrity_status = 'VALID'
            WHERE id = :anchor_id
        """), {"anchor_id": anchor_id})

        # 3. 相対座標を持つ部材の表示用座標を更新
        update_sql = text("""
            UPDATE members
            SET
                pos_x = COALESCE(relative_x, 0.0),
                pos_y = COALESCE(relative_y, 0.0),
                integrity_status = 'VALID'
            WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :project_id)
              AND is_anchor = FALSE
              AND relative_x IS NOT NULL
        """)

        result = await db.execute(update_sql, {"project_id": project_id})
        count = result.rowcount
        await db.commit()

        logger.info(f"Resolved coordinates for {count} members relative to Anchor {anchor_id}.")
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
    async def validate_total_length(db: AsyncSession, project_id: UUID) -> dict:
        """
        建物寸法チェック:
        Anchorテーブルの建物全長と、部材のBounding Boxを比較。
        差が10cm以上なら WARNING。
        """
        check_table_sql = text("SELECT to_regclass('public.anchors')")
        table_exists = (await db.execute(check_table_sql)).scalar()

        if not table_exists:
            return {"status": "SKIPPED", "message": "Anchor data table missing."}

        try:
            anchors_sql = text("SELECT type, length FROM anchors WHERE project_id = :pid")
            anchors_res = (await db.execute(anchors_sql, {"pid": project_id})).all()

            ai_limit_x = None
            ai_limit_y = None

            for row in anchors_res:
                atype = row.type.upper()
                if 'WIDTH' in atype:
                    ai_limit_x = row.length
                elif 'DEPTH' in atype:
                    ai_limit_y = row.length
        except Exception as e:
            logger.warning(f"Skipping Length Validation: Error reading anchors. ({e})")
            return {"status": "SKIPPED", "message": f"Error: {e}"}

        if ai_limit_x is None and ai_limit_y is None:
            return {"status": "SKIPPED", "message": "No Anchor dimensions found."}

        extent_sql = text("""
            SELECT
                MIN(pos_x - COALESCE(width, 0)/2),
                MAX(pos_x + COALESCE(width, 0)/2),
                MIN(pos_y - COALESCE(depth, 0)/2),
                MAX(pos_y + COALESCE(depth, 0)/2)
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND m.is_deleted = FALSE
              AND m.width IS NOT NULL
        """)
        extent = (await db.execute(extent_sql, {"pid": project_id})).fetchone()

        if not extent or extent[0] is None:
            return {"status": "SKIPPED", "message": "No members with dimensions found."}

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
