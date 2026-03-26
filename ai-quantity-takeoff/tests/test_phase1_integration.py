"""
Phase 1統合テスト: 仕様書抽出API

仕様書抽出サービスとAPIエンドポイントの統合テスト
"""

import requests
import json

# APIベースURL
API_BASE = "http://localhost:8085"

def test_spec_extractor():
    """仕様書抽出サービスの単体テスト"""
    print("=" * 60)
    print("Test 1: 仕様書抽出サービス（単体テスト）")
    print("=" * 60)
    
    from app.services.spec_extractor import SpecificationExtractor
    
    extractor = SpecificationExtractor()
    
    # テストテキスト
    test_cases = [
        {
            "text": "型枠工事は普通合板型枠とする。",
            "expected_type": "普通合板"
        },
        {
            "text": "化粧型枠を使用すること。",
            "expected_type": "化粧"
        },
        {
            "text": "コンクリート打放し仕上げ（B種）とする。",
            "expected_type": "打放し"
        }
    ]
    
    for i, case in enumerate(test_cases, 1):
        formwork_type, confidence = extractor.extract_formwork_type(case["text"])
        status = "✅" if formwork_type == case["expected_type"] else "❌"
        print(f"{status} Test Case {i}: {formwork_type} (期待値: {case['expected_type']}, 信頼度: {confidence:.2f})")
    
    print()

def test_api_health():
    """APIヘルスチェック"""
    print("=" * 60)
    print("Test 2: APIヘルスチェック")
    print("=" * 60)
    
    try:
        response = requests.get(f"{API_BASE}/")
        if response.status_code == 200:
            print("✅ API is running")
            print(f"   Response: {response.json()}")
        else:
            print(f"❌ API returned status code: {response.status_code}")
    except Exception as e:
        print(f"❌ API connection failed: {e}")
    
    print()

def test_page_classifier():
    """ページ分類機能のテスト"""
    print("=" * 60)
    print("Test 3: ページ分類機能")
    print("=" * 60)
    
    from app.services.page_classifier import is_formwork_specification
    
    test_texts = [
        ("型枠は普通合板とする。", True),
        ("化粧型枠を使用すること。", True),
        ("打放し仕上げとする。", True),
        ("これは普通のテキストです。", False)
    ]
    
    for text, expected in test_texts:
        result = is_formwork_specification(text)
        status = "✅" if result == expected else "❌"
        print(f"{status} '{text[:20]}...' -> {result} (期待値: {expected})")
    
    print()

def main():
    """統合テストのメイン関数"""
    print("\n" + "=" * 60)
    print("Phase 1 統合テスト: 仕様書抽出API")
    print("=" * 60 + "\n")
    
    # Test 1: 仕様書抽出サービス
    test_spec_extractor()
    
    # Test 2: APIヘルスチェック
    test_api_health()
    
    # Test 3: ページ分類機能
    test_page_classifier()
    
    print("=" * 60)
    print("テスト完了")
    print("=" * 60)

if __name__ == "__main__":
    main()
