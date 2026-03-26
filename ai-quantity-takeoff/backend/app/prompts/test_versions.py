"""
プロンプトバージョン管理システムのテスト
"""

import sys
sys.path.insert(0, 'c:/Users/syou/formwork_estimation_system/ai-quantity-takeoff/backend')

from app.prompts import (
    PromptType,
    PromptRegistry,
    get_prompt_registry
)


def test_prompt_registry():
    """プロンプトレジストリのテスト"""
    print("[TEST] プロンプトレジストリのテスト開始...")
    
    # レジストリを取得
    registry = get_prompt_registry()
    print("[OK] レジストリ取得成功")
    
    # プロンプトを登録
    test_prompt = """
    あなたはプロの型枠積算士です。
    図面を分析してください。
    """
    
    pv = registry.register(
        prompt_type=PromptType.DRAWING_CLASSIFICATION,
        version="1.0.0",
        prompt=test_prompt,
        description="初期バージョン",
        author="test"
    )
    print(f"[OK] プロンプト登録成功: version={pv.version}")
    
    # 最新バージョンを取得
    latest = registry.get_latest(PromptType.DRAWING_CLASSIFICATION)
    assert latest is not None, "最新バージョンが取得できません"
    assert latest.version == "1.0.0", f"バージョンが一致しません: {latest.version}"
    print(f"[OK] 最新バージョン取得成功: {latest.version}")
    
    # メトリクスを更新
    latest.add_metric("accuracy", 0.95)
    latest.increment_execution(success=True)
    print(f"[OK] メトリクス更新成功: accuracy={latest.metrics.accuracy}")
    
    # 新しいバージョンを登録
    pv2 = registry.register(
        prompt_type=PromptType.DRAWING_CLASSIFICATION,
        version="1.1.0",
        prompt=test_prompt + "\n改善版",
        description="精度向上版",
        author="test"
    )
    print(f"[OK] 新バージョン登録成功: version={pv2.version}")
    
    # 最新バージョンが更新されたことを確認
    latest2 = registry.get_latest(PromptType.DRAWING_CLASSIFICATION)
    assert latest2.version == "1.1.0", f"最新バージョンが更新されていません: {latest2.version}"
    print(f"[OK] 最新バージョン更新確認: {latest2.version}")
    
    # 旧バージョンが非アクティブになったことを確認
    assert not pv.is_active, "旧バージョンがアクティブのままです"
    print("[OK] 旧バージョン非アクティブ化確認")
    
    # すべてのバージョンを取得
    all_versions = registry.get_all_versions(PromptType.DRAWING_CLASSIFICATION)
    assert len(all_versions) == 2, f"バージョン数が一致しません: {len(all_versions)}"
    print(f"[OK] 全バージョン取得成功: {len(all_versions)}件")
    
    # 辞書形式に変換
    registry_dict = registry.to_dict()
    assert "drawing_classification" in registry_dict, "辞書変換に失敗しました"
    print("[OK] 辞書変換成功")
    
    print("\n[SUCCESS] すべてのテストが成功しました!")
    return True


if __name__ == "__main__":
    try:
        test_prompt_registry()
        print("\n[OK] テスト完了")
        sys.exit(0)
    except Exception as e:
        print(f"\n[ERROR] テスト失敗: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
