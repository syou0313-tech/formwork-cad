"""AI取込の null 耐性回帰テスト（2026-07-28 フェーズ0-4）

固定する仕様:
- response_schema で nullable 宣言済みフィールドは「キーが存在して値が null」が正常応答
- 旧実装は float(m.get("height", 3.0)) が null で TypeError → 取込全体が死んでいた
- 確信度なし/不正は 1.0（レビュー網から抜ける）ではなく 0.5（要レビュー側）に倒す
"""
from src.services.import_pipeline_service import _num


class TestNumGuard:
    def test_null_returns_default(self):
        assert _num(None, 3.0) == 3.0

    def test_missing_key_semantics(self):
        # m.get("height") は キー欠落でも None → default
        m = {}
        assert _num(m.get("height"), 3.0) == 3.0

    def test_valid_value_passes(self):
        assert _num(0.6, 3.0) == 0.6

    def test_numeric_string_coerced(self):
        assert _num("0.25", 0.0) == 0.25

    def test_garbage_string_returns_default(self):
        assert _num("六百", 0.0) == 0.0

    def test_zero_is_not_default(self):
        # 0.0 は正当値（default に化けてはいけない）
        assert _num(0.0, 3.0) == 0.0


class TestConfidenceDefaultPolicy:
    def test_missing_confidence_is_review_side(self):
        # 確信度なし＝AIが自信を示していない → 0.5（要レビュー側）
        m = {"type": "COL", "name": "C1"}
        assert _num(m.get("confidence"), 0.5) == 0.5

    def test_null_confidence_is_review_side(self):
        m = {"confidence": None}
        assert _num(m.get("confidence"), 0.5) == 0.5


class TestGridLabelResolution:
    """通り芯ラベル解決（2026-07-28 フェーズ1-6: 実図面標準 X1/Y1 対応）"""

    def _resolve(self, label):
        from src.services.import_pipeline_service import ImportPipelineService
        return ImportPipelineService._resolve_grid_index(label, 10)

    def test_x1_style(self):
        assert self._resolve("X1") == 0
        assert self._resolve("Y3") == 2
        assert self._resolve("x10") == 9

    def test_fullwidth_and_separator(self):
        assert self._resolve("Ｘ１") == 0     # 全角
        assert self._resolve("X-2") == 1      # ハイフン区切り
        assert self._resolve("Y 4") == 3      # 空白区切り

    def test_legacy_formats_still_work(self):
        assert self._resolve("①") == 0        # 丸数字
        assert self._resolve("3") == 2        # 素の数字
        assert self._resolve("B") == 1        # アルファベット

    def test_invalid_returns_none(self):
        assert self._resolve("") is None
        assert self._resolve("通り") is None
        assert self._resolve("XA") is None

    def test_unresolved_beam_is_flagged_for_review(self):
        """解決不能な梁は無言スキップでなく確信度を下げて要レビュー側に倒す"""
        from src.services.import_pipeline_service import ImportPipelineService
        m = {"type": "GIR", "name": "G1", "from_grid": "??", "to_grid": "X2",
             "direction": "X", "confidence": 0.9}
        out = ImportPipelineService._resolve_beam_geometry(m, [0.0, 6.0], [0.0])
        assert out.get("width") is None or "width" not in out  # スパン未設定のまま
        assert out["confidence"] == 0.5


class TestBuildGridCoords:
    """grid_spacings の null 耐性（2026-07-30 実測クラッシュの回帰固定）

    response_schema で nullable 宣言済みのキーは「キーが存在して値が null」が
    正常応答。旧実装の .get(key, []) は None を返し for ループで TypeError
    → 8頁PDFの8頁目で取込が2回連続クラッシュした。
    """

    def _build(self, dims):
        from src.services.import_pipeline_service import ImportPipelineService
        return ImportPipelineService._build_grid_coords(dims)

    def test_null_spacings_do_not_crash(self):
        # 2026-07-30 実測の実応答: {'width': 0.0, 'depth': 0.0,
        #  'grid_spacings_x': None, 'grid_spacings_y': None}
        x, y = self._build({"width": 0.0, "depth": 0.0,
                            "grid_spacings_x": None, "grid_spacings_y": None})
        assert x == [0.0] and y == [0.0]

    def test_missing_keys_do_not_crash(self):
        x, y = self._build({})
        assert x == [0.0] and y == [0.0]

    def test_valid_spacings_accumulate(self):
        x, y = self._build({"grid_spacings_x": [3.4, 4.6], "grid_spacings_y": [4.9]})
        assert x == [0.0, 3.4, 8.0]
        assert y == [0.0, 4.9]
