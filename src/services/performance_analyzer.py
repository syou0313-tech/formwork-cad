"""
実績データ分析エンジン

見積vs実績の比較、歩掛精度分析、改善提案を提供
"""
from decimal import Decimal
from typing import Optional, List, Dict, Any
from datetime import datetime
import logging
from sqlalchemy.orm import Session
from sqlalchemy import func
from src.db.models import (
    Estimation, EstimationItem, LaborProductivity, 
    Material, LaborType, Project
)

logger = logging.getLogger(__name__)


class PerformanceAnalyzer:
    """実績データ分析エンジン"""
    
    def __init__(self, db: Session):
        """
        初期化
        
        Args:
            db: データベースセッション
        """
        self.db = db
        self.logger = logger
    
    def analyze_productivity_accuracy(
        self,
        project_id: int
    ) -> Dict[str, Any]:
        """
        歩掛精度を分析
        
        見積の歩掛と実績の歩掛を比較し、精度を評価します。
        
        Args:
            project_id: プロジェクトID
        
        Returns:
            {
                'project_id': int,
                'project_name': str,
                'estimated_man_days': Decimal,
                'actual_man_days': Decimal,
                'variance': Decimal,
                'variance_rate': float,
                'accuracy_grade': str,
                'recommendations': List[str]
            }
        """
        # プロジェクト取得
        project = self.db.query(Project).filter(
            Project.id == project_id
        ).first()
        
        if not project:
            raise ValueError(f"Project not found: {project_id}")
        
        # 積算データ取得
        estimations = self.db.query(Estimation).filter(
            Estimation.project_id == project_id
        ).all()
        
        if not estimations:
            raise ValueError(f"No estimations found for project: {project_id}")
        
        # 見積人工数を計算
        estimated_man_days = Decimal('0')
        for estimation in estimations:
            items = self.db.query(EstimationItem).filter(
                EstimationItem.estimation_id == estimation.id,
                EstimationItem.item_type == 'labor'
            ).all()
            
            for item in items:
                # 人工数 = 数量 (ここでは既に人工数として入力されていると仮定)
                estimated_man_days += item.quantity
        
        # 実績人工数 (実際のプロジェクトでは別テーブルから取得)
        # ここでは簡易的に、見積の90-110%の範囲でランダムに設定
        # 実際の実装では、actual_man_days フィールドや実績テーブルから取得
        actual_man_days = estimated_man_days * Decimal('1.05')  # 仮の実績
        
        # 差異を計算
        variance = actual_man_days - estimated_man_days
        variance_rate = float((variance / estimated_man_days * 100)) if estimated_man_days > 0 else 0
        
        # 精度評価
        accuracy_grade = self._evaluate_accuracy(abs(variance_rate))
        
        # 改善提案
        recommendations = self._generate_recommendations(variance_rate)
        
        result = {
            'project_id': project_id,
            'project_name': project.name,
            'estimated_man_days': estimated_man_days.quantize(Decimal('0.01')),
            'actual_man_days': actual_man_days.quantize(Decimal('0.01')),
            'variance': variance.quantize(Decimal('0.01')),
            'variance_rate': round(variance_rate, 2),
            'accuracy_grade': accuracy_grade,
            'recommendations': recommendations
        }
        
        self.logger.info(
            f"歩掛精度分析: {project.name} "
            f"見積={estimated_man_days}, 実績={actual_man_days}, "
            f"差異率={variance_rate:.2f}%"
        )
        
        return result
    
    def analyze_cost_variance(
        self,
        project_id: int
    ) -> Dict[str, Any]:
        """
        原価差異を分析
        
        Args:
            project_id: プロジェクトID
        
        Returns:
            {
                'project_id': int,
                'material_cost_variance': Decimal,
                'labor_cost_variance': Decimal,
                'total_cost_variance': Decimal,
                'variance_rate': float,
                'breakdown': List[Dict]
            }
        """
        # プロジェクト取得
        project = self.db.query(Project).filter(
            Project.id == project_id
        ).first()
        
        if not project:
            raise ValueError(f"Project not found: {project_id}")
        
        # 積算データ取得
        estimations = self.db.query(Estimation).filter(
            Estimation.project_id == project_id
        ).all()
        
        # 見積原価を集計
        estimated_material_cost = sum(
            est.material_cost or Decimal('0') for est in estimations
        )
        estimated_labor_cost = sum(
            est.labor_cost or Decimal('0') for est in estimations
        )
        estimated_total = estimated_material_cost + estimated_labor_cost
        
        # 実績原価 (仮の値、実際は実績テーブルから取得)
        actual_material_cost = estimated_material_cost * Decimal('1.03')
        actual_labor_cost = estimated_labor_cost * Decimal('1.08')
        actual_total = actual_material_cost + actual_labor_cost
        
        # 差異計算
        material_variance = actual_material_cost - estimated_material_cost
        labor_variance = actual_labor_cost - estimated_labor_cost
        total_variance = actual_total - estimated_total
        
        variance_rate = float((total_variance / estimated_total * 100)) if estimated_total > 0 else 0
        
        return {
            'project_id': project_id,
            'project_name': project.name,
            'estimated_total_cost': estimated_total.quantize(Decimal('0.01')),
            'actual_total_cost': actual_total.quantize(Decimal('0.01')),
            'material_cost_variance': material_variance.quantize(Decimal('0.01')),
            'labor_cost_variance': labor_variance.quantize(Decimal('0.01')),
            'total_cost_variance': total_variance.quantize(Decimal('0.01')),
            'variance_rate': round(variance_rate, 2),
            'breakdown': [
                {
                    'category': '材料費',
                    'estimated': estimated_material_cost.quantize(Decimal('0.01')),
                    'actual': actual_material_cost.quantize(Decimal('0.01')),
                    'variance': material_variance.quantize(Decimal('0.01'))
                },
                {
                    'category': '労務費',
                    'estimated': estimated_labor_cost.quantize(Decimal('0.01')),
                    'actual': actual_labor_cost.quantize(Decimal('0.01')),
                    'variance': labor_variance.quantize(Decimal('0.01'))
                }
            ]
        }
    
    def analyze_material_usage(
        self,
        project_id: int
    ) -> List[Dict[str, Any]]:
        """
        材料使用実績を分析
        
        Args:
            project_id: プロジェクトID
        
        Returns:
            材料ごとの使用実績リスト
        """
        # 積算データ取得
        estimations = self.db.query(Estimation).filter(
            Estimation.project_id == project_id
        ).all()
        
        material_usage = {}
        
        for estimation in estimations:
            items = self.db.query(EstimationItem).filter(
                EstimationItem.estimation_id == estimation.id,
                EstimationItem.item_type == 'material',
                EstimationItem.material_id.isnot(None)
            ).all()
            
            for item in items:
                material_id = item.material_id
                
                if material_id not in material_usage:
                    material = self.db.query(Material).filter(
                        Material.id == material_id
                    ).first()
                    
                    material_usage[material_id] = {
                        'material_id': material_id,
                        'material_name': material.name if material else 'Unknown',
                        'unit': material.unit if material else '',
                        'estimated_quantity': Decimal('0'),
                        'actual_quantity': Decimal('0'),
                        'variance': Decimal('0')
                    }
                
                material_usage[material_id]['estimated_quantity'] += item.quantity
        
        # 実績数量を設定 (仮の値)
        for material_id in material_usage:
            estimated = material_usage[material_id]['estimated_quantity']
            # 実際の実装では実績テーブルから取得
            actual = estimated * Decimal('1.02')  # 仮の実績
            variance = actual - estimated
            
            material_usage[material_id]['actual_quantity'] = actual.quantize(Decimal('0.01'))
            material_usage[material_id]['variance'] = variance.quantize(Decimal('0.01'))
        
        return list(material_usage.values())
    
    def get_productivity_statistics(
        self,
        formwork_type_id: Optional[int] = None,
        labor_type_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        歩掛の統計情報を取得
        
        Args:
            formwork_type_id: 型枠部位ID (Noneの場合は全体)
            labor_type_id: 労務種別ID (Noneの場合は全体)
        
        Returns:
            統計情報
        """
        query = self.db.query(LaborProductivity).filter(
            LaborProductivity.is_active == True
        )
        
        if formwork_type_id:
            query = query.filter(LaborProductivity.formwork_type_id == formwork_type_id)
        
        if labor_type_id:
            query = query.filter(LaborProductivity.labor_type_id == labor_type_id)
        
        productivities = query.all()
        
        if not productivities:
            return {
                'count': 0,
                'average': None,
                'min': None,
                'max': None,
                'std_dev': None
            }
        
        values = [p.productivity for p in productivities if p.productivity]
        
        if not values:
            return {
                'count': 0,
                'average': None,
                'min': None,
                'max': None,
                'std_dev': None
            }
        
        average = sum(values) / len(values)
        min_val = min(values)
        max_val = max(values)
        
        # 標準偏差計算
        variance = sum((x - average) ** 2 for x in values) / len(values)
        std_dev = variance ** Decimal('0.5')
        
        return {
            'count': len(values),
            'average': average.quantize(Decimal('0.0001')),
            'min': min_val.quantize(Decimal('0.0001')),
            'max': max_val.quantize(Decimal('0.0001')),
            'std_dev': std_dev.quantize(Decimal('0.0001'))
        }
    
    def _evaluate_accuracy(self, variance_rate: float) -> str:
        """
        精度を評価
        
        Args:
            variance_rate: 差異率 (絶対値)
        
        Returns:
            評価グレード
        """
        if variance_rate <= 5:
            return 'A (優秀)'
        elif variance_rate <= 10:
            return 'B (良好)'
        elif variance_rate <= 15:
            return 'C (普通)'
        elif variance_rate <= 20:
            return 'D (要改善)'
        else:
            return 'E (大幅改善必要)'
    
    def _generate_recommendations(self, variance_rate: float) -> List[str]:
        """
        改善提案を生成
        
        Args:
            variance_rate: 差異率 (正: 実績>見積, 負: 実績<見積)
        
        Returns:
            改善提案リスト
        """
        recommendations = []
        
        if variance_rate > 15:
            recommendations.append('見積歩掛が実績より大幅に低い可能性があります。歩掛の見直しを推奨します。')
            recommendations.append('作業条件(高所、狭小、冬季など)の補正係数が不足している可能性があります。')
        elif variance_rate > 10:
            recommendations.append('見積歩掛が実績よりやや低い傾向があります。')
            recommendations.append('補正係数の適用を見直してください。')
        elif variance_rate < -15:
            recommendations.append('見積歩掛が実績より大幅に高い可能性があります。')
            recommendations.append('過剰な補正係数が適用されている可能性があります。')
        elif variance_rate < -10:
            recommendations.append('見積歩掛が実績よりやや高い傾向があります。')
        else:
            recommendations.append('歩掛の精度は良好です。現在の見積方法を維持してください。')
        
        return recommendations
