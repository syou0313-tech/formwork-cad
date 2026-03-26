"""
システム統合検証テスト
AI分析（llm_engine）と計算ロジック（mlit/formwork）の接続を確認する
"""

import sys
import os
import unittest
from unittest.mock import patch, MagicMock

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

# Mock missing dependencies
sys.modules["pytesseract"] = MagicMock()
sys.modules["pdf2image"] = MagicMock()

class TestSystemIntegration(unittest.TestCase):
    
    @patch.dict(os.environ, {"USE_MOCK_AI": "true", "GEMINI_API_KEY": "dummy"}, clear=True)
    def test_analyze_image_with_integration(self):
        """AI分析フローに計算ロジックが統合されているかテスト"""
        from app.services.llm_engine import analyze_image_with_gemini
        from app.schemas import DrawingType
        
        print("\n🧪 統合テスト開始: analyze_image_with_gemini (Mock Mode)")
        
        # タイルとして存在するダミー画像パス（存在しなくてもMockなのでOKだが、ファイルオープン等で落ちないように注意）
        # Mockモードでもclassify_page_typeやconvert_from_pathが呼ばれる可能性があるため、
        # 既存のテスト用PDFなどがあればそれを使う、なければ例外処理を確認
        
        # classify_page_typeをモック化してファイルアクセスを回避
        with patch('app.services.page_classifier.classify_page_type') as mock_classify:
            mock_classify.return_value = ("DRAWING", {"confidence": 0.99})
            
            # Mockモードのロジックを通過させる
            # analyze_image_with_geminiの内部で os.path.exists などをチェックしている箇所はないか？
            # 実装を見ると、Mockモードでも冒頭で classify_page_type(image_path) を呼んでいる。
            # 引数はダミーでも通るようにモック化が必要。
            
            result = analyze_image_with_gemini("dummy_path.pdf")
            
            # 検証1: MLIT基準が含まれているか
            self.assertIsNotNone(result.mlit_compliance, "❌ MLIT基準結果が含まれていません")
            print(f"✅ MLIT Compliance: {result.mlit_compliance.mlit_compliant_area:.2f} m2")
            
            # 検証2: 型枠コストが含まれているか
            self.assertIsNotNone(result.formwork_cost, "❌ 型枠コスト結果が含まれていません")
            print(f"✅ Formwork Cost: {result.formwork_cost.total_cost:,.0f} JPY")
            
            # データの中身も軽くチェック
            self.assertTrue(result.mlit_compliance.enabled)
            self.assertEqual(result.formwork_cost.reuse_count, 3)

if __name__ == "__main__":
    unittest.main()
