"""
Phase 3 Part 2 統合テスト

AI再考メカニズムのテスト
"""

import asyncio
from app.services.geometry_validator import GeometryValidator
from app.services.llm_engine import generate_feedback_prompt
from app.schemas.validation_schemas import Contradiction

def test_feedback_prompt_generation():
    """フィードバックプロンプト生成のテスト"""
    print("\n" + "="*60)
    print("Test: フィードバックプロンプト生成")
    print("="*60 + "\n")
    
    # テスト用の矛盾データ
    contradictions = [
        Contradiction(
            type="floating_wall",
            element_id="wall-001",
            message="壁が柱と接続していません",
            severity="high",
            suggestion="壁の端点に柱を追加してください"
        ),
        Contradiction(
            type="floating_beam",
            element_id="beam-001",
            message="梁が柱と接続していません",
            severity="high",
            suggestion="梁の両端に柱を追加してください"
        ),
        Contradiction(
            type="overlapping_members",
            element_id="wall-002",
            message="同じ位置に複数の部材が存在します",
            severity="medium",
            suggestion="重複している部材を削除してください"
        )
    ]
    
    # プロンプト生成
    prompt = generate_feedback_prompt(contradictions)
    
    print("生成されたプロンプト:")
    print("-" * 60)
    print(prompt)
    print("-" * 60)
    
    # 検証
    assert "壁が柱と接続していません" in prompt
    assert "梁が柱と接続していません" in prompt
    assert "重複している部材" in prompt
    
    print("\n✅ テスト成功: フィードバックプロンプトが正しく生成されました\n")
    return True

def test_contradiction_schema():
    """Contradictionスキーマのテスト"""
    print("\n" + "="*60)
    print("Test: Contradictionスキーマ")
    print("="*60 + "\n")
    
    # スキーマのインスタンス化
    contradiction = Contradiction(
        type="floating_wall",
        element_id="test-001",
        message="テストメッセージ",
        severity="high",
        geometry="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))",
        suggestion="テスト提案"
    )
    
    print(f"Type: {contradiction.type}")
    print(f"Element ID: {contradiction.element_id}")
    print(f"Message: {contradiction.message}")
    print(f"Severity: {contradiction.severity}")
    print(f"Geometry: {contradiction.geometry}")
    print(f"Suggestion: {contradiction.suggestion}")
    
    # dict変換
    data = contradiction.dict()
    print(f"\nDict: {data}")
    
    print("\n✅ テスト成功: Contradictionスキーマが正しく動作しました\n")
    return True

def main():
    """メインテスト関数"""
    print("\n" + "="*60)
    print("Phase 3 Part 2: AI再考メカニズム 統合テスト")
    print("="*60)
    
    results = []
    
    # Test 1: Contradictionスキーマ
    results.append(("Contradictionスキーマ", test_contradiction_schema()))
    
    # Test 2: フィードバックプロンプト生成
    results.append(("フィードバックプロンプト生成", test_feedback_prompt_generation()))
    
    # 結果サマリー
    print("\n" + "="*60)
    print("テスト結果サマリー")
    print("="*60)
    
    for name, result in results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status}: {name}")
    
    total = len(results)
    passed = sum(1 for _, r in results if r)
    print(f"\n合計: {passed}/{total} テスト成功")
    
    return passed == total

if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)
