"""
簡易検証スクリプト
net_geometryカラムの存在確認とシリアライザのテスト
"""
import sys
import asyncio

# シリアライザのテスト
print("=" * 60)
print("シリアライザのテスト")
print("=" * 60)

try:
    sys.path.insert(0, '/app')
    from app.schemas.spatial_serializers import validate_geometry, serialize_geometry
    
    # GeoJSON → Shapely
    test_geojson = {
        "type": "Polygon",
        "coordinates": [[[139.7671, 35.6812], [139.7681, 35.6812], [139.7681, 35.6822], [139.7671, 35.6822], [139.7671, 35.6812]]]
    }
    
    geom = validate_geometry(test_geojson)
    print(f"✅ GeoJSON → Shapely: {geom.geom_type}, 面積={geom.area:.8f}")
    
    # Shapely → GeoJSON
    result = serialize_geometry(geom)
    print(f"✅ Shapely → GeoJSON: {result['type']}, 座標数={len(result['coordinates'][0])}")
    
    print("\n✅ シリアライザテスト成功")
    
except Exception as e:
    print(f"❌ シリアライザエラー: {e}")
    import traceback
    traceback.print_exc()

# データベーススキーマのテスト
print("\n" + "=" * 60)
print("データベーススキーマのテスト")
print("=" * 60)

async def check_schema():
    try:
        from app.db.database import async_session_maker
        from sqlalchemy import text
        
        async with async_session_maker() as session:
            result = await session.execute(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name='spatial_columns' AND column_name='net_geometry'"
            ))
            row = result.fetchone()
            
            if row:
                print(f"✅ net_geometryカラムが存在します")
                return True
            else:
                print(f"⚠️ net_geometryカラムが見つかりません")
                return False
                
    except Exception as e:
        print(f"❌ データベースエラー: {e}")
        import traceback
        traceback.print_exc()
        return False

try:
    result = asyncio.run(check_schema())
    if result:
        print("\n🎉 Phase 1の実装が完了しました！")
    else:
        print("\n⚠️ マイグレーションを実行してください")
except Exception as e:
    print(f"❌ 実行エラー: {e}")
