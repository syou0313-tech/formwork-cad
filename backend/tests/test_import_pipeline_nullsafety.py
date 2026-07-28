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
