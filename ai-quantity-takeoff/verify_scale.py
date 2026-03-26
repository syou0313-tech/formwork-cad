
import asyncio
import os
import sys
import json
import uuid

# Backendパスの追加
sys.path.append(os.path.join(os.getcwd(), 'backend'))

# 必要なモジュールのインポート
# 実際のAPIエンドポイントを叩くのではなく、DBからデータを取得してシリアライズ結果を確認する
from app.db.database import async_session_maker
from app.models.spatial import SpatialColumn
from sqlalchemy import select
from shapely.wkt import loads
from geoalchemy2.shape import to_shape

TARGET_PROJECT_ID = uuid.UUID('00000000-0000-0000-0000-000000000001')

async def verify_data_scale():
    async with async_session_maker() as session:
        print(f"🔍 プロジェクトID: {TARGET_PROJECT_ID} のデータ検証")
        print("=" * 60)

        # 柱データを1件取得
        stmt = select(SpatialColumn).where(SpatialColumn.project_id == TARGET_PROJECT_ID).limit(1)
        result = await session.execute(stmt)
        col = result.scalar_one_or_none()

        if not col:
            print("❌ データが見つかりません。")
            return

        print(f"✅ スポットチェック対象: {col.member_name} (ID: {col.id})")
        
        # 属性データの確認
        print(f"   [属性] 幅: {col.width_mm} mm, 奥行: {col.depth_mm} mm, 高さ: {col.height_mm} mm")
        print(f"   [属性] 床レベル: {col.floor_level_mm} mm")

        # ジオメトリデータの確認 (WKT -> Shapely)
        # Note: to_shape は GeoAlchemy2 の要素を Shapely オブジェクトに変換
        geom = to_shape(col.geometry)
        bounds = geom.bounds # (minx, miny, maxx, maxy)
        
        print(f"   [座標] バウンディングボックス: {bounds}")
        print(f"      Min X: {bounds[0]}")
        print(f"      Min Y: {bounds[1]}")
        
        # 判定
        if bounds[0] > 1000:
            print("⚠️ 判定: 座標系は「ミリメートル(mm)」のようです。")
        else:
            print("⚠️ 判定: 座標系は「メートル(m)」のようです。")

        print("=" * 60)
        print("フロントエンドの CoordinateSystem.ts と一致しているか確認してください。")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify_data_scale())
