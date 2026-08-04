"""
CoordinateResolver Service
===========================
アンカー部材を基準点(0,0,0)として、全部材の絶対座標を計算する。

役割分担:
- AI: 寸法と相対関係を抽出、アンカー部材を指定
- このサービス: アンカーから全部材の座標を算出
- UI: 座標を使って表示・エクスポート
"""
import logging
from uuid import UUID
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


class CoordinateResolver:
    """
    アンカー基準座標解決エンジン

    AIが指定したアンカー部材を(0,0,0)として、
    他の部材の座標を相対距離から算出する。
    """

    @staticmethod
    async def resolve_coordinates(
        db: AsyncSession,
        project_id: UUID,
        anchor_member_id: Optional[UUID] = None
    ) -> int:
        """
        プロジェクト内の全部材の座標を解決する。

        Args:
            db: データベースセッション
            project_id: プロジェクトID
            anchor_member_id: アンカー部材のID（指定がなければ自動選択）

        Returns:
            更新された部材数
        """
        logger.info(f"Resolving coordinates for project {project_id}")

        # Step 1: アンカー部材を特定
        if anchor_member_id is None:
            anchor_member_id = await CoordinateResolver._find_anchor_member(
                db, project_id
            )

        if anchor_member_id is None:
            logger.warning("No anchor member found. Cannot resolve coordinates.")
            return 0

        # Step 2: アンカー部材の座標を(0,0,0)に設定
        #
        # anchor_member_id は引数で外から渡せる（自動選択は project_id で絞った
        # SELECT から来るが、明示指定の経路は素通り）。案件の縛りを WHERE に入れて
        # おかないと、別案件・別組織の部材の座標を原点に飛ばせる
        # （2026-08-03 段階5 の掃討でこの UPDATE だけ縛りが無いのを確認して追加）。
        anchored = await db.execute(
            text("""
                UPDATE members
                SET pos_x = 0, pos_y = 0, pos_z = 0
                WHERE id = :anchor_id
                  AND floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
            """),
            {"anchor_id": anchor_member_id, "pid": project_id}
        )
        if not anchored.rowcount:
            # 0 行なら「原点に置いた」と言わない（この後の相対計算の前提が崩れている）
            logger.warning(
                "アンカー部材 %s は案件 %s に属していません。座標解決を中止します",
                anchor_member_id, project_id,
            )
            return 0
        logger.info(f"Anchor member {anchor_member_id} set to (0,0,0)")

        # Step 3: 他の部材の座標をアンカーからの相対距離で計算
        # 現時点では、既存のpos_x, pos_yをアンカーからのオフセットとして再計算
        result = await db.execute(
            text("""
                WITH anchor AS (
                    SELECT pos_x as ax, pos_y as ay, pos_z as az
                    FROM members
                    WHERE id = :anchor_id
                )
                UPDATE members m
                SET
                    pos_x = m.pos_x - (SELECT ax FROM anchor),
                    pos_y = m.pos_y - (SELECT ay FROM anchor),
                    pos_z = m.pos_z - (SELECT az FROM anchor)
                FROM floors f
                WHERE m.floor_id = f.id
                  AND f.project_id = :project_id
                  AND m.id != :anchor_id
            """),
            {"anchor_id": anchor_member_id, "project_id": project_id}
        )

        count = result.rowcount
        await db.commit()
        logger.info(f"Resolved coordinates for {count} members")
        return count

    @staticmethod
    async def _find_anchor_member(
        db: AsyncSession,
        project_id: UUID
    ) -> Optional[UUID]:
        """
        アンカー部材を自動選択する。
        優先順位: 柱(COL) > 基礎(FND) > その他
        位置: 最も左下（pos_x + pos_y が最小）の部材

        Returns:
            アンカー部材のID、見つからなければNone
        """
        result = await db.execute(
            text("""
                SELECT m.id
                FROM members m
                JOIN floors f ON m.floor_id = f.id
                WHERE f.project_id = :project_id
                  AND m.type = 'COL'
                ORDER BY (m.pos_x + m.pos_y) ASC
                LIMIT 1
            """),
            {"project_id": project_id}
        )
        row = result.fetchone()

        if row:
            logger.info(f"Auto-selected anchor member: {row[0]}")
            return row[0]

        # 柱がなければ任意の部材を選択
        result = await db.execute(
            text("""
                SELECT m.id
                FROM members m
                JOIN floors f ON m.floor_id = f.id
                WHERE f.project_id = :project_id
                ORDER BY (m.pos_x + m.pos_y) ASC
                LIMIT 1
            """),
            {"project_id": project_id}
        )
        row = result.fetchone()

        if row:
            logger.info(f"Fallback anchor member: {row[0]}")
            return row[0]

        return None

    @staticmethod
    async def validate_total_dimensions(
        db: AsyncSession,
        project_id: UUID,
        expected_width: float,
        expected_depth: float
    ) -> dict:
        """
        部材配置が外周寸法（アンカー）に収まっているか検証する。

        Args:
            expected_width: 図面から読み取った全幅（X方向）
            expected_depth: 図面から読み取った全奥行（Y方向）

        Returns:
            検証結果（is_valid, actual_width, actual_depth, diff_width, diff_depth）
        """
        result = await db.execute(
            text("""
                SELECT
                    MAX(m.pos_x + COALESCE(m.width, 0)) -
                        MIN(m.pos_x) as actual_width,
                    MAX(m.pos_y + COALESCE(m.depth, 0)) -
                        MIN(m.pos_y) as actual_depth
                FROM members m
                JOIN floors f ON m.floor_id = f.id
                WHERE f.project_id = :project_id
            """),
            {"project_id": project_id}
        )
        row = result.fetchone()

        if not row or row[0] is None:
            return {"is_valid": False, "error": "No members found"}

        actual_width = row[0]
        actual_depth = row[1]

        diff_width = abs(expected_width - actual_width)
        diff_depth = abs(expected_depth - actual_depth)

        # 許容誤差: 100mm
        tolerance = 0.1
        is_valid = diff_width <= tolerance and diff_depth <= tolerance

        return {
            "is_valid": is_valid,
            "expected_width": expected_width,
            "expected_depth": expected_depth,
            "actual_width": actual_width,
            "actual_depth": actual_depth,
            "diff_width": diff_width,
            "diff_depth": diff_depth
        }
