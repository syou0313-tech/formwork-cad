"""
型枠積算ドメインモデル

=== 核心的定義 ===

柱の本数 ≠ 符号の種類
柱の本数 = 伏図上の配置位置の数

=== 論理構造 ===

1. 符号（Symbol）: 断面タイプを表す（例: C1 = □500×500）
2. 配置（Location）: 伏図上の座標（x, y）と階（floor）
3. 柱（Column）: 1つの配置位置 = 1本の柱
4. 本数（Count）: 全ての配置位置の合計

=== 積算計算 ===

型枠面積 = Σ(各柱の周長 × 階高 × 該当階数)

例: 
  C1タイプ（周長2.0m）が2箇所、3階建て（各階2.8m）
  面積 = 2.0m × 2.8m × 3階 × 2箇所 = 33.6m²

=== 重要 ===

これは積算士の報酬に直結する定義である。
符号の種類を数えるのではなく、配置位置を数えなければならない。
"""

from dataclasses import dataclass, field
from typing import List, Dict, Optional
from enum import Enum


class MemberType(str, Enum):
    """構造部材タイプ"""
    COLUMN = "column"       # 柱
    GIRDER = "girder"       # 大梁
    BEAM = "beam"           # 小梁
    WALL = "wall"           # 壁
    SLAB = "slab"           # スラブ
    FOUNDATION = "foundation"  # 基礎


class FormworkGrade(str, Enum):
    """型枠グレード"""
    GENERAL = "general"     # 一般
    EXPOSED = "exposed"     # 打放し
    DECORATIVE = "decorative"  # 化粧


@dataclass
class Dimensions:
    """寸法"""
    width_mm: int           # 幅 (mm)
    depth_mm: int           # せい/奥行 (mm)
    height_mm: Optional[int] = None  # 高さ (mm) - 壁用
    span_mm: Optional[int] = None    # スパン (mm) - 梁用


@dataclass
class Location:
    """配置位置 - これが1本の柱/1箇所の壁を表す"""
    x: float                # 伏図上のX座標
    y: float                # 伏図上のY座標
    floor: str              # 階（"1階", "2階", "3階" など）
    grid_x: Optional[str] = None  # 通り芯X（"X1", "X2" など）
    grid_y: Optional[str] = None  # 通り芯Y（"Y1", "Y2" など）


@dataclass
class ColumnType:
    """
    柱タイプ（符号）
    
    *** 重要な定義 ***
    これは「柱の種類」であり「柱の本数」ではない。
    本数は locations の長さで決まる。
    """
    symbol: str             # 符号（例: "C1"）
    dimensions: Dimensions  # 断面寸法
    locations: List[Location] = field(default_factory=list)  # 配置位置リスト
    floors: List[str] = field(default_factory=list)  # 通す階
    
    @property
    def count(self) -> int:
        """
        柱の本数 = 配置位置の数
        
        *** これが核心的定義 ***
        符号の数ではなく、配置位置の数を返す。
        """
        return len(self.locations)
    
    @property
    def perimeter_mm(self) -> int:
        """周長 (mm)"""
        return (self.dimensions.width_mm + self.dimensions.depth_mm) * 2
    
    def formwork_area_m2(self, floor_height_mm: int = 2800) -> float:
        """
        型枠面積を計算 (m²)
        
        面積 = 周長 × 階高 × 階数 × 本数
        
        Args:
            floor_height_mm: 1階あたりの高さ (mm)
        
        Returns:
            型枠面積 (m²)
        """
        perimeter_m = self.perimeter_mm / 1000
        height_m = (floor_height_mm * len(self.floors)) / 1000
        count = self.count  # ← 配置位置の数
        
        return perimeter_m * height_m * count


@dataclass
class StructuralModel:
    """
    構造モデル
    
    伏図から読み取った構造体の全体像
    """
    building_name: str
    columns: Dict[str, ColumnType] = field(default_factory=dict)  # 符号 -> 柱タイプ
    # TODO: 梁、壁、スラブも同様に定義
    
    @property
    def total_column_count(self) -> int:
        """
        全柱本数
        
        *** 重要 ***
        符号の種類数ではなく、全配置位置の合計を返す。
        """
        return sum(col.count for col in self.columns.values())
    
    @property
    def column_type_count(self) -> int:
        """柱符号の種類数"""
        return len(self.columns)
    
    def total_column_formwork_area_m2(self, floor_height_mm: int = 2800) -> float:
        """全柱型枠面積 (m²)"""
        return sum(
            col.formwork_area_m2(floor_height_mm) 
            for col in self.columns.values()
        )


