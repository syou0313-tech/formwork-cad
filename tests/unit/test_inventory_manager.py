"""
在庫管理エンジンの単体テスト
"""
import pytest
from decimal import Decimal
from unittest.mock import Mock, MagicMock
from src.services.inventory_manager import InventoryManager
from src.db.models import Material


class TestInventoryManager:
    """InventoryManagerクラスのテスト"""
    
    def test_get_available_quantity_basic(self):
        """有効在庫数取得 - 基本"""
        db = Mock()
        material = Material(
            id=1,
            name="合板",
            stock_quantity=Decimal('100'),
            reserved_quantity=Decimal('30')
        )
        
        db.query().filter().first.return_value = material
        
        manager = InventoryManager(db)
        available = manager.get_available_quantity(1)
        
        # 有効在庫 = 100 - 30 = 70
        assert available == Decimal('70.00')
    
    def test_get_available_quantity_no_reserved(self):
        """有効在庫数取得 - 引当なし"""
        db = Mock()
        material = Material(
            id=1,
            name="合板",
            stock_quantity=Decimal('100'),
            reserved_quantity=None
        )
        
        db.query().filter().first.return_value = material
        
        manager = InventoryManager(db)
        available = manager.get_available_quantity(1)
        
        # 有効在庫 = 100 - 0 = 100
        assert available == Decimal('100.00')
    
    def test_reserve_material_success(self):
        """材料引当 - 成功"""
        db = Mock()
        material = Material(
            id=1,
            name="合板",
            stock_quantity=Decimal('100'),
            reserved_quantity=Decimal('30'),
            unit="枚"
        )
        
        db.query().filter().first.return_value = material
        
        manager = InventoryManager(db)
        result = manager.reserve_material(1, Decimal('20'), 1)
        
        # 引当前: 100 - 30 = 70
        # 引当後: 100 - 50 = 50
        assert result['success'] == True
        assert result['quantity'] == Decimal('20')
        assert result['available_before'] == Decimal('70.00')
        assert result['available_after'] == Decimal('50.00')
        assert result['shortage'] == Decimal('0')
    
    def test_reserve_material_shortage(self):
        """材料引当 - 不足"""
        db = Mock()
        material = Material(
            id=1,
            name="合板",
            stock_quantity=Decimal('100'),
            reserved_quantity=Decimal('90'),
            unit="枚"
        )
        
        db.query().filter().first.return_value = material
        
        manager = InventoryManager(db)
        result = manager.reserve_material(1, Decimal('20'), 1)
        
        # 有効在庫: 100 - 90 = 10
        # 必要数量: 20
        # 不足: 10
        assert result['success'] == False
        assert result['shortage'] == Decimal('10')
    
    def test_release_material(self):
        """材料解放"""
        db = Mock()
        material = Material(
            id=1,
            name="合板",
            stock_quantity=Decimal('100'),
            reserved_quantity=Decimal('50'),
            unit="枚"
        )
        
        db.query().filter().first.return_value = material
        
        manager = InventoryManager(db)
        result = manager.release_material(1, Decimal('20'), 1)
        
        # 解放前: 100 - 50 = 50
        # 解放後: 100 - 30 = 70
        assert result['success'] == True
        assert result['quantity'] == Decimal('20')
        assert result['available_before'] == Decimal('50.00')
        assert result['available_after'] == Decimal('70.00')
    
    def test_get_low_stock_materials(self):
        """在庫が少ない材料取得"""
        db = Mock()
        
        materials = [
            Material(
                id=1,
                name="合板",
                stock_quantity=Decimal('100'),
                reserved_quantity=Decimal('90'),  # 90%引当
                is_active=True,
                unit="枚"
            ),
            Material(
                id=2,
                name="鋼管",
                stock_quantity=Decimal('100'),
                reserved_quantity=Decimal('50'),  # 50%引当
                is_active=True,
                unit="本"
            )
        ]
        
        db.query().filter().all.return_value = materials
        
        manager = InventoryManager(db)
        low_stock = manager.get_low_stock_materials(Decimal('0.2'))  # 20%閾値
        
        # 合板: 有効在庫率 = 10/100 = 0.1 < 0.2 → 該当
        # 鋼管: 有効在庫率 = 50/100 = 0.5 > 0.2 → 非該当
        assert len(low_stock) == 1
        assert low_stock[0]['material_name'] == "合板"
