"""
EstimationService 積算基準計算テスト

seed_and_calculate.py の手計算値と一致することを検証。
1スパン×1スパン×1階（柱4本・梁4本・壁1面・スラブ1枚）の最小構成。
"""
import pytest
from types import SimpleNamespace
from uuid import uuid4
from src.services.estimation_service import EstimationService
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
    梁と床板は面積にかかわらず控除する（公共建築数量積算基準）。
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
        """梁Y方向1本: 片側の床板接続0.6㎡も控除 → 6.02㎡"""
        gir_w = 0.350
        gir_h = 0.600
        span = 4.0
        slb_t = 0.150
        gross = (gir_w + gir_h * 2) * span          # 6.20
        beam = SimpleNamespace(id=uuid4(), name="G1", type="GIR", pos_x=0, pos_y=0, pos_z=0)
        slab = SimpleNamespace(id=uuid4(), name="S1", type="SLB", width=4, depth=span,
                               height=slb_t, pos_x=2 + gir_w / 2, pos_y=0, pos_z=0)
        result = EstimationService._calc_beam(beam, gir_w, gir_h, span, [slab])
        assert not result.has_error
        # 空いた両端 0.35×0.6×2＝0.42 を足す
        assert result.gross_area == pytest.approx(gross + 0.42)
        assert result.net_area == pytest.approx(6.02)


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


class _StairStub:
    """階段部材のスタブ（DB を使わず _calc_stairs を直接呼ぶため）

    properties は本番と同じく「人が画面で入れた値 / AI が読んだ値」を模す。
    None は「段情報が未入力の既存部材」を表す。
    """

    id = "00000000-0000-0000-0000-0000000000st"
    name = "階段1"
    type = "STR"

    def __init__(self, properties=None):
        self.properties = properties


