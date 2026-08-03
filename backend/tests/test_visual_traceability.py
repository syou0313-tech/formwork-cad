"""視覚トレーサビリティ（2026-07-30 フェーズ3-3）の単体テスト

内訳書の行から部材へ辿れること／図面出所の bbox が安全に正規化されることを検証する。
DB を使わず、集計結果と正規化ロジック単体を対象にする。
"""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.services import internal_breakdown_export_service as ibe_module
from src.services.import_pipeline_service import ImportPipelineService
from src.services.internal_breakdown_export_service import InternalBreakdownExportService

M1, M2, M3 = str(uuid4()), str(uuid4()), str(uuid4())


def _summary():
    return {
        "results": [],
        "summary": {
            "by_type": {},
            "by_classification": [
                {
                    "formwork_type": "NORMAL", "location_type": "ABOVE_GROUND",
                    "label": "普通型枠 地上部", "count": 2,
                    "formwork_area": 103.58, "concrete_volume": 12.0,
                    "member_ids": [M1, M2],
                },
            ],
            "special_formwork": [
                {"type": "MIZ", "label": "溝型枠", "count": 1,
                 "formwork_area": 2.0, "member_ids": [M3]},
            ],
            "auxiliary_items": [
                {"name": "運搬費", "quantity": 130.12, "unit": "m²", "basis": "コア型枠合計面積"},
            ],
            "embedded_hardware": [
                {"type": "タラップ", "quantity": 5},
                {"type": "未入力のもの", "quantity": 0},
            ],
            "total_formwork": 105.58,
            "total_concrete": 12.0,
        },
        "mode": "estimation_standard",
    }


@pytest.fixture
def mock_estimation(monkeypatch):
    async def fake_calc(db, project_id):
        return _summary()
    # 2026-08-03 段階4-2: 内訳書の入力元が「計算実行」から「保存値の読み取り」へ変わった
    monkeypatch.setattr(ibe_module.QuantityReadService, "read_project_quantities",
                        AsyncMock(side_effect=fake_calc))


# ============================================================
# 内訳書行 → 部材の逆引き
# ============================================================


class TestBreakdownRows:
    """rows() が「行 → 部材」を辿れる形で返すこと"""

    @pytest.mark.asyncio
    async def test_core_row_carries_member_ids(self, mock_estimation):
        """コア型枠の行に、その数量を作った部材IDが入る"""
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())
        core = next(s for s in data["sections"] if s["key"] == "core")
        assert core["rows"][0]["member_ids"] == [M1, M2]
        assert core["rows"][0]["traceable"] is True

    @pytest.mark.asyncio
    async def test_special_row_carries_member_ids(self, mock_estimation):
        """特殊型枠の行も部材まで辿れる"""
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())
        special = next(s for s in data["sections"] if s["key"] == "special")
        assert special["rows"][0]["member_ids"] == [M3]
        assert special["rows"][0]["traceable"] is True

    @pytest.mark.asyncio
    async def test_derived_rows_are_not_traceable(self, mock_estimation):
        """補助項目・金物手間は部材の積み上げでないため traceable=False で明示する

        辿れないものを辿れるように見せると、検算する人間を欺くことになる。
        """
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())
        for key in ("auxiliary", "hardware"):
            sec = next(s for s in data["sections"] if s["key"] == key)
            assert all(r["traceable"] is False for r in sec["rows"])
            assert all(r["member_ids"] == [] for r in sec["rows"])

    @pytest.mark.asyncio
    async def test_label_split_matches_excel(self, mock_estimation):
        """名称・品質寸法の分解が Excel 出力と同じ規則であること"""
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())
        core = next(s for s in data["sections"] if s["key"] == "core")
        assert core["rows"][0]["name"] == "普通型枠"
        assert core["rows"][0]["spec"] == "地上部"

    @pytest.mark.asyncio
    async def test_zero_quantity_hardware_excluded(self, mock_estimation):
        """数量0の金物手間は Excel と同様に行を出さない"""
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())
        hw = next(s for s in data["sections"] if s["key"] == "hardware")
        assert [r["name"] for r in hw["rows"]] == ["タラップ"]

    @pytest.mark.asyncio
    async def test_subtotal_equals_row_sum(self, mock_estimation):
        """小計が行の合計と一致する（画面の数字が積み上げと食い違わない）"""
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())
        for key in ("core", "special"):
            sec = next(s for s in data["sections"] if s["key"] == key)
            assert sec["subtotal"] == pytest.approx(
                sum(r["quantity"] for r in sec["rows"]), abs=0.011)

    @pytest.mark.asyncio
    async def test_total_matches_summary(self, mock_estimation):
        """総合計は積算サマリの値をそのまま返す（別計算にしない）"""
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())
        assert data["total_formwork"] == 105.58


