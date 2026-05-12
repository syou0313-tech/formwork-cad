"""型枠区分（formwork_type / location_type）のテスト

S1-A: 檀社長社内フォーマット用の型枠区分を Member モデルに追加
- FormworkType: NORMAL（普通型枠）/ EXPOSED（打放型枠）
- LocationType: FOUNDATION（基礎部）/ ABOVE_GROUND（地上部）/ EQUIPMENT_FOUNDATION（設備基礎）

DB アクセスを伴わない Python レベル単体テスト。
DB 統合テストは S1-B（estimation_service 拡張）の中で実施する。
"""

from src.db.models import FormworkType, LocationType, Member


# ============================================================
# Enum 値の検証（API / DB と整合する文字列値）
# ============================================================


class TestFormworkTypeEnum:
    """FormworkType Enum の値検証"""

    def test_has_normal(self):
        assert FormworkType.NORMAL.value == "NORMAL"

    def test_has_exposed(self):
        assert FormworkType.EXPOSED.value == "EXPOSED"

    def test_total_count(self):
        """v1 では 2 値のみ。追加時はテストを更新すること。"""
        assert len(FormworkType) == 2

    def test_is_str_enum(self):
        """str を継承していること（JSON シリアライズ・SQL Enum 対応）"""
        assert isinstance(FormworkType.NORMAL.value, str)


class TestLocationTypeEnum:
    """LocationType Enum の値検証"""

    def test_has_foundation(self):
        assert LocationType.FOUNDATION.value == "FOUNDATION"

    def test_has_above_ground(self):
        assert LocationType.ABOVE_GROUND.value == "ABOVE_GROUND"

    def test_has_equipment_foundation(self):
        assert LocationType.EQUIPMENT_FOUNDATION.value == "EQUIPMENT_FOUNDATION"

    def test_total_count(self):
        """v1 では 3 値のみ。追加時はテストを更新すること。"""
        assert len(LocationType) == 3

    def test_is_str_enum(self):
        assert isinstance(LocationType.FOUNDATION.value, str)


# ============================================================
# Member モデルのデフォルト値
# ============================================================


class TestMemberFormworkOmission:
    """Member インスタンス作成時の省略可能性

    注意: SQLAlchemy の Column(default=...) は DB INSERT 時に適用される仕様。
    Python レベルのインスタンス化直後は属性が None のまま。
    DB レベルのデフォルト値は migration の server_default で確保される
    （'NORMAL'::formworktype / 'ABOVE_GROUND'::locationtype）。
    DB INSERT 後の値は S1-B の統合テストで検証する。
    """

    def test_formwork_type_can_be_omitted_on_init(self):
        """formwork_type を省略してもインスタンス化できる"""
        m = Member(type="COL", name="C1-test")
        # インスタンス直後は None（DB INSERT 時に server_default で NORMAL が入る）
        assert m.formwork_type is None
        # 名前は普通に設定できる
        assert m.name == "C1-test"

    def test_location_type_can_be_omitted_on_init(self):
        """location_type を省略してもインスタンス化できる"""
        m = Member(type="COL", name="C1-test")
        assert m.location_type is None
        assert m.name == "C1-test"


class TestMemberFormworkAssignment:
    """Member の型枠区分を変更できること"""

    def test_can_set_exposed(self):
        m = Member(
            type="WAL",
            name="W1-test",
            formwork_type=FormworkType.EXPOSED,
        )
        assert m.formwork_type == FormworkType.EXPOSED

    def test_can_set_foundation(self):
        m = Member(
            type="FND",
            name="F1-test",
            location_type=LocationType.FOUNDATION,
        )
        assert m.location_type == LocationType.FOUNDATION

    def test_can_set_equipment_foundation(self):
        m = Member(
            type="FND",
            name="EQ-base-test",
            location_type=LocationType.EQUIPMENT_FOUNDATION,
        )
        assert m.location_type == LocationType.EQUIPMENT_FOUNDATION

    def test_can_combine_exposed_and_foundation(self):
        """打放型枠×基礎部の組み合わせ（実図面で頻出）"""
        m = Member(
            type="WAL",
            name="W-basement-test",
            formwork_type=FormworkType.EXPOSED,
            location_type=LocationType.FOUNDATION,
        )
        assert m.formwork_type == FormworkType.EXPOSED
        assert m.location_type == LocationType.FOUNDATION
