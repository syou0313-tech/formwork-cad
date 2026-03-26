
import asyncio
import os
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from src.db.models import Project, Floor, Member, Organization, User
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.asyncio import AsyncSession
from geoalchemy2 import WKTElement
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

DB_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork")

async def verify_stacking():
    print("Initializing Stacking Test...")
    engine = create_async_engine(DB_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    project_id = uuid.uuid4()
    
    async with async_session() as session:
        async with session.begin():
            # Setup Org/User/Project/Floor with unique IDs
            org_id = uuid.uuid4()
            slug = f"stack-org-{org_id.hex[:8]}"
            org = Organization(id=org_id, name="Stack Org", slug=slug)
            user = User(id=uuid.uuid4(), organization_id=org.id, email="stack@ex.com", hashed_password="pw", role="admin")
            project = Project(id=project_id, name="Stack Project", created_by=user.id, organization_id=org.id)
            floor = Floor(id=uuid.uuid4(), project_id=project_id, name="1F", elevation=0.0)
            
            session.add_all([org, user, project, floor])
            
            # 1. Slab (Base)
            # 2m x 2m x 0.5m thick at Z=0
            slab_wkt = "POLYHEDRALSURFACE Z (((0 0 0, 2 0 0, 2 2 0, 0 2 0, 0 0 0)), ((0 0 0.5, 0 2 0.5, 2 2 0.5, 2 0 0.5, 0 0 0.5)), ((0 0 0, 0 0 0.5, 2 0 0.5, 2 0 0, 0 0 0)), ((2 0 0, 2 0 0.5, 2 2 0.5, 2 2 0, 2 0 0)), ((2 2 0, 2 2 0.5, 0 2 0.5, 0 2 0, 2 2 0)), ((0 2 0, 0 2 0.5, 0 0 0.5, 0 0 0, 0 2 0)))"
            slab = Member(
                id=uuid.uuid4(), floor_id=floor.id, type="slab", name="Slab1",
                pos_x=1.0, pos_y=1.0, pos_z=0.0, width=2000, height=2000, depth=500,
                net_geometry=WKTElement(slab_wkt, srid=0), solid_geometry=WKTElement(slab_wkt, srid=0)
            )
            session.add(slab)
            
            # 2. Column (Sitting on Slab)
            # 1m x 1m x 2m high at Z=0.5 (Centered on slab for simplicity, 0.5 offset)
            # Base at Z=0.5, Top at Z=2.5
            col_wkt = "POLYHEDRALSURFACE Z (((0.5 0.5 0.5, 1.5 0.5 0.5, 1.5 1.5 0.5, 0.5 1.5 0.5, 0.5 0.5 0.5)), ((0.5 0.5 2.5, 0.5 1.5 2.5, 1.5 1.5 2.5, 1.5 0.5 2.5, 0.5 0.5 2.5)), ((0.5 0.5 0.5, 0.5 0.5 2.5, 1.5 0.5 2.5, 1.5 0.5 0.5, 0.5 0.5 0.5)), ((1.5 0.5 0.5, 1.5 0.5 2.5, 1.5 1.5 2.5, 1.5 1.5 0.5, 1.5 0.5 0.5)), ((1.5 1.5 0.5, 1.5 1.5 2.5, 0.5 1.5 2.5, 0.5 1.5 0.5, 1.5 1.5 0.5)), ((0.5 1.5 0.5, 0.5 1.5 2.5, 0.5 0.5 2.5, 0.5 0.5 0.5, 0.5 1.5 0.5)))"
            col = Member(
                id=uuid.uuid4(), floor_id=floor.id, type="column", name="Col1",
                pos_x=1.0, pos_y=1.0, pos_z=1.5, width=1000, height=1000, depth=2000,
                net_geometry=WKTElement(col_wkt, srid=0), solid_geometry=WKTElement(col_wkt, srid=0)
            )
            session.add(col)
            
            print(f"Created Slab {slab.id} and Column {col.id}")

    # Run Calculation
    print("Running Calculation...")
    async with async_session() as session:
        await SpatialCalculationServiceV2.calculate_formwork_areas(session, project_id)
        
        # Verify - use ID to avoid stale data
        result = await session.execute(
            text("SELECT name, formwork_area_sfcgal FROM members WHERE id = :cid"),
            {"cid": col.id}
        )
        row = result.fetchone()
        
        print(f"Column Formwork Area: {row.formwork_area_sfcgal}")
        
        # Expected:
        # Side Area: 4 sides * (1m width * 2m height) = 8.0 m2
        # Top: Excluded (-1)
        # Bottom: Excluded (Touching Slab) (-1)
        # Total Expected: 8.0
        
        if abs(row.formwork_area_sfcgal - 8.0) < 0.01:
            print("SUCCESS: Bottom face correctly excluded!")
        else:
            print(f"FAILURE: Expected 8.0, got {row.formwork_area_sfcgal}")

    await engine.dispose()

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify_stacking())
