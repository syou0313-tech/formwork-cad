
import asyncio
import os
import sys

# パス設定
sys.path.append(os.path.join(os.path.dirname(__file__), '../../'))

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from app.services.geometry_validator import GeometryValidator

# 環境変数
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql+asyncpg://postgres:postgres@db:5432/formwork_db')

async def test_validator():
    print("🚀 Testing GeometryValidator...")
    
    # DB接続
    engine = create_async_engine(DATABASE_URL, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as session:
        validator = GeometryValidator(session)
        
        # デモプロジェクトID
        project_id = "00000000-0000-0000-0000-000000000001"
        
        try:
            contradictions = await validator.detect_contradictions(project_id)
            
            print(f"\n✅ Verification Completed. Found {len(contradictions)} contradictions.")
            for c in contradictions:
                print(f"   - [{c.severity}] {c.type}: {c.message}")
                
        except Exception as e:
            print(f"❌ Error during validation: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(test_validator())
