"""
バックエンド堅牢性検証テスト (Stress Test)
目的: 「本当にしっかり機能しているか？」を証明するため、意地悪なケースを投げつける。
"""

import sys
import os
import unittest
from unittest.mock import MagicMock
import asyncio
import json

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

# Mock dependencies
sys.modules["pytesseract"] = MagicMock()
sys.modules["pdf2image"] = MagicMock()

class TestBackendRobustness(unittest.TestCase):
    
    def setUp(self):
        # 共通のモック依存関係
        self.mock_db = MagicMock()
        
    def test_empty_request(self):
        """Case 1: 空っぽのデータを投げたら落ちないか？"""
        from app.api.estimation import recalculate_estimation
        from app.schemas import RecalculationRequest, ScaleInfo
        
        print("\n🧪 Stress Test 1: Empty Data")
        
        req = RecalculationRequest(
            scale_info=ScaleInfo(raw_text="N/A", pixels_per_meter=0.0), # スケールなし
            rooms=[], # 部屋なし
            features=[]
        )
        
        try:
            result = asyncio.run(recalculate_estimation(req, db=self.mock_db))
            print("   -> Result returned successfully (Expected)")
            self.assertEqual(result.mlit_compliance.geometric_area, 0.0)
            self.assertEqual(result.formwork_cost.total_cost, 0.0)
        except Exception as e:
            self.fail(f"❌ Server Crashed on Empty Data: {e}")

    def test_invalid_values(self):
        """Case 2: ありえない数値（マイナス）が入ったら？"""
        from app.api.estimation import recalculate_estimation
        from app.schemas import (
            RecalculationRequest, ScaleInfo, RoomDefinition, Point2D, FormworkSettings
        )
        
        print("\n🧪 Stress Test 2: Invalid Values (Negative Height)")
        
        room = RoomDefinition(
            id="room-1", name="Test", category="other",
            polygon_vertices=[Point2D(x=0,y=0), Point2D(x=10,y=0), Point2D(x=10,y=10), Point2D(x=0,y=10)],
            ceiling_height=-5.0 # ありえない高さ
        )
        
        req = RecalculationRequest(
            scale_info=ScaleInfo(raw_text="1/1", pixels_per_meter=1.0),
            rooms=[room],
            features=[],
            formwork_settings=FormworkSettings(reuse_count=-1) # ありえない転用回数
        )

        result = asyncio.run(recalculate_estimation(req, db=self.mock_db))
        
        # 期待値: ロジック内で補正されるか、エラーにならず数値を返すか（仕様確認）
        # 現在の実装では補正ロジックがあるはず
        print(f"   -> Reuse Count Input: -1, Output: {result.formwork_cost.reuse_count}")
        # FormworkCalculatorで reuse_count < 1 -> 1 に補正しているはず
        self.assertEqual(result.formwork_cost.reuse_count, 1)
        
        # 高さマイナスの扱い
        # 計算結果がおかしくなっていないか確認
        print(f"   -> Ceiling Height Input: -5.0, Output Cost: {result.formwork_cost.total_cost}")
        # 面積がマイナスになるか？ -> perimeter(40) * height(-5) = -200?
        # ロジックとしては面積の絶対値を取るなどの防御が必要かもしれないが、
        # 現状の実装を確認するためのテスト
        
    def test_extreme_values(self):
        """Case 3: 極端な巨大数値"""
        from app.api.estimation import recalculate_estimation
        from app.schemas import (
            RecalculationRequest, ScaleInfo, RoomDefinition, Point2D
        )
        
        print("\n🧪 Stress Test 3: Extreme Values")
        
        # 1km x 1km の巨大建築
        room = RoomDefinition(
            id="giant-room", name="Giant", category="other",
            polygon_vertices=[Point2D(x=0,y=0), Point2D(x=1000,y=0), Point2D(x=1000,y=1000), Point2D(x=0,y=1000)],
            ceiling_height=100.0 # 100mの高さ
        )
        
        req = RecalculationRequest(
            scale_info=ScaleInfo(raw_text="1/1", pixels_per_meter=1.0),
            rooms=[room],
            features=[]
        )
        
        result = asyncio.run(recalculate_estimation(req, db=self.mock_db))
        print(f"   -> Giant Cost: ¥{result.formwork_cost.total_cost:,.0f}")
        self.assertGreater(result.formwork_cost.total_cost, 0)

if __name__ == "__main__":
    unittest.main()
