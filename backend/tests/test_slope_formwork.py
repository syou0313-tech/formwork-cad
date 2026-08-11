"""傾斜上面の型枠（勾配 n/10 超・ハンチ）の識別テスト

## 規定（一次情報）

建築数量積算基準:
    傾斜（ハンチ）の勾配が n/10 を超える場合、上面型枠を計測する。n＝3

出典: 福井コンピュータ「J-BIM施工図CAD 躯体積算 計算条件」公式マニュアル
      https://www.fukuicompu.co.jp/mnl/JBIM/2018/guide/manual/Kutaisekisan.pdf
      （PDF を取得し本文を抽出して確認・2026-08-12）
      「※ハンチの勾配が、ｎ/10を超える場合は上面型枠を計測します。
        ｎ：専用初期設定の値を参照 ［建築数量積算基準 ｎ＝3］」

## 固定する仕様

1. 判定は「**超える**」（等号では計測しない）＝基準の文言どおり
2. 閾値 n は案件設定で上書きできる（小開口 0.5㎡ と同じ扱い）
3. 入力が無いとき 0 だが、**理由を必ず返す**
   （「入れていないから 0」と「基準以下だから 0」は意味が違う）
4. 対象外の部材型では何も足さないし、余計な理由も出さない
"""
import pytest

from src.services.slope_formwork import (
    SLOPE_AWARE_TYPES,
    SLOPE_TOP_N_DEFAULT,
    exceeds_threshold,
    resolve_slope_n,
    slope_inputs,
    slope_top_area,
)


class TestThreshold:
    """勾配の判定（H/L > n/10）"""

    def test_default_is_three_tenths(self):
        assert SLOPE_TOP_N_DEFAULT == 3

    def test_above_threshold_is_measured(self):
        # 0.5/1.0 = 0.5 > 0.3
        assert exceeds_threshold(0.5, 1.0, 3) is True

    def test_exactly_at_threshold_is_not_measured(self):
        """等号では計測しない

        基準の文言は「n/10 を **超える** 場合」。
        ここを >= にすると、ちょうど 3/10 の法面が全国の現場で
        一斉に計上され、他社の積算と合わなくなる。
        """
        assert exceeds_threshold(0.3, 1.0, 3) is False

    def test_below_threshold_is_not_measured(self):
        assert exceeds_threshold(0.29, 1.0, 3) is False

    def test_zero_run_is_not_measured(self):
        """水平長さ 0 は判定不能。0 除算で落とさず「計測しない」に倒す"""
        assert exceeds_threshold(0.5, 0.0, 3) is False


class TestResolveN:
    """閾値の案件設定（小開口 0.5㎡ と同じ作法）"""

    def test_default_when_unset(self):
        assert resolve_slope_n(None) == 3.0
        assert resolve_slope_n({}) == 3.0

    def test_project_can_override(self):
        assert resolve_slope_n({"slope_top_n": 2}) == 2.0

    def test_invalid_falls_back_to_default(self):
        assert resolve_slope_n({"slope_top_n": "あ"}) == 3.0
        assert resolve_slope_n({"slope_top_n": -1}) == 3.0


class TestInputs:
    """properties の読み取り（単位は mm・階段の riser/tread と揃える）"""

    def test_mm_to_m(self):
        rise, run, faces = slope_inputs({"slope_rise": 300, "slope_run": 600})
        assert rise == 0.3
        assert run == 0.6
        assert faces is None

    def test_zero_and_garbage_are_treated_as_unset(self):
        """0 や文字は「未入力」。0 を有効値にすると勾配 0 と区別できない"""
        rise, run, _ = slope_inputs({"slope_rise": 0, "slope_run": "あ"})
        assert rise is None
        assert run is None


class TestBeamHaunch:
    """梁・基礎梁のハンチ上面"""

    def test_measured_when_slope_exceeds(self):
        # 斜面 √(0.3²+0.6²)=0.6708 × 長さ6.0 × 2面 = 8.0498
        area, reasons = slope_top_area(
            'GIR', {"slope_rise": 300, "slope_run": 600, "slope_faces": 2},
            w=6.0, h=0.7, d=0.4)
        assert area == pytest.approx(8.0498, abs=1e-3)
        assert any("上面を計測" in r for r in reasons)

    def test_not_measured_when_slope_is_gentle(self):
        area, reasons = slope_top_area(
            'GIR', {"slope_rise": 100, "slope_run": 600}, w=6.0, h=0.7, d=0.4)
        assert area == 0.0
        # 「基準以下だから 0」と分かる文言であること
        assert any("計測しません" in r for r in reasons)

    def test_default_faces_is_two_for_beams(self):
        """面数を書かなければ両側ハンチ（断面の両肩）"""
        with_faces, _ = slope_top_area(
            'BEM', {"slope_rise": 300, "slope_run": 600, "slope_faces": 2},
            w=6.0, h=0.7, d=0.4)
        without_faces, _ = slope_top_area(
            'BEM', {"slope_rise": 300, "slope_run": 600}, w=6.0, h=0.7, d=0.4)
        assert without_faces == with_faces

    def test_span_is_the_longer_horizontal_side(self):
        """長手方向はA式の梁と同じ判定（幅と奥行の大きい方）"""
        x_beam, _ = slope_top_area(
            'GIR', {"slope_rise": 300, "slope_run": 600}, w=6.0, h=0.7, d=0.4)
        y_beam, _ = slope_top_area(
            'GIR', {"slope_rise": 300, "slope_run": 600}, w=0.4, h=0.7, d=6.0)
        assert x_beam == y_beam


class TestSlabSlope:
    """勾配屋根・水勾配のスラブ上面"""

    def test_top_is_measured_with_slope_stretch(self):
        # 平面積 5×4=20 × √(1+0.5²)=1.1180 = 22.3607
        area, reasons = slope_top_area(
            'SLB', {"slope_rise": 500, "slope_run": 1000}, w=5.0, h=0.15, d=4.0)
        assert area == pytest.approx(22.3607, abs=1e-3)
        assert any("平面積" in r for r in reasons)

    def test_gentle_slope_adds_nothing(self):
        """1/10 勾配の水勾配では上面型枠を計上しない（基準どおり）"""
        area, _ = slope_top_area(
            'SLB', {"slope_rise": 100, "slope_run": 1000}, w=5.0, h=0.15, d=4.0)
        assert area == 0.0


class TestSilence:
    """0 のときも黙らない"""

    def test_missing_input_is_reported(self):
        area, reasons = slope_top_area('GIR', None, w=6.0, h=0.7, d=0.4)
        assert area == 0.0
        assert reasons, "入力が無いことを根拠に残していない"
        assert any("入力" in r for r in reasons)

    def test_unaware_type_says_nothing(self):
        """対象外の部材型では余計な理由を出さない

        全部材に「勾配を入れていません」が並ぶと、本当に見るべき警告が埋もれる。
        """
        area, reasons = slope_top_area('COL', None, w=0.6, h=3.0, d=0.6)
        assert area == 0.0
        assert reasons == []

    def test_aware_types_cover_the_real_project(self):
        """実案件で使われている部材型（壁・スラブ・大梁）のうち、
        傾斜を持ちうるスラブと大梁が対象に入っている
        """
        assert 'SLB' in SLOPE_AWARE_TYPES
        assert 'GIR' in SLOPE_AWARE_TYPES
        # 独立基礎は上部寸法が要るため今回は対象外（黙って0にしない＝対象表に入れない）
        assert 'FND' not in SLOPE_AWARE_TYPES
