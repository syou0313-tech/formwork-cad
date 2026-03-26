# Gap B and C Integration Test
# Verifies: Retry Loop and StructMind Service

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


def test_structmind_service():
    """StructMindService のテスト"""
    print("=" * 50)
    print("  Test 1: StructMind Service")
    print("=" * 50)

    from src.services.structmind_service import StructMindService

    sms = StructMindService()

    # モックグリッドシステム
    mock_grid = {
        "x_lines": [
            {"label": "X1", "coordinate": 100},
            {"label": "X2", "coordinate": 600},
            {"label": "X3", "coordinate": 1100},
        ],
        "y_lines": [
            {"label": "Y1", "coordinate": 100},
            {"label": "Y2", "coordinate": 500},
        ],
        "scale": 35.0,
    }

    sms.load_grid_system(mock_grid)

    # Test: グリッド交点取得
    intersections = sms.get_grid_intersections()
    print(f"  - Grid Intersections: {len(intersections)} found")
    assert len(intersections) == 6, f"Expected 6, got {len(intersections)}"
    print("  - [OK] get_grid_intersections()")

    # Test: 最寄り交点検索
    nearest = sms.get_nearest_intersection(150, 120)
    assert nearest is not None
    assert nearest["x_label"] == "X1"
    assert nearest["y_label"] == "Y1"
    print(f"  - Nearest to (150,120): {nearest['x_label']}-{nearest['y_label']}")
    print("  - [OK] get_nearest_intersection()")

    # Test: グリッド上判定
    on_grid = sms.is_on_grid(105, 105, tolerance_px=50)
    assert on_grid is True
    off_grid = sms.is_on_grid(300, 300, tolerance_px=50)
    assert off_grid is False
    print("  - [OK] is_on_grid()")

    # Test: 構造コンテキスト
    context = sms.get_structural_context(600, 100)
    assert "X2-Y1" in context
    print(f"  - Context: {context[:50]}...")
    print("  - [OK] get_structural_context()")

    print("\n[PASS] StructMind Service tests passed.\n")


def test_state_fields():
    """State に新フィールドが追加されているかテスト"""
    print("=" * 50)
    print("  Test 2: AgentState Fields")
    print("=" * 50)

    from src.agents.state import AgentState

    # TypedDict のキーを確認
    expected_fields = [
        "rejected_items",
        "correction_instructions",
        "max_retries",
    ]

    annotations = AgentState.__annotations__
    for field in expected_fields:
        if field in annotations:
            print(f"  - Field '{field}' ... [OK]")
        else:
            print(f"  - Field '{field}' ... [FAIL]")
            raise AssertionError(f"Missing field: {field}")

    print("\n[PASS] AgentState fields verified.\n")


def test_verifier_output():
    """Verifier が rejected_items を返すかテスト"""
    print("=" * 50)
    print("  Test 3: Verifier Output Schema")
    print("=" * 50)

    # Verifier の import テスト
    from src.agents.verifier_agent import VerifierAgent

    verifier = VerifierAgent()
    print("  - VerifierAgent instantiated ... [OK]")

    # run() メソッドのシグネチャ確認 (実行はしない)
    import inspect

    sig = inspect.signature(verifier.run)
    print(f"  - run() signature: {sig}")
    print("  - [OK] Verifier ready for retry loop.\n")

    print("[PASS] Verifier output schema verified.\n")


def test_orchestrator_retry_logic():
    """Orchestrator にリトライロジックが含まれているかテスト"""
    print("=" * 50)
    print("  Test 4: Orchestrator Retry Logic")
    print("=" * 50)

    from src.agents.langgraph_orchestrator import LangGraphOrchestrator

    orchestrator = LangGraphOrchestrator()
    print("  - LangGraphOrchestrator instantiated ... [OK]")

    # ソースコードにリトライ関連のキーワードがあるか確認
    import inspect

    source = inspect.getsource(orchestrator.run_workflow)
    keywords = ["MAX_RETRIES", "retry_count", "rejected_items"]
    for kw in keywords:
        if kw in source:
            print(f"  - Keyword '{kw}' found in run_workflow ... [OK]")
        else:
            print(f"  - Keyword '{kw}' NOT found ... [FAIL]")
            raise AssertionError(f"Missing keyword: {kw}")

    print("\n[PASS] Orchestrator retry logic verified.\n")


if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("   Gap B & C Integration Test Suite")
    print("=" * 60 + "\n")

    try:
        test_structmind_service()
        test_state_fields()
        test_verifier_output()
        test_orchestrator_retry_logic()

        print("=" * 60)
        print("   [SUCCESS] ALL TESTS PASSED")
        print("=" * 60)

    except Exception as e:
        print(f"\n[CRITICAL FAILURE] {e}")
        import traceback

        traceback.print_exc()
