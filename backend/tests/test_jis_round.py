"""jis_round の回帰テスト（JIS Z 8401 準拠）"""
import pytest
from src.utils.jis_round import jis_round


def test_round_half_up_integer():
    assert jis_round(2.5, 0) == 3.0
    assert jis_round(3.5, 0) == 4.0
    assert jis_round(4.5, 0) == 5.0


def test_round_2_decimal():
    assert jis_round(1.235, 2) == 1.24
    assert jis_round(1.234, 2) == 1.23
    assert jis_round(0.005, 2) == 0.01


def test_none_returns_zero():
    assert jis_round(None, 2) == 0.0


def test_zero():
    assert jis_round(0.0, 2) == 0.0


def test_negative():
    # ROUND_HALF_UP は絶対値で丸める: -1.235 → -1.24（ゼロから遠ざかる方向）
    assert jis_round(-1.235, 2) == -1.24


def test_construction_examples():
    # 柱C1: (0.6+0.6)×2 × 2.85 = 6.84
    assert jis_round(6.84, 2) == 6.84
    # 梁G1-X: 手計算 8.75
    assert jis_round(8.750, 2) == 8.75
    # 壁W1: 6.4×2.25×2 = 28.80
    assert jis_round(28.800, 2) == 28.80
    # スラブS1: 7.0×4.0 = 28.00
    assert jis_round(28.000, 2) == 28.00


def test_default_digits():
    # デフォルト digits=2
    assert jis_round(1.2345) == 1.23


def test_binary_noise_does_not_split_exact_half_values():
    """2 進の誤差で 22.995 が 22.99499… になっても、ちょうど半分の値は切り上げる（手書きの期待値）"""
    assert jis_round(24.0 - 0.67 * 1.5, 2) == 23.0
    assert jis_round(0.67 * 1.5, 2) == 1.01
    assert jis_round(4.0 * 0.67 + 4.0 * 1.5 * 2 + 0.67 * 1.5, 2) == 15.69