# ============================================================
# 図面出所の bbox 正規化
# ============================================================


class TestBboxNormalization:
    """AI の bbox_2d を安全に取り込むこと。

    間違った位置に枠を出すくらいなら「出所なし」の方が誠実、という設計判断の検証。
    """

    def test_valid_bbox_kept(self):
        assert ImportPipelineService._normalize_bbox([0.1, 0.2, 0.3, 0.4]) == [0.1, 0.2, 0.3, 0.4]

    def test_reversed_corners_are_sorted(self):
        """左右・上下が逆で返っても昇順に整える"""
        assert ImportPipelineService._normalize_bbox([0.3, 0.4, 0.1, 0.2]) == [0.1, 0.2, 0.3, 0.4]

    def test_slight_overflow_is_clamped(self):
        """わずかな範囲外は 0-1 に丸める（AIの端数誤差を許容）"""
        assert ImportPipelineService._normalize_bbox([-0.02, 0.2, 1.03, 0.4]) == [0.0, 0.2, 1.0, 0.4]

    @pytest.mark.parametrize("bad", [
        None,
        [],
        [0.1, 0.2, 0.3],                 # 要素数違い
        [0.1, 0.2, 0.3, 0.4, 0.5],       # 要素数違い
        [0.1, "x", 0.3, 0.4],            # 非数値
        [0.5, 0.5, 0.5, 0.9],            # 幅0
        [0.5, 0.5, 0.9, 0.5],            # 高さ0
        [-3.0, 0.2, 0.3, 0.4],           # 明らかな範囲外
        [0.1, 0.2, 5.0, 0.4],            # 明らかな範囲外
        "0.1,0.2,0.3,0.4",               # 型違い
    ])
    def test_broken_bbox_becomes_none(self, bad):
        assert ImportPipelineService._normalize_bbox(bad) is None


# ============================================================
# 部材固有の属性（properties）の取込（2026-08-01 段階1-2）
# ============================================================


class TestPropertiesNormalization:
    """AI が読んだ階段の段情報を取り込む形に整えること。

    何を固定する仕様か:
        Gemini の応答スキーマは全キー nullable のため、値の無いキーが null で
        並んだ dict が普通に返る。null だけの dict を保存すると「入力済み」に
        見えてしまい、人が段数を入れるべき階段が要確認から漏れる。
    """

    def test_values_are_kept(self):
        assert ImportPipelineService._normalize_properties(
            {"step_count": 12, "riser": 150, "tread": 300}
        ) == {"step_count": 12, "riser": 150, "tread": 300}

    def test_null_keys_are_dropped(self):
        """値なし(null)のキーは落とす（他部材型のキーが null で並ぶため）"""
        assert ImportPipelineService._normalize_properties(
            {"step_count": 12, "riser": 150, "tread": None, "pitch_mm": None}
        ) == {"step_count": 12, "riser": 150}

    @pytest.mark.parametrize("empty", [
        None,
        {},
        {"step_count": None, "riser": None, "tread": None},  # 全て null＝未入力
        "step_count=12",                                     # 型違いは解釈しない
        [12, 150, 300],                                      # 型違いは解釈しない
    ])
    def test_empty_or_broken_becomes_none(self, empty):
        assert ImportPipelineService._normalize_properties(empty) is None
