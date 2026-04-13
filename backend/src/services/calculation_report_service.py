"""
計算根拠レポートサービス

calculation_reasons テーブルから計算根拠を集計し、
全14部材型の計算根拠レポートを生成する。
"""
import logging
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# 全14部材型
ALL_MEMBER_TYPES = [
    ("COL", "柱"),
    ("GIR", "大梁"),
    ("BEM", "小梁"),
    ("WAL", "壁"),
    ("SLB", "スラブ"),
    ("STR", "階段"),
    ("FND", "基礎"),
    ("FGB", "地中梁"),
    ("RWL", "擁壁"),
    ("PAR", "パラペット"),
    ("PIT", "ピット"),
    ("DOM", "土間"),
    ("EVE", "庇"),
    ("HRW", "手摺壁"),
]


class CalculationReportService:
    """計算根拠レポートの生成"""

    @staticmethod
    async def generate_report(db: AsyncSession, project_id: UUID) -> dict:
        """
        プロジェクトの計算根拠レポートを生成

        Returns:
            dict: {
                "project_id": ...,
                "summary": { total_reasons, by_type },
                "by_member_type": [
                    {
                        "type_code": "COL",
                        "type_name": "柱",
                        "member_count": 5,
                        "reasons": [
                            {
                                "member_name": "C1",
                                "calculation_type": "formwork",
                                "rule_applied": "...",
                                "input_values": {...},
                                "output_value": 12.34,
                                "reasoning": "..."
                            }
                        ]
                    }
                ]
            }
        """
        # 計算根拠を部材と結合して取得
        sql = text("""
            SELECT
                cr.calculation_type,
                cr.rule_applied,
                cr.input_values,
                cr.output_value,
                cr.reasoning,
                cr.created_at,
                m.id as member_id,
                m.name as member_name,
                m.type as member_type
            FROM calculation_reasons cr
            LEFT JOIN members m ON cr.member_id = m.id
            WHERE cr.project_id = :project_id
            ORDER BY m.type, m.name, cr.calculation_type, cr.created_at DESC
        """)
        result = await db.execute(sql, {"project_id": project_id})
        rows = result.fetchall()

        # 部材型ごとにグループ化
        type_map = {code: {"type_code": code, "type_name": name, "reasons": [], "member_ids": set()} for code, name in ALL_MEMBER_TYPES}

        for row in rows:
            member_type = row.member_type or "OTH"
            if member_type not in type_map:
                type_map[member_type] = {"type_code": member_type, "type_name": member_type, "reasons": [], "member_ids": set()}

            entry = type_map[member_type]
            entry["reasons"].append({
                "member_id": str(row.member_id) if row.member_id else None,
                "member_name": row.member_name or "N/A",
                "calculation_type": row.calculation_type,
                "rule_applied": row.rule_applied,
                "input_values": row.input_values if isinstance(row.input_values, dict) else {},
                "output_value": row.output_value,
                "reasoning": row.reasoning,
            })
            if row.member_id:
                entry["member_ids"].add(str(row.member_id))

        # 出力形式に整形
        by_member_type = []
        for code, name in ALL_MEMBER_TYPES:
            entry = type_map[code]
            by_member_type.append({
                "type_code": code,
                "type_name": name,
                "member_count": len(entry["member_ids"]),
                "reason_count": len(entry["reasons"]),
                "reasons": entry["reasons"],
            })

        # サマリー
        total_reasons = len(rows)
        by_calc_type = {}
        for row in rows:
            ct = row.calculation_type
            by_calc_type[ct] = by_calc_type.get(ct, 0) + 1

        return {
            "project_id": str(project_id),
            "summary": {
                "total_reasons": total_reasons,
                "by_calculation_type": by_calc_type,
            },
            "by_member_type": by_member_type,
        }
