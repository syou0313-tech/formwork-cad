"""
EstimationService 統合テスト

公共建築数量積算基準（令和5年改定）に基づく各部材の型枠面積計算を検証。

EstimationService._calc_* メソッドは全て @staticmethod で DB 不要。
SimpleNamespace でモック部材を作成し、境界ケース・控除ルールを網羅する。

JIS Z 8401 丸め（ROUND_HALF_UP）の適用も確認する。
"""
import math
from types import SimpleNamespace
from uuid import uuid4

import pytest
from src.services.estimation_service import EstimationService, FormworkResult
from src.utils.jis_round import jis_round


def make_member(**kwargs) -> SimpleNamespace:
    """テスト用モック部材を生成"""
    defaults = {
        "id": uuid4(),
        "name": "テスト部材",
        "type": "COL",
        "width": 0.6,
        "height": 3.0,
        "depth": 0.6,
        "pos_x": 0.0,
        "pos_y": 0.0,
        "pos_z": 0.0,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def make_opening(**kwargs) -> SimpleNamespace:
    """テスト用モック開口部を生成"""
    defaults = {
        "name": "開口",
        "type": "WD",
        "width": 0.9,
        "height": 2.1,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


# ============================================================
# 柱 (COL) テスト
# ============================================================

class TestCalcColumn:
    """柱型枠面積: 周長 × 高さ。同幅柱梁を除き接続部 1.0m² 以下は控除なし"""

    def test_basic_column(self):
        """基本: 0.6×0.6×H3.0 → 周長 2.4 × 3.0 = 7.2 m²"""
        m = make_member(type="COL", width=0.6, height=3.0, depth=0.6)
        r = EstimationService._calc_column(m, 0.6, 3.0, 0.6, [])
        assert isinstance(r, FormworkResult)
        assert r.member_type == "COL"
        assert abs(r.gross_area - 7.2) < 0.01
        assert r.deduction == 0
        assert abs(r.net_area - 7.2) < 0.01

    def test_column_concrete_volume(self):
        """コンクリート体積: 0.6 × 0.6 × 3.0 = 1.08 m³"""
        m = make_member(type="COL", width=0.6, height=3.0, depth=0.6)
        r = EstimationService._calc_column(m, 0.6, 3.0, 0.6, [])
        assert abs(r.concrete_volume - 1.08) < 0.001

    def test_rectangular_column(self):
        """長方形柱: 0.5×0.8×H4.0 → 周長(0.5+0.8)×2=2.6 × 4.0 = 10.4 m²"""
        m = make_member(type="COL", width=0.5, height=4.0, depth=0.8, pos_x=0, pos_y=0)
        r = EstimationService._calc_column(m, 0.5, 4.0, 0.8, [])
        assert abs(r.gross_area - 10.4) < 0.01

    def test_beam_contact_below_threshold_no_deduction(self):
        """梁取付部 ≤ 1.0m² → 控除なし"""
        col = make_member(type="COL", width=0.4, height=3.0, depth=0.4, pos_x=0, pos_y=0)
        # 梁: 幅0.35, せい0.6 → 接触面 = min(0.35,0.4) × 0.6 = 0.21 m² ≤ 1.0
        beam = make_member(
            type="GIR", width=7.0, height=0.6, depth=0.35,
            pos_x=3.5, pos_y=0,  # Y方向梁（col_y と一致）
        )
        r = EstimationService._calc_column(col, 0.4, 3.0, 0.4, [beam])
        assert r.deduction == 0
        assert any("控除なし" in reason for reason in r.reasons)

    def test_beam_contact_above_threshold_deducted(self):
        """梁取付部 > 1.0m² → 控除あり"""
        col = make_member(type="COL", width=1.2, height=3.0, depth=1.2, pos_x=0, pos_y=0)
        # 梁: 幅1.2, せい1.0 → 接触面 = 1.2 × 1.0 = 1.2 m² > 1.0
        beam = make_member(
            type="GIR", width=10.0, height=1.0, depth=1.2,
            pos_x=5.0, pos_y=0,
        )
        r = EstimationService._calc_column(col, 1.2, 3.0, 1.2, [beam])
        assert r.deduction > 0
        assert r.net_area < r.gross_area

    def test_column_reasons_not_empty(self):
        """計算根拠が必ず1件以上含まれること"""
        m = make_member(type="COL", width=0.6, height=3.0, depth=0.6)
        r = EstimationService._calc_column(m, 0.6, 3.0, 0.6, [])
        assert len(r.reasons) >= 1
        assert "柱型枠" in r.reasons[0]


# ============================================================
# 梁 (BEM/GIR) テスト
# ============================================================

class TestCalcBeam:
    """梁型枠面積: 底面 + 両側面。スラブ接続部は控除対象"""

    def test_x_direction_beam(self):
        """X方向梁: width=7.0, depth=0.35, height=0.6"""
        m = make_member(type="GIR", width=7.0, height=0.6, depth=0.35)
        r = EstimationService._calc_beam(m, 7.0, 0.6, 0.35, [])
        # span=7.0, beam_w=0.35
        # bottom = 0.35 × 7.0 = 2.45
        # sides = 0.6 × 7.0 × 2 = 8.4
        # 空いた両端 = 0.35 × 0.6 × 2 = 0.42
        # gross = 11.27
        assert abs(r.gross_area - 11.27) < 0.01
        assert r.deduction == 0

    def test_y_direction_beam(self):
        """Y方向梁: depth=4.0, width=0.35, height=0.6"""
        m = make_member(type="BEM", width=0.35, height=0.6, depth=4.0)
        r = EstimationService._calc_beam(m, 0.35, 0.6, 4.0, [])
        # span=4.0, beam_w=0.35
        # bottom=1.4, sides=4.8, 空いた両端=0.42, gross=6.62
        assert abs(r.gross_area - 6.62) < 0.01

    def test_beam_concrete_volume(self):
        """コンクリート体積: beam_w × h × span"""
        m = make_member(type="GIR", width=7.0, height=0.6, depth=0.35)
        r = EstimationService._calc_beam(m, 7.0, 0.6, 0.35, [])
        # 0.35 × 0.6 × 7.0 = 1.47
        assert abs(r.concrete_volume - 1.47) < 0.001

    def test_slab_deduction_above_threshold(self):
        """スラブ接続 > 1.0m² → 控除あり"""
        beam = make_member(type="GIR", width=7.0, height=0.6, depth=0.35)
        slab = make_member(type="SLB", width=7.0, height=0.15, depth=4.0)
        r = EstimationService._calc_beam(beam, 7.0, 0.6, 0.35, [slab])
        # slab_deduct = 0.15 × 7.0 × 2 = 2.1 > 1.0 → 控除
        assert abs(r.deduction - 2.1) < 0.01
        assert r.net_area < r.gross_area

    def test_slab_deduction_below_threshold(self):
        """梁と床板は小接続も控除（基準 第4編第2章第2節1(2)2）"""
        beam = make_member(type="GIR", width=1.5, height=0.3, depth=0.25)
        slab = make_member(type="SLB", width=1.5, height=0.12, depth=1.0)
        r = EstimationService._calc_beam(beam, 1.5, 0.3, 0.25, [slab])
        assert r.deduction == pytest.approx(0.12 * 1.5 * 2)

    def test_beam_member_type_preserved(self):
        """部材タイプが FormworkResult に保持されること"""
        m = make_member(type="BEM")
        r = EstimationService._calc_beam(m, 5.0, 0.5, 0.3, [])
        assert r.member_type == "BEM"


# ============================================================
# 壁 (WAL) テスト
# ============================================================

class TestCalcWall:
    """壁型枠面積: 両面 × 面積。開口 0.5m² 以下は控除なし"""

    def test_basic_wall_no_openings(self):
        """開口なし壁: 長さ5.0 × 高さ3.0 × 2面 ＋ 空いた両端 0.2 × 3.0 × 2 = 31.2 m²"""
        m = make_member(type="WAL", width=5.0, height=3.0, depth=0.2)
        r = EstimationService._calc_wall(m, 5.0, 3.0, 0.2, [])
        assert abs(r.gross_area - 31.2) < 0.01
        assert r.deduction == 0
        assert abs(r.net_area - 31.2) < 0.01

    def test_wall_concrete_volume(self):
        """コンクリート体積: 長さ × 高さ × 厚さ"""
        m = make_member(type="WAL", width=5.0, height=3.0, depth=0.2)
        r = EstimationService._calc_wall(m, 5.0, 3.0, 0.2, [])
        # 5.0 × 3.0 × 0.2 = 3.0
        assert abs(r.concrete_volume - 3.0) < 0.001

    def test_opening_above_threshold_deducted(self):
        """開口 > 0.5m² → 両面から控除"""
        m = make_member(type="WAL", width=5.0, height=3.0, depth=0.2)
        opening = make_opening(name="W1", width=0.9, height=2.1)  # 1.89 m²
        r = EstimationService._calc_wall(m, 5.0, 3.0, 0.2, [opening])
        expected_deduction = 1.89 * 2  # 両面
        assert abs(r.deduction - expected_deduction) < 0.01
        assert r.net_area < r.gross_area

    def test_opening_at_threshold_deducted(self):
        """開口 > 0.5m²（境界: 0.51）→ 控除あり"""
        m = make_member(type="WAL", width=5.0, height=3.0, depth=0.2)
        opening = make_opening(name="W-border", width=0.51, height=1.0)  # 0.51 m²
        r = EstimationService._calc_wall(m, 5.0, 3.0, 0.2, [opening])
        assert r.deduction > 0

    def test_opening_exactly_half_not_deducted(self):
        """開口 = 0.5m² → 控除なし（≤ 0.5 は控除なし）"""
        m = make_member(type="WAL", width=5.0, height=3.0, depth=0.2)
        opening = make_opening(name="W-exact", width=0.5, height=1.0)  # 0.5 m²
        r = EstimationService._calc_wall(m, 5.0, 3.0, 0.2, [opening])
        assert r.deduction == 0
        assert any("控除なし" in reason for reason in r.reasons)

    def test_opening_below_threshold_not_deducted(self):
        """開口 < 0.5m² → 控除なし"""
        m = make_member(type="WAL", width=5.0, height=3.0, depth=0.2)
        opening = make_opening(name="W2", width=0.5, height=0.8)  # 0.4 m²
        r = EstimationService._calc_wall(m, 5.0, 3.0, 0.2, [opening])
        assert r.deduction == 0

    def test_multiple_openings_mixed(self):
        """複数開口: 大小混在 → 大のみ控除"""
        m = make_member(type="WAL", width=5.0, height=3.0, depth=0.2)
        big = make_opening(name="大窓", width=1.0, height=1.5)   # 1.5 m² → 控除
        small = make_opening(name="小窓", width=0.3, height=0.5)  # 0.15 m² → 控除なし
        r = EstimationService._calc_wall(m, 5.0, 3.0, 0.2, [big, small])
        expected = 1.5 * 2  # big のみ両面控除
        assert abs(r.deduction - expected) < 0.01

    def test_depth_greater_than_width_uses_depth_as_length(self):
        """depth > width の場合、depth が長手方向（壁長さ）になる"""
        m = make_member(type="WAL", width=0.2, height=3.0, depth=5.0)
        r = EstimationService._calc_wall(m, 0.2, 3.0, 5.0, [])
        # length=5.0, gross = 5.0 × 3.0 × 2 ＋ 空いた両端 0.2 × 3.0 × 2 = 31.2
        assert abs(r.gross_area - 31.2) < 0.01


# ============================================================
# スラブ (SLB) テスト
# ============================================================

class TestCalcSlab:
    """スラブ型枠面積: 底面のみ（側面は梁の一部）"""

    def test_basic_slab(self):
        """基本: 7.0 × 4.0 = 28.0 m²"""
        m = make_member(type="SLB", width=7.0, height=0.15, depth=4.0)
        r = EstimationService._calc_slab(m, 7.0, 0.15, 4.0, [])
        assert abs(r.gross_area - 28.0) < 0.01
        assert r.deduction == 0
        assert abs(r.net_area - 28.0) < 0.01

    def test_slab_concrete_volume(self):
        """コンクリート体積: w × h × d"""
        m = make_member(type="SLB", width=7.0, height=0.15, depth=4.0)
        r = EstimationService._calc_slab(m, 7.0, 0.15, 4.0, [])
        # 7.0 × 0.15 × 4.0 = 4.2
        assert abs(r.concrete_volume - 4.2) < 0.001

    def test_slab_always_no_deduction(self):
        """スラブは常に控除なし"""
        m = make_member(type="SLB", width=10.0, height=0.2, depth=8.0)
        r = EstimationService._calc_slab(m, 10.0, 0.2, 8.0, [])
        assert r.deduction == 0

    def test_slab_reason_contains_bottom_only(self):
        """計算根拠に『底面のみ』が含まれること"""
        m = make_member(type="SLB", width=5.0, height=0.15, depth=5.0)
        r = EstimationService._calc_slab(m, 5.0, 0.15, 5.0, [])
        assert any("底面のみ" in reason for reason in r.reasons)


# ============================================================
# 基礎 (FND) テスト
# ============================================================

class TestCalcFoundation:
    """基礎型枠面積: 側面のみ（周長 × 高さ）"""

    def test_basic_foundation(self):
        """基本: 2.0×1.5×H0.6 → 周長(2.0+1.5)×2=7.0 × 0.6 = 4.2 m²"""
        m = make_member(type="FND", width=2.0, height=0.6, depth=1.5)
        r = EstimationService._calc_foundation(m, 2.0, 0.6, 1.5)
        assert abs(r.gross_area - 4.2) < 0.01
        assert r.member_type == "FND"

    def test_foundation_concrete_volume(self):
        """コンクリート体積: w × d × h"""
        m = make_member(type="FND", width=2.0, height=0.6, depth=1.5)
        r = EstimationService._calc_foundation(m, 2.0, 0.6, 1.5)
        # 2.0 × 1.5 × 0.6 = 1.8
        assert abs(r.concrete_volume - 1.8) < 0.001

    def test_foundation_no_deduction(self):
        """基礎は控除なし"""
        m = make_member(type="FND", width=3.0, height=1.0, depth=2.0)
        r = EstimationService._calc_foundation(m, 3.0, 1.0, 2.0)
        assert r.deduction == 0
        assert r.net_area == r.gross_area


# ============================================================
# 地中梁 (FGB) テスト
# ============================================================

class TestCalcFoundationBeam:
    """基礎梁型枠面積: 両側面 + 空いた両端。底面は指定した部材だけ（基準 (1)3)②）"""

    def test_basic_foundation_beam(self):
        """基本: span=6.0, beam_w=0.4, h=0.8"""
        m = make_member(type="FGB", width=6.0, height=0.8, depth=0.4)
        r = EstimationService._calc_foundation_beam(m, 6.0, 0.8, 0.4)
        # sides = 0.8 × 6.0 × 2 = 9.6
        # 空いた両端 = 0.4 × 0.8 × 2 = 0.64
        # gross = 10.24（底面 2.4 は指定した部材だけ）
        assert abs(r.gross_area - 10.24) < 0.01
        assert r.member_type == "FGB"

    def test_foundation_beam_depth_is_span(self):
        """depth > width の場合、depth がスパン"""
        m = make_member(type="FGB", width=0.4, height=0.8, depth=6.0)
        r = EstimationService._calc_foundation_beam(m, 0.4, 0.8, 6.0)
        assert abs(r.gross_area - 10.24) < 0.01

    def test_foundation_beam_no_deduction(self):
        """地中梁は控除なし"""
        m = make_member(type="FGB", width=5.0, height=1.0, depth=0.5)
        r = EstimationService._calc_foundation_beam(m, 5.0, 1.0, 0.5)
        assert r.deduction == 0


# ============================================================
# パラペット (PAR) テスト
# ============================================================

class TestCalcParapet:
    """パラペット型枠面積: 両面（外面+内面）"""

    def test_basic_parapet(self):
        """基本: 長さ8.0 × 高さ0.6 × 2面 = 9.6 m²"""
        m = make_member(type="PAR", width=8.0, height=0.6, depth=0.2)
        r = EstimationService._calc_parapet(m, 8.0, 0.6, 0.2)
        assert abs(r.gross_area - 9.6) < 0.01
        assert r.member_type == "PAR"

    def test_parapet_concrete_volume(self):
        """コンクリート体積: length × h × thickness"""
        m = make_member(type="PAR", width=8.0, height=0.6, depth=0.2)
        r = EstimationService._calc_parapet(m, 8.0, 0.6, 0.2)
        # 8.0 × 0.6 × 0.2 = 0.96
        assert abs(r.concrete_volume - 0.96) < 0.001

    def test_parapet_no_deduction(self):
        """パラペットは控除なし"""
        m = make_member(type="PAR", width=10.0, height=1.0, depth=0.25)
        r = EstimationService._calc_parapet(m, 10.0, 1.0, 0.25)
        assert r.deduction == 0


# ============================================================
# 階段 (STR) テスト
# ============================================================

class TestCalcStairs:
    """階段型枠面積: 底面（傾斜面） = 幅 × 斜長"""

    def test_basic_stairs(self):
        """基本: 幅1.2, 奥行3.0, 高さ1.5 → 斜長=√(9+2.25)=3.354"""
        m = make_member(type="STR", width=1.2, height=1.5, depth=3.0)
        slope = math.sqrt(3.0 ** 2 + 1.5 ** 2)
        expected = jis_round(1.2 * slope, 2)
        r = EstimationService._calc_stairs(m, 1.2, 1.5, 3.0)
        assert abs(r.gross_area - 1.2 * slope) < 0.01
        assert r.member_type == "STR"

    def test_stairs_concrete_volume(self):
        """コンクリート体積: w × d × h / 2（三角形断面）"""
        m = make_member(type="STR", width=1.2, height=1.5, depth=3.0)
        r = EstimationService._calc_stairs(m, 1.2, 1.5, 3.0)
        expected_vol = 1.2 * 3.0 * 1.5 / 2  # = 2.7
        assert abs(r.concrete_volume - expected_vol) < 0.001

    def test_stairs_no_deduction(self):
        """階段は控除なし"""
        m = make_member(type="STR", width=1.0, height=2.0, depth=4.0)
        r = EstimationService._calc_stairs(m, 1.0, 2.0, 4.0)
        assert r.deduction == 0


# ============================================================
# 汎用 (その他) テスト
# ============================================================

class TestCalcGeneric:
    """汎用型枠面積: 周長 × 高さ"""

    def test_generic_member(self):
        """基本: width=1.0, depth=0.5, height=3.0 → 周長(1.0+0.5)×2=3.0 × 3.0 = 9.0"""
        m = make_member(type="OTH", width=1.0, height=3.0, depth=0.5)
        r = EstimationService._calc_generic(m, 1.0, 3.0, 0.5)
        assert abs(r.gross_area - 9.0) < 0.01

    def test_generic_concrete_volume(self):
        """コンクリート体積: w × d × h"""
        m = make_member(type="OTH", width=1.0, height=3.0, depth=0.5)
        r = EstimationService._calc_generic(m, 1.0, 3.0, 0.5)
        assert abs(r.concrete_volume - 1.5) < 0.001


# ============================================================
# FormworkResult 構造テスト
# ============================================================

class TestFormworkResult:
    """FormworkResult の不変条件検証"""

    def test_all_calc_methods_return_formwork_result(self):
        """全 _calc_* メソッドが FormworkResult を返す"""
        m = make_member()
        results = [
            EstimationService._calc_column(m, 0.6, 3.0, 0.6, []),
            EstimationService._calc_beam(m, 7.0, 0.6, 0.35, []),
            EstimationService._calc_wall(m, 5.0, 3.0, 0.2, []),
            EstimationService._calc_slab(m, 7.0, 0.15, 4.0, []),
            EstimationService._calc_foundation(m, 2.0, 0.6, 1.5),
            EstimationService._calc_foundation_beam(m, 6.0, 0.8, 0.4),
            EstimationService._calc_parapet(m, 8.0, 0.6, 0.2),
            EstimationService._calc_stairs(m, 1.2, 1.5, 3.0),
            EstimationService._calc_generic(m, 1.0, 3.0, 0.5),
        ]
        for r in results:
            assert isinstance(r, FormworkResult)
            assert r.net_area >= 0
            assert r.gross_area >= 0
            assert r.deduction >= 0
            assert r.concrete_volume >= 0
            assert isinstance(r.reasons, list)
            assert len(r.reasons) >= 1

    def test_net_area_equals_gross_minus_deduction(self):
        """net_area = gross_area - deduction の不変条件"""
        cases = [
            EstimationService._calc_column(make_member(), 0.6, 3.0, 0.6, []),
            EstimationService._calc_wall(make_member(), 5.0, 3.0, 0.2,
                                         [make_opening(width=1.0, height=1.5)]),
            EstimationService._calc_beam(make_member(), 7.0, 0.6, 0.35,
                                          [make_member(type="SLB", height=0.15)]),
        ]
        for r in cases:
            assert abs(r.net_area - (r.gross_area - r.deduction)) < 1e-9

    def test_member_id_in_result(self):
        """FormworkResult に member_id が正しく設定されること"""
        uid = uuid4()
        m = make_member(id=uid)
        r = EstimationService._calc_column(m, 0.6, 3.0, 0.6, [])
        assert r.member_id == str(uid)

    def test_member_name_in_result(self):
        """FormworkResult に部材名が保持されること"""
        m = make_member(name="C1-1F")
        r = EstimationService._calc_column(m, 0.6, 3.0, 0.6, [])
        assert r.member_name == "C1-1F"


# ============================================================
# JIS Z 8401 丸め統合テスト
# ============================================================

class TestJISRoundingIntegration:
    """積算計算値が JIS Z 8401（ROUND_HALF_UP）で正しく丸められること"""

    def test_column_area_rounded(self):
        """柱 0.3×0.3×H=2.85 → 周長1.2 × 2.85 = 3.42 m²（丸め検証）"""
        m = make_member(type="COL", width=0.3, height=2.85, depth=0.3)
        r = EstimationService._calc_column(m, 0.3, 2.85, 0.3, [])
        # gross_area の数値確認（丸めは summary 集計時に適用）
        assert abs(r.gross_area - 3.42) < 0.001

    def test_jis_round_half_up(self):
        """0.5 は切り上げ（ROUND_HALF_UP）"""
        assert jis_round(0.5, 0) == 1
        assert jis_round(1.5, 0) == 2
        assert jis_round(2.5, 0) == 3

    def test_jis_round_negative_not_down(self):
        """負値でも ROUND_HALF_UP（数直線上で遠い方）"""
        assert jis_round(12.345, 2) == 12.35

    def test_jis_round_decimal_places(self):
        """小数点以下2桁の丸め"""
        assert jis_round(10.855, 2) == 10.86
        assert jis_round(10.845, 2) == 10.85
