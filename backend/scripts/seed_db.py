import asyncio
import sys
import uuid
import os

# Ensure /app is in sys.path
sys.path.append('/app')

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select, delete

from src.db.models import User, Project, Floor, Member, Grid, Organization
from src.config import settings
from src.core.security import get_password_hash

async def seed_data():
    print("Connecting to DB...")
    db_url = settings.DATABASE_URL
    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://")

    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        print("Checking User...")
        # Get Admin User or Create
        user_stmt = select(User).where(User.email == "test_e2e@example.com")
        user = (await db.execute(user_stmt)).scalar_one_or_none()
        
        if not user:
            print("Creating test_e2e user...")
            # Org
            org_stmt = select(Organization).limit(1)
            org = (await db.execute(org_stmt)).scalars().first()
            if not org:
                org = Organization(id=uuid.uuid4(), name="Test Org", slug="test-org")
                db.add(org)
                await db.flush()
            
            user = User(
                id=uuid.uuid4(),
                email="test_e2e@example.com",
                hashed_password=get_password_hash("password123"),
                full_name="E2E Test User",
                organization_id=org.id,
                is_active=True,
                role="admin"
            )
            db.add(user)
            await db.flush()
        
        # Cleanup Project (Skip cleanup, use unique name)
        # proj_name = "E2E Seeded Project"
        # del_stmt = select(Project).where(Project.name == proj_name)
        # old_proj = (await db.execute(del_stmt)).scalars().first()
        # if old_proj:
        #     await db.delete(old_proj)
        #     await db.commit() 

        # Create Project
        proj_name = f"E2E Seeded Project {uuid.uuid4()}"
        print(f"Creating Project: {proj_name}")
        pid = uuid.uuid4()
        project = Project(
            id=pid,
            name=proj_name,
            organization_id=user.organization_id,
            created_by=user.id,
            description="Seeded for E2E Tests"
        )
        db.add(project)
        await db.flush()

        # Create Floor
        fid = uuid.uuid4()
        floor = Floor(id=fid, project_id=pid, name="1F", elevation=0.0)
        db.add(floor)
        await db.flush()

        # Create Members (Column & Beam)
        print("Adding Members...")
        # C1
        c1 = Member(
            id=uuid.uuid4(), floor_id=fid, type="COL", name="C1",
            pos_x=0.0, pos_y=0.0, pos_z=0.0,
            width=0.6, depth=0.6, height=3.0,
            is_confirmed=True, is_snapped=True
        )
        db.add(c1)
        
        # G1
        g1 = Member(
            id=uuid.uuid4(), floor_id=fid, type="GIR", name="G1",
            pos_x=3.0, pos_y=0.0, pos_z=2.4,
            width=0.4, depth=6.0, height=0.6, 
            is_confirmed=True, is_snapped=True
        )
        db.add(g1)

        await db.commit()
        print("✅ Seed Data Created Successfully.")

    await engine.dispose()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(seed_data())
    except Exception:
        import traceback
        traceback.print_exc()
