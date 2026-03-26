
import sys
sys.path.append('/app')
import uuid
import logging
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from src.config import settings
from src.db.models import Project, Floor, Grid, Member

# Setup Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def clean_and_interpolate():
    db_url = settings.DATABASE_URL
    if "postgresql+asyncpg://" in db_url:
        db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    
    engine = create_engine(db_url)
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()

    target_project_id = 'f853e5d1-5e93-48c3-ad8b-f01363186f7e'

    try:
        # 1. MARK OTH AS IGNORED
        logger.info("--- Step 1: Cleaning OTH Data ---")
        stmt = text("UPDATE members SET integrity_status = 'IGNORED' WHERE type = 'OTH' AND floor_id IN (SELECT id FROM floors WHERE project_id = :pid)")
        res = session.execute(stmt, {"pid": target_project_id})
        logger.info(f"Marked {res.rowcount} OTH members as IGNORED.")
        
        # 2. FLOOR INTERPOLATION
        logger.info("--- Step 2: Floor Interpolation ---")
        
        # Get 2F (Source)
        floor_2f = session.query(Floor).filter(Floor.project_id == target_project_id, Floor.name == '2F').first()
        if not floor_2f:
            logger.error("2F not found! Cannot interpolate.")
            return

        # Define Target Floors
        # 2F is 3.5m. RF is 14.0m.
        # Targets: 3F (7.0m), 4F (10.5m)
        targets = [
            {"name": "3F", "elevation": 7.0},
            {"name": "4F", "elevation": 10.5}
        ]

        # Fetch 2F Data
        source_grids = session.query(Grid).filter(Grid.floor_id == floor_2f.id).all()
        # Only copy VALID members (exclude IGNORED)
        source_members = session.query(Member).filter(Member.floor_id == floor_2f.id, Member.integrity_status != 'IGNORED').all()
        
        logger.info(f"Source 2F: {len(source_grids)} grids, {len(source_members)} members.")

        for target in targets:
            # Check if exists
            existing = session.query(Floor).filter(Floor.project_id == target_project_id, Floor.name == target["name"]).first()
            if existing:
                logger.info(f"Floor {target['name']} already exists. Skipping.")
                continue
            
            # Create Floor
            new_floor_id = uuid.uuid4()
            new_floor = Floor(
                id=new_floor_id,
                project_id=target_project_id,
                name=target["name"],
                elevation=target["elevation"]
            )
            session.add(new_floor)
            session.flush() # Get ID
            
            # Copy Grids & Build Map
            grid_map = {} # old_id -> new_id
            for g in source_grids:
                new_grid_id = uuid.uuid4()
                new_grid = Grid(
                    id=new_grid_id,
                    floor_id=new_floor_id,
                    axis_type=g.axis_type,
                    label=g.label,
                    coordinate=g.coordinate
                )
                session.add(new_grid)
                grid_map[g.id] = new_grid_id
            
            session.flush()
            
            # Copy Members
            count = 0
            for m in source_members:
                # Map grid IDs if they exist
                gx = grid_map.get(m.grid_id_x) if m.grid_id_x else None
                gy = grid_map.get(m.grid_id_y) if m.grid_id_y else None
                
                new_member = Member(
                    id=uuid.uuid4(),
                    floor_id=new_floor_id,
                    type=m.type,
                    name=m.name,
                    width=m.width,
                    height=m.height,
                    depth=m.depth,
                    pos_x=m.pos_x,
                    pos_y=m.pos_y,
                    pos_z=m.pos_z, # Keep existing Z? For 3F/4F relative pos? 
                    # Note: pos_z usually 0 for floor-based. 
                    # If it's relative to floor, it's fine. 
                    # If it's absolute, we might need adjustment.
                    # Current logic uses `elevation` from Floor + `pos_z` (relative).
                    # So copying `pos_z` is correct.
                    integrity_status='VALID', # Copied are valid
                    grid_id_x=gx,
                    grid_id_y=gy,
                    # Geometry WKT might need distinct handling if absolute coords are burnt in?
                    # WKT usually stores absolute X/Y. Z is ignored or 0.
                    # So safe to copy.
                    geometry=m.geometry
                )
                session.add(new_member)
                count += 1
            
            logger.info(f"Created {target['name']} with {len(source_grids)} grids and {count} members.")
            
        session.commit()
        logger.info("Done.")

    except Exception as e:
        logger.error(f"Error: {e}")
        session.rollback()
    finally:
        session.close()

if __name__ == "__main__":
    clean_and_interpolate()