class TestStairFormwork:
    """階段STR 型枠面積計算（2026-08-01 段階1-2 / 同日 側板の式を是正）

    出典の区別（ここを混ぜると根拠のない式が復活する）:
        確定 = **どの面を拾うか**。檀社長ヒアリング F-1 の回答
               「階段は全て拾う＝底面・蹴上げ・側板・踊り場」。
        未確定 = **各面をどう計算するか**。ヒアリング票 F-2「拾いに使う寸法」は未回答。
        よって算式は「入力された寸法だけで組み、入力が無い面は計上しない」。

    何を固定する仕様か:
        (1) 段数・蹴上が未入力なら蹴上（段型枠）を計上せず、その事実が根拠文に出る。
        (2) 側板のせい（side_depth）が未入力なら側板を計上せず、その事実が根拠文に出る。
            蹴上・踏面から側板のせいを推測しない。
        (3) 踊り場の幅・奥行が未入力なら踊り場を計上せず、その事実が根拠文に出る。
        (4) 入っている寸法の面だけを手計算どおりに拾う。

    寸法は製品監査（docs/2026-07-31-product-audit.md）が挙げた事例に合わせる:
        幅 1.2 m ／ 水平長 3.6 m ／ 高さ 1.8 m ／ 12段（蹴上150・踏面300）
    """

    W, H, D = 1.2, 1.8, 3.6

    # 斜長 = √(3.6² + 1.8²) = √16.2 = 4.024922…
    SLOPE = 4.024922359499621

    def test_slope_length_is_the_hypotenuse(self):
        """前提の確認: 斜長は水平長と高さの斜辺（ここがずれると以降が全部ずれる）"""
        import math
        assert round(math.sqrt(self.D ** 2 + self.H ** 2), 9) == round(self.SLOPE, 9)

    def test_without_step_count_area_is_unchanged(self):
        """段数未入力 = 現行値のまま 4.83 m²

        手計算: 底板斜面 1.2 × 4.024922 = 4.829907 → 4.83
        段型枠を勝手に推定して数量を増やさないことを固定する。
        """
        r = EstimationService._calc_stairs(_StairStub(), self.W, self.H, self.D)
        assert jis_round(r.gross_area, 2) == 4.83
        assert jis_round(r.net_area, 2) == 4.83
        assert r.has_error is False

    def test_without_step_count_reason_says_so(self):
        """段数未入力のときは「計上していない」と根拠文に出る（黙って0にしない）"""
        r = EstimationService._calc_stairs(_StairStub(), self.W, self.H, self.D)
        assert any("段数未入力" in s and "計上していない" in s for s in r.reasons), r.reasons

    def test_every_uncounted_face_is_named_in_the_reasons(self):
        """入力が無い面は、面の名前を出して「計上していない」と書く

        沈黙（黙って0）を作らないことが仕様。合計だけ見た人が
        「側板も踊り場も入っている」と誤認できないようにする。
        """
        r = EstimationService._calc_stairs(_StairStub(), self.W, self.H, self.D)
        joined = "\n".join(r.reasons)
        assert "段数未入力のため蹴上（段型枠）を計上していない" in joined, r.reasons
        assert "側板のせいが未入力のため側板（ささら）を計上していない" in joined, r.reasons
        assert "踊り場の寸法（幅・奥行）が未入力のため踊り場を計上していない" in joined, r.reasons

    def test_empty_properties_is_same_as_未入力(self):
        """properties が空 dict / 0 / 空文字でも「未入力」と同じ扱い

        画面の入力欄を一度触って消すと 0 や "" が入る。0段の階段は存在しないので
        根拠のない 0 を段数として数量に流さない。
        """
        for props in ({}, {"step_count": 0, "riser": 150}, {"step_count": "", "riser": ""}):
            r = EstimationService._calc_stairs(_StairStub(props), self.W, self.H, self.D)
            assert jis_round(r.gross_area, 2) == 4.83, props

    def test_with_step_count_matches_hand_calculation(self):
        """12段・蹴上150・踏面300 = 11.31 m²（側板のせい未入力なので側板は 0）

        手計算の内訳:
            斜長      = √(3.6² + 1.8²) = 4.024922 m
            底板斜面  = 幅1.2 × 4.024922         = 4.829907 m²
            蹴上      = 蹴上0.15 × 幅1.2 × 12段  = 2.160000 m²
            踏面      = 踏面0.30 × 幅1.2 × 12段  = 4.320000 m²（基準 (6)2)、通則(2)5)）
            側板ささら= せい未入力のため 0
            踊り場    = 寸法未入力のため 0
            合計      = 11.309907 → 11.31 m²
        ※ 2026-08-01 以前はここで 8.20 を期待していたが、その 1.207477 m² の差は
          「側板のせい ← 蹴上を流用」という出典の無い式によるもので、削除した。
        """
        props = {"step_count": 12, "riser": 150, "tread": 300}
        r = EstimationService._calc_stairs(_StairStub(props), self.W, self.H, self.D)
        assert jis_round(r.gross_area, 2) == 11.31
        assert jis_round(r.net_area, 2) == 11.31
        assert round(r.gross_area, 6) == round(4.829907 + 2.16 + 4.32, 6)

    def test_side_board_is_not_counted_without_its_own_depth(self):
        """側板は「せい」の入力が無ければ計上しない（蹴上・踏面から推測しない）

        ここが本丸。蹴上 0.15 を側板のせいに流用すると 1.207477 m² が黙って乗る。
        出典（ヒアリング F-2）が無い値なので、入っていないことを数字で固定する。
        """
        props = {"step_count": 12, "riser": 150, "tread": 300}
        r = EstimationService._calc_stairs(_StairStub(props), self.W, self.H, self.D)
        side_area_if_riser_were_reused = self.SLOPE * 0.15 * 2   # 1.207477
        assert round(r.gross_area, 6) == round(4.829907 + 2.16 + 4.32, 6)
        assert round(r.gross_area, 6) != round(
            4.829907 + 2.16 + 4.32 + side_area_if_riser_were_reused, 6)
        assert any("側板のせいが未入力" in s for s in r.reasons), r.reasons

    def test_side_board_uses_the_entered_side_depth(self):
        """側板のせい 250mm を入れたら 斜長 × 0.25 × 2面 が加わる

        せいを変えれば面積が比例して変わる＝式が入力を読んでいることの確認。
        蹴上を流用する旧式なら、せいを変えても面積は動かない。
        """
        base = {"step_count": 12, "riser": 150, "tread": 300}
        r250 = EstimationService._calc_stairs(
            _StairStub({**base, "side_depth": 250}), self.W, self.H, self.D)
        r500 = EstimationService._calc_stairs(
            _StairStub({**base, "side_depth": 500}), self.W, self.H, self.D)

        assert round(r250.gross_area, 6) == round(4.829907 + 2.16 + 4.32 + self.SLOPE * 0.25 * 2, 6)
        assert jis_round(r250.gross_area, 2) == 13.32
        # せいを倍にすると側板だけが倍になる（他の面は動かない）
        assert round(r500.gross_area - r250.gross_area, 6) == round(self.SLOPE * 0.25 * 2, 6)
        assert any("側板（ささら）" in s and "せい0.250" in s for s in r250.reasons), r250.reasons

    def test_side_board_can_be_counted_without_step_count(self):
        """側板は段数が無くても、せいさえ入っていれば拾える（面ごとに独立）

        「段数が無いから側板も出さない」は入力に無い依存で、
        側板のせいを入れた人の入力を黙って捨てることになる。
        """
        r = EstimationService._calc_stairs(
            _StairStub({"side_depth": 250}), self.W, self.H, self.D)
        assert round(r.gross_area, 6) == round(4.829907 + self.SLOPE * 0.25 * 2, 6)
        assert any("段数未入力" in s for s in r.reasons), r.reasons

    def test_with_step_count_reasons_break_down_each_face(self):
        """根拠文に面ごとの内訳が出る（人が図面と突き合わせて検算できる）"""
        props = {"step_count": 12, "riser": 150, "tread": 300, "side_depth": 250}
        r = EstimationService._calc_stairs(_StairStub(props), self.W, self.H, self.D)
        joined = "\n".join(r.reasons)
        assert "底板斜面" in joined
        assert "蹴上（段型枠）" in joined
        assert "側板（ささら）" in joined
        assert "階段型枠 合計 = 13.32 m²" in joined

    def test_riser_tread_and_side_depth_are_millimetres(self):
        """蹴上・踏面・側板のせいは mm で受ける（画面も AI も mm で入れる契約）

        m と取り違えて 0.15 を渡すと面積がほぼ0になる＝黙って過小になるので、
        数量は入力どおりにしたうえで「mm の欄です」と根拠文で知らせる。
        """
        mm = EstimationService._calc_stairs(
            _StairStub({"step_count": 12, "riser": 150, "tread": 300}), self.W, self.H, self.D)
        as_m = EstimationService._calc_stairs(
            _StairStub({"step_count": 12, "riser": 0.15, "tread": 0.3}), self.W, self.H, self.D)
        assert jis_round(mm.gross_area, 2) == 11.31
        assert jis_round(as_m.gross_area, 2) == 4.84   # 単位違いは面積がほとんど増えない（底面 4.83）
        assert any("mm で入力する欄" in s and "蹴上" in s for s in as_m.reasons), as_m.reasons
        assert not any("mm で入力する欄" in s for s in mm.reasons), mm.reasons

        side_as_m = EstimationService._calc_stairs(
            _StairStub({"side_depth": 0.25}), self.W, self.H, self.D)
        assert jis_round(side_as_m.gross_area, 2) == 4.83
        assert any("mm で入力する欄" in s and "側板のせい" in s
                   for s in side_as_m.reasons), side_as_m.reasons

    def test_dimension_mismatch_is_reported_not_corrected(self):
        """段数×蹴上が高さと合わない入力は、勝手に補正せず根拠文で知らせる

        10段×150 = 1.5 m ≠ 高さ 1.8 m。数量は入力値どおり（補正すると誤入力が
        正しい数量に化けて検算できなくなる）。
        """
        props = {"step_count": 10, "riser": 150, "tread": 300}
        r = EstimationService._calc_stairs(_StairStub(props), self.W, self.H, self.D)
        # 底板斜面 4.829907 ＋ 蹴上 0.15×1.2×10 = 1.8 ＋ 踏面 0.30×1.2×10 = 3.6（側板はせい未入力のため 0）
        assert round(r.gross_area, 6) == round(4.829907 + 1.8 + 3.6, 6)
        assert any("要確認" in s and "段数×蹴上" in s for s in r.reasons), r.reasons

    def test_landing_is_added_only_when_entered(self):
        """踊り場は寸法が入っている時だけ加える（無ければ計上せず根拠文に書く）

        踊り場 1.2 × 1.5 = 1.80 m² を底面として加算 → 11.309907 + 1.8 = 13.109907 → 13.11
        入力欄は画面（StairSection の「踊り場 幅 / 奥行」）にある＝
        計算だけあって誰も入れられない片肺ではない。
        """
        without = EstimationService._calc_stairs(
            _StairStub({"step_count": 12, "riser": 150, "tread": 300}), self.W, self.H, self.D)
        assert any("踊り場" in s and "計上していない" in s for s in without.reasons)

        with_landing = EstimationService._calc_stairs(
            _StairStub({"step_count": 12, "riser": 150, "tread": 300,
                        "landing_width": 1.2, "landing_depth": 1.5}),
            self.W, self.H, self.D)
        assert jis_round(with_landing.gross_area, 2) == 13.11
        assert round(with_landing.gross_area - without.gross_area, 6) == 1.8
        # 拾ったのは底面だけ＝側面は拾っていないことを根拠文で明示する
        assert any("踊り場（底面のみ・側面は未計上）" in s for s in with_landing.reasons), \
            with_landing.reasons

    def test_landing_needs_both_dimensions(self):
        """踊り場は幅・奥行の片方だけでは計上しない（片方から正方形等を推測しない）"""
        for half in ({"landing_width": 1.2}, {"landing_depth": 1.5}):
            r = EstimationService._calc_stairs(_StairStub(half), self.W, self.H, self.D)
            assert jis_round(r.gross_area, 2) == 4.83, half
            assert any("踊り場" in s and "計上していない" in s for s in r.reasons), half

    def test_broken_properties_do_not_crash_or_inflate(self):
        """properties が dict でない（文字列等）場合は未入力扱い＝現行値のまま"""
        for broken in ("step_count=12", [12, 150, 300], 3):
            r = EstimationService._calc_stairs(_StairStub(broken), self.W, self.H, self.D)
            assert jis_round(r.gross_area, 2) == 4.83, broken
            assert r.has_error is False

    def test_member_without_properties_attribute_still_calculates(self):
        """properties 列を持たない部材行（旧いクエリ結果）でも落ちない

        A式は raw SQL の Row を受け取る。列を落としたクエリから呼ばれても
        「段情報なし」として現行値を返す＝計算が止まらない。
        """
        class _NoProps:
            id = "00000000-0000-0000-0000-0000000000np"
            name = "階段2"
            type = "STR"

        r = EstimationService._calc_stairs(_NoProps(), self.W, self.H, self.D)
        assert jis_round(r.gross_area, 2) == 4.83
        assert r.has_error is False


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
