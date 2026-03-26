import sys
import os
import unittest

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

from app.schemas import Point2D, FeatureDefinition, MLITComplianceSettings
from app.services.mlit_compliance import MLITComplianceEngine
from app.services.formwork_calculator import FormworkCalculator

class TestLogicComprehensive(unittest.TestCase):
    
    def test_shoelace_formula_direction(self):
        """Shoelace公式の検証: 時計回り・反時計回りで同じ面積(正)が出るか"""
        engine = MLITComplianceEngine(MLITComplianceSettings(enabled=True))
        
        # 1x1 の正方形 (面積1.0)
        # 反時計回り
        ccw = [Point2D(x=0,y=0), Point2D(x=1,y=0), Point2D(x=1,y=1), Point2D(x=0,y=1)]
        area_ccw = engine._calculate_polygon_area(ccw)
        
        # 時計回り
        cw = [Point2D(x=0,y=0), Point2D(x=0,y=1), Point2D(x=1,y=1), Point2D(x=1,y=0)]
        area_cw = engine._calculate_polygon_area(cw)
        
        print(f"\n📐 Shoelace Test: CCW={area_ccw}, CW={area_cw}")
        self.assertEqual(area_ccw, 1.0)
        self.assertEqual(area_cw, 1.0)
        
    def test_deduction_boundary(self):
        """MLIT控除ルールの境界値テスト"""
        settings = MLITComplianceSettings(
            enabled=True,
            small_opening_threshold_sqm=0.1,
            opening_threshold_sqm=0.5
        )
        engine = MLITComplianceEngine(settings)
        
        wall_area = 10.0
        
        # Case 1: 0.1㎡ジャスト -> 控除なし
        f1 = FeatureDefinition(id="f1", type="opening", name="Just 0.1", polygon_vertices=[
            Point2D(x=0,y=0), Point2D(x=0.1,y=0), Point2D(x=0.1,y=1.0), Point2D(x=0,y=1.0)
        ]) # 0.1 x 1.0 = 0.1
        
        # Case 2: 0.5㎡ジャスト -> 控除なし
        f2 = FeatureDefinition(id="f2", type="opening", name="Just 0.5", polygon_vertices=[
            Point2D(x=0,y=0), Point2D(x=0.5,y=0), Point2D(x=0.5,y=1.0), Point2D(x=0,y=1.0)
        ]) # 0.5 x 1.0 = 0.5
        
        # Case 3: 0.500001㎡ -> 全額控除
        f3 = FeatureDefinition(id="f3", type="opening", name="Over 0.5", polygon_vertices=[
            Point2D(x=0,y=0), Point2D(x=0.50001,y=0), Point2D(x=0.50001,y=1.0), Point2D(x=0,y=1.0)
        ]) # > 0.5
        
        res, details = engine._apply_opening_deduction_rules(wall_area, [f1, f2, f3])
        
        print(f"📐 MLIT Boundary Test: {len(details)} openings processed")
        for d in details:
            print(f"   - {d.element_name}: Area={d.geometric_area:.5f} -> Deducted={d.deducted_area:.5f}")
            
        # 検証
        # f1: 控除0
        self.assertEqual(details[0].deducted_area, 0.0)
        # f2: 控除0
        self.assertEqual(details[1].deducted_area, 0.0)
        # f3: 全額控除
        self.assertGreater(details[2].deducted_area, 0.5)
        
    def test_cost_calculation_math(self):
        """型枠コスト計算の数学的整合性"""
        calc = FormworkCalculator()
        
        # Case: 転用1回 vs 3回
        cost1 = calc.calculate_formwork_cost(area_sqm=100, ceiling_height_m=3.0, reuse_count=1, formwork_type="wall")
        cost3 = calc.calculate_formwork_cost(area_sqm=100, ceiling_height_m=3.0, reuse_count=3, formwork_type="wall")
        
        # 材料費部分: cost1 は cost3 の3倍になるはず（労務費などは別なので全体としては3倍未満）
        mat1 = cost1.depreciation_cost
        mat3 = cost3.depreciation_cost
        
        print(f"\n💰 Cost Math Test: Reuse 1={mat1:.0f}, Reuse 3={mat3:.0f}")
        # 浮動小数点誤差を考慮して近似比較
        self.assertAlmostEqual(mat1 / 3.0, mat3, delta=1.0)
        
        # Case: マイナス入力への耐性（再確認）
        cost_neg = calc.calculate_formwork_cost(area_sqm=-100, ceiling_height_m=3.0, reuse_count=-5)
        self.assertEqual(cost_neg.area_sqm, 100) # 絶対値か
        self.assertEqual(cost_neg.reuse_count, 1) # 1に補正か
        self.assertGreater(cost_neg.total_cost, 0)
        print(f"💰 Negative Input Test: Passed (Total={cost_neg.total_cost:.0f})")

if __name__ == "__main__":
    unittest.main()
