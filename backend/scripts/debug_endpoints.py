import asyncio
import httpx
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"
API_URL = "http://localhost:8000/api"

async def main():
    # 1. Get Project ID
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT id FROM projects LIMIT 1"))
        project_id = result.scalar()
        if not project_id:
            print("No project found. Run verify_modes.py first.")
            return
        
        print(f"Project ID: {project_id}")
        
    async with httpx.AsyncClient(timeout=30.0) as client:
        # 2. Test Strict Calculation
        print("Testing Strict Calculation...")
        try:
            resp = await client.post(f"{API_URL}/spatial-calc/calculate/quantities", params={"project_id": str(project_id)})
            print(f"Strict Calc Status: {resp.status_code}")
            print(f"Strict Calc Body: {resp.text}")
        except Exception as e:
            print(f"Strict Calc Error: {e}")

        # 3. Test Neuro-Symbolic AI
        print("Testing Neuro-Symbolic AI...")
        try:
            resp = await client.post(f"{API_URL}/analysis/neuro-symbolic/calculate", json={"project_id": str(project_id)})
            print(f"Neuro AI Status: {resp.status_code}")
            print(f"Neuro AI Body: {resp.text}")
        except Exception as e:
            print(f"Neuro AI Error: {e}")

if __name__ == "__main__":
    asyncio.run(main())
