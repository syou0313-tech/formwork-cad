"""
在庫管理エンジン

材料の在庫引当・解放・不足アラートを管理
"""
from decimal import Decimal
from typing import Optional, List, Dict, Any
from datetime import datetime
import logging
from sqlalchemy.orm import Session
from src.db.models import Material, Estimation, EstimationItem

logger = logging.getLogger(__name__)


class InventoryManager:
    """在庫管理エンジン"""
    
    def __init__(self, db: Session):
        """
        初期化
        
        Args:
            db: データベースセッション
        """
        self.db = db
        self.logger = logger
    
    def get_available_quantity(self, material_id: int) -> Decimal:
        """
        有効在庫数を取得
        
        有効在庫 = 在庫数 - 引当済数量
        
        Args:
            material_id: 材料ID
        
        Returns:
            有効在庫数
        """
        material = self.db.query(Material).filter(
            Material.id == material_id
        ).first()
        
        if not material:
            raise ValueError(f"Material not found: {material_id}")
        
        stock = material.stock_quantity or Decimal('0')
        reserved = material.reserved_quantity or Decimal('0')
        
        available = stock - reserved
        
        return available.quantize(Decimal('0.01'))
    
    def reserve_material(
        self,
        material_id: int,
        quantity: Decimal,
        estimation_id: int,
        notes: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        材料を引き当てる
        
        Args:
            material_id: 材料ID
            quantity: 引当数量
            estimation_id: 積算データID
            notes: 備考
        
        Returns:
            {
                'success': bool,
                'material_id': int,
                'quantity': Decimal,
                'available_before': Decimal,
                'available_after': Decimal,
                'shortage': Decimal (不足数量、不足がない場合は0)
            }
        
        Raises:
            ValueError: 材料が見つからない場合
        """
        material = self.db.query(Material).filter(
            Material.id == material_id
        ).first()
        
        if not material:
            raise ValueError(f"Material not found: {material_id}")
        
        # 引当前の有効在庫
        available_before = self.get_available_quantity(material_id)
        
        # 不足数量を計算
        shortage = Decimal('0')
        if available_before < quantity:
            shortage = quantity - available_before
            self.logger.warning(
                f"在庫不足: {material.name} "
                f"必要数量={quantity}, 有効在庫={available_before}, "
                f"不足={shortage}"
            )
            # 不足アラートを送信
            self._send_shortage_alert(material, shortage)
        
        # 引当実行 (不足していても引当は実行)
        current_reserved = material.reserved_quantity or Decimal('0')
        material.reserved_quantity = current_reserved + quantity
        
        self.db.add(material)
        self.db.commit()
        self.db.refresh(material)
        
        # 引当後の有効在庫
        available_after = self.get_available_quantity(material_id)
        
        # ログ記録
        self.logger.info(
            f"在庫引当: {material.name} "
            f"{quantity}{material.unit} (積算ID={estimation_id})"
        )
        
        return {
            'success': shortage == 0,
            'material_id': material_id,
            'quantity': quantity,
            'available_before': available_before,
            'available_after': available_after,
            'shortage': shortage
        }
    
    def release_material(
        self,
        material_id: int,
        quantity: Decimal,
        estimation_id: int
    ) -> Dict[str, Any]:
        """
        材料引当を解放
        
        Args:
            material_id: 材料ID
            quantity: 解放数量
            estimation_id: 積算データID
        
        Returns:
            {
                'success': bool,
                'material_id': int,
                'quantity': Decimal,
                'available_before': Decimal,
                'available_after': Decimal
            }
        """
        material = self.db.query(Material).filter(
            Material.id == material_id
        ).first()
        
        if not material:
            raise ValueError(f"Material not found: {material_id}")
        
        # 解放前の有効在庫
        available_before = self.get_available_quantity(material_id)
        
        # 解放実行
        current_reserved = material.reserved_quantity or Decimal('0')
        new_reserved = current_reserved - quantity
        
        # 引当数量が負にならないようにする
        if new_reserved < 0:
            self.logger.warning(
                f"引当数量が負になります: {material.name} "
                f"現在の引当={current_reserved}, 解放数量={quantity}"
            )
            new_reserved = Decimal('0')
        
        material.reserved_quantity = new_reserved
        
        self.db.add(material)
        self.db.commit()
        self.db.refresh(material)
        
        # 解放後の有効在庫
        available_after = self.get_available_quantity(material_id)
        
        # ログ記録
        self.logger.info(
            f"在庫解放: {material.name} "
            f"{quantity}{material.unit} (積算ID={estimation_id})"
        )
        
        return {
            'success': True,
            'material_id': material_id,
            'quantity': quantity,
            'available_before': available_before,
            'available_after': available_after
        }
    
    def reserve_estimation_materials(
        self,
        estimation_id: int
    ) -> List[Dict[str, Any]]:
        """
        積算データの全材料を引き当てる
        
        Args:
            estimation_id: 積算データID
        
        Returns:
            引当結果のリスト
        """
        # 積算明細から材料を取得
        items = self.db.query(EstimationItem).filter(
            EstimationItem.estimation_id == estimation_id,
            EstimationItem.item_type == 'material',
            EstimationItem.material_id.isnot(None)
        ).all()
        
        results = []
        
        for item in items:
            try:
                result = self.reserve_material(
                    item.material_id,
                    item.quantity,
                    estimation_id,
                    notes=f"積算ID={estimation_id}の引当"
                )
                results.append(result)
            except Exception as e:
                self.logger.error(
                    f"引当エラー: 材料ID={item.material_id}, "
                    f"エラー={str(e)}"
                )
                results.append({
                    'success': False,
                    'material_id': item.material_id,
                    'error': str(e)
                })
        
        return results
    
    def release_estimation_materials(
        self,
        estimation_id: int
    ) -> List[Dict[str, Any]]:
        """
        積算データの全材料引当を解放
        
        Args:
            estimation_id: 積算データID
        
        Returns:
            解放結果のリスト
        """
        # 積算明細から材料を取得
        items = self.db.query(EstimationItem).filter(
            EstimationItem.estimation_id == estimation_id,
            EstimationItem.item_type == 'material',
            EstimationItem.material_id.isnot(None)
        ).all()
        
        results = []
        
        for item in items:
            try:
                result = self.release_material(
                    item.material_id,
                    item.quantity,
                    estimation_id
                )
                results.append(result)
            except Exception as e:
                self.logger.error(
                    f"解放エラー: 材料ID={item.material_id}, "
                    f"エラー={str(e)}"
                )
                results.append({
                    'success': False,
                    'material_id': item.material_id,
                    'error': str(e)
                })
        
        return results
    
    def _send_shortage_alert(
        self,
        material: Material,
        shortage: Decimal
    ):
        """
        在庫不足アラートを送信
        
        Args:
            material: 材料
            shortage: 不足数量
        """
        # 実際の実装では、メール送信やSlack通知などを行う
        # ここではログ出力のみ
        self.logger.warning(
            f"【在庫不足アラート】\n"
            f"材料名: {material.name}\n"
            f"不足数量: {shortage}{material.unit}\n"
            f"現在の在庫: {material.stock_quantity}{material.unit}\n"
            f"引当済: {material.reserved_quantity}{material.unit}\n"
            f"有効在庫: {self.get_available_quantity(material.id)}{material.unit}"
        )
    
    def get_low_stock_materials(
        self,
        threshold_rate: Decimal = Decimal('0.2')
    ) -> List[Dict[str, Any]]:
        """
        在庫が少ない材料を取得
        
        Args:
            threshold_rate: 閾値率 (有効在庫/在庫数がこの値以下の材料を抽出)
        
        Returns:
            在庫が少ない材料のリスト
        """
        materials = self.db.query(Material).filter(
            Material.is_active == True,
            Material.stock_quantity > 0
        ).all()
        
        low_stock = []
        
        for material in materials:
            stock = material.stock_quantity or Decimal('0')
            if stock == 0:
                continue
            
            available = self.get_available_quantity(material.id)
            rate = available / stock
            
            if rate <= threshold_rate:
                low_stock.append({
                    'material_id': material.id,
                    'material_name': material.name,
                    'stock_quantity': stock,
                    'reserved_quantity': material.reserved_quantity or Decimal('0'),
                    'available_quantity': available,
                    'availability_rate': float(rate),
                    'unit': material.unit
                })
        
        return low_stock
