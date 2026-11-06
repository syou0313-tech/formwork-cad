"""実図面（UACJ 社有寮 構造図）の読み取り正解データに対する回帰テスト

`tests/golden/uacj_2f.py` は AI ではなく**人手で原図から読み取った値**。
これを固定点として、通り芯解決・符号表引当・積算が実図面の寸法で正しく動くかを検証する。
mock の合成図面では出てこない実案件の特徴（不等間隔スパン・9,100/6,100 の端部、
900×1000 の大断面柱、EW28 の厚壁）をここで踏む。

役割分担での位置づけ:
  AIが拾う値 = 通り芯ラベル・符号・断面 → ここでは正解データで代替して固定
  幾何が計算する = 長さ・面積          → **この層をテストしている**
  人がチェックする                       → 正解データそのものが人のチェック結果
"""
from types import SimpleNamespace

from src.services.import_pipeline_service import ImportPipelineService
from src.services.estimation_service import EstimationService
from src.utils.jis_round import jis_round
from tests.golden import uacj_2f as G


class _Stub:
    id = "00000000-0000-0000-0000-000000000001"
    name = "M"
    pos_x = 0.0
    pos_y = 0.0
    pos_z = 0.0  # 隣接柱と同一高さにある梁という既存の手計算前提。
    type = "GIR"


def _col(name: str, w: float, d: float, x: float, y: float = 0.0):
    """隣接判定に使う柱スタブ（_calc_beam が参照する属性だけ持つ）"""
    return SimpleNamespace(
        id=f"col-{name}-{x}", name=name, type="COL",
        width=w, height=3.0, depth=d, pos_x=x, pos_y=y, pos_z=0.0,
    )


def _maps():
    dims = {
        "grid_labels_x": G.grid_labels(G.GRID_X_LABELS, G.GRID_X_SPACINGS),
        "grid_labels_y": G.grid_labels(G.GRID_Y_LABELS, G.GRID_Y_SPACINGS),
        "grid_spacings_x": G.GRID_X_SPACINGS,
        "grid_spacings_y": G.GRID_Y_SPACINGS,
    }
    x_map, y_map = ImportPipelineService._build_grid_maps(dims)
    x_coords, y_coords = ImportPipelineService._build_grid_coords(dims)
    return dims, x_map, y_map, x_coords, y_coords


class TestGoldenDataIsSelfConsistent:
    """正解データ自体の読み取り誤りを検出する（合計寸法との突合）"""

    def test_x_spacings_match_drawing_total(self):
        assert round(sum(G.GRID_X_SPACINGS), 6) == G.GRID_X_TOTAL   # 78,200
        assert len(G.GRID_X_LABELS) == len(G.GRID_X_SPACINGS) + 1

    def test_y_spacings_match_drawing_total(self):
        assert round(sum(G.GRID_Y_SPACINGS), 6) == G.GRID_Y_TOTAL   # 15,800
        assert len(G.GRID_Y_LABELS) == len(G.GRID_Y_SPACINGS) + 1


