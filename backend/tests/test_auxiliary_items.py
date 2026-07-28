"""S1-D: 補助項目自動算出テスト"""
from types import SimpleNamespace

import pytest
from src.services.auxiliary_items_service import AuxiliaryItemsService, AuxiliaryItem
from src.services.estimation_service import _horizontal_length


class TestAuxiliaryItems:
    """補助項目算出のテスト"""

    def _make_summary(self, total=100.0, wall=30.0, fnd=10.0, fgb=5.0,
                      wall_length=12.0, foundation_length=8.0):
        return {
            "total_formwork": total,
            "by_type": {
                "COL": {"count": 4, "formwork": 27.36, "concrete": 3.0},
                "WAL": {"count": 1, "formwork": wall, "concrete": 5.0},
                "FND": {"count": 1, "formwork": fnd, "concrete": 2.0},
                "FGB": {"count": 1, "formwork": fgb, "concrete": 1.0},
            },
            "wall_length": wall_length,
            "foundation_length": foundation_length,
        }

    def test_transport_equals_total(self):
        """運搬費数量 == コア型枠合計"""
        summary = self._make_summary(total=111.66)
        items = AuxiliaryItemsService.calculate(summary)
        transport = next(i for i in items if i.name == "運搬費")
        assert transport.quantity == 111.66
        assert transport.unit == "m²"

    def test_repair_equals_total(self):
        """躯体補修費数量 == コア型枠合計"""
        summary = self._make_summary(total=111.66)
        items = AuxiliaryItemsService.calculate(summary)
        repair = next(i for i in items if i.name == "躯体補修費")
        assert repair.quantity == 111.66

    def test_joint_strip_from_wall_length(self):
        """打継目地棒 == 壁延長（m 単位。㎡連動の旧仕様は単価崩壊のため廃止）"""
        summary = self._make_summary(wall_length=24.50)
        items = AuxiliaryItemsService.calculate(summary)
        joint = next(i for i in items if i.name == "打継目地棒")
        assert joint.quantity == 24.50
        assert joint.unit == "m"

    def test_induced_joint_from_wall_length(self):
        """誘発目地棒 == 壁延長（m 単位）"""
        summary = self._make_summary(wall_length=24.50)
        items = AuxiliaryItemsService.calculate(summary)
        induced = next(i for i in items if i.name == "誘発目地棒")
        assert induced.quantity == 24.50
        assert induced.unit == "m"

    def test_waterstop_from_foundation_length(self):
        """止水板 == 基礎部壁延長（FND + FGB・m 単位）"""
        summary = self._make_summary(foundation_length=16.0)
        items = AuxiliaryItemsService.calculate(summary)
        waterstop = next(i for i in items if i.name == "止水板")
        assert waterstop.quantity == 16.0
        assert waterstop.unit == "m"

    def test_empty_project(self):
        """部材0件 → 全数量0"""
        summary = {"total_formwork": 0, "by_type": {}}
        items = AuxiliaryItemsService.calculate(summary)
        assert all(i.quantity == 0 for i in items)
        assert len(items) == 5

    def test_returns_five_items(self):
        summary = self._make_summary()
        items = AuxiliaryItemsService.calculate(summary)
        assert len(items) == 5
        names = [i.name for i in items]
        assert "運搬費" in names
        assert "躯体補修費" in names
        assert "打継目地棒" in names
        assert "誘発目地棒" in names
        assert "止水板" in names


class TestHorizontalLength:
    """壁延長の導出（2026-07-28 敵対レビュー検出の回帰固定）

    長手判定は _calc_wall / _calc_foundation_beam と同一契約 max(width, depth)。
    Y方向部材はスパンが depth に入るため width 固定だと壁厚(0.18)を延長と誤認する。
    """

    def test_y_direction_wall_uses_depth(self):
        m = SimpleNamespace(width=0.18, depth=6.0)
        assert _horizontal_length(m) == 6.0

    def test_x_direction_wall_uses_width(self):
        m = SimpleNamespace(width=4.0, depth=0.2)
        assert _horizontal_length(m) == 4.0

    def test_none_dims_are_zero(self):
        m = SimpleNamespace(width=None, depth=None)
        assert _horizontal_length(m) == 0.0
