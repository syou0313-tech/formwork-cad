"""
Phase 1 検証テスト: レイヤー管理機能
"""

import sys
import asyncio
from uuid import uuid4

# テスト用のモックデータ
def test_layer_manager_logic():
    """LayerManager のロジックをテスト"""
    print("=" * 60)
    print("Test 1: LayerManager Logic Verification")
    print("=" * 60)
    
    # 部材タイプマッピングの検証
    from app.services.layer_manager import ELEMENT_TYPE_MAP
    
    expected_types = ["column", "beam", "wall", "slab"]
    for etype in expected_types:
        assert etype in ELEMENT_TYPE_MAP, f"Missing element type: {etype}"
        print(f"✅ Element type '{etype}' is mapped correctly")
    
    print("\n✅ All element types are correctly mapped\n")
    return True


def test_manual_input_schemas():
    """手動入力スキーマの検証"""
    print("=" * 60)
    print("Test 2: Manual Input Schemas Verification")
    print("=" * 60)
    
    from app.api.manual_input import (
        ManualColumnCreate,
        ManualBeamCreate,
        ManualWallCreate,
        ManualSlabCreate
    )
    
    # 柱スキーマのテスト
    column_data = {
        "width_mm": 300.0,
        "depth_mm": 300.0,
        "height_mm": 3000.0,
        "position_x": 5.0,
        "position_y": 5.0,
        "column_type_name": "C1"
    }
    column = ManualColumnCreate(**column_data)
    assert column.width_mm == 300.0
    print("✅ ManualColumnCreate schema validated")
    
    # 梁スキーマのテスト
    beam_data = {
        "width_mm": 250.0,
        "height_mm": 400.0,
        "length_mm": 5000.0,
        "start_x": 0.0,
        "start_y": 0.0,
        "end_x": 5.0,
        "end_y": 0.0,
        "beam_type_name": "B1"
    }
    beam = ManualBeamCreate(**beam_data)
    assert beam.length_mm == 5000.0
    print("✅ ManualBeamCreate schema validated")
    
    # 壁スキーマのテスト
    wall_data = {
        "thickness_mm": 150.0,
        "height_mm": 3000.0,
        "start_x": 0.0,
        "start_y": 0.0,
        "end_x": 5.0,
        "end_y": 0.0,
        "wall_type_name": "W1"
    }
    wall = ManualWallCreate(**wall_data)
    assert wall.thickness_mm == 150.0
    print("✅ ManualWallCreate schema validated")
    
    # スラブスキーマのテスト
    slab_data = {
        "thickness_mm": 150.0,
        "min_x": 0.0,
        "min_y": 0.0,
        "max_x": 10.0,
        "max_y": 10.0,
        "slab_type_name": "S1"
    }
    slab = ManualSlabCreate(**slab_data)
    assert slab.thickness_mm == 150.0
    print("✅ ManualSlabCreate schema validated")
    
    print("\n✅ All manual input schemas are valid\n")
    return True


def test_bulk_update_schemas():
    """一括更新スキーマの検証"""
    print("=" * 60)
    print("Test 3: Bulk Update Schemas Verification")
    print("=" * 60)
    
    from app.api.bulk_update import (
        BulkPromoteRequest,
        BulkUpdateAttributesRequest,
        FilterRequest
    )
    
    # 一括昇格リクエストのテスト
    promote_data = {
        "element_ids": [1, 2, 3],
        "element_type": "column"
    }
    promote_req = BulkPromoteRequest(**promote_data)
    assert len(promote_req.element_ids) == 3
    print("✅ BulkPromoteRequest schema validated")
    
    # 一括更新リクエストのテスト
    update_data = {
        "element_ids": [1, 2],
        "element_type": "wall",
        "updates": {"thickness_mm": 200.0}
    }
    update_req = BulkUpdateAttributesRequest(**update_data)
    assert update_req.updates["thickness_mm"] == 200.0
    print("✅ BulkUpdateAttributesRequest schema validated")
    
    # フィルタリクエストのテスト
    filter_data = {
        "element_type": "beam",
        "layer": "L1_AI",
        "min_confidence": 0.8
    }
    filter_req = FilterRequest(**filter_data)
    assert filter_req.min_confidence == 0.8
    print("✅ FilterRequest schema validated")
    
    print("\n✅ All bulk update schemas are valid\n")
    return True


def test_spatial_model_extensions():
    """空間モデルの拡張フィールド検証"""
    print("=" * 60)
    print("Test 4: Spatial Model Extensions Verification")
    print("=" * 60)
    
    from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
    
    # 各モデルに必要なフィールドが存在するか確認
    required_fields = ["layer", "status", "confidence", "edited_by_user", "original_ai_data"]
    
    for model_class in [SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab]:
        model_name = model_class.__name__
        for field in required_fields:
            assert hasattr(model_class, field), f"{model_name} is missing field: {field}"
        print(f"✅ {model_name} has all required layer management fields")
    
    print("\n✅ All spatial models have been extended correctly\n")
    return True


def main():
    """メインテスト実行"""
    print("\n" + "=" * 60)
    print("Phase 1 Backend Foundation - Verification Test")
    print("=" * 60 + "\n")
    
    results = []
    
    # Test 1: LayerManager Logic
    try:
        results.append(("LayerManager Logic", test_layer_manager_logic()))
    except Exception as e:
        print(f"❌ Test 1 Failed: {e}")
        results.append(("LayerManager Logic", False))
    
    # Test 2: Manual Input Schemas
    try:
        results.append(("Manual Input Schemas", test_manual_input_schemas()))
    except Exception as e:
        print(f"❌ Test 2 Failed: {e}")
        results.append(("Manual Input Schemas", False))
    
    # Test 3: Bulk Update Schemas
    try:
        results.append(("Bulk Update Schemas", test_bulk_update_schemas()))
    except Exception as e:
        print(f"❌ Test 3 Failed: {e}")
        results.append(("Bulk Update Schemas", False))
    
    # Test 4: Spatial Model Extensions
    try:
        results.append(("Spatial Model Extensions", test_spatial_model_extensions()))
    except Exception as e:
        print(f"❌ Test 4 Failed: {e}")
        results.append(("Spatial Model Extensions", False))
    
    # 結果サマリー
    print("=" * 60)
    print("Test Summary")
    print("=" * 60)
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for test_name, result in results:
        status = "[PASS]" if result else "[FAIL]"
        print(f"{status}: {test_name}")
    
    print(f"\nTotal: {passed}/{total} tests passed")
    
    if passed == total:
        print("\n✅ All Phase 1 backend tests passed!")
        return 0
    else:
        print(f"\n❌ {total - passed} test(s) failed")
        return 1


if __name__ == "__main__":
    exit(main())