# ============================================================
# 新栄1丁目の正しいモデル
# ============================================================

def create_shinei_model() -> StructuralModel:
    """
    新栄1丁目の構造モデルを作成
    
    翔さんの指摘に基づく正しいデータ:
    - 柱符号: 4種類 (C1, C2, C3, C4)
    - 柱本数: 6本 (C1×2, C2×2, C3×1, C4×1)
    """
    
    floors_all = ["1階", "2階", "3階"]
    
    model = StructuralModel(
        building_name="（仮称）名古屋市中区新栄1丁目Ⅱ 新築工事",
        columns={
            "C1": ColumnType(
                symbol="C1",
                dimensions=Dimensions(width_mm=500, depth_mm=500),
                floors=floors_all,
                locations=[
                    # C1は2箇所に配置（= 2本）
                    Location(x=200, y=200, floor="1階", grid_x="X1", grid_y="Y1"),
                    Location(x=200, y=500, floor="1階", grid_x="X1", grid_y="Y3"),
                ]
            ),
            "C2": ColumnType(
                symbol="C2",
                dimensions=Dimensions(width_mm=500, depth_mm=500),
                floors=floors_all,
                locations=[
                    # C2は2箇所に配置（= 2本）
                    Location(x=600, y=200, floor="1階", grid_x="X3", grid_y="Y1"),
                    Location(x=600, y=350, floor="1階", grid_x="X3", grid_y="Y2"),
                ]
            ),
            "C3": ColumnType(
                symbol="C3",
                dimensions=Dimensions(width_mm=500, depth_mm=500),
                floors=floors_all,
                locations=[
                    # C3は1箇所に配置（= 1本）
                    Location(x=400, y=200, floor="1階", grid_x="X2", grid_y="Y1"),
                ]
            ),
            "C4": ColumnType(
                symbol="C4",
                dimensions=Dimensions(width_mm=450, depth_mm=450),
                floors=floors_all,
                locations=[
                    # C4は1箇所に配置（= 1本）
                    Location(x=600, y=500, floor="1階", grid_x="X3", grid_y="Y3"),
                ]
            ),
        }
    )
    
    return model


def verify_model():
    """モデルの検証"""
    model = create_shinei_model()
    
    print("=" * 60)
    print("新栄1丁目 構造モデル検証")
    print("=" * 60)
    print(f"建物名: {model.building_name}")
    print()
    print("【核心的定義】")
    print("  柱の本数 ≠ 符号の種類")
    print("  柱の本数 = 伏図上の配置位置の数")
    print()
    print(f"柱符号の種類: {model.column_type_count}種類")
    print(f"柱の本数:     {model.total_column_count}本")
    print()
    print("【符号別内訳】")
    for symbol, col in model.columns.items():
        print(f"  {symbol}: {col.count}本 ({col.dimensions.width_mm}×{col.dimensions.depth_mm})")
    print()
    print("【型枠面積計算】")
    total_area = model.total_column_formwork_area_m2(floor_height_mm=2800)
    print(f"  柱型枠面積合計: {total_area:.1f}m²")
    print()
    print("【計算根拠】")
    for symbol, col in model.columns.items():
        area = col.formwork_area_m2(floor_height_mm=2800)
        print(f"  {symbol}: 周長{col.perimeter_mm/1000:.1f}m × 高さ8.4m × {col.count}本 = {area:.1f}m²")
    print()
    print("=" * 60)
    
    # 検証
    assert model.column_type_count == 4, f"符号は4種類のはず: {model.column_type_count}"
    assert model.total_column_count == 6, f"柱は6本のはず: {model.total_column_count}"
    
    print("✅ 検証成功: 符号4種類、柱6本")
    return True


if __name__ == "__main__":
    verify_model()
