import asyncio
import os
import sys
from uuid import uuid4

import httpx

# Add project root to python path to allow importing from src
sys.path.append(os.getcwd())

from src.core.security import create_access_token, get_password_hash
from src.db.models import User, Organization, Project, Floor, Member
from src.config import settings
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy import select
from sqlalchemy import text

# --- Configuration ---
API_BASE_URL = "http://localhost:8000/api"
TEST_EMAIL = f"integration_test_{uuid4().hex[:8]}@example.com"
TEST_PASSWORD = "password123"
ORG_NAME = "Integration Test Org"

# --- Database Setup (Direct DB access needed to seed user) ---
# Assuming running inside docker or with access to same DB
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@db:5432/formwork")
if not DATABASE_URL.startswith("postgresql+asyncpg://") and DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")

engine = create_async_engine(DATABASE_URL, echo=False)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

async def seed_data():
    """Create a test organization, user, project, and members securely."""
    async with AsyncSessionLocal() as session:
        # 1. Create Organization
        org_id = uuid4()
        org = Organization(id=org_id, name=ORG_NAME, slug=f"test-org-{org_id}")
        session.add(org)

        # 2. Create User
        user_id = uuid4()
        hashed_pw = get_password_hash(TEST_PASSWORD)
        user = User(
            id=user_id,
            organization_id=org_id,
            email=TEST_EMAIL,
            hashed_password=hashed_pw,
            full_name="Integration Tester",
            role="owner"
        )
        session.add(user)
        
        # 3. Create Project
        project_id = uuid4()
        project = Project(
            id=project_id,
            organization_id=org_id,
            name="Integration Test Project",
            created_by=user_id
        )
        session.add(project)

        # 4. Create Floor
        floor_id = uuid4()
        floor = Floor(
            id=floor_id,
            project_id=project_id,
            name="1F",
            elevation=0.0
        )
        session.add(floor)

        # 5. Create Members (Intersecting Column and Girder)
        # Column at (0,0)
        col = Member(
            id=uuid4(), floor_id=floor_id, type="COL", name="C1",
            width=1.0, depth=1.0, height=3.0,
            pos_x=0.0, pos_y=0.0, pos_z=0.0,
            geometry=text("ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))')")
        )
        # Girder intersecting Column
        gir = Member(
            id=uuid4(), floor_id=floor_id, type="GIR", name="G1",
            width=0.5, depth=None, height=1.0,
            pos_x=0.5, pos_y=0.0, pos_z=2.0, # Top is at 3.0 (same as col top)
            geometry=text("ST_GeomFromText('POLYGON((0.5 0, 5 0, 5 0.5, 0.5 0.5, 0.5 0))')")
        )
        session.add_all([col, gir])

        await session.commit()
        
        print(f"Seeded Data: User={TEST_EMAIL}, Project={project_id}")
        return user, project

async def run_verification(user, project):
    """Run the API verification sequence."""
    
    async with httpx.AsyncClient(base_url=API_BASE_URL, timeout=30.0) as client:
        # 1. Login
        print("\n--- 1. Logging In ---")
        resp = await client.post("/auth/login", data={
            "username": TEST_EMAIL,
            "password": TEST_PASSWORD
        })
        if resp.status_code != 200:
            print(f"Login failed: {resp.text}")
            return False
        
        cookies = resp.cookies
        print("Login Successful")

        # 2. Start Calculation
        print("\n--- 2. Starting Calculation ---")
        calc_url = f"/spatial-calc/calculate/project/{project.id}"
        resp = await client.post(calc_url, cookies=cookies)
        
        if resp.status_code != 202:
            print(f"Calculation start failed: {resp.status_code} {resp.text}")
            return False
        
        data = resp.json()
        job_id = data["job_id"]
        poll_url = data["poll_url"] # Relative URL
        print(f"Job Started: {job_id}")

        # 3. Poll for Completion
        print("\n--- 3. Polling for Completion ---")
        status = "running"
        attempts = 0
        while status in ["queued", "running"] and attempts < 20:
            await asyncio.sleep(0.5)
            # Note: poll_url from API response is relative path like /api/spatial-calc/jobs/...
            # We need to correctly handle it.
            # However, the API returns full path usually or logic might need adjustment.
            # Let's just use the job_id directly to construct URL to be safe, or use the direct url if absolute.
            
            # Construct check URL manually to be safe
            check_url = f"/spatial-calc/jobs/{job_id}"
            
            resp = await client.get(check_url, cookies=cookies)
            if resp.status_code != 200:
                print(f"Poll failed: {resp.status_code} {resp.text}")
                return False
            
            job_data = resp.json()
            status = job_data["status"]
            progress = job_data["progress"]
            print(f"Status: {status} ({progress}%) - {job_data['message']}")
            
            attempts += 1

        if status != "completed":
            print(f"Job failed or timed out. Status: {status}")
            if "error" in job_data:
                print(f"Error: {job_data['error']}")
            return False

        # 4. Verification
        print("\n--- 4. Verification ---")
        result = job_data["result"]
        print(f"Result: {result}")
        
        if result["generated_solids"] == 2 and result["boolean_processed"] >= 0:
             print("SUCCESS: Calculation completed successfully via API Integration!")
             return True
        else:
             print("WARNING: Unexpected result counts.")
             return False

async def main():
    try:
        user, project = await seed_data()
        success = await run_verification(user, project)
        if not success:
            sys.exit(1)
    except Exception as e:
        print(f"An error occurred: {e}")
        sys.exit(1)
    finally:
        await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
