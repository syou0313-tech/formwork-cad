"""
AI窓口エージェント サービス
自然言語でデータ編集・試算・操作を行う

翔理論準拠:
- 確認ステップ必須
- 操作ログ記録
- 数学的正確性は維持（計算はPostGIS）
"""
import json
import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Member
from src.db.queries.spatial_queries import MEMBER_WRITABLE_PREDICATE

logger = logging.getLogger(__name__)


class ActionType(Enum):
    """実行可能なアクション"""
    QUERY = "query"           # 読み取り専用クエリ
    UPDATE = "update"         # データ更新
    CALCULATE = "calculate"   # 積算実行
    UNDO = "undo"             # 元に戻す


@dataclass
class ActionPlan:
    """AIが生成するアクションプラン"""
    action_type: ActionType
    target_table: str
    target_id: Optional[UUID]
    target_name: Optional[str]
    field: Optional[str]
    old_value: Optional[str]
    new_value: Optional[str]
    description: str          # ユーザー向け説明
    sql_preview: Optional[str]  # 実行されるSQL（デバッグ用）


class AIAgentService:
    """AI窓口エージェント"""

    # 編集コマンドのパターン（日本語対応）
    EDIT_PATTERNS = [
        # 高さ変更
        (r"(.+?)の高さを(.+?)に(変更|修正|直|して)", "height"),
        # 幅変更
        (r"(.+?)の幅を(.+?)に(変更|修正|直|して)", "width"),
        # 奥行変更
        (r"(.+?)の奥行.?を(.+?)に(変更|修正|直|して)", "depth"),
        # X座標変更
        (r"(.+?)のX座標を(.+?)に(変更|修正|直|して)", "pos_x"),
        # Y座標変更
        (r"(.+?)のY座標を(.+?)に(変更|修正|直|して)", "pos_y"),
        # 名前変更
        (r"(.+?)の名前を(.+?)に(変更|修正|直|して)", "name"),
    ]

    # 数値抽出パターン
    NUMBER_PATTERN = r"(\d+\.?\d*)\s*(m|mm|cm|メートル|ミリ|センチ)?"

    @staticmethod
    async def parse_instruction(
        db: AsyncSession,
        project_id: UUID,
        instruction: str
    ) -> Optional[ActionPlan]:
        """自然言語指示を解析してアクションプランを生成"""

        instruction = instruction.strip()
        logger.info(f"Parsing instruction: {instruction}")

        # 元に戻すコマンド
        if any(kw in instruction for kw in ["元に戻", "戻して", "undo", "取り消"]):
            return ActionPlan(
                action_type=ActionType.UNDO,
                target_table="",
                target_id=None,
                target_name=None,
                field=None,
                old_value=None,
                new_value=None,
                description="直前の操作を元に戻します",
                sql_preview=None,
            )

        # 積算コマンド
        if any(kw in instruction for kw in ["積算", "計算", "算出", "calculate"]):
            return ActionPlan(
                action_type=ActionType.CALCULATE,
                target_table="members",
                target_id=None,
                target_name=None,
                field=None,
                old_value=None,
                new_value=None,
                description="積算を実行します",
                sql_preview=None,
            )

        # 編集コマンドの解析
        for pattern, field in AIAgentService.EDIT_PATTERNS:
            match = re.search(pattern, instruction)
            if match:
                target_name = match.group(1).strip()
                value_str = match.group(2).strip()

                # 数値を抽出
                num_match = re.search(AIAgentService.NUMBER_PATTERN, value_str)
                if num_match:
                    value = float(num_match.group(1))
                    unit = num_match.group(2) or "m"

                    # 単位変換（mm, cmはmに変換）
                    if unit in ["mm", "ミリ"]:
                        value = value / 1000
                    elif unit in ["cm", "センチ"]:
                        value = value / 100

                    # 対象部材を検索
                    member = await AIAgentService.find_member_by_name(
                        db, project_id, target_name
                    )

                    if member:
                        old_value = getattr(member, field, None)
                        return ActionPlan(
                            action_type=ActionType.UPDATE,
                            target_table="members",
                            target_id=member.id,
                            target_name=member.name,
                            field=field,
                            old_value=str(old_value) if old_value else None,
                            new_value=str(value),
                            description=f"「{member.name}」の{field}を {old_value} → {value}m に変更します",
                            sql_preview=f"UPDATE members SET {field} = {value} WHERE id = '{member.id}'",
                        )
                    else:
                        return ActionPlan(
                            action_type=ActionType.QUERY,
                            target_table="members",
                            target_id=None,
                            target_name=target_name,
                            field=None,
                            old_value=None,
                            new_value=None,
                            description=f"部材「{target_name}」が見つかりませんでした",
                            sql_preview=None,
                        )

        # 認識できない指示
        return None

    @staticmethod
    async def find_member_by_name(
        db: AsyncSession,
        project_id: UUID,
        name: str
    ) -> Optional[Member]:
        """名前で部材を検索"""
        # 完全一致
        sql = text("""
            SELECT m.* FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id
              AND LOWER(m.name) = LOWER(:name)
            LIMIT 1
        """)
        result = await db.execute(sql, {"project_id": project_id, "name": name})
        row = result.fetchone()

        if row:
            member = Member()
            member.id = row.id
            member.name = row.name
            member.height = row.height
            member.width = row.width
            member.depth = row.depth
            member.pos_x = row.pos_x
            member.pos_y = row.pos_y
            member.pos_z = row.pos_z
            return member

        # 部分一致
        sql_like = text("""
            SELECT m.* FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id
              AND LOWER(m.name) LIKE LOWER(:pattern)
            LIMIT 1
        """)
        result = await db.execute(sql_like, {
            "project_id": project_id,
            "pattern": f"%{name}%"
        })
        row = result.fetchone()

        if row:
            member = Member()
            member.id = row.id
            member.name = row.name
            member.height = row.height
            member.width = row.width
            member.depth = row.depth
            member.pos_x = row.pos_x
            member.pos_y = row.pos_y
            member.pos_z = row.pos_z
            return member

        return None

    @staticmethod
    async def execute_action(
        db: AsyncSession,
        user_id: UUID,
        project_id: UUID,
        plan: ActionPlan,
    ) -> dict:
        """アクションを実行"""
        from src.services.operation_log_service import log_operation

        if plan.action_type == ActionType.UPDATE:
            if not plan.target_id or not plan.field:
                return {"success": False, "message": "実行に必要な情報が不足しています"}

            # 変更前の値を保存
            old_data = {plan.field: float(plan.old_value) if plan.old_value else None}
            new_data = {plan.field: float(plan.new_value)}

            # 更新実行。
            #
            # ロックガード（2026-08-03 段階4 是正）:
            #   旧実装は `UPDATE members SET {field} = :value WHERE id = :id` で、
            #   人手ロック（is_locked）も承認凍結（is_locked_by_approval）も見ずに
            #   書き換えていた。実測で承認済み案件の部材寸法が AI 経由で変更でき、
            #   その後の再計算・帳票の前提が黙って動いた。
            #   他の書込経路（members API・幾何計算・積算）と同じ正典の述語を使う。
            #   API 側（require_pending_action_project_editable）と二重の防波堤。
            update_sql = text(f"""
                UPDATE members SET {plan.field} = :value
                WHERE id = :id AND {MEMBER_WRITABLE_PREDICATE}
            """)
            updated = await db.execute(update_sql, {
                "value": float(plan.new_value),
                "id": plan.target_id
            })

            # 0 行なら「変更しました」と言わない（黙って何もしないのが一番危ない）
            if not updated.rowcount:
                await db.rollback()
                return {
                    "success": False,
                    "message": (
                        f"{plan.target_name} は確定済み（ロック中）のため変更できません。"
                        f"先にロックを解除してください"
                    ),
                }

            # 操作ログを記録
            await log_operation(
                db=db,
                user_id=user_id,
                project_id=project_id,
                action_type="UPDATE",
                target_table="members",
                target_id=plan.target_id,
                target_name=plan.target_name,
                old_value=old_data,
                new_value=new_data,
                ai_instruction=plan.description,
            )

            await db.commit()

            return {
                "success": True,
                "message": f"{plan.target_name}の{plan.field}を{plan.new_value}mに変更しました",
                "changed": {
                    "member": plan.target_name,
                    "field": plan.field,
                    "old": plan.old_value,
                    "new": plan.new_value,
                }
            }

        elif plan.action_type == ActionType.UNDO:
            # Undo処理は別途呼び出し
            return {"success": True, "message": "Undoを実行してください"}

        elif plan.action_type == ActionType.CALCULATE:
            # 積算実行は既存のサービスを呼び出し
            return {"success": True, "message": "積算を実行します"}

        return {"success": False, "message": "不明なアクション"}


# フィールド名の日本語マッピング
FIELD_NAMES_JA = {
    "height": "高さ",
    "width": "幅",
    "depth": "奥行",
    "pos_x": "X座標",
    "pos_y": "Y座標",
    "pos_z": "Z座標",
    "name": "名前",
}
