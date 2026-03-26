
import asyncio
import uuid
import json
import logging
import math
import re
import sys
import os
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select

# Import models
sys.path.append(os.getcwd())
sys.path.append(os.path.join(os.getcwd(), "backend"))
from src.db.models import Base, Project, Floor, Member, User, Organization, Grid
from src.config import settings

# Configure Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("RegisterLiteProject")

# JSON Path
JSON_PATH = Path(__file__).parent.parent / "detected_structure.json"

async def register():
    if not JSON_PATH.exists():
        logger.error("JSON file not found.")
        return

    with open(JSON_PATH, "r", encoding="utf-8") as f:
        all_floors_data = json.load(f)

    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        # 0. Log Config
        logger.info(f"Using Database: {settings.DATABASE_URL}")

        # 1. Get User/Org (Create if missing)
        from src.core.security import get_password_hash
        
        stmt = select(User).where(User.email == "admin@example.com")
        res = await db.execute(stmt)
        user = res.scalar_one_or_none()
        
        if not user:
            logger.info("User 'admin@example.com' not found. Creating...")
            
            # Org Check
            org_stmt = select(Organization).limit(1)
            org = (await db.execute(org_stmt)).scalars().first()
            if not org:
                oid = uuid.uuid4()
                org = Organization(id=oid, name="Default Org", slug="default")
                db.add(org)
                await db.flush()
                
            user = User(
                id=uuid.uuid4(),
                email="admin@example.com",
                hashed_password=get_password_hash("password"),
                full_name="Admin User",
                organization_id=org.id,
                is_active=True,
                is_superuser=True
            )
            db.add(user)
            await db.flush()
            logger.info("Created user: admin@example.com / password")

        # 2. Setup Project
        project_name = "新栄1丁目 (AI Analysis)"
        existing_stmt = select(Project).where(Project.name == project_name)
        existing_proj = (await db.execute(existing_stmt)).scalars().first()
        if existing_proj:
            await db.delete(existing_proj)
            await db.commit()
            logger.info(f"Deleted existing project: {project_name}")

        pid = uuid.uuid4()
        project = Project(
            id=pid, 
            name=project_name, 
            organization_id=user.organization_id, 
            created_by=user.id,
            description="AI-detected structural data (LITE VERSION for E2E)"
        )
        db.add(project)
        await db.flush()

        logger.info(f"Created Project: {project_name} ({pid})")

        # 3. Process Each Floor Loop
        for floor_name, floor_data in all_floors_data.items():
            logger.info(f"🏗️ Processing Floor: {floor_name} (LITE MODE)...")

            # Setup Scale & Coordinate System
            scale_mm = floor_data.get("scale_mm_per_pixel", 35.285)
            meter_per_pixel = scale_mm / 1000.0
            
            # Determine Origin
            grids_data = floor_data.get("grids", {})
            x_grids = grids_data.get("X", [])
            y_grids = grids_data.get("Y", [])
            
            sorted_x = sorted(x_grids, key=lambda g: g["center"][0])
            sorted_y = sorted(y_grids, key=lambda g: g["center"][1])
            
            origin_x = sorted_x[0]["center"][0] if sorted_x else 0
            origin_y = sorted_y[0]["center"][1] if sorted_y else 0

            def to_world(px, py):
                wx = (px - origin_x) * meter_per_pixel
                wy = -(py - origin_y) * meter_per_pixel 
                return wx, wy

            # 4. Create Floor Record
            elevation = 0.0
            cleaned_name = floor_name.upper()
            if "2F" in cleaned_name: elevation = 3.5
            elif "3F" in cleaned_name: elevation = 7.0
            elif "4F" in cleaned_name: elevation = 10.5
            elif "R" in cleaned_name or "RF" in cleaned_name: elevation = 14.0
            
            fid = uuid.uuid4()
            floor = Floor(id=fid, project_id=pid, name=floor_name, elevation=elevation)
            db.add(floor)
            await db.flush()

            # --- Register Grids ---
            created_grids = [] 
            for g in sorted_x:
                cx, cy = g["center"]
                wx, wy = to_world(cx, cy)
                grid = Grid(id=uuid.uuid4(), floor_id=fid, axis_type="X", label=g.get("label", "?"), coordinate=wx)
                db.add(grid)
                created_grids.append(grid)
            
            for g in sorted_y:
                cx, cy = g["center"]
                wx, wy = to_world(cx, cy)
                grid = Grid(id=uuid.uuid4(), floor_id=fid, axis_type="Y", label=g.get("label", "?"), coordinate=wy)
                db.add(grid)
                created_grids.append(grid)
            
            await db.flush()

            # --- Register Members (LITE: Max 3 per type) ---
            new_members_count = 0

            def create_member(item, default_type, default_height):
                if "center" not in item: return None
                
                cx, cy = item["center"]
                wx, wy = to_world(cx, cy)
                
                if "geometry" in item and item["geometry"]:
                    coords = item["geometry"]
                    xs = [p[0] for p in coords]
                    ys = [p[1] for p in coords]
                    w_px = max(xs) - min(xs)
                    d_px = max(ys) - min(ys)
                    width = w_px * meter_per_pixel
                    depth = d_px * meter_per_pixel
                else:
                     width, depth = 0.6, 0.6

                if width < 0.1 or depth < 0.1: return None

                # Simplified linking (skip exhaustive distance check for speed/simplicity in lite mode)
                return Member(
                    id=uuid.uuid4(), floor_id=fid, type=default_type, name=item.get("label", "?"),
                    pos_x=wx, pos_y=wy, pos_z=0, width=width, depth=depth, height=default_height,
                    is_confirmed=True,
                    is_snapped=True
                )

            # Columns - Limit 2
            cols = floor_data.get("columns", [])[:2]
            for item in cols:
                member = create_member(item, 'COL', 3.0)
                if member:
                    db.add(member)
                    new_members_count += 1
            
            # Walls - Limit 2
            walls = floor_data.get("walls", [])[:2]
            for item in walls:
                member = create_member(item, 'WAL', 3.0)
                if member:
                    db.add(member)
                    new_members_count += 1
            
            # Others - Limit 2 Beams
            others = floor_data.get("others", [])
            beams = [x for x in others if x.get("type") == "BEAM"][:2]
            for item in beams:
                member = create_member(item, 'GIR', 0.6)
                if member:
                    member.pos_z = 2.4
                    db.add(member)
                    new_members_count += 1

            logger.info(f"Registered {new_members_count} members for {floor_name} (LITE).")

        await db.commit()
        logger.info("✅ All floors registered successfully (LITE MODE).")

if __name__ == "__main__":
    print("[INFO] REGISTER LITE SCRIPT STARTING...", flush=True)
    try:
        if sys.platform == 'win32':
             asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(register())
    except Exception as e:
        print(f"[ERROR] CRITICAL ERROR: {e}", flush=True)
        import traceback
        traceback.print_exc()
    print("[INFO] SCRIPT FINISHED.", flush=True)