class TestGridResolutionOnRealDrawing:
    def test_labels_resolve_to_cumulative_positions(self):
        _, x_map, y_map, _, _ = _maps()
        assert x_map["X1"] == 0.0
        assert x_map["X2"] == 9.1
        assert x_map["X5"] == 36.1     # 9.1 + 9.0×3
        assert x_map["X10"] == 78.2    # 図面記載の総寸法と一致
        assert y_map["Y2"] == 6.9
        assert y_map["Y3"] == 8.9      # 6.9 + 2.0（狭いスパン）
        assert y_map["Y4"] == 15.8

    def test_unequal_end_span_is_not_averaged(self):
        """端部の 9,100 / 6,100 は他スパン(9,000)と違う。等間隔と決めつけない"""
        _, x_map, y_map, x_coords, y_coords = _maps()
        first = ImportPipelineService._resolve_beam_geometry(
            {"type": "GIR", "name": "G-端西", "direction": "X",
             "from_grid": "X1", "to_grid": "X2", "confidence": 0.9,
             "width": 0.5, "depth": 0.8, "height": 0.8},
            x_coords, y_coords, x_map=x_map, y_map=y_map)
        last = ImportPipelineService._resolve_beam_geometry(
            {"type": "GIR", "name": "G-端東", "direction": "X",
             "from_grid": "X9", "to_grid": "X10", "confidence": 0.9,
             "width": 0.5, "depth": 0.8, "height": 0.8},
            x_coords, y_coords, x_map=x_map, y_map=y_map)
        assert first["width"] == 9.1
        assert last["width"] == 6.1

    def test_narrow_y_span_between_y2_y3(self):
        """Y2-Y3 は 2,000 しかない。ここを 6,900 と取り違えると数量が3倍になる"""
        _, x_map, y_map, x_coords, y_coords = _maps()
        out = ImportPipelineService._resolve_beam_geometry(
            {"type": "GIR", "name": "G-狭", "direction": "Y",
             "from_grid": "Y2", "to_grid": "Y3", "confidence": 0.9,
             "width": 0.5, "depth": 0.8, "height": 0.8},
            x_coords, y_coords, x_map=x_map, y_map=y_map)
        assert out["depth"] == 2.0

    def test_span_across_multiple_grids(self):
        """通り芯を跨ぐ通し梁（X1→X4）も加算で正しく出る"""
        _, x_map, y_map, x_coords, y_coords = _maps()
        out = ImportPipelineService._resolve_beam_geometry(
            {"type": "GIR", "name": "G-通し", "direction": "X",
             "from_grid": "X1", "to_grid": "X4", "confidence": 0.9,
             "width": 0.5, "depth": 0.8, "height": 0.8},
            x_coords, y_coords, x_map=x_map, y_map=y_map)
        assert out["width"] == 27.1   # 9.1 + 9.0 + 9.0


