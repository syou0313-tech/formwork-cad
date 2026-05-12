"""estimation_service の型枠区分別集計テスト

S1-B: by_classification（型枠区分 × 部位の多次元集計）の追加機能テスト
- FormworkResult dataclass の拡張（formwork_type / location_type）
- 日本語ラベル変換（FORMWORK_TYPE_LABELS / LOCATION_TYPE_LABELS）
- _classification_label ヘルパー関数

DB アクセスを伴う統合テスト（calculate_project 全体）は
formwork_test_dev 整備後に S1-B 後半で実施する。
"""

from src.services.estimation_service import (
    FORMWORK_TYPE_LABELS,
    LOCATION_TYPE_LABELS,
    FormworkResult,
    _classification_label,
)


# ============================================================
# 日本語ラベル定数
# ============================================================


class TestFormworkTypeLabels:
    """FORMWORK_TYPE_LABELS の値検証"""

    def test_has_normal_label(self):
        assert FORMWORK_TYPE_LABELS["NORMAL"] == "普通型枠"

    def test_has_exposed_label(self):
        assert FORMWORK_TYPE_LABELS["EXPOSED"] == "打放型枠"

    def test_total_count(self):
        assert len(FORMWORK_TYPE_LABELS) == 2


class TestLocationTypeLabels:
    """LOCATION_TYPE_LABELS の値検証"""

    def test_has_foundation_label(self):
        assert LOCATION_TYPE_LABELS["FOUNDATION"] == "基礎部"

    def test_has_above_ground_label(self):
        assert LOCATION_TYPE_LABELS["ABOVE_GROUND"] == "地上部"

    def test_has_equipment_foundation_label(self):
        assert LOCATION_TYPE_LABELS["EQUIPMENT_FOUNDATION"] == "設備基礎"

    def test_total_count(self):
        assert len(LOCATION_TYPE_LABELS) == 3


# ============================================================
# _classification_label ヘルパー関数
# ============================================================


class TestClassificationLabel:
    """型枠区分の組み合わせから日本語ラベルを生成"""

    def test_normal_foundation(self):
        assert _classification_label("NORMAL", "FOUNDATION") == "普通型枠 基礎部"

    def test_normal_above_ground(self):
        assert _classification_label("NORMAL", "ABOVE_GROUND") == "普通型枠 地上部"

    def test_normal_equipment_foundation(self):
        assert _classification_label("NORMAL", "EQUIPMENT_FOUNDATION") == "普通型枠 設備基礎"

    def test_exposed_foundation(self):
        assert _classification_label("EXPOSED", "FOUNDATION") == "打放型枠 基礎部"

    def test_exposed_above_ground(self):
        assert _classification_label("EXPOSED", "ABOVE_GROUND") == "打放型枠 地上部"

    def test_exposed_equipment_foundation(self):
        assert _classification_label("EXPOSED", "EQUIPMENT_FOUNDATION") == "打放型枠 設備基礎"

    def test_unknown_formwork_type_fallback(self):
        """未知の formwork_type は値そのままを使う（壊さない）"""
        assert _classification_label("UNKNOWN", "FOUNDATION") == "UNKNOWN 基礎部"

    def test_unknown_location_type_fallback(self):
        """未知の location_type は値そのままを使う"""
        assert _classification_label("NORMAL", "UNKNOWN") == "普通型枠 UNKNOWN"


# ============================================================
# FormworkResult dataclass の拡張
# ============================================================


class TestFormworkResultClassification:
    """FormworkResult に formwork_type / location_type が追加されている"""

    def _make(self, **overrides):
        defaults = dict(
            member_id="m1",
            member_name="C1",
            member_type="COL",
            gross_area=10.0,
            deduction=0.0,
            net_area=10.0,
            concrete_volume=1.0,
            reasons=[],
        )
        defaults.update(overrides)
        return FormworkResult(**defaults)

    def test_default_formwork_type(self):
        """formwork_type のデフォルトは NORMAL"""
        r = self._make()
        assert r.formwork_type == "NORMAL"

    def test_default_location_type(self):
        """location_type のデフォルトは ABOVE_GROUND"""
        r = self._make()
        assert r.location_type == "ABOVE_GROUND"

    def test_can_set_exposed(self):
        r = self._make(formwork_type="EXPOSED")
        assert r.formwork_type == "EXPOSED"

    def test_can_set_foundation(self):
        r = self._make(location_type="FOUNDATION")
        assert r.location_type == "FOUNDATION"

    def test_existing_fields_preserved(self):
        """既存フィールドが壊れていないこと（後方互換性確認）"""
        r = self._make(gross_area=100.0, deduction=10.0, net_area=90.0)
        assert r.gross_area == 100.0
        assert r.deduction == 10.0
        assert r.net_area == 90.0
        assert r.member_id == "m1"
        assert r.member_type == "COL"
