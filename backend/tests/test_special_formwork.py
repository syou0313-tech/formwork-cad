"""S1-C: 特殊型枠計算テスト"""
import math
import pytest
from unittest.mock import MagicMock
from src.services.special_formwork_service import SpecialFormworkService, SPECIAL_TYPES, SPECIAL_LABELS
from src.utils.jis_round import jis_round


def _make_member(type_code, w=0, h=0, d=0):
    m = MagicMock()
    m.id = f"test-{type_code.lower()}"
    m.name = f"TEST-{type_code}"
    m.type = type_code
    m.width = w
    m.height = h
    m.depth = d
    return m


class TestSpecialFormworkCalculations:
    def test_miz(self):
        """溝型枠: (0.2+0.1×2)×5.0 = 2.0 m²"""
        m = _make_member('MIZ', w=0.2, h=0.1, d=5.0)
        r = SpecialFormworkService._calc_miz(m, 0.2, 0.1, 5.0)
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == 2.0

    def test_kmb(self):
        """釜場型枠: (0.4×2+0.4×2)×0.4 + 0.4×0.4 = 1.44 m²"""
        m = _make_member('KMB', w=0.4, h=0.4, d=0.4)
        r = SpecialFormworkService._calc_kmb(m, 0.4, 0.4, 0.4)
        # sides = (0.4*2 + 0.4*2) * 0.4 = 1.6*0.4 = 0.64
        # bottom = 0.4*0.4 = 0.16
        # total = 0.80
        expected = (0.4*2 + 0.4*2) * 0.4 + 0.4 * 0.4
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == jis_round(expected, 2)

    def test_jtk(self):
        """人通孔型枠: π×0.6×0.6 = 1.13 m²"""
        m = _make_member('JTK', w=0.6, h=0, d=0.6)
        r = SpecialFormworkService._calc_jtk(m, 0.6, 0, 0.6)
        expected = math.pi * 0.6 * 0.6
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == jis_round(expected, 2)

    def test_yds(self):
        """床段差型枠: 0.15×10.0 = 1.5 m²"""
        m = _make_member('YDS', w=0, h=0.15, d=10.0)
        r = SpecialFormworkService._calc_yds(m, 0, 0.15, 10.0)
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == 1.5

    def test_las(self):
        """ラス型枠: 2.0×1.5 = 3.0 m²"""
        m = _make_member('LAS', w=2.0, h=1.5, d=0)
        r = SpecialFormworkService._calc_las(m, 2.0, 1.5, 0)
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == 3.0

    def test_uch(self):
        """打継止め型枠: 0.3×0.15 = 0.045 m²（1箇所）"""
        m = _make_member('UCH', w=0.3, h=0.15, d=0)
        r = SpecialFormworkService._calc_uch(m, 0.3, 0.15, 0)
        expected = 0.3 * 0.15
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == jis_round(expected, 2)

    def test_suc(self):
        """スラブ打継型枠: 0.15×20.0 = 3.0 m²"""
        m = _make_member('SUC', w=0, h=0.15, d=20.0)
        r = SpecialFormworkService._calc_suc(m, 0, 0.15, 20.0)
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == 3.0


class TestSpecialTypeConstants:
    def test_all_types_have_labels(self):
        for t in SPECIAL_TYPES:
            assert t in SPECIAL_LABELS

    def test_seven_types(self):
        assert len(SPECIAL_TYPES) == 7
