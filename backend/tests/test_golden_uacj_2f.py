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

    def test_slab_s1_thickness_is_not_used_as_plan_dimension(self):
        """S1 = t180。スラブ型枠は底面のみ＝板厚は面積に入らない
        X2-X3 × Y1-Y2 = 9.0 × 6.9 = 62.1 m²
        """
        r = EstimationService._calc_slab(_Stub(), 9.0, G.SLAB_THICKNESS["S1"], 6.9, [])
        assert round(r.gross_area, 6) == 62.1
