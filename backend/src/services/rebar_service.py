"""
鉄筋計算サービス

定着長さ、継手位置の自動計算

ルール:
- 定着長さ: コンクリート強度と鉄筋径に基づき計算（例: L2=40d, L3=50d）
- 重ね継手: 柱は応力の小さい位置（中央付近）、梁は曲げモーメント0点付近
- 定尺割付: 12m定尺を超える場合は自動で継手を配置

翔理論準拠:
- JIS Z 8401 準拠の数値丸め
- 計算根拠の記録
"""
import logging
import math
from dataclasses import dataclass
from typing import List, Optional
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.spatial_calculation_service_v2 import jis_round

logger = logging.getLogger(__name__)


# 鉄筋の単位質量（kg/m）- JIS G 3112
REBAR_UNIT_WEIGHT = {
    10: 0.560,
    13: 0.995,
    16: 1.56,
    19: 2.25,
    22: 3.04,
    25: 3.98,
    29: 5.04,
    32: 6.23,
    35: 7.51,
    38: 8.95,
    41: 10.5,
    51: 15.9,
}

# 定着長さ倍率（コンクリート強度別）
# Fc21-27: 40d, Fc30-36: 35d, Fc39以上: 30d
ANCHORAGE_MULTIPLIER = {
    "L1": 30,  # 直接定着
    "L2": 40,  # 一般定着
    "L3": 50,  # 特殊定着
}

# 定尺長さ（m）
STANDARD_LENGTHS = [3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 7.0, 8.0, 9.0, 10.0, 12.0]


@dataclass
class RebarCalculationResult:
    """鉄筋計算結果"""
    diameter: int  # 径（mm）
    length: float  # 長さ（m）
    quantity: int  # 本数
    weight: float  # 質量（kg）
    anchorage_length: float  # 定着長さ（m）
    lap_splice_length: float  # 重ね継手長さ（m）
    splice_count: int  # 継手箇所数
    reasons: List[str]  # 計算根拠


