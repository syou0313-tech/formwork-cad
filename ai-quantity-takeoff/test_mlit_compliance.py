"""
MLIT基準適用エンジンの検証テスト
"""

import sys
import os

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

def test_mlit_compliance_engine():
    """MLIT基準適用エンジンのテスト"""
    print("=" * 60)
    print("テスト: MLIT基準適用エンジン")
    print("=" * 60)
    
    try:
        from app.services.mlit_compliance import MLITComplianceEngine
        from app.schemas import MLITComplianceSettings, FeatureDefinition, Point2D
        
        # テスト1: MLIT基準無効の場合
        print("\n[テスト1] MLIT基準無効")
        settings_disabled = MLITComplianceSettings(enabled=False)
        engine = MLITComplianceEngine(settings_disabled)
        
        result = engine.apply_compliance(wall_area=100.0, openings=[])
        
        assert result.enabled == False
        assert result.geometric_area == 100.0
        assert result.mlit_compliant_area == 100.0
        print("✅ MLIT基準無効時: 幾何学的面積がそのまま返される")
        
        # テスト2: 開口部控除ルール（0.5㎡基準）
        print("\n[テスト2] 開口部控除ルール")
        settings_enabled = MLITComplianceSettings(
            enabled=True,
            opening_threshold_sqm=0.5,
            small_opening_threshold_sqm=0.1
        )
        engine = MLITComplianceEngine(settings_enabled)
        
        # 開口部を作成
        # 小開口部（0.05㎡）: 控除なし
        small_opening = FeatureDefinition(
            id="opening1",
            name="小窓",
            type="opening",
            polygon_vertices=[
                Point2D(x=0, y=0),
                Point2D(x=0.2, y=0),  # 0.2m × 0.25m = 0.05㎡
                Point2D(x=0.2, y=0.25),
                Point2D(x=0, y=0.25)
            ]
        )
        
        # 中開口部（0.3㎡）: 控除なし
        medium_opening = FeatureDefinition(
            id="opening2",
            name="中窓",
            type="opening",
            polygon_vertices=[
                Point2D(x=0, y=0),
                Point2D(x=0.5, y=0),  # 0.5m × 0.6m = 0.3㎡
                Point2D(x=0.5, y=0.6),
                Point2D(x=0, y=0.6)
            ]
        )
        
        # 大開口部（1.0㎡）: 控除あり
        large_opening = FeatureDefinition(
            id="opening3",
            name="大窓",
            type="opening",
            polygon_vertices=[
                Point2D(x=0, y=0),
                Point2D(x=1.0, y=0),  # 1.0m × 1.0m = 1.0㎡
                Point2D(x=1.0, y=1.0),
                Point2D(x=0, y=1.0)
            ]
        )
        
        wall_area = 100.0
        openings = [small_opening, medium_opening, large_opening]
        
        result = engine.apply_compliance(wall_area, openings)
        
        assert result.enabled == True
        assert result.geometric_area == 100.0
        
        # 控除されるのは大開口部（1.0㎡）のみ
        expected_area = 100.0 - 1.0
        assert abs(result.mlit_compliant_area - expected_area) < 0.01
        
        # 控除詳細を確認
        assert len(result.deduction_details) == 3
        
        # 小開口部: 控除なし
        small_detail = next(d for d in result.deduction_details if d.element_id == "opening1")
        assert small_detail.deducted_area == 0.0
        assert "0.1㎡以下" in small_detail.reason
        
        # 中開口部: 控除なし
        medium_detail = next(d for d in result.deduction_details if d.element_id == "opening2")
        assert medium_detail.deducted_area == 0.0
        assert "0.5㎡以下" in medium_detail.reason
        
        # 大開口部: 控除あり
        large_detail = next(d for d in result.deduction_details if d.element_id == "opening3")
        assert abs(large_detail.deducted_area - 1.0) < 0.01
        assert "0.5㎡超" in large_detail.reason
        
        print("✅ 開口部控除ルール: 正常動作")
        print(f"   幾何学的面積: {result.geometric_area}㎡")
        print(f"   MLIT適用後: {result.mlit_compliant_area}㎡")
        print(f"   控除詳細: {len(result.deduction_details)}件")
        
        # テスト3: 端数処理
        print("\n[テスト3] 端数処理")
        settings_rounding = MLITComplianceSettings(
            enabled=True,
            rounding_rule="up",
            rounding_precision=2
        )
        engine = MLITComplianceEngine(settings_rounding)
        
        # 端数のある面積
        result = engine.apply_compliance(wall_area=99.123456, openings=[])
        
        # 切り上げで小数点第2位まで
        assert result.mlit_compliant_area == 99.13
        print("✅ 端数処理（切り上げ）: 99.123456 → 99.13")
        
        return True
        
    except Exception as e:
        print(f"❌ エラー: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    """全テストを実行"""
    print("\n🧪 MLIT基準適用エンジン 検証テスト開始\n")
    
    success = test_mlit_compliance_engine()
    
    print("\n" + "=" * 60)
    print("テスト結果")
    print("=" * 60)
    
    if success:
        print("🎉 全てのテストが成功しました！")
        return 0
    else:
        print("⚠️  テストが失敗しました")
        return 1

if __name__ == "__main__":
    exit(main())
