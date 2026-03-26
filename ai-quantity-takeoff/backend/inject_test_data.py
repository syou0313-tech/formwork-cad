
import asyncio
import os
import uuid
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text

# Docker内部から接続するためのURL
DATABASE_URL = "postgresql+asyncpg://postgres:postgres@db:5432/formwork_db"

PROJECT_ID = "1c2a6a20-a24e-4a23-abc0-f752940b3196"

async def inject_data():
    engine = create_async_engine(DATABASE_URL, echo=True)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as session:
        async with session.begin():
            print(f"Injecting data for Project: {PROJECT_ID}")
            
            # 1. Create Drawing
            drawing_id = str(uuid.uuid4())
            await session.execute(text("""
                INSERT INTO drawings (id, project_id, filename, storage_path, scale)
                VALUES (:id, :project_id, 'demo_plan.pdf', 'demo/demo_plan.pdf', 100.0)
            """), {"id": drawing_id, "project_id": PROJECT_ID})
            print(f"Created Drawing: {drawing_id}")

            # 2. Create Annotations (Column)
            await session.execute(text("""
                INSERT INTO annotations (drawing_id, type, data, layer_name, confidence)
                VALUES (:drawing_id, 'rectangle', :data, 'structure', 0.95)
            """), {
                "drawing_id": drawing_id,
                "data": '{"points": [100, 100, 50, 50], "label": "Column (柱)"}' # Fabric.js format approximations
            })
            
            # 3. Create Annotations (Bean)
            await session.execute(text("""
                INSERT INTO annotations (drawing_id, type, data, layer_name, confidence)
                VALUES (:drawing_id, 'rectangle', :data, 'structure', 0.88)
            """), {
                "drawing_id": drawing_id,
                "data": '{"points": [200, 100, 300, 50], "label": "Beam (梁)"}'
            })

            print("Data injection complete.")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(inject_data())
