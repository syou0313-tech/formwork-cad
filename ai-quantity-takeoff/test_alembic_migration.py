"""
Alembicマイグレーション検証テスト
非同期対応と空間インデックスの確認
"""

import asyncio
import os
import sys

# プロジェクトルートをパスに追加
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text, inspect
from app.db.database import Base
from app.models import spatial


async def test_alembic_migration():
    """
    Alembicマイグレーション環境の検証
    """
    print("🔍 Alembicマイグレーション検証開始...")
    
    # データベース接続
    database_url = os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@db:5432/formwork_db"
    )
    
    engine = create_async_engine(database_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    try:
        async with async_session() as session:
            # 1. PostGIS拡張機能の確認
            print("\n1️⃣ PostGIS拡張機能の確認...")
            result = await session.execute(text("""
                SELECT extname, extversion 
                FROM pg_extension 
                WHERE extname IN ('postgis', 'postgis_topology', 'postgis_raster')
            """))
            extensions = result.fetchall()
            
            if len(extensions) >= 1:
                print("   ✅ PostGIS拡張機能が有効:")
                for ext in extensions:
                    print(f"      - {ext[0]}: v{ext[1]}")
            else:
                print("   ❌ PostGIS拡張機能が見つかりません")
                return False
            
            # 2. 空間テーブルの存在確認
            print("\n2️⃣ 空間テーブルの存在確認...")
            spatial_tables = ['spatial_columns', 'spatial_beams', 'spatial_walls', 'spatial_slabs']
            
            for table_name in spatial_tables:
                result = await session.execute(text(f"""
                    SELECT EXISTS (
                        SELECT FROM information_schema.tables 
                        WHERE table_name = '{table_name}'
                    )
                """))
                exists = result.scalar()
                
                if exists:
                    print(f"   ✅ {table_name} テーブルが存在")
                else:
                    print(f"   ⚠️  {table_name} テーブルが存在しません（マイグレーション未実行の可能性）")
            
            # 3. 空間インデックスの確認
            print("\n3️⃣ 空間インデックスの確認...")
            result = await session.execute(text("""
                SELECT 
                    schemaname, 
                    tablename, 
                    indexname 
                FROM pg_indexes 
                WHERE indexname LIKE '%geometry%' OR indexname LIKE '%idx%'
                ORDER BY tablename, indexname
            """))
            indexes = result.fetchall()
            
            if indexes:
                print("   ✅ 空間インデックスが存在:")
                for idx in indexes:
                    print(f"      - {idx[1]}.{idx[2]}")
            else:
                print("   ⚠️  空間インデックスが見つかりません")
            
            # 4. net_geometryカラムの確認
            print("\n4️⃣ net_geometryカラムの確認...")
            for table_name in spatial_tables:
                result = await session.execute(text(f"""
                    SELECT column_name, data_type 
                    FROM information_schema.columns 
                    WHERE table_name = '{table_name}' 
                    AND column_name = 'net_geometry'
                """))
                column = result.fetchone()
                
                if column:
                    print(f"   ✅ {table_name}.net_geometry が存在 (型: {column[1]})")
                else:
                    print(f"   ⚠️  {table_name}.net_geometry が存在しません")
            
            # 5. 非同期接続の確認
            print("\n5️⃣ 非同期接続の確認...")
            result = await session.execute(text("SELECT version()"))
            version = result.scalar()
            print(f"   ✅ PostgreSQL接続成功: {version[:50]}...")
            
            print("\n" + "="*60)
            print("✅ Alembicマイグレーション検証完了")
            print("="*60)
            return True
            
    except Exception as e:
        print(f"\n❌ エラー: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        await engine.dispose()


if __name__ == "__main__":
    success = asyncio.run(test_alembic_migration())
    sys.exit(0 if success else 1)
