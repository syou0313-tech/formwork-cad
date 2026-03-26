"""
再計算APIの検証テスト
POST /estimations/recalculate 相当の動作をテスト
"""

import sys
import os
import unittest
from unittest.mock import MagicMock
import asyncio

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

# Mock dependencies
sys.modules["pytesseract"] = MagicMock()
sys.modules["pdf2image"] = MagicMock()

class TestRecalculationAPI(unittest.TestCase):
    
    def test_recalculate_logic(self):
        """設定変更による再計算ロジックの検証"""
        from app.api.estimation import recalculate_estimation
        from app.schemas import (
            RecalculationRequest, ScaleInfo, RoomDefinition, 
            Point2D, MLITComplianceSettings, FormworkSettings
        )
        
        # 1. テストデータ作成
        # 10m x 10m の部屋 (周長40m, 高さ3m) -> 壁面積120m2
        room = RoomDefinition(
            id="test-room",
            name="Test Room",
            category="other",
            polygon_vertices=[
                Point2D(x=0, y=0),
                Point2D(x=10, y=0),
                Point2D(x=10, y=10),
                Point2D(x=0, y=10)
            ],
            ceiling_height=3.0
        )
        scale = ScaleInfo(raw_text="1/1", pixels_per_meter=1.0) # 1px = 1m for simplicity
        
        # 2. リクエスト作成 (デフォルト設定)
        req = RecalculationRequest(
            scale_info=scale,
            rooms=[room],
            features=[],
            formwork_settings=FormworkSettings(
                reuse_count=3,
                ceiling_height_override=None
            )
        )
        
        # 3. 実行 (Async function calls require loop or run)
        result1 = asyncio.run(recalculate_estimation(req, db=MagicMock()))
        
        print(f"\n📊 Test 1 (Default): 3回転用")
        print(f"   MLIT Compliant Area: {result1.mlit_compliance.mlit_compliant_area} m2")
        print(f"   Formwork Cost: ¥{result1.formwork_cost.total_cost:,.0f}")
        
        # 4. リクエスト作成 (設定変更: 転用なし=1回, 高さ変更=7m -> システム支保工)
        req2 = RecalculationRequest(
            scale_info=scale,
            rooms=[room],
            features=[],
            formwork_settings=FormworkSettings(
                reuse_count=1,
                ceiling_height_override=7.0,
                formwork_type="slab"  # Slabなら支保工がつく
            )
        )
        
        result2 = asyncio.run(recalculate_estimation(req2, db=MagicMock()))
        
        print(f"📊 Test 2 (Modified): Slab, 1回転用, 高さ7m(システム支保工)")
        print(f"   MLIT Compliant Area: {result2.mlit_compliance.mlit_compliant_area} m2")
        print(f"   Formwork Cost: ¥{result2.formwork_cost.total_cost:,.0f}")
        
        # 5. 検証
        # 転用3回 -> 1回 なので単価は上がるはず
        # 壁面積は同じ
        self.assertEqual(result1.mlit_compliance.mlit_compliant_area, 120.0)
        self.assertEqual(result2.mlit_compliance.mlit_compliant_area, 120.0)
        
        self.assertTrue(result2.formwork_cost.total_cost > result1.formwork_cost.total_cost)
        self.assertEqual(result2.formwork_cost.support_type, "system") # 7m > 6.0m
        self.assertEqual(result1.formwork_cost.support_type, "none")   # Wall default usually none logic, but ch=3m -> pipe if slab/beam. Wait, formwork_type defaults to "wall".
        
        # Wall doesn't use support in logic?
        # formwork_calculator logic: 
        # if formwork_type in ["slab", "beam"]: determine support type
        # else: support_type = "none" (in return object construction logic, it sets logic based on type)
        # However, result2 override height=7m.
        # If formwork_type="wall", support_premium is 0.
        # But depreciation (reuse=1) is massive.
        
        print("✅ 再計算ロジック検証完了: 設定変更がコストに反映されました")

if __name__ == "__main__":
    unittest.main()
