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
    """梁型枠面積計算（スラブ接続控除あり）

    2026-06-11 A式精度改善で更新:
    seed の梁は全て外周梁（スラブは内側1面のみ取り付く）のため、
    スラブ接続控除は「取り付く側面のみ × 接触長さ」で評価し、
    1接続部あたり 1.0㎡ 以下は控除しない（公共建築数量積算基準）。
    旧期待値（両側一律控除: X=8.75 / Y=5.00）は実況と合わない解釈だった。
    """

    def test_x_girder_area(self):
        """梁X方向1本: (0.35 + 0.6×2) × 7.0 - 0.15 × 7.0 ×（内側1面）"""
        gir_w = 0.350
        gir_h = 0.600
        span = 7.0
        slb_t = 0.150
        gross = (gir_w + gir_h * 2) * span          # 10.85
        deduction = slb_t * span                     # 1.05 > 1.0㎡ → 控除
        net = gross - deduction
        assert jis_round(net, 2) == 9.80

    def test_y_girder_area(self):
        """梁Y方向1本: 接続部 0.15×4.0 = 0.6㎡ ≤ 1.0㎡ → 控除しない"""
        gir_w = 0.350
        gir_h = 0.600
        span = 4.0
        slb_t = 0.150
        gross = (gir_w + gir_h * 2) * span          # 6.20
        connection = slb_t * span                    # 0.60 ≤ 1.0㎡
        assert connection <= 1.0
        net = gross                                  # 控除なし
        assert jis_round(net, 2) == 6.20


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
        """合計型枠面積: 27.36 + 19.60 + 12.40 + 28.80 + 28.00 = 116.16

        （2026-06-11 A式精度改善後の seed A値手計算。
        旧 111.66 は両側一律控除の旧解釈による値）
        """
        col_total = 27.36
        gir_x_total = 9.80 * 2
        gir_y_total = 6.20 * 2
        wall_total = 28.80
        slab_total = 28.00
        total = col_total + gir_x_total + gir_y_total + wall_total + slab_total
        assert jis_round(total, 2) == 116.16
