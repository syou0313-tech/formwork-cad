"""
コンクリート体積計算サービス

型枠部位ごとのコンクリート体積を計算する
"""
from decimal import Decimal
from typing import Dict, Any, Optional


class ConcreteVolumeCalculator:
    """コンクリート体積計算クラス"""
    
    @staticmethod
    def calculate_wall_volume(
        length: Decimal,
        height: Decimal,
        thickness: Decimal,
        count: int = 1
    ) -> Decimal:
        """
        壁の体積計算
        
        Args:
            length: 長さ (m)
            height: 高さ (m)
            thickness: 厚さ (mm)
            count: 枚数
            
        Returns:
            体積 (m³)
        """
        # 厚さをmmからmに変換
        thickness_m = thickness / Decimal("1000")
        volume = length * height * thickness_m * Decimal(count)
        return volume.quantize(Decimal("0.001"))
    
    @staticmethod
    def calculate_column_volume(
        width: Decimal,
        depth: Decimal,
        height: Decimal,
        count: int = 1
    ) -> Decimal:
        """
        柱の体積計算
        
        Args:
            width: 幅 (mm)
            depth: 奥行き (mm)
            height: 高さ (m)
            count: 本数
            
        Returns:
            体積 (m³)
        """
        # 幅と奥行きをmmからmに変換
        width_m = width / Decimal("1000")
        depth_m = depth / Decimal("1000")
        volume = width_m * depth_m * height * Decimal(count)
        return volume.quantize(Decimal("0.001"))
    
    @staticmethod
    def calculate_beam_volume(
        width: Decimal,
        height: Decimal,
        length: Decimal,
        count: int = 1
    ) -> Decimal:
        """
        梁の体積計算
        
        Args:
            width: 幅 (mm)
            height: 高さ (mm)
            length: 長さ (m)
            count: 本数
            
        Returns:
            体積 (m³)
        """
        # 幅と高さをmmからmに変換
        width_m = width / Decimal("1000")
        height_m = height / Decimal("1000")
        volume = width_m * height_m * length * Decimal(count)
        return volume.quantize(Decimal("0.001"))
    
    @staticmethod
    def calculate_slab_volume(
        area: Decimal,
        thickness: Decimal
    ) -> Decimal:
        """
        スラブの体積計算
        
        Args:
            area: 面積 (m²)
            thickness: 厚さ (mm)
            
        Returns:
            体積 (m³)
        """
        # 厚さをmmからmに変換
        thickness_m = thickness / Decimal("1000")
        volume = area * thickness_m
        return volume.quantize(Decimal("0.001"))
    
    @staticmethod
    def calculate_stairs_volume(
        width: Decimal,
        length: Decimal,
        height: Decimal,
        step_count: int
    ) -> Decimal:
        """
        階段の体積計算
        
        階段の体積 = (幅 × 長さ × 高さ) / 2
        ※三角形の断面積を持つ階段の簡易計算
        
        Args:
            width: 幅 (m)
            length: 長さ (m)
            height: 高さ (m)
            step_count: 段数
            
        Returns:
            体積 (m³)
        """
        # 階段の体積は三角柱として計算
        volume = (width * length * height) / Decimal("2")
        return volume.quantize(Decimal("0.001"))
    
    @staticmethod
    def apply_loss_rate(
        volume: Decimal,
        loss_rate: Decimal = Decimal("0.05")
    ) -> Decimal:
        """
        ロス率を適用
        
        Args:
            volume: 体積 (m³)
            loss_rate: ロス率 (デフォルト5% = 0.05)
            
        Returns:
            ロス率適用後の数量 (m³)
        """
        quantity = volume * (Decimal("1") + loss_rate)
        return quantity.quantize(Decimal("0.001"))
    
    @staticmethod
    def calculate_volume(
        formwork_type_code: str,
        dimensions: Dict[str, Any],
        thickness: Optional[Decimal] = None
    ) -> tuple[Decimal, str]:
        """
        型枠部位コードに応じた体積計算
        
        Args:
            formwork_type_code: 部位コード (wall, column, beam, slab, stairs)
            dimensions: 寸法データ
            thickness: 厚さ (mm) - スラブ、壁で必要
            
        Returns:
            (体積, 使用した計算式)
        """
        calculator = ConcreteVolumeCalculator()
        
        if formwork_type_code == "wall":
            length = Decimal(str(dimensions.get("length", 0)))
            height = Decimal(str(dimensions.get("height", 0)))
            count = int(dimensions.get("count", 1))
            if thickness is None:
                raise ValueError("壁の体積計算には厚さ(thickness)が必要です")
            volume = calculator.calculate_wall_volume(length, height, thickness, count)
            formula = f"長さ({length}m) × 高さ({height}m) × 厚さ({thickness}mm) × 枚数({count})"
            
        elif formwork_type_code == "column":
            width = Decimal(str(dimensions.get("width", 0)))
            depth = Decimal(str(dimensions.get("depth", 0)))
            height = Decimal(str(dimensions.get("height", 0)))
            count = int(dimensions.get("count", 1))
            volume = calculator.calculate_column_volume(width, depth, height, count)
            formula = f"幅({width}mm) × 奥行き({depth}mm) × 高さ({height}m) × 本数({count})"
            
        elif formwork_type_code == "beam":
            width = Decimal(str(dimensions.get("width", 0)))
            height = Decimal(str(dimensions.get("height", 0)))
            length = Decimal(str(dimensions.get("length", 0)))
            count = int(dimensions.get("count", 1))
            volume = calculator.calculate_beam_volume(width, height, length, count)
            formula = f"幅({width}mm) × 高さ({height}mm) × 長さ({length}m) × 本数({count})"
            
        elif formwork_type_code == "slab":
            area = Decimal(str(dimensions.get("area", 0)))
            if thickness is None:
                raise ValueError("スラブの体積計算には厚さ(thickness)が必要です")
            volume = calculator.calculate_slab_volume(area, thickness)
            formula = f"面積({area}m²) × 厚さ({thickness}mm)"
            
        elif formwork_type_code == "stairs":
            width = Decimal(str(dimensions.get("width", 0)))
            length = Decimal(str(dimensions.get("length", 0)))
            height = Decimal(str(dimensions.get("height", 0)))
            step_count = int(dimensions.get("step_count", 0))
            volume = calculator.calculate_stairs_volume(width, length, height, step_count)
            formula = f"(幅({width}m) × 長さ({length}m) × 高さ({height}m)) / 2"
            
        else:
            raise ValueError(f"未対応の型枠部位コード: {formwork_type_code}")
        
        return volume, formula
