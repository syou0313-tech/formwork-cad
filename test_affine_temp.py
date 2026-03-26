"""
AffineTransformerサービスの検証テスト
"""

import sys
import os

# Windows環境でのUnicodeエンコーディング問題を回避
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# プロジェクトルートをパスに追加
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.services.affine_transformer import AffineTransformer
import numpy as np


def test_affine_transformer():
    """AffineTransformerの基本機能をテスト"""
    
    print("=" * 60)
    print("AffineTransformer 検証テスト")
    print("=" * 60)
    
    # テストデータ: 4点の対応関係
    # ピクセル座標（画面上の点）
    src_points = [
        (100.0, 100.0),  # 左上
        (500.0, 100.0),  # 右上
        (500.0, 400.0),  # 右下
        (100.0, 400.0)   # 左下
    ]
    
    # 実寸mm座標（図面上の実際の座標）
    # 例: 10m x 7.5m の矩形
    dst_points = [
        (0.0, 0.0),        # 左上
        (10000.0, 0.0),    # 右上
        (10000.0, 7500.0), # 右下
        (0.0, 7500.0)      # 左下
    ]
    
    # テスト1: アフィン行列の推定
    print("\n[テスト1] アフィン行列の推定")
    print("-" * 60)
    
    transformer = AffineTransformer()
    result = transformer.estimate_transform(src_points, dst_points)
    
    print(f"✓ 変換行列:")
    print(f"  {result['matrix'][0]}")
    print(f"  {result['matrix'][1]}")
    print(f"✓ 残差の二乗和: {result['residuals']:.6f}")
    print(f"✓ RMSE: {result['rmse']:.6f} mm")
    print(f"✓ 最大誤差: {result['max_error']:.6f} mm")
    
    # 精度チェック: RMSEが5mm以内であることを確認
    assert result['rmse'] < 5.0, f"RMSE が大きすぎます: {result['rmse']:.2f} mm"
    print("✓ 精度チェック: RMSE < 5mm ✅")
    
    # テスト2: 点変換
    print("\n[テスト2] 点変換")
    print("-" * 60)
    
    test_point = (300.0, 250.0)  # ピクセル座標
    transformed = transformer.transform_point(test_point)
    
    print(f"✓ 入力: {test_point}")
    print(f"✓ 出力: ({transformed[0]:.2f}, {transformed[1]:.2f}) mm")
    
    # 期待値: (300-100)/(500-100) * 10000 = 5000, (250-100)/(400-100) * 7500 = 3750
    expected_x = 5000.0
    expected_y = 3750.0
    error_x = abs(transformed[0] - expected_x)
    error_y = abs(transformed[1] - expected_y)
    
    print(f"✓ 期待値: ({expected_x:.2f}, {expected_y:.2f}) mm")
    print(f"✓ 誤差: ({error_x:.2f}, {error_y:.2f}) mm")
    
    assert error_x < 10.0 and error_y < 10.0, f"変換誤差が大きすぎます"
    print("✓ 変換精度チェック: 誤差 < 10mm ✅")
    
    # テスト3: 複数点の一括変換
    print("\n[テスト3] 複数点の一括変換")
    print("-" * 60)
    
    test_points = [
        (100.0, 100.0),
        (300.0, 250.0),
        (500.0, 400.0)
    ]
    
    transformed_points = transformer.transform_points(test_points)
    
    for i, (src, dst) in enumerate(zip(test_points, transformed_points)):
        print(f"✓ 点{i+1}: {src} → ({dst[0]:.2f}, {dst[1]:.2f}) mm")
    
    assert len(transformed_points) == len(test_points), "変換後の点数が一致しません"
    print("✓ 一括変換チェック: OK ✅")
    
    # テスト4: 逆変換
    print("\n[テスト4] 逆変換")
    print("-" * 60)
    
    inv_matrix = transformer.inverse_transform()
    print(f"✓ 逆変換行列:")
    print(f"  {inv_matrix[0]}")
    print(f"  {inv_matrix[1]}")
    
    # 逆変換を適用
    transformer_inv = AffineTransformer()
    transformer_inv.matrix = inv_matrix
    
    # 変換した点を逆変換して元に戻す
    back_transformed = transformer_inv.transform_point(transformed)
    
    print(f"✓ 元の点: {test_point}")
    print(f"✓ 変換後: ({transformed[0]:.2f}, {transformed[1]:.2f}) mm")
    print(f"✓ 逆変換後: ({back_transformed[0]:.2f}, {back_transformed[1]:.2f})")
    
    error = np.linalg.norm(np.array(test_point) - np.array(back_transformed))
    print(f"✓ 往復誤差: {error:.6f} pixel")
    
    assert error < 0.01, f"逆変換の誤差が大きすぎます: {error}"
    print("✓ 逆変換チェック: OK ✅")
    
    # テスト5: JSON変換
    print("\n[テスト5] JSON変換")
    print("-" * 60)
    
    json_str = transformer.matrix_to_json()
    print(f"✓ JSON文字列: {json_str[:100]}...")
    
    # JSON から復元
    transformer_restored = AffineTransformer()
    restored_matrix = transformer_restored.matrix_from_json(json_str)
    
    # 復元した行列で変換
    restored_transformed = transformer_restored.transform_point(test_point)
    
    print(f"✓ 元の変換結果: ({transformed[0]:.2f}, {transformed[1]:.2f}) mm")
    print(f"✓ 復元後の変換結果: ({restored_transformed[0]:.2f}, {restored_transformed[1]:.2f}) mm")
    
    error = np.linalg.norm(np.array(transformed) - np.array(restored_transformed))
    print(f"✓ 復元誤差: {error:.6f} mm")
    
    assert error < 0.01, f"JSON復元の誤差が大きすぎます: {error}"
    print("✓ JSON変換チェック: OK ✅")
    
    print("\n" + "=" * 60)
    print("✅ すべてのテストが成功しました！")
    print("=" * 60)
    
    return True


if __name__ == "__main__":
    try:
        test_affine_transformer()
        print("\n✅ AffineTransformer検証完了")
        sys.exit(0)
    except Exception as e:
        print(f"\n❌ テスト失敗: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
