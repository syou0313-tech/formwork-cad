"""通り芯ラベル対応表（WS-D・2026-07-31）の回帰テスト

固定する仕様:
- ラベル表（grid_labels_x/y）がある場合は**完全一致のみ**で座標解決。
  表に無いラベルは未解決（「X5=5番目」の暗黙添字変換を復活させない）
- X3始まり・欠番・全角ラベルの図面で正しく解決できる
- 表が無い応答（旧プロンプト・mock）はレガシー添字解決で従来どおり動く
"""
from src.services.import_pipeline_service import ImportPipelineService


def _maps(dims):
    return ImportPipelineService._build_grid_maps(dims)


class TestBuildGridMaps:
    def test_basic_labels(self):
        x_map, y_map = _maps({
            "grid_labels_x": [{"label": "X3", "position": 0.0},
                              {"label": "X4", "position": 6.5},
                              {"label": "X5", "position": 13.0}],
            "grid_labels_y": [{"label": "YA", "position": 0.0}],
        })
        assert x_map == {"X3": 0.0, "X4": 6.5, "X5": 13.0}
        assert y_map == {"YA": 0.0}

    def test_fullwidth_and_separator_normalized(self):
        x_map, _ = _maps({"grid_labels_x": [
            {"label": "Ｘ３", "position": 0.0}, {"label": "X-4", "position": 7.0}]})
        assert x_map == {"X3": 0.0, "X4": 7.0}

    def test_absent_labels_returns_none(self):
        assert _maps({}) == (None, None)
        assert _maps({"grid_labels_x": None, "grid_labels_y": []}) == (None, None)

    def test_broken_entries_skipped(self):
        x_map, _ = _maps({"grid_labels_x": [
            {"label": "X1", "position": 0.0},
            {"label": "", "position": 5.0},          # ラベル空
            {"label": "X2", "position": None},        # 座標 null
            {"label": "X3", "position": "七"},        # 数値化不能
            "garbage",                                  # dict でない
        ]})
        assert x_map == {"X1": 0.0}


class TestResolvePosition:
    X3_MAP = {"X3": 0.0, "X4": 6.5, "X5": 13.0}

    def test_map_exact_match(self):
        f = ImportPipelineService._resolve_grid_position
        assert f("X4", self.X3_MAP, []) == 6.5
        assert f("Ｘ５", self.X3_MAP, []) == 13.0  # 全角も正規化で一致

    def test_map_miss_returns_none_no_index_fallback(self):
        # 2026-07-30 実測バグの核心: 表があるのに X7 を参照 → 未解決（5番目と解釈しない）
        f = ImportPipelineService._resolve_grid_position
        assert f("X7", self.X3_MAP, [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0]) is None

    def test_legacy_fallback_without_map(self):
        f = ImportPipelineService._resolve_grid_position
        coords = [0.0, 7.0, 13.5]
        assert f("X2", None, coords) == 7.0     # X1形式 → 添字
        assert f("①", None, coords) == 0.0      # 丸数字
        assert f("X9", None, coords) is None    # 範囲外


class TestBeamGeometryWithLabels:
    def test_x3_start_drawing_resolves_span(self):
        """X3始まりの図面: 旧実装は X3→添字2 と誤解釈してスパンがズレていた"""
        # 断面寸法（幅b・せいD）を持たせる: 2026-07-31 の断面契約修正で、
        # 断面が読めていない梁は要レビューへ落ちるようになったため
        # （このテストの主旨は通り芯解決なので、実データ相当の寸法を与える）
        m = {"type": "GIR", "name": "G1", "from_grid": "X3", "to_grid": "X5",
             "direction": "X", "confidence": 0.9,
             "width": 0.4, "depth": 0.7, "height": 0.7}
        out = ImportPipelineService._resolve_beam_geometry(
            m, [0.0], [0.0], x_map={"X3": 0.0, "X4": 6.5, "X5": 13.0}, y_map=None)
        assert out["width"] == 13.0
        assert out["_center_x"] == 6.5
        assert out["confidence"] == 0.9  # 解決成功＝確信度は下げない

    def test_unlisted_label_flags_review(self):
        m = {"type": "GIR", "name": "G9", "from_grid": "X5", "to_grid": "X7",
             "direction": "X", "confidence": 0.9}
        out = ImportPipelineService._resolve_beam_geometry(
            m, [0.0, 3.65, 7.575], [0.0],
            x_map={"X1": 0.0, "X2": 3.65, "X3": 7.575}, y_map=None)
        assert "width" not in out or out.get("width") is None
        assert out["confidence"] == 0.5

    def test_legacy_behavior_without_labels(self):
        """表なし応答（mock 含む）は従来の添字解決のまま＝後方互換"""
        m = {"type": "GIR", "name": "G1", "from_grid": "X1", "to_grid": "X2",
             "direction": "X", "confidence": 0.9}
        out = ImportPipelineService._resolve_beam_geometry(m, [0.0, 7.0], [0.0])
        assert out["width"] == 7.0


class TestGateWithLabels:
    def test_gate_uses_label_table(self):
        from src.services.extraction_validation_service import ExtractionValidationService
        result = {
            "members": [
                {"type": "COL", "name": "C1", "relative_x": 0.0, "relative_y": 0.0},
                {"type": "GIR", "name": "G1", "from_grid": "X3", "to_grid": "X4",
                 "direction": "X", "relative_x": 0.0, "relative_y": 0.0},
            ],
            "building_dimensions": {"width": 6.5, "depth": 5.0},
        }
        r = ExtractionValidationService.validate(
            result, [0.0], [0.0],
            x_map={"X3": 0.0, "X4": 6.5}, y_map=None)
        assert r.verdict == "ACCEPT", [f.code for f in r.findings]

    def test_gate_rejects_unlisted_refs_via_table(self):
        from src.services.extraction_validation_service import ExtractionValidationService
        result = {
            "members": [
                {"type": "COL", "name": "C1", "relative_x": 0.0, "relative_y": 0.0},
                {"type": "GIR", "name": "G1", "from_grid": "X5", "to_grid": "X7",
                 "direction": "X", "relative_x": 0.0, "relative_y": 0.0},
            ],
            "building_dimensions": {"width": 6.5, "depth": 5.0},
        }
        r = ExtractionValidationService.validate(
            result, [0.0], [0.0],
            x_map={"X3": 0.0, "X4": 6.5}, y_map=None)
        assert r.verdict == "REJECT"
        assert any(f.code == "E_GRID_RANGE" for f in r.findings)
