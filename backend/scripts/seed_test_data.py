
import asyncio
import os
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from src.db.models import Base, Project, Floor, Member, Organization, User
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.asyncio import AsyncSession
from geoalchemy2 import WKTElement

DB_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork")

async def seed():
    engine = create_async_engine(DB_URL)
    async_session = sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False
    )

    async with async_session() as session:
        async with session.begin():
            # 1. Create Organization
            org_id = uuid.uuid4()
            org = Organization(id=org_id, name="Test Org", slug="test-org")
            session.add(org)
            
            # 2. Create User
            user_id = uuid.uuid4()
            user = User(
                id=user_id, 
                organization_id=org_id, 
                email="test@example.com", 
                hashed_password="hash", 
                role="admin",
                full_name="Test User"
            )
            session.add(user)

            # 3. Create Project
            project_id = uuid.uuid4()
            print(f"Project ID: {project_id}")
            project = Project(
                id=project_id, 
                name="Test Project", 
                created_by=user_id,
                organization_id=org_id
            )
            session.add(project)

            # 4. Create Floor
            floor_id = uuid.uuid4()
            floor = Floor(
                id=floor_id, 
                project_id=project_id, 
                name="1F", 
                elevation=0.0
            )
            session.add(floor)

            # 5. Create Member (Column)
            # Simple Cube: 1x1x1 at origin
            # POLYHEDRALSURFACE Z (
            #   ((0 0 0, 0 1 0, 1 1 0, 1 0 0, 0 0 0)),  -- Bottom
            #   ((0 0 1, 1 0 1, 1 1 1, 0 1 1, 0 0 1)),  -- Top
            #   ((0 0 0, 1 0 0, 1 0 1, 0 0 1, 0 0 0)),  -- Front
            #   ((1 0 0, 1 1 0, 1 1 1, 1 0 1, 1 0 0)),  -- Right
            #   ((1 1 0, 0 1 0, 0 1 1, 1 1 1, 1 1 0)),  -- Back
            #   ((0 1 0, 0 0 0, 0 0 1, 0 1 1, 0 1 0))   -- Left
            # )
            cube_wkt = "POLYHEDRALSURFACE Z (((0 0 0, 0 1 0, 1 1 0, 1 0 0, 0 0 0)), ((0 0 1, 1 0 1, 1 1 1, 0 1 1, 0 0 1)), ((0 0 0, 1 0 0, 1 0 1, 0 0 1, 0 0 0)), ((1 0 0, 1 1 0, 1 1 1, 1 0 1, 1 0 0)), ((1 1 0, 0 1 0, 0 1 1, 1 1 1, 1 1 0)), ((0 1 0, 0 0 0, 0 0 1, 0 1 1, 0 1 0)))"
            
            member_id = uuid.uuid4()
            member = Member(
                id=member_id,
                floor_id=floor_id,
                type="column",
                name="C1",
                pos_x=0.0, pos_y=0.0, pos_z=0.0,
                width=1000, height=1000, depth=1000,
                net_geometry=WKTElement(cube_wkt, srid=0),
                solid_geometry=WKTElement(cube_wkt, srid=0)
            )
            session.add(member)
            print(f"Created member {member_id} with net_geometry")
            
            # Create a second member touching the first one to test nudge check?
            # Touching at x=1. (Face at x=1 of first member).
            # Second member: 1x1x1 at x=1.
            # Faces: ...
            # I'll rely on generating geometry or just inserting it.
            # Let's insert another cube at x=1
             # POLYHEDRALSURFACE Z (
            #   ((1 0 0, 1 1 0, 2 1 0, 2 0 0, 1 0 0)),  -- Bottom
            #   ((1 0 1, 2 0 1, 2 1 1, 1 1 1, 1 0 1)),  -- Top
            #   ((1 0 0, 2 0 0, 2 0 1, 1 0 1, 1 0 0)),  -- Front
            #   ((2 0 0, 2 1 0, 2 1 1, 2 0 1, 2 0 0)),  -- Right
            #   ((2 1 0, 1 1 0, 1 1 1, 2 1 1, 2 1 0)),  -- Back
            #   ((1 1 0, 1 0 0, 1 0 1, 1 1 1, 1 1 0))   -- Left (matches Right of member 1)
            # )
            cube2_wkt = "POLYHEDRALSURFACE Z (((1 0 0, 1 1 0, 2 1 0, 2 0 0, 1 0 0)), ((1 0 1, 2 0 1, 2 1 1, 1 1 1, 1 0 1)), ((1 0 0, 2 0 0, 2 0 1, 1 0 1, 1 0 0)), ((2 0 0, 2 1 0, 2 1 1, 2 0 1, 2 0 0)), ((2 1 0, 1 1 0, 1 1 1, 2 1 1, 2 1 0)), ((1 1 0, 1 0 0, 1 0 1, 1 1 1, 1 1 0)))"
            
            member2 = Member(
                id=uuid.uuid4(),
                floor_id=floor_id,
                type="wall",
                name="W1",
                pos_x=1000.0, pos_y=0.0, pos_z=0.0, # Scaled units? 1.0 vs 1000? Geometry is 1.0. Let's assume units match geometry.
                width=1000, height=1000, depth=1000,
                net_geometry=WKTElement(cube2_wkt, srid=0),
                solid_geometry=WKTElement(cube2_wkt, srid=0)
            )
            session.add(member2)
            print("Created member2")

        print("Seeding complete.")

    await engine.dispose()

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(seed())
