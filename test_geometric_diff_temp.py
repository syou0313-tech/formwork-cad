"""
GeometricDiffDetectorサービスの検証テスト
"""

import sys
import os

# Windows環境でのUnicodeエンコーディング問題を回避
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# プロジェクトルートをパスに追加
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.services.geometric_diff_detector import GeometricDiffDetector


def test_geometric_diff_detector():
    """GeometricDiffDetectorの基本機能をテスト"""
    
    print("=" * 60)
    print("GeometricDiffDetector 検証テスト")
    print("=" * 60)
    
    # テスト1: クラスのインスタンス化
    print("\n[テスト1] クラスのインスタンス化")
    print("-" * 60)
    
    # データベースセッションのモック（実際のDBは不要）
    class MockDB:
        async def execute(self, query, params):
            # ダミーレスポンス
            class MockResult:
                def fetchall(self):
                    return []
                def fetchone(self):
                    return None
            return MockResult()
    
    db_mock = MockDB()
    detector = GeometricDiffDetector(db_mock)
    
    print("✓ GeometricDiffDetectorのインスタンス化成功")
    print(f"✓ クラス名: {detector.__class__.__name__}")
    
    # テスト2: メソッドの存在確認
    print("\n[テスト2] メソッドの存在確認")
    print("-" * 60)
    
    required_methods = [
        'detect_differences',
        '_detect_missing',
        '_detect_extra',
        '_detect_misaligned',
        '_detect_matched',
        'get_statistics'
    ]
    
    for method_name in required_methods:
        assert hasattr(detector, method_name), f"メソッド {method_name} が見つかりません"
        print(f"✓ {method_name} メソッド: 存在確認OK")
    
    # テスト3: detect_differences メソッドのシグネチャ確認
    print("\n[テスト3] detect_differences メソッドのシグネチャ確認")
    print("-" * 60)
    
    import inspect
    sig = inspect.signature(detector.detect_differences)
    params = list(sig.parameters.keys())
    
    print(f"✓ パラメータ: {params}")
    
    assert 'drawing_id' in params, "drawing_id パラメータが見つかりません"
    assert 'tolerance_mm' in params, "tolerance_mm パラメータが見つかりません"
    
    # デフォルト値の確認
    default_tolerance = sig.parameters['tolerance_mm'].default
    print(f"✓ tolerance_mm のデフォルト値: {default_tolerance}mm")
    
    assert default_tolerance == 10.0, f"デフォルト値が不正です: {default_tolerance}"
    print("✓ デフォルト値チェック: OK")
    
    # テスト4: get_statistics メソッドのシグネチャ確認
    print("\n[テスト4] get_statistics メソッドのシグネチャ確認")
    print("-" * 60)
    
    sig = inspect.signature(detector.get_statistics)
    params = list(sig.parameters.keys())
    
    print(f"✓ パラメータ: {params}")
    
    assert 'drawing_id' in params, "drawing_id パラメータが見つかりません"
    print("✓ パラメータチェック: OK")
    
    # テスト5: PostGISクエリの構文チェック（簡易）
    print("\n[テスト5] PostGISクエリの構文チェック（簡易）")
    print("-" * 60)
    
    # ソースコードを読み込んで、PostGIS関数の使用を確認
    source_file = 'src/services/geometric_diff_detector.py'
    
    with open(source_file, 'r', encoding='utf-8') as f:
        source_code = f.read()
    
    postgis_functions = [
        'ST_Difference',
        'ST_HausdorffDistance',
        'ST_Buffer',
        'ST_DWithin',
        'ST_SnapToGrid',
        'ST_Union',
        'ST_Length',
        'ST_AsGeoJSON'
    ]
    
    for func in postgis_functions:
        if func in source_code:
            print(f"✓ {func}: 使用確認OK")
        else:
            print(f"⚠ {func}: 使用されていません")
    
    print("\n" + "=" * 60)
    print("✅ すべてのテストが成功しました！")
    print("=" * 60)
    
    return True


if __name__ == "__main__":
    try:
        test_geometric_diff_detector()
        print("\n✅ GeometricDiffDetector検証完了")
        sys.exit(0)
    except Exception as e:
        print(f"\n❌ テスト失敗: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