class RebarCalculationService:
    """
    鉄筋計算サービス

    公共建築数量積算基準に準拠
    """

    @staticmethod
    def calculate_anchorage_length(
        diameter: int,
        anchorage_type: str = "L2",
    ) -> float:
        """
        定着長さを計算

        Args:
            diameter: 鉄筋径（mm）
            anchorage_type: 定着種別（L1, L2, L3）

        Returns:
            float: 定着長さ（m）
        """
        multiplier = ANCHORAGE_MULTIPLIER.get(anchorage_type, 40)
        # d × 倍率 / 1000 = m
        anchorage = (diameter * multiplier) / 1000
        return jis_round(anchorage, 3)

    @staticmethod
    def calculate_lap_splice_length(
        diameter: int,
        lap_type: str = "L2",
    ) -> float:
        """
        重ね継手長さを計算

        Args:
            diameter: 鉄筋径（mm）
            lap_type: 継手種別

        Returns:
            float: 重ね継手長さ（m）
        """
        multiplier = ANCHORAGE_MULTIPLIER.get(lap_type, 40)
        lap_length = (diameter * multiplier) / 1000
        return jis_round(lap_length, 3)

    @staticmethod
    def calculate_rebar_weight(
        diameter: int,
        length: float,
        quantity: int,
    ) -> float:
        """
        鉄筋質量を計算

        Args:
            diameter: 鉄筋径（mm）
            length: 長さ（m）
            quantity: 本数

        Returns:
            float: 質量（kg）
        """
        unit_weight = REBAR_UNIT_WEIGHT.get(diameter, 0)
        total_weight = unit_weight * length * quantity
        return jis_round(total_weight, 2)

    @staticmethod
    def auto_layout_splices(
        total_length: float,
        max_bar_length: float = 12.0,
        lap_length: float = 0.8,
    ) -> tuple[int, List[float]]:
        """
        継手位置を自動割付

        Args:
            total_length: 鉄筋の全長（m）
            max_bar_length: 最大定尺長さ（m）
            lap_length: 重ね継手長さ（m）

        Returns:
            tuple: (継手箇所数, 各継手の位置リスト)
        """
        if total_length <= max_bar_length:
            return 0, []

        # 必要な継手箇所数
        effective_length = max_bar_length - lap_length
        splice_count = math.ceil((total_length - max_bar_length) / effective_length)

        # 等間隔に配置
        positions = []
        interval = total_length / (splice_count + 1)
        for i in range(1, splice_count + 1):
            positions.append(jis_round(interval * i, 2))

        return splice_count, positions

    @staticmethod
    async def calculate_member_rebar(
        db: AsyncSession,
        member_id: UUID,
        member_type: str,
        member_height: float,
        main_bar_diameter: int = 22,
        main_bar_quantity: int = 8,
        stirrup_diameter: int = 10,
        stirrup_spacing: float = 0.2,  # @200
    ) -> List[RebarCalculationResult]:
        """
        部材の鉄筋を計算

        Args:
            db: データベースセッション
            member_id: 部材ID
            member_type: 部材タイプ（COL, GIR, WAL等）
            member_height: 部材高さ（m）
            main_bar_diameter: 主筋径（mm）
            main_bar_quantity: 主筋本数
            stirrup_diameter: せん断補強筋径（mm）
            stirrup_spacing: せん断補強筋間隔（m）

        Returns:
            List[RebarCalculationResult]: 鉄筋計算結果リスト
        """
        results = []
        reasons = []

        # 主筋計算
        main_length = member_height
        main_anchorage = RebarCalculationService.calculate_anchorage_length(
            main_bar_diameter, "L2"
        )
        main_lap = RebarCalculationService.calculate_lap_splice_length(
            main_bar_diameter, "L2"
        )

        # 継手自動割付
        splice_count, splice_positions = RebarCalculationService.auto_layout_splices(
            main_length, 12.0, main_lap
        )

        # 継手増分を加算
        total_main_length = main_length + (splice_count * main_lap)

        main_weight = RebarCalculationService.calculate_rebar_weight(
            main_bar_diameter, total_main_length, main_bar_quantity
        )

        reasons.append(
            f"主筋: D{main_bar_diameter} × {main_bar_quantity}本 × {jis_round(total_main_length, 2)}m"
        )
        if splice_count > 0:
            reasons.append(
                f"  継手{splice_count}箇所 @ {splice_positions}m"
            )
        reasons.append(
            f"  定着長L2 = {main_anchorage}m, 重ね継手 = {main_lap}m"
        )

        results.append(RebarCalculationResult(
            diameter=main_bar_diameter,
            length=total_main_length,
            quantity=main_bar_quantity,
            weight=main_weight,
            anchorage_length=main_anchorage,
            lap_splice_length=main_lap,
            splice_count=splice_count,
            reasons=reasons.copy(),
        ))

        # せん断補強筋計算
        stirrup_count = int(member_height / stirrup_spacing) + 1
        stirrup_length = 1.5  # 仮（周長）
        stirrup_weight = RebarCalculationService.calculate_rebar_weight(
            stirrup_diameter, stirrup_length, stirrup_count
        )

        stirrup_reasons = [
            f"せん断補強筋: D{stirrup_diameter} @ {int(stirrup_spacing * 1000)}mm",
            f"  本数 = {stirrup_count}本, 周長 = {stirrup_length}m",
        ]

        results.append(RebarCalculationResult(
            diameter=stirrup_diameter,
            length=stirrup_length,
            quantity=stirrup_count,
            weight=stirrup_weight,
            anchorage_length=0,
            lap_splice_length=0,
            splice_count=0,
            reasons=stirrup_reasons,
        ))

        # DBに保存
        for result in results:
            insert_sql = text("""
                INSERT INTO rebars
                (member_id, position, diameter, quantity, length,
                 anchorage_length, lap_splice_length, splice_count, weight)
                VALUES
                (:member_id, :position, :diameter, :quantity, :length,
                 :anchorage_length, :lap_splice_length, :splice_count, :weight)
            """)
            await db.execute(insert_sql, {
                "member_id": member_id,
                "position": "main" if result.diameter == main_bar_diameter else "stirrup",
                "diameter": result.diameter,
                "quantity": result.quantity,
                "length": result.length,
                "anchorage_length": result.anchorage_length,
                "lap_splice_length": result.lap_splice_length,
                "splice_count": result.splice_count,
                "weight": result.weight,
            })

        await db.commit()

        return results
