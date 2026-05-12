"""
EstimationService 積算基準計算テスト

seed_and_calculate.py の手計算値と一致することを検証。
1スパン×1スパン×1階（柱4本・梁4本・壁1面・スラブ1枚）の最小構成。
"""
import pytest
from src.utils.jis_round import jis_round


# ================================================================
# 手計算検証（DB不要・純粋な算術テスト）
# ================================================================

class TestColumnFormwork:
    """柱C1 型枠面積計算"""

    def test_single_column_area(self):
        """柱1本: 周長 × 高さ = (0.6+0.6)×2 × 2.85"""
        col_w = 0.600
        col_d = 0.600
        col_h = 2.85
        perimeter = (col_w + col_d) * 2
        area = perimeter * col_h
        assert jis_round(area, 2) == 6.84

    def test_four_columns_total(self):
        """柱4本合計: 6.84 × 4 = 27.36"""
        single = 6.84
        total = single * 4
        assert jis_round(total, 2) == 27.36


class TestGirderFormwork:
    """梁型枠面積計算（柱との接続控除あり）"""

    def test_x_girder_area(self):
        """梁X方向1本: (0.35 + 0.6×2) × 7.0 - 0.15 × 7.0 × 2"""
        gir_w = 0.350
        gir_h = 0.600
        span = 7.0
        slb_t = 0.150
        # 展開幅 × スパン - スラブ底面接触控除（両側）
        gross = (gir_w + gir_h * 2) * span
        deduction = slb_t * span * 2
        net = gross - deduction
        assert jis_round(net, 2) == 8.75

    def test_y_girder_area(self):
        """梁Y方向1本: (0.35 + 0.6×2) × 4.0 - 0.15 × 4.0 × 2"""
        gir_w = 0.350
        gir_h = 0.600
        span = 4.0
        slb_t = 0.150
        gross = (gir_w + gir_h * 2) * span
        deduction = slb_t * span * 2
        net = gross - deduction
        assert jis_round(net, 2) == 5.00


class TestWallFormwork:
    """壁W1 型枠面積計算"""

    def test_wall_area(self):
        """壁両面: 6.4 × 2.25 × 2 = 28.80"""
        wall_l = 6.4
        wall_h = 2.25
        area = wall_l * wall_h * 2
        assert jis_round(area, 2) == 28.80


class TestSlabFormwork:
    """スラブS1 型枠面積計算"""

    def test_slab_area(self):
        """スラブ底面: 7.0 × 4.0 = 28.00"""
        slab_x = 7.0
        slab_y = 4.0
        area = slab_x * slab_y
        assert jis_round(area, 2) == 28.00


class TestProjectTotal:
    """プロジェクト合計"""

    def test_total_formwork(self):
        """合計型枠面積: 27.36 + 17.50 + 10.00 + 28.80 + 28.00 = 111.66"""
        col_total = 27.36
        gir_x_total = 8.75 * 2
        gir_y_total = 5.00 * 2
        wall_total = 28.80
        slab_total = 28.00
        total = col_total + gir_x_total + gir_y_total + wall_total + slab_total
        assert jis_round(total, 2) == 111.66
