"""補助項目自動算出サービス（S1-D）

コア型枠面積から運搬費/補修費/打継目地棒/誘発目地棒/止水板を自動算出する。
補助項目は「部材」ではなく「集計結果の導出値」。

係数: 暫定で1.0（春日井内訳書から後で調整）
"""
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class AuxiliaryItem:
    name: str           # "運搬費" 等
    quantity: float     # 数量
    unit: str           # "m²" or "m"
    basis: str          # 算出根拠


class AuxiliaryItemsService:
    """補助項目の自動算出"""

    @staticmethod
    def calculate(summary: dict) -> list[AuxiliaryItem]:
        """summary（EstimationService.calculate_project の返り値）から補助項目を算出

        Args:
            summary: by_type, total_formwork 等を含む dict

        Returns:
            list[AuxiliaryItem]
        """
        total = summary.get("total_formwork", 0)
        by_type = summary.get("by_type", {})

        wall_area = by_type.get("WAL", {}).get("formwork", 0)
        fnd_area = sum(
            by_type.get(t, {}).get("formwork", 0)
            for t in ("FND", "FGB")
        )

        return [
            AuxiliaryItem("運搬費", total, "m²", "コア型枠合計面積"),
            AuxiliaryItem("躯体補修費", total, "m²", "コア型枠合計面積"),
            AuxiliaryItem("打継目地棒", wall_area, "m²", "壁型枠面積に連動"),
            AuxiliaryItem("誘発目地棒", wall_area, "m²", "壁型枠面積に連動"),
            AuxiliaryItem("止水板", fnd_area, "m²", "基礎部型枠面積に連動"),
        ]
