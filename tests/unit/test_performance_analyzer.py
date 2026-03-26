"""
実績データ分析エンジンの単体テスト
"""
import pytest
from decimal import Decimal
from unittest.mock import Mock
from src.services.performance_analyzer import PerformanceAnalyzer
from src.db.models import Project, Estimation, LaborProductivity


class TestPerformanceAnalyzer:
    """PerformanceAnalyzerクラスのテスト"""
    
    def test_analyze_productivity_accuracy(self):
        """歩掛精度分析"""
        db = Mock()
        
        project = Project(id=1, name="テストプロジェクト")
        estimation = Estimation(
            id=1,
            project_id=1,
            material_cost=Decimal('100000'),
            labor_cost=Decimal('50000')
        )
        
        db.query().filter().first.return_value = project
        db.query().filter().all.return_value = [estimation]
        
        analyzer = PerformanceAnalyzer(db)
        result = analyzer.analyze_productivity_accuracy(1)
        
        assert result['project_id'] == 1
        assert 'estimated_man_days' in result
        assert 'actual_man_days' in result
        assert 'variance_rate' in result
        assert 'accuracy_grade' in result
    
    def test_get_productivity_statistics(self):
        """歩掛統計情報取得"""
        db = Mock()
        
        productivities = [
            LaborProductivity(id=1, productivity=Decimal('0.5'), is_active=True)
        ]
        
        db.query().filter().all.return_value = productivities
        
        analyzer = PerformanceAnalyzer(db)
        result = analyzer.get_productivity_statistics()
        
        assert result['count'] == 1
        assert result['average'] == Decimal('0.5000')
