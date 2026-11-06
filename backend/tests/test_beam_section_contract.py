"""梁の断面寸法契約（2026-07-31）の回帰テスト

固定する仕様:
- AI 申告契約は width=梁幅b / depth=梁せいD / height=梁成。
  積算側の契約は スパン=max(width,depth) / 梁幅=min(width,depth) / せい=height。
  スパンを入れる軸の断面寸法は、必ずもう一方の軸へ退避する。
- **向きを変えても同じ梁は同じ数量になる**（旧実装は X 方向で梁幅 b を捨てており、
  min(width,depth) が「せい」を拾って底面幅に化け、X/Y で 16.7% ズレていた）
- 断面寸法・せいが読めていない梁は黙って既定値で計算せず要レビューへ落とす（沈黙ゼロ）
"""
from src.services.import_pipeline_service import ImportPipelineService
from src.services.estimation_service import EstimationService


X_MAP = {"X1": 0.0, "X2": 6.0}
Y_MAP = {"Y1": 0.0, "Y2": 6.0}


class _Stub:
    """_calc_beam / _calc_foundation_beam が参照する最小限の部材"""
    id = "00000000-0000-0000-0000-000000000001"
    name = "G1"
    pos_x = 3.0
    pos_y = 3.0
    pos_z = 0.0  # 断面・スパンの比較は同一高さの部材で行う。
    type = "GIR"


def _resolve(direction, width, depth, height, confidence=0.9, mtype="GIR"):
    m = {"name": f"G-{direction}", "type": mtype, "direction": direction,
         "from_grid": f"{direction}1", "to_grid": f"{direction}2",
         "width": width, "depth": depth, "height": height, "confidence": confidence}
    return ImportPipelineService._resolve_beam_geometry(
        m, [0.0, 6.0], [0.0, 6.0], x_map=X_MAP, y_map=Y_MAP)


class TestSectionSurvivesSpanOverwrite:
    def test_x_direction_keeps_beam_width(self):
        """X 方向: スパンは width、梁幅 b は depth へ退避される"""
        out = _resolve("X", width=0.4, depth=0.7, height=0.7)
        assert out["width"] == 6.0    # スパン
        assert out["depth"] == 0.4    # 梁幅 b（旧実装はここが 0.7＝せいのままだった）
        assert out["height"] == 0.7   # せい

    def test_y_direction_keeps_beam_width(self):
        """Y 方向: スパンは depth、梁幅 b は width のまま"""
        out = _resolve("Y", width=0.4, depth=0.7, height=0.7)
        assert out["depth"] == 6.0
        assert out["width"] == 0.4
        assert out["height"] == 0.7

    def test_same_beam_same_quantity_regardless_of_direction(self):
        """向きだけ違う同一断面・同一スパンの梁は同じ型枠面積になる"""
        areas = {}
        for direction in ("X", "Y"):
            out = _resolve(direction, width=0.4, depth=0.7, height=0.7)
            r = EstimationService._calc_beam(
                _Stub(), out["width"], out["height"], out["depth"], [])
            areas[direction] = round(r.gross_area, 6)
        # 底面(0.4×6.0)=2.4 + 側面(0.7×6.0×2)=8.4 + 空いた両端(0.4×0.7×2)=0.56 = 11.36
        assert areas["X"] == areas["Y"] == 11.36

    def test_foundation_beam_same_contract(self):
        """地中梁(FGB)も同じ経路を通るため同様に一致する"""
        areas = {}
        for direction in ("X", "Y"):
            out = _resolve(direction, width=0.4, depth=0.8, height=0.8, mtype="FGB")
            r = EstimationService._calc_foundation_beam(
                _Stub(), out["width"], out["height"], out["depth"])
            areas[direction] = round(r.gross_area, 6)
        assert areas["X"] == areas["Y"]

    def test_solid_extents_are_not_inflated(self):
        """3Dソリッドの元になる寸法も実断面どおり（X方向の厚みが「せい」に化けない）"""
        out = _resolve("X", width=0.4, depth=0.7, height=0.7)
        # width=X方向の広がり, depth=Y方向の広がり, height=Z方向
        assert (out["width"], out["depth"], out["height"]) == (6.0, 0.4, 0.7)


