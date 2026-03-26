"""
Phase 1検証テストスクリプト
空間データモデルとシリアライザの動作確認
"""
import asyncio
import sys
sys.path.insert(0, '/app')

from sqlalchemy import text
from app.db.database import async_session_maker
from app.schemas.spatial_serializers import validate_geometry, serialize_geometry
from shapely.geometry import Polygon


async def test_database_schema():
    """データベーススキーマの確認"""
    print("=" * 60)
    print("Phase 1: データベーススキーマ検証")
    print("=" * 60)
    
    async with async_session_maker() as session:
        # spatial_columnsテーブルの構造を確認
        result = await session.execute(text("""
            SELECT column_name, data_type, udt_name
            FROM information_schema.columns
            WHERE table_name = 'spatial_columns'
            ORDER BY ordinal_position;
        """))
        
        columns = result.fetchall()
        print("\n✅ spatial_columnsテーブルの構造:")
        for col in columns:
            print(f"  - {col[0]}: {col[1]} ({col[2]})")
        
        # net_geometryカラムの存在確認
        has_net_geometry = any(col[0] == 'net_geometry' for col in columns)
        if has_net_geometry:
            print("\n✅ net_geometryカラムが存在します")
        else:
            print("\n⚠️ net_geometryカラムが見つかりません（マイグレーション未実行）")
        
        return has_net_geometry


async def test_serializers():
    """シリアライザの動作確認"""
    print("\n" + "=" * 60)
    print("Phase 1: シリアライザ検証")
    print("=" * 60)
    
    # テストデータ: GeoJSON形式のポリゴン
    test_geojson = {
        "type": "Polygon",
        "coordinates": [
            [
                [139.7671, 35.6812],
                [139.7681, 35.6812],
                [139.7681, 35.6822],
                [139.7671, 35.6822],
                [139.7671, 35.6812]
            ]
        ]
    }
    
    try:
        # GeoJSON → Shapely変換
        print("\n1. GeoJSON → Shapely変換:")
        geom = validate_geometry(test_geojson)
        print(f"  ✅ 変換成功: {geom.geom_type}")
        print(f"  ✅ 有効性: {geom.is_valid}")
        print(f"  ✅ 面積: {geom.area:.8f}")
        
        # Shapely → GeoJSON変換
        print("\n2. Shapely → GeoJSON変換:")
        result_geojson = serialize_geometry(geom)
        print(f"  ✅ 変換成功: {result_geojson['type']}")
        print(f"  ✅ 座標数: {len(result_geojson['coordinates'][0])}")
        
        # WKT形式のテスト
        print("\n3. WKT → Shapely変換:")
        test_wkt = "POLYGON((139.7671 35.6812, 139.7681 35.6812, 139.7681 35.6822, 139.7671 35.6822, 139.7671 35.6812))"
        geom_from_wkt = validate_geometry(test_wkt)
        print(f"  ✅ 変換成功: {geom_from_wkt.geom_type}")
        
        print("\n✅ 全てのシリアライザテストが成功しました")
        return True
        
    except Exception as e:
        print(f"\n❌ シリアライザエラー: {e}")
        import traceback
        traceback.print_exc()
        return False


async def main():
    """メイン実行"""
    print("\n🚀 Phase 1: PostGIS統合とPydantic v2シリアライズ検証\n")
    
    # データベーススキーマ検証
    schema_ok = await test_database_schema()
    
    # シリアライザ検証
    serializer_ok = await test_serializers()
    
    # 結果サマリー
    print("\n" + "=" * 60)
    print("検証結果サマリー")
    print("=" * 60)
    print(f"データベーススキーマ: {'✅ OK' if schema_ok else '⚠️ マイグレーション必要'}")
    print(f"シリアライザ: {'✅ OK' if serializer_ok else '❌ NG'}")
    
    if schema_ok and serializer_ok:
        print("\n🎉 Phase 1の実装が完了しました！")
        return 0
    else:
        print("\n⚠️ 一部の検証が失敗しました")
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
