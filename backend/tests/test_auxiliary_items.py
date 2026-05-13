"""S1-D: 補助項目自動算出テスト"""
import pytest
from src.services.auxiliary_items_service import AuxiliaryItemsService, AuxiliaryItem


class TestAuxiliaryItems:
    """補助項目算出のテスト"""

    def _make_summary(self, total=100.0, wall=30.0, fnd=10.0, fgb=5.0):
        return {
            "total_formwork": total,
            "by_type": {
                "COL": {"count": 4, "formwork": 27.36, "concrete": 3.0},
                "WAL": {"count": 1, "formwork": wall, "concrete": 5.0},
                "FND": {"count": 1, "formwork": fnd, "concrete": 2.0},
                "FGB": {"count": 1, "formwork": fgb, "concrete": 1.0},
            },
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

    def test_joint_strip_from_wall(self):
        """打継目地棒 == 壁面積"""
        summary = self._make_summary(wall=28.80)
        items = AuxiliaryItemsService.calculate(summary)
        joint = next(i for i in items if i.name == "打継目地棒")
        assert joint.quantity == 28.80

    def test_induced_joint_from_wall(self):
        """誘発目地棒 == 壁面積"""
        summary = self._make_summary(wall=28.80)
        items = AuxiliaryItemsService.calculate(summary)
        induced = next(i for i in items if i.name == "誘発目地棒")
        assert induced.quantity == 28.80

    def test_waterstop_from_foundation(self):
        """止水板 == 基礎部面積(FND + FGB)"""
        summary = self._make_summary(fnd=10.0, fgb=5.0)
        items = AuxiliaryItemsService.calculate(summary)
        waterstop = next(i for i in items if i.name == "止水板")
        assert waterstop.quantity == 15.0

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
