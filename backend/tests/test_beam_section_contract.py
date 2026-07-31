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
        # 底面(0.4×6.0)=2.4 + 側面(0.7×6.0×2)=8.4 = 10.8
        assert areas["X"] == areas["Y"] == 10.8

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
        assert (h, review) == (4.0, False)
        assert m["_height_source"] == "floor_elevation"

    def test_wall_falls_back_to_floor_height(self):
        m = {"type": "WAL", "name": "W1", "height": None}
        h, review = ImportPipelineService._resolve_member_height(m, 4.0)
        assert (h, review) == (4.0, False)

    def test_without_floor_height_flags_review(self):
        """階高が導けない（単一階・最上階）なら 3.0m を仮置きして要レビュー"""
        m = {"type": "COL", "name": "C3", "height": None}
        h, review = ImportPipelineService._resolve_member_height(m, None)
        assert (h, review) == (3.0, True)
        assert m["_height_source"] == "default_3m"

    def test_non_vertical_member_does_not_use_floor_height(self):
        """梁のせいは階高ではない。階高で埋めない"""
        m = {"type": "GIR", "name": "G1", "height": None}
        h, review = ImportPipelineService._resolve_member_height(m, 4.0)
        assert (h, review) == (3.0, True)


class TestMissingSectionGoesToReview:
    def test_missing_section_lowers_confidence(self):
        out = _resolve("X", width=None, depth=None, height=None, confidence=0.95)
        assert out["confidence"] <= 0.5

    def test_missing_height_falls_back_to_section_depth(self):
        """せい未申告でも断面 D で補い、3.0m 既定への転落を防ぐ"""
        out = _resolve("Y", width=0.4, depth=0.7, height=None)
        assert out["height"] == 0.7
        assert out["confidence"] == 0.9   # 補完できたので要レビューにはしない

    def test_complete_section_keeps_confidence(self):
        out = _resolve("X", width=0.4, depth=0.7, height=0.7, confidence=0.9)
        assert out["confidence"] == 0.9
