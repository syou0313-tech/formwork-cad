"""補助項目自動算出サービス（S1-D）＋ 人による上書き（2026-08-03 段階3-3）

コア型枠面積から運搬費/補修費/打継目地棒/誘発目地棒/止水板を自動算出する。
補助項目は「部材」ではなく「集計結果の導出値」。

## 係数は暫定 1.0（＝この数量は仮）
面積・延長をそのまま計上している。春日井内訳書・檀社長の単価表ヒアリング（G-4）が
返るまで正しい係数は分からない。打継目地棒と誘発目地棒に至っては
どちらも壁の水平延長そのままで **必ず同値**になる（実データで両方 188.0 m）。

推測で係数を作って金額を動かすことはしない。代わりに2つだけやる:
  1. 自動算出値に「仮」の印（provisional）と、何が未確定かの注記を付ける
  2. **人が上書きできるようにする**（自動値は既定であって固定ではない）

## 実効値の決め方（ここが唯一の判定箇所）
    実効値 = 上書きがあれば上書き値、無ければ自動算出値
自動算出値は上書き後も `auto_quantity` に残す（消さない）。
元がいくらだったか分からなくなると、上書きが妥当かを誰も検算できない。

## 上書きの保存先
`auxiliary_item_overrides` テーブル（プロジェクト × 項目名で1件）。
自動算出値は保存しない（毎回その場で計算する）＝ 再計算しても上書きは消えず、
部材が増えれば自動値だけが最新に追従する。
"""
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import AuxiliaryItemOverride, User

logger = logging.getLogger(__name__)


# 補助項目の正典（名前と単位）。単価カタログ unit_price_service._AUX_ITEMS と対。
# ⚠ 項目を足すときは両方に足すこと（片方だけだと単価を登録する手段が無い行になる）
AUXILIARY_ITEM_UNITS: dict[str, str] = {
    "運搬費": "m²",
    "躯体補修費": "m²",
    "打継目地棒": "m",
    "誘発目地棒": "m",
    "止水板": "m",
}
AUXILIARY_ITEM_NAMES: tuple[str, ...] = tuple(AUXILIARY_ITEM_UNITS)

# 自動算出値が「仮」である理由。画面と Excel に出して確定値だと誤読させない。
# ヒアリングで係数が決まったらこの注記ごと差し替える（黙って消さない）
PROVISIONAL_NOTES: dict[str, str] = {
    "運搬費": "係数は仮の値1.0（コア型枠合計面積をそのまま計上）。実際の数量は上書きできます",
    "躯体補修費": "係数は仮の値1.0（コア型枠合計面積をそのまま計上）。実際の数量は上書きできます",
    "打継目地棒": "壁の水平延長をそのまま計上（誘発目地棒と必ず同値になる）。打継の実配置は未確認",
    "誘発目地棒": "壁の水平延長をそのまま計上（打継目地棒と必ず同値になる）。誘発目地の間隔は未確認",
    "止水板": "基礎部（FND/FGB）の水平延長をそのまま計上。実際の敷設範囲は未確認",
}

# 上書き入力の境界。上限は実務であり得ない桁を弾く安全弁で、意味のある上限ではない
# （面積 m² / 延長 m のどちらにも同じ枠を使う）
QUANTITY_MAX = 1_000_000.0
REASON_MAX_LEN = 500


@dataclass
class AuxiliaryItem:
    """補助項目1件。

    quantity は **実効値**（上書きがあれば上書き値）。
    自動算出値は auto_quantity に必ず残る（上書きしても消さない）。
    """
    name: str           # "運搬費" 等
    quantity: float     # 実効値（内訳書・Excel に出る数量）
    unit: str           # "m²" or "m"
    basis: str          # 実効値の根拠（上書き時は「人が上書き（理由）」）

    # --- 自動算出側（上書きされても保持する）---
    auto_quantity: float = 0.0
    auto_basis: str = ""
    # 自動算出値が仮であることの明示（上書き済みの行は人が決めた値なので False）
    provisional: bool = False
    provisional_note: str | None = None

    # --- 上書き側（無ければ全て None / False）---
    is_overridden: bool = False
    override_reason: str | None = None
    overridden_by_name: str | None = None
    overridden_at: str | None = None     # ISO8601 文字列（JSON へそのまま載せる）


