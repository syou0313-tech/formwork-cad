"""
Multi-Drawing機能の検証テスト

実装した機能:
1. DrawingType Enum
2. Drawing Type識別
3. 統合ロジック
4. Batch Upload API
"""

import sys
import os

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

def test_drawing_type_enum():
    """DrawingType Enumのテスト"""
    print("=" * 60)
    print("テスト1: DrawingType Enum")
    print("=" * 60)
    
    try:
        from app.schemas import DrawingType
        
        # Enum値の確認
        assert DrawingType.ARCHITECTURAL == "architectural"
        assert DrawingType.STRUCTURAL == "structural"
        assert DrawingType.EQUIPMENT == "equipment"
        assert DrawingType.UNKNOWN == "unknown"
        
        print("✅ DrawingType Enum: 正常に動作")
        return True
    except Exception as e:
        print(f"❌ DrawingType Enum: エラー - {e}")
        import traceback
        traceback.print_exc()
        return False

def test_takeoff_result_schema():
    """TakeoffResultスキーマのテスト"""
    print("\n" + "=" * 60)
    print("テスト2: TakeoffResult with drawing_type")
    print("=" * 60)
    
    try:
        from app.schemas import TakeoffResult, ScaleInfo, DrawingType
        
        # モックデータ
        result = TakeoffResult(
            scale_info=ScaleInfo(raw_text="1/100", pixels_per_meter=100.0),
            rooms=[],
            features=[],
            metadata={},
            drawing_type=DrawingType.ARCHITECTURAL
        )
        
        assert result.drawing_type == DrawingType.ARCHITECTURAL
        
        print("✅ TakeoffResult: drawing_typeフィールドが正常に動作")
        return True
    except Exception as e:
        print(f"❌ TakeoffResult: エラー - {e}")
        import traceback
        traceback.print_exc()
        return False

def test_drawing_integrator():
    """DrawingIntegratorのテスト"""
    print("\n" + "=" * 60)
    print("テスト3: DrawingIntegrator")
    print("=" * 60)
    
    try:
        from app.services.drawing_integrator import DrawingIntegrator
        from app.schemas import TakeoffResult, ScaleInfo, RoomDefinition, FeatureDefinition, Point2D, DrawingType
        
        integrator = DrawingIntegrator()
        
        # 意匠図のモックデータ
        arch_result = TakeoffResult(
            scale_info=ScaleInfo(raw_text="1/100", pixels_per_meter=100.0),
            rooms=[
                RoomDefinition(
                    id="room1",
                    name="リビング",
                    category="living",
                    polygon_vertices=[Point2D(x=0, y=0), Point2D(x=100, y=0), Point2D(x=100, y=100), Point2D(x=0, y=100)]
                )
            ],
            features=[],
            metadata={},
            drawing_type=DrawingType.ARCHITECTURAL
        )
        
        # 構造図のモックデータ
        struct_result = TakeoffResult(
            scale_info=ScaleInfo(raw_text="1/100", pixels_per_meter=100.0),
            rooms=[],
            features=[
                FeatureDefinition(
                    id="column1",
                    name="柱C1",
                    type="column",
                    polygon_vertices=[Point2D(x=50, y=50), Point2D(x=60, y=50), Point2D(x=60, y=60), Point2D(x=50, y=60)]
                )
            ],
            metadata={},
            drawing_type=DrawingType.STRUCTURAL
        )
        
        # 統合
        integrated = integrator.integrate([arch_result, struct_result])
        
        # 検証
        assert integrated is not None, "統合結果がNone"
        assert len(integrated.rooms) == 1, f"部屋数が不正: {len(integrated.rooms)}"
        assert len(integrated.features) == 1, f"構造要素数が不正: {len(integrated.features)}"
        assert integrated.metadata.get("integrated") == True, "統合フラグが設定されていない"
        assert integrated.drawing_type == DrawingType.ARCHITECTURAL, "drawing_typeが不正"
        
        print("✅ DrawingIntegrator: 統合ロジックが正常に動作")
        print(f"   部屋数: {len(integrated.rooms)}")
        print(f"   構造要素数: {len(integrated.features)}")
        return True
    except Exception as e:
        print(f"❌ DrawingIntegrator: エラー - {e}")
        import traceback
        traceback.print_exc()
        return False

def test_api_import():
    """API エンドポイントのインポートテスト"""
    print("\n" + "=" * 60)
    print("テスト4: API Endpoint Import")
    print("=" * 60)
    
    try:
        from app.api import projects
        
        # batch_upload_drawings 関数が存在するか確認
        assert hasattr(projects, 'batch_upload_drawings'), "batch_upload_drawings関数が見つかりません"
        
        print("✅ API Endpoint: batch_upload_drawingsが正常にインポート")
        return True
    except Exception as e:
        print(f"❌ API Endpoint: エラー - {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    """全テストを実行"""
    print("\n" + "🧪 Multi-Drawing機能 検証テスト開始\n")
    
    results = []
    
    # テスト実行
    results.append(("DrawingType Enum", test_drawing_type_enum()))
    results.append(("TakeoffResult Schema", test_takeoff_result_schema()))
    results.append(("DrawingIntegrator", test_drawing_integrator()))
    results.append(("API Endpoint", test_api_import()))
    
    # 結果サマリー
    print("\n" + "=" * 60)
    print("テスト結果サマリー")
    print("=" * 60)
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for name, result in results:
        status = "✅ 成功" if result else "❌ 失敗"
        print(f"{name}: {status}")
    
    print(f"\n成功率: {passed}/{total} ({passed/total*100:.1f}%)")
    
    if passed == total:
        print("\n🎉 全てのテストが成功しました！")
        return 0
    else:
        print(f"\n⚠️  {total - passed}件のテストが失敗しました")
        return 1

if __name__ == "__main__":
    exit(main())