class TestMemberHeightSource:
    """高さの出所（2026-07-31）

    伏図に柱・壁の高さは描かれておらず、プロンプトにも柱の height 指示は無い。
    旧実装は無条件で 3.0m を入れていたため、階高4.0mの建物で柱型枠が25%過小になり、
    しかも要レビューにもならず「読み取った値」として通っていた。
    """
    def test_declared_height_wins(self):
        h, review = ImportPipelineService._resolve_member_height(
            {"type": "COL", "name": "C1", "height": 3.8}, 4.0)
        assert (h, review) == (3.8, False)

    def test_column_falls_back_to_floor_height(self):
        m = {"type": "COL", "name": "C2", "height": None}
        h, review = ImportPipelineService._resolve_member_height(m, 4.0)
        assert (h, review) == (4.0, True)
        assert m["_height_source"] == "floor_elevation"

    def test_wall_falls_back_to_floor_height(self):
        m = {"type": "WAL", "name": "W1", "height": None}
        h, review = ImportPipelineService._resolve_member_height(m, 4.0)
        assert (h, review) == (4.0, True)

    def test_without_floor_height_flags_review(self):
        """階高が導けない（単一階・最上階）なら0=未入力で人の入力を待つ"""
        m = {"type": "COL", "name": "C3", "height": None}
        h, review = ImportPipelineService._resolve_member_height(m, None)
        assert (h, review) == (0.0, True)
        assert m["_height_source"] == "missing"

    def test_non_vertical_member_does_not_use_floor_height(self):
        """梁のせいは階高ではない。階高で埋めない"""
        m = {"type": "GIR", "name": "G1", "height": None}
        h, review = ImportPipelineService._resolve_member_height(m, 4.0)
        assert (h, review) == (0.0, True)


class TestMissingSectionGoesToReview:
    def test_missing_section_lowers_confidence(self):
        out = _resolve("X", width=None, depth=None, height=None, confidence=0.95)
        assert out["confidence"] <= 0.5

    def test_missing_height_falls_back_to_section_depth(self):
        """せい未申告でも断面 D で補い、3.0m 既定への転落を防ぐ"""
        out = _resolve("Y", width=0.4, depth=0.7, height=None)
        assert out["height"] == 0.7
        assert out["_height_source"] == "section_depth"
        assert out["confidence"] == 0.9   # 補完できたので要レビューにはしない

    def test_complete_section_keeps_confidence(self):
        out = _resolve("X", width=0.4, depth=0.7, height=0.7, confidence=0.9)
        assert out["confidence"] == 0.9


class TestWallLengthFromGrid:
    """壁の長さも通り芯から決める（2026-07-31）

    旧実装は梁系だけを解決しており、壁の長さは AI の引き算任せだった
    （「X5=5番目」と同類の誤りが残る経路）。役割分担どおり、AI は
    「どの通り芯からどの通り芯までか」だけを読み、長さは幾何側で決める。
    """
    def _wall(self, direction, **kw):
        m = {"type": "WAL", "name": f"W-{direction}", "height": 3.0, "confidence": 0.9,
             "from_grid": f"{direction}1", "to_grid": f"{direction}2",
             "direction": direction}
        m.update(kw)
        return ImportPipelineService._resolve_beam_geometry(
            m, [0.0, 7.0], [0.0, 6.0], x_map={"X1": 0.0, "X2": 7.0},
            y_map={"Y1": 0.0, "Y2": 6.0})

    def test_x_wall_length_comes_from_grid(self):
        out = self._wall("X", width=0.18)
        assert out["width"] == 7.0     # 長さ＝通り芯間
        assert out["depth"] == 0.18    # 厚み

    def test_y_wall_length_comes_from_grid(self):
        out = self._wall("Y", width=0.18)
        assert out["depth"] == 6.0
        assert out["width"] == 0.18

    def test_wall_area_matches_grid_span(self):
        out = self._wall("Y", width=0.18)
        r = EstimationService._calc_wall(_Stub(), out["width"], out["height"], out["depth"], [])
        assert round(r.gross_area, 6) == 37.08    # 6.0 × 3.0 × 2面 ＋ 空いた両端 0.18 × 3.0 × 2

    def test_legacy_payload_with_length_in_depth_still_works(self):
        """旧流儀（長さを depth に入れる応答）でも厚みと長さが取り違わらない"""
        out = self._wall("Y", width=0.18, depth=6.0)
        assert out["depth"] == 6.0
        assert out["width"] == 0.18

    def test_wall_without_grid_keeps_ai_dimensions(self):
        """通り芯が読めない壁は従来どおり AI 申告値を使う（後方互換）"""
        m = {"type": "WAL", "name": "W", "width": 0.18, "depth": 5.0,
             "height": 3.0, "confidence": 0.9}
        out = ImportPipelineService._resolve_beam_geometry(
            m, [0.0, 7.0], [0.0, 6.0], x_map={"X1": 0.0}, y_map={"Y1": 0.0})
        assert (out["width"], out["depth"]) == (0.18, 5.0)
        assert out["confidence"] == 0.9

    def test_missing_thickness_goes_to_review(self):
        out = self._wall("Y", confidence=0.95)
        assert out["confidence"] <= 0.5

    def test_gate_counts_walls_too(self):
        """受け入れゲートが数える部材型と、取込が解決する部材型を一致させる"""
        from src.services.import_pipeline_service import GRID_REF_TYPES
        from src.services.extraction_validation_service import _grid_ref_types
        assert "WAL" in GRID_REF_TYPES
        assert _grid_ref_types() == GRID_REF_TYPES
