import sys
import os
sys.path.append(os.path.join(os.getcwd(), "backend"))

import asyncio
from fastapi.testclient import TestClient
from src.main import app
from src.db.engine import get_db
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# Mock DB or use real DB? using real DB.
# We need to override get_db if we want to control session, but TestClient works with standard app.
# However, async endpoints with TestClient require `AsyncClient` or handling event loop.
# Standard TestClient is synchronous. It might fail on async db calls if loop is involved?
# Actually, TestClient starts its own event loop or runs in thread.
# Best strict async test is using httpx.AsyncClient.

import pytest
import asyncio
from httpx import AsyncClient

# We will just write a simple async script using httpx pointing to app
# But we can't "point to app" without serving it?
# httpx.AsyncClient(app=app) works nicely.

async def test_endpoint():
    print("Initializing AsyncClient...")
    async with AsyncClient(app=app, base_url="http://test") as ac:
        project_id = "33f2d162-1610-415c-9972-261c12c93b14"
        print(f"Calling endpoint for project {project_id}...")
        response = await ac.post(f"/api/spatial-calc/calculate/project/{project_id}")
        print(f"Status: {response.status_code}")
        print(f"Response: {response.json()}")

if __name__ == "__main__":
    asyncio.run(test_endpoint())
