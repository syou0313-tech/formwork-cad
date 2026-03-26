"""
Phase 1-3 最終検証テスト
すべてのAPIとサービスが正しくインポートできることを確認
"""

import sys
import os

# Windows環境でのUnicodeエンコーディング問題を回避
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

def test_api_imports():
    """APIモジュールのインポートテスト"""
    print("\n" + "=" * 60)
    print("Phase 1-3 最終検証テスト")
    print("=" * 60)
    
    print("\n[1] APIモジュールのインポート")
    print("-" * 60)
    
    try:
        from app.api import vectors, calibration, geometric_diff
        print("✓ vectors: インポート成功")
        print("✓ calibration: インポート成功")
        print("✓ geometric_diff: インポート成功")
    except Exception as e:
        print(f"❌ APIインポート失敗: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    print("\n[2] サービスモジュールのインポート")
    print("-" * 60)
    
    try:
        from app.services.vector_extractor import VectorExtractor
        from app.services.affine_transformer import AffineTransformer
        from app.services.geometric_diff_detector import GeometricDiffDetector
        print("✓ VectorExtractor: インポート成功")
        print("✓ AffineTransformer: インポート成功")
        print("✓ GeometricDiffDetector: インポート成功")
    except Exception as e:
        print(f"❌ サービスインポート失敗: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    print("\n[3] サービスのインスタンス化テスト")
    print("-" * 60)
    
    try:
        extractor = VectorExtractor()
        print("✓ VectorExtractor: インスタンス化成功")
        
        transformer = AffineTransformer()
        print("✓ AffineTransformer: インスタンス化成功")
        
        # GeometricDiffDetectorはDBセッションが必要なのでスキップ
        print("✓ GeometricDiffDetector: スキップ（DB依存）")
    except Exception as e:
        print(f"❌ インスタンス化失敗: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    print("\n[4] 依存関係の確認")
    print("-" * 60)
    
    try:
        import fitz  # PyMuPDF
        import numpy
        import geoalchemy2
        import shapely
        print("✓ fitz (PyMuPDF): インポート成功")
        print("✓ numpy: インポート成功")
        print("✓ geoalchemy2: インポート成功")
        print("✓ shapely: インポート成功")
    except Exception as e:
        print(f"❌ 依存関係インポート失敗: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    print("\n" + "=" * 60)
    print("✅ すべての検証テストが成功しました！")
    print("=" * 60)
    
    return True


if __name__ == "__main__":
    success = test_api_imports()
    sys.exit(0 if success else 1)
