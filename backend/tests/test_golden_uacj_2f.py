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
from src.services.import_pipeline_service import ImportPipelineService
from src.services.estimation_service import EstimationService
from src.utils.jis_round import jis_round
from tests.golden import uacj_2f as G


class _Stub:
    id = "00000000-0000-0000-0000-000000000001"
    name = "M"
    pos_x = 0.0
    pos_y = 0.0
    type = "GIR"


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
        底面 0.4×9.0 = 3.6 ／ 側面 0.8×9.0×2 = 14.4 ／ 計 18.0 m²
        """
        _, x_map, y_map, x_coords, y_coords = _maps()
        b, d = G.SMALL_BEAM_SECTIONS["b4"]
        out = ImportPipelineService._resolve_beam_geometry(
            {"type": "BEM", "name": "b4", "direction": "X",
             "from_grid": "X2", "to_grid": "X3", "confidence": 0.9,
             "width": b, "depth": d, "height": d},
            x_coords, y_coords, x_map=x_map, y_map=y_map)
        r = EstimationService._calc_beam(_Stub(), out["width"], out["height"], out["depth"], [])
        assert round(r.gross_area, 6) == 18.0

    def test_deep_small_beam_b8_is_not_confused_with_width(self):
        """b8 = 450×900。幅とせいの取り違えは面積差として現れる
        正: 底面 0.45×9.0 = 4.05 ／ 側面 0.9×9.0×2 = 16.2 ／ 計 20.25 m²
        誤（幅に せい を使う）: 8.1 + 16.2 = 24.3 m²
        """
        _, x_map, y_map, x_coords, y_coords = _maps()
        b, d = G.SMALL_BEAM_SECTIONS["b8"]
        out = ImportPipelineService._resolve_beam_geometry(
            {"type": "BEM", "name": "b8", "direction": "X",
             "from_grid": "X2", "to_grid": "X3", "confidence": 0.9,
             "width": b, "depth": d, "height": d},
            x_coords, y_coords, x_map=x_map, y_map=y_map)
        r = EstimationService._calc_beam(_Stub(), out["width"], out["height"], out["depth"], [])
        assert round(r.gross_area, 6) == 20.25
        assert round(r.gross_area, 6) != 24.3

    def test_wall_ew28_length_from_grid(self):
        """EW28（t=280）が Y1→Y2（6,900）に立つ。高さは階高不明のため 3.0 を仮定
        6.9 × 3.0 × 2面 = 41.4 m²（厚み 0.28 は長さに使わない）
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
        assert round(r.gross_area, 6) == 41.4

    def test_column_c1_perimeter_from_section_list(self):
        """C1（2F）= 900×1000。周長 (0.9+1.0)×2 = 3.8 → 階高 3.0 で 11.4 m²"""
        w, d = G.COLUMN_SECTIONS_2F["C1"]
        r = EstimationService._calc_column(_Stub(), w, 3.0, d, [])
        assert round(r.gross_area, 6) == 11.4

    def test_stair_picks_up_the_faces_whose_dimensions_are_entered(self):
        """階段は底板斜面だけでなく蹴上も拾う。側板は「せい」入力があるときだけ（段階1-2）

        何を固定する仕様か:
            拾う面は檀社長ヒアリング F-1「階段は全て拾う＝底面・蹴上げ・側板・踊り場」。
            ただし各面の算式（F-2 拾いに使う寸法）は未回答＝未確定のため、
            入力された寸法だけで拾える面を計上する。
            段数・蹴上・踏面が入っていれば底板斜面＋蹴上 = 6.99 m² と一致し、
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
            G.STAIR_SOFFIT_AREA + G.STAIR_RISER_AREA, 6)
        assert any("側板のせいが未入力" in s and "計上していない" in s for s in r.reasons), r.reasons

    def test_stair_side_board_uses_the_entered_depth_not_the_riser(self):
        """側板は入力された「せい」で拾う（蹴上を流用しない）

        何を固定する仕様か:
            せい 250mm を入れたら 斜長 × 0.25 × 2面 が加わること。
            蹴上 150mm を流用する旧式なら 1.207477 m² にしかならず 9.00 にならない。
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
            G.STAIR_SOFFIT_AREA + G.STAIR_RISER_AREA + G.STAIR_SIDE_AREA_FOR_EXAMPLE, 6)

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