class TestQuantitiesFromRealSections:
    """実図面の断面寸法 × 実図面のスパンで、手計算と一致するか"""

    def test_small_beam_b4_between_x2_x3(self):
        """b4 = 400×800、X2→X3 = 9,000
        底面 0.4×9.0 = 3.6 ／ 側面 0.8×9.0×2 = 14.4 ／ 空いた両端 0.4×0.8×2 = 0.64 ／ 計 18.64 m²
        """
        _, x_map, y_map, x_coords, y_coords = _maps()
        b, d = G.SMALL_BEAM_SECTIONS["b4"]
        out = ImportPipelineService._resolve_beam_geometry(
            {"type": "BEM", "name": "b4", "direction": "X",
             "from_grid": "X2", "to_grid": "X3", "confidence": 0.9,
             "width": b, "depth": d, "height": d},
            x_coords, y_coords, x_map=x_map, y_map=y_map)
        r = EstimationService._calc_beam(_Stub(), out["width"], out["height"], out["depth"], [])
        assert round(r.gross_area, 6) == 18.64

    def test_beam_records_both_columns_it_frames_into(self):
        """b4（400×800）の両端に C1（900×1000）がある。柱を接続部として評価する

        何を固定する仕様か（段階2-5）:
            旧実装は梁の隣接ループが `adj.type != 'SLB'` で柱を弾いており、
            柱側（_calc_column）が梁との接続部を控除しているのに梁側は柱を
            「見てすらいない」非対称だった。ここでは柱2本が接続部として
            **評価され根拠文に残る**ことを固定する。

            ただしこの断面では控除は発生しない:
              貫入長 0.45（通り芯から柱面まで＝柱幅0.9の半分）
              × 断面周長(梁幅0.4 + 梁せい0.8×2 = 2.0) = 0.90 m²/箇所
              0.90 ≤ 1.0（公共建築数量積算基準の接続部閾値）→ 控除しない
            gross は拾い基準（通り芯フルスパン）を変えていないので 18.0 のまま。
        """
        _, x_map, y_map, x_coords, y_coords = _maps()
        b, d = G.SMALL_BEAM_SECTIONS["b4"]
        out = ImportPipelineService._resolve_beam_geometry(
            {"type": "BEM", "name": "b4", "direction": "X",
             "from_grid": "X2", "to_grid": "X3", "confidence": 0.9,
             "width": b, "depth": d, "height": d},
            x_coords, y_coords, x_map=x_map, y_map=y_map)
        cw, cd = G.COLUMN_SECTIONS_2F["C1"]
        span = out["width"]
        cols = [_col("C1-西", cw, cd, -span / 2), _col("C1-東", cw, cd, span / 2)]

        r = EstimationService._calc_beam(
            _Stub(), out["width"], out["height"], out["depth"], cols)

        assert round(r.gross_area, 6) == 18.0           # 両端は柱に接するので拾わない
        assert r.deduction == 0.0                      # 0.90 m²/箇所 ≤ 1.0 m²
        col_reasons = [s for s in r.reasons if s.startswith("柱(")]
        assert len(col_reasons) == 2, r.reasons        # 柱を「見ていない」状態に戻さない
        assert all("控除なし" in s for s in col_reasons), col_reasons

    def test_beam_deduction_is_its_own_formwork_not_the_column_face(self):
        """梁から引くのは「柱に埋まった区間の梁の型枠面」であって端面ではない

        何を固定する仕様か（2026-08-02 是正）:
            柱側 _calc_column が引くのは「梁の端面（小口）が塞ぐ柱の側面」＝
            接触長 × 梁せい で、これは柱の gross（周長×高さ）に実在する面。
            対して梁の gross は 底面 + 側面×2 の3面だけで**端面を含まない**ため、
            同じ式を梁から引くと gross に一度も入っていない面を引くことになる。
            梁が実際に失うのは 貫入長 × (梁幅 + 梁せい×2)。
            2つの式は値が違う（＝どちらの面を引いているかがここで判別できる）。
        """
        cw, cd = G.COLUMN_SECTIONS_2F["C1"]     # 900 × 1000
        span, bw, bd = 9.0, 0.7, 1.5            # スパン / 梁幅 / 梁せい
        col = _col("C1-西", cw, cd, -span / 2)

        r = EstimationService._calc_beam(_Stub(), span, bd, bw, [col])

        penetration = cw / 2                     # 通り芯から柱面まで = 0.45
        expected = penetration * (bw + bd * 2)   # 0.45 × 3.7 = 1.665
        wrong_column_face = min(bw, cd) * bd     # 旧式（柱が失う面）= 1.05
        assert abs(r.deduction - expected) < 1e-9, r.reasons
        assert abs(r.deduction - wrong_column_face) > 0.5, \
            "柱側の式（端面）をそのまま梁から引いている"
        assert any("実被覆面" in s and "控除対象" in s for s in r.reasons), r.reasons

    def test_beam_deducts_column_connection_over_threshold(self):
        """接続部が 1.0 m² を超える梁は柱接続部を控除し、控除前後が両方根拠に残る

        ⚠ この断面（700×1500）は原図読み取り値ではない。大梁リスト(2)（2FL 断面）は
        未読取のため、golden データに実在の大梁断面が無い。ここで固定したいのは
        寸法ではなく**閾値を超えたときに控除が働くこと**なので、閾値をまたぐ
        最小限の合成断面を使う（uacj_2f.py の STAIR_CASE と同じ扱い）。

            貫入長 0.45 × 断面周長(0.7 + 1.5×2 = 3.7) = 1.665 m²/箇所 > 1.0 → 控除
            柱2本 → 3.33 m² 控除
        """
        cw, cd = G.COLUMN_SECTIONS_2F["C1"]
        span, bw, bd = 9.0, 0.7, 1.5   # スパン / 梁幅 / 梁せい
        cols = [_col("C1-西", cw, cd, -span / 2), _col("C1-東", cw, cd, span / 2)]

        r = EstimationService._calc_beam(_Stub(), span, bd, bw, cols)

        gross = bw * span + bd * span * 2               # 6.3 + 27.0 = 33.3
        assert round(r.gross_area, 6) == round(gross, 6)
        assert abs(r.deduction - 2 * 1.665) < 1e-9
        assert abs(r.net_area - (gross - 3.33)) < 1e-9
        # 控除前と控除後が**両方**根拠文に出ること
        summary = [s for s in r.reasons if s.startswith("控除前")]
        assert len(summary) == 1, r.reasons
        assert f"{jis_round(r.gross_area, 2)}" in summary[0]
        assert f"{jis_round(r.net_area, 2)}" in summary[0]

    def test_edge_beam_with_column_on_one_side_deducts_half(self):
        """片側だけ柱に取り付く端部梁は控除が半分になる（両端柱の梁と同条件で比較）"""
        cw, cd = G.COLUMN_SECTIONS_2F["C1"]
        span, bw, bd = 9.0, 0.7, 1.5

        both = EstimationService._calc_beam(
            _Stub(), span, bd, bw,
            [_col("C1-西", cw, cd, -span / 2), _col("C1-東", cw, cd, span / 2)])
        one = EstimationService._calc_beam(
            _Stub(), span, bd, bw, [_col("C1-西", cw, cd, -span / 2)])

        assert abs(one.deduction - both.deduction / 2) < 1e-9
        assert abs(one.deduction - 1.665) < 1e-9
        assert one.net_area > both.net_area

    def test_y_direction_beam_uses_the_y_axis_for_penetration(self):
        """Y方向の梁は Y 軸の重なりを貫入長にする（X 軸を見ない）

        何を固定する仕様か:
            梁の長手方向の分岐（w > d か否か）を取り違えると、Y方向の梁で
            X 軸の重なり（＝梁幅と柱幅の重なり）を貫入長として使ってしまい、
            控除が別の値になる。X方向梁だけのテストではこの分岐を一度も踏まない。
        """
        cw, cd = G.COLUMN_SECTIONS_2F["C1"]     # 幅0.9 × 奥行1.0（非タイ断面）
        span, bw, bd = 9.0, 0.7, 1.5
        # Y方向梁: 平面は 幅0.7（X）× 長さ9.0（Y）。柱は南北の端に1本ずつ
        cols = [
            SimpleNamespace(id="cN", name="C1-北", type="COL", width=cw, height=3.0,
                            depth=cd, pos_x=0.0, pos_y=span / 2, pos_z=0.0),
            SimpleNamespace(id="cS", name="C1-南", type="COL", width=cw, height=3.0,
                            depth=cd, pos_x=0.0, pos_y=-span / 2, pos_z=0.0),
        ]

        r = EstimationService._calc_beam(_Stub(), bw, bd, span, cols)

        # 貫入長は柱の **奥行 cd**（Y方向の見付け）の半分 = 0.5
        expected = 2 * (cd / 2) * (bw + bd * 2)      # 2 × 0.5 × 3.7 = 3.70
        assert abs(r.deduction - expected) < 1e-9, r.reasons
        # 柱幅 cw を使う取り違えなら 2 × 0.45 × 3.7 = 3.33 になる
        assert abs(r.deduction - 2 * (cw / 2) * (bw + bd * 2)) > 0.3

    def test_through_beam_loses_the_whole_column_width(self):
        """柱を貫通する通し梁は、柱の見付け幅ぶん丸ごと型枠面を失う"""
        cw, cd = G.COLUMN_SECTIONS_2F["C1"]
        span, bw, bd = 18.0, 0.7, 1.5
        middle = _col("C1-中", cw, cd, 0.0)      # スパンの真ん中に柱

        r = EstimationService._calc_beam(_Stub(), span, bd, bw, [middle])

        assert abs(r.deduction - cw * (bw + bd * 2)) < 1e-9, r.reasons   # 0.9 × 3.7
        # 端部梁（貫入0.45）の2倍になる＝貫入長で効いていることの確認
        edge = EstimationService._calc_beam(
            _Stub(), span, bd, bw, [_col("C1-端", cw, cd, -span / 2)])
        assert abs(r.deduction - edge.deduction * 2) < 1e-9

    def test_connection_exactly_one_square_meter_is_not_deducted(self):
        """接続部がちょうど 1.0 m² のときは控除しない（1.0m²「以下」は控除しない）

        何を固定する仕様か:
            基準プロジェクトの G-X*-Y3Y4（梁400×800・柱900×1000）は
            貫入0.5 × 断面周長2.0 = ちょうど 1.0 m² になる。
            float で計算すると 1.0000000000000036 になり、生の `>` 比較では
            計算誤差 3.6e-15 だけで控除側へ落ちる。根拠文（丸め済み）は
            「1.0 m² ≤ 1.0m² → 控除なし」と書くのに実際は控除する、という
            説明できない状態になるため、判定も契約精度へ丸めてから行う。
        """
        span, bw, bd = 9.0, 0.4, 0.8              # 断面周長 = 0.4 + 1.6 = 2.0
        col = _col("C1", 1.0, 1.0, -span / 2)     # 貫入 = 1.0/2 = 0.5 → ちょうど1.0 m²

        r = EstimationService._calc_beam(_Stub(), span, bd, bw, [col])
        assert r.deduction == 0.0, r.reasons
        assert any("≤ 1.0m² → 控除なし" in s for s in r.reasons), r.reasons

        # わずかでも超えれば控除する（境界の向きが逆でないことの確認）
        over = EstimationService._calc_beam(
            _Stub(), span, 0.81, bw, [_col("C1", 1.0, 1.0, -span / 2)])
        assert over.deduction > 0.0, over.reasons

    def test_beam_stopping_at_the_column_face_loses_nothing(self):
        """柱面までで切られている梁（貫入0）からは何も引かない

        伏図の梁が内法で入力されていれば貫入長は 0 になる。ここで控除すると
        「拾い基準を推測して金額を動かす」ことになる。
        """
        cw, cd = G.COLUMN_SECTIONS_2F["C1"]
        span, bw, bd = 9.0, 0.7, 1.5
        # 柱の東面（x = -span/2 - cw/2 の柱）に梁の西端がちょうど接する配置
        col = _col("C1-西", cw, cd, -span / 2 - cw / 2)

        r = EstimationService._calc_beam(_Stub(), span, bd, bw, [col])

        assert r.deduction == 0.0, r.reasons
        assert any("貫入なし" in s for s in r.reasons), r.reasons

    def test_beam_ignores_distant_column(self):
        """離れた柱は接続部にしない（旧・柱側 OR 判定の誤控除を梁側で作り直さない）"""
        cw, cd = G.COLUMN_SECTIONS_2F["C1"]
        span, bw, bd = 9.0, 0.7, 1.5
        far = _col("C1-遠", cw, cd, -span / 2, y=10.0)   # X は重なるが Y が 10m 離れている

        r = EstimationService._calc_beam(_Stub(), span, bd, bw, [far])

        assert r.deduction == 0.0
        assert not [s for s in r.reasons if s.startswith("柱(")], r.reasons

    def test_beam_ignores_column_far_along_its_own_axis(self):
        """長手方向にだけ離れた柱も接続部にしない（直交方向だけの判定に退行させない）"""
        cw, cd = G.COLUMN_SECTIONS_2F["C1"]
        span, bw, bd = 9.0, 0.7, 1.5
        far_x = _col("C1-延長線上", cw, cd, span / 2 + 5.0)   # Y は重なるが X が 5m 先

        r = EstimationService._calc_beam(_Stub(), span, bd, bw, [far_x])

        assert r.deduction == 0.0, r.reasons

    def test_deep_small_beam_b8_is_not_confused_with_width(self):
        """b8 = 450×900。幅とせいの取り違えは面積差として現れる
        正: 底面 0.45×9.0 = 4.05 ／ 側面 0.9×9.0×2 = 16.2 ／ 空いた両端 0.45×0.9×2 = 0.81 ／ 計 21.06 m²
        誤（幅に せい を使う）: 8.1 + 16.2 + 1.62 = 25.92 m²
        """
        _, x_map, y_map, x_coords, y_coords = _maps()
        b, d = G.SMALL_BEAM_SECTIONS["b8"]
        out = ImportPipelineService._resolve_beam_geometry(
            {"type": "BEM", "name": "b8", "direction": "X",
             "from_grid": "X2", "to_grid": "X3", "confidence": 0.9,
             "width": b, "depth": d, "height": d},
            x_coords, y_coords, x_map=x_map, y_map=y_map)
        r = EstimationService._calc_beam(_Stub(), out["width"], out["height"], out["depth"], [])
        assert round(r.gross_area, 6) == 21.06
        assert round(r.gross_area, 6) != 25.92

    def test_wall_ew28_length_from_grid(self):
        """EW28（t=280）が Y1→Y2（6,900）に立つ。高さは階高不明のため 3.0 を仮定
        6.9 × 3.0 × 2面 ＋ 空いた両端 0.28 × 3.0 × 2 = 43.08 m²（厚み 0.28 は長さに使わない）
        """
        _, x_map, y_map, x_coords, y_coords = _maps()
        t = G.WALL_THICKNESS["EW28"]
        out = ImportPipelineService._resolve_beam_geometry(
            {"type": "WAL", "name": "EW28", "direction": "Y",
             "from_grid": "Y1", "to_grid": "Y2", "confidence": 0.9,
             "width": t, "height": 3.0},
            x_coords, y_coords, x_map=x_map, y_map=y_map)
        assert out["depth"] == 6.9      # 長さ
        assert out["width"] == 0.28     # 厚み
        r = EstimationService._calc_wall(_Stub(), out["width"], 3.0, out["depth"], [])
        assert round(r.gross_area, 6) == 43.08

    def test_column_c1_perimeter_from_section_list(self):
        """C1（2F）= 900×1000。周長 (0.9+1.0)×2 = 3.8 → 階高 3.0 で 11.4 m²"""
        w, d = G.COLUMN_SECTIONS_2F["C1"]
        r = EstimationService._calc_column(_Stub(), w, 3.0, d, [])
        assert round(r.gross_area, 6) == 11.4

    def test_stair_picks_up_the_faces_whose_dimensions_are_entered(self):
        """階段は底板斜面・蹴上・踏面を拾う。側板は「せい」入力があるときだけ

        何を固定する仕様か:
            基準 (6)2)「底面、他の部分に接続しない側面、踏面及び蹴上げの面積」。
            段数・蹴上・踏面が入っていれば底板斜面＋蹴上＋踏面 = 11.31 m² と一致し、
            旧実装の底板斜面のみ 4.83 m² には戻らないこと。
            側板のせいは未入力なので側板は 0（推測で足さない）。
        ※ この寸法だけは原図読み取りではない（tests/golden/uacj_2f.py の注記参照）
        """
        c = G.STAIR_CASE

        class _Stair(_Stub):
            type = "STR"
            properties = {"step_count": c["step_count"],
                          "riser": c["riser_mm"], "tread": c["tread_mm"]}

        r = EstimationService._calc_stairs(_Stair(), c["width"], c["rise"], c["run"])
        assert jis_round(r.gross_area, 2) == G.STAIR_TOTAL_AREA
        assert jis_round(r.gross_area, 2) != G.STAIR_LEGACY_SOFFIT_ONLY_AREA
        # 面ごとの内訳（どこを拾ったか）も固定する。合計だけ合わせても
        # 「別の面を足して偶然一致」を見逃す
        assert round(r.gross_area, 6) == round(
            G.STAIR_SOFFIT_AREA + G.STAIR_RISER_AREA + G.STAIR_TREAD_AREA, 6)
        assert any("側板のせいが未入力" in s and "計上していない" in s for s in r.reasons), r.reasons

    def test_stair_side_board_uses_the_entered_depth_not_the_riser(self):
        """側板は入力された「せい」で拾う（蹴上を流用しない）

        何を固定する仕様か:
            せい 250mm を入れたら 斜長 × 0.25 × 2面 が加わること。
            蹴上 150mm を流用する旧式なら 1.207477 m² にしかならず 13.32 にならない。
        """
        c = G.STAIR_CASE

        class _Stair(_Stub):
            type = "STR"
            properties = {"step_count": c["step_count"],
                          "riser": c["riser_mm"], "tread": c["tread_mm"],
                          "side_depth": G.STAIR_SIDE_DEPTH_MM_EXAMPLE}

        r = EstimationService._calc_stairs(_Stair(), c["width"], c["rise"], c["run"])
        assert jis_round(r.gross_area, 2) == G.STAIR_TOTAL_AREA_WITH_SIDE
        assert round(r.gross_area, 6) == round(
            G.STAIR_SOFFIT_AREA + G.STAIR_RISER_AREA + G.STAIR_TREAD_AREA + G.STAIR_SIDE_AREA_FOR_EXAMPLE, 6)

    def test_stair_without_step_count_keeps_legacy_area(self):
        """段数が未入力の階段は現行値（底板斜面のみ）のまま＝推測で増やさない"""
        c = G.STAIR_CASE

        class _Stair(_Stub):
            type = "STR"
            properties = None

        r = EstimationService._calc_stairs(_Stair(), c["width"], c["rise"], c["run"])
        assert jis_round(r.gross_area, 2) == G.STAIR_LEGACY_SOFFIT_ONLY_AREA

    def test_slab_s1_thickness_is_not_used_as_plan_dimension(self):
        """S1 = t180。スラブ型枠は底面のみ＝板厚は面積に入らない
        X2-X3 × Y1-Y2 = 9.0 × 6.9 = 62.1 m²
        """
        r = EstimationService._calc_slab(_Stub(), 9.0, G.SLAB_THICKNESS["S1"], 6.9, [])
        assert round(r.gross_area, 6) == 62.1