def override_basis(reason: str, auto_quantity: float, unit: str) -> str:
    """上書き行の根拠テキスト。自動算出値も併記して「何から何に変えたか」を残す

    Excel の根拠欄・画面の根拠列・API の basis が同じ文字列を使う
    （別々に組み立てると「Excel では上書きと分かるが画面では分からない」が起きる）。
    """
    return f"人が上書き（{reason}）／自動算出は {auto_quantity} {unit}"


class AuxiliaryItemsService:
    """補助項目の自動算出と、人による上書きの適用"""

    @staticmethod
    def calculate(summary: dict, overrides: dict[str, dict] | None = None,
                  ) -> list[AuxiliaryItem]:
        """summary（EstimationService.calculate_project の返り値）から補助項目を算出

        Args:
            summary: by_type, total_formwork, wall_length, foundation_length 等を含む dict
            overrides: 項目名 → {"quantity": float, "reason": str,
                                 "by": str|None, "at": str|None}
                       （get_overrides の戻り値をそのまま渡す）。
                       None または該当項目が無ければ自動算出値がそのまま実効値になる

        Returns:
            list[AuxiliaryItem]（並びは内訳書の並びで固定）
        """
        total = summary.get("total_formwork", 0)
        # 目地棒・止水板は延長（m）が実務単位。母数は壁/基礎壁の水平延長合計
        # （旧実装は㎡連動＝単価が延長m単価の項目に㎡数量が載り金額列が崩壊していた）
        wall_length = summary.get("wall_length", 0)
        foundation_length = summary.get("foundation_length", 0)

        auto: list[tuple[str, float, str]] = [
            ("運搬費", total, "コア型枠合計面積"),
            ("躯体補修費", total, "コア型枠合計面積"),
            ("打継目地棒", wall_length, "壁延長に連動"),
            ("誘発目地棒", wall_length, "壁延長に連動"),
            ("止水板", foundation_length, "基礎部壁延長に連動"),
        ]

        overrides = overrides or {}
        items: list[AuxiliaryItem] = []
        for name, auto_quantity, auto_basis in auto:
            unit = AUXILIARY_ITEM_UNITS[name]
            ov = overrides.get(name)
            if ov is None:
                items.append(AuxiliaryItem(
                    name=name, quantity=auto_quantity, unit=unit, basis=auto_basis,
                    auto_quantity=auto_quantity, auto_basis=auto_basis,
                    provisional=True, provisional_note=PROVISIONAL_NOTES.get(name),
                ))
                continue
            reason = ov.get("reason") or ""
            items.append(AuxiliaryItem(
                name=name,
                quantity=float(ov["quantity"]),
                unit=unit,
                basis=override_basis(reason, auto_quantity, unit),
                auto_quantity=auto_quantity,
                auto_basis=auto_basis,
                # 人が理由付きで決めた値なので「仮」ではない
                provisional=False,
                provisional_note=None,
                is_overridden=True,
                override_reason=reason,
                overridden_by_name=ov.get("by"),
                overridden_at=ov.get("at"),
            ))
        return items

    # ================================================================
    # 上書きの読み書き（DB）
    # ================================================================

    @staticmethod
    async def get_overrides(db: AsyncSession, project_id: UUID) -> dict[str, dict]:
        """プロジェクトの上書きを 項目名 → dict で返す（calculate にそのまま渡せる形）

        上書きが1件も無ければ空 dict＝全項目が自動算出値のまま。
        """
        rows = (await db.execute(
            select(AuxiliaryItemOverride, User.full_name, User.email)
            .outerjoin(User, AuxiliaryItemOverride.overridden_by == User.id)
            .where(AuxiliaryItemOverride.project_id == project_id)
        )).all()

        result: dict[str, dict] = {}
        for row, full_name, email in rows:
            result[row.item_name] = {
                "quantity": row.quantity_override,
                "reason": row.reason,
                # 表示名が無ければメール。どちらも取れない（ユーザー削除済み）なら None
                "by": full_name or email or None,
                "at": row.overridden_at.isoformat() if row.overridden_at else None,
            }
        return result

    @staticmethod
    def validate(item_name: str, quantity: Any, reason: str | None) -> tuple[float, str]:
        """上書き入力の検証。通れば (数量, 理由) を正規化して返す

        ValueError のメッセージはそのまま画面に出す前提の日本語。
        """
        if item_name not in AUXILIARY_ITEM_UNITS:
            raise ValueError(
                f"補助項目 '{item_name}' は存在しません。"
                f"対象: {', '.join(AUXILIARY_ITEM_NAMES)}")

        reason = (reason or "").strip()
        if not reason:
            # 理由なしの上書きは受け付けない。金額を動かす操作の根拠が残らない状態を
            # 作らない（＝この製品が潰してきた「沈黙」そのもの）
            raise ValueError("上書き理由は必須です（なぜこの数量にしたかを残してください）")
        if len(reason) > REASON_MAX_LEN:
            raise ValueError(f"上書き理由は {REASON_MAX_LEN} 文字以内で入力してください")

        try:
            quantity = float(quantity)
        except (TypeError, ValueError):
            raise ValueError("上書き数量は数値で入力してください")
        # NaN/Inf は比較が全て False になり、下の境界チェックをすり抜けて DB に入る
        if quantity != quantity or quantity in (float("inf"), float("-inf")):
            raise ValueError("上書き数量は数値で入力してください")
        if quantity < 0:
            raise ValueError("上書き数量に負の値は入力できません")
        if quantity > QUANTITY_MAX:
            raise ValueError(f"上書き数量が大きすぎます（上限 {QUANTITY_MAX:,.0f}）")

        return quantity, reason

    @staticmethod
    async def set_override(
        db: AsyncSession,
        project_id: UUID,
        item_name: str,
        quantity: Any,
        reason: str | None,
        user_id: UUID | None,
    ) -> dict[str, Any]:
        """上書きを保存（既にあれば更新）。戻り値は監査ログ用の before/after

        **commit しない**（2026-08-03 段階3 是正）。ここで commit すると
        上書きだけが先に確定し、その後の監査ログ記録が失敗したときに
        「記録の無い上書き」がDBに残る（金額を動かす操作が記録に残らない状態＝
        このモジュールが冒頭で禁じているもの）。commit は呼び出し側が
        監査ログまで書き終えてから1回だけ行う（api/auxiliary_items.py）。
        flush までは済ませるので、同じセッション内の後続の読み出しには見える。

        Returns:
            {"old": {...} | None, "new": {...}}
            old が None＝初回（それまでは自動算出値だった）
        """
        quantity, reason = AuxiliaryItemsService.validate(item_name, quantity, reason)

        row = (await db.execute(
            select(AuxiliaryItemOverride)
            .where(AuxiliaryItemOverride.project_id == project_id)
            .where(AuxiliaryItemOverride.item_name == item_name)
        )).scalar_one_or_none()

        old = None
        if row is not None:
            old = {
                "quantity": row.quantity_override,
                "reason": row.reason,
                "overridden_at": row.overridden_at.isoformat() if row.overridden_at else None,
            }
            row.quantity_override = quantity
            row.reason = reason
            row.overridden_by = user_id
            row.overridden_at = datetime.utcnow()
        else:
            db.add(AuxiliaryItemOverride(
                id=uuid4(),
                project_id=project_id,
                item_name=item_name,
                quantity_override=quantity,
                reason=reason,
                overridden_by=user_id,
                overridden_at=datetime.utcnow(),
            ))
        await db.flush()
        return {"old": old, "new": {"quantity": quantity, "reason": reason}}

    @staticmethod
    async def clear_override(
        db: AsyncSession, project_id: UUID, item_name: str,
    ) -> dict | None:
        """上書きを解除して自動算出値へ戻す。戻り値は解除前の値（無ければ None）

        set_override と同じく **commit しない**。解除は「消えた事実」を監査ログに
        残す操作なので、記録より先に削除が確定してはいけない。
        """
        if item_name not in AUXILIARY_ITEM_UNITS:
            raise ValueError(
                f"補助項目 '{item_name}' は存在しません。"
                f"対象: {', '.join(AUXILIARY_ITEM_NAMES)}")

        row = (await db.execute(
            select(AuxiliaryItemOverride)
            .where(AuxiliaryItemOverride.project_id == project_id)
            .where(AuxiliaryItemOverride.item_name == item_name)
        )).scalar_one_or_none()
        if row is None:
            return None

        old = {"quantity": row.quantity_override, "reason": row.reason}
        await db.delete(row)
        await db.flush()
        return old
