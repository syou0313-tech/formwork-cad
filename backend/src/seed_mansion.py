
import asyncio
import uuid
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# Import models
from src.db.models import Base, Project, Floor, Member, User, Organization
from src.config import settings

# Configure Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- CONSTRUCTION DETAILS (mm -> m) ---
SPAN_X = 6.5
SPAN_Y = 8.5
COL_W = 0.8
COL_D = 0.8
GIR_W = 0.45
GIR_H = 0.85
WALL_T = 0.20
SLAB_T = 0.20
H_FL = 3.3

# Precision Details
FUKASHI_T = 0.05      # Concrete increment (Fukashi)
SASH_FRAME = 0.05     # Sash Frame size
BASEBOARD_H = 0.10    # Baseboard height (Habaki) - though distinct from Formwork? No, formwork for RC baseboard exists.
DITCH_W = 0.20        # Drainage Ditch Width
DITCH_D = 0.10        # Depth

# Levels
LV_FL = 0.00
LV_GEN = -0.15
LV_BATH = -0.45 # Deepened for Unit Bath
LV_BAL = -0.15

async def seed():
    logger.info("Starting Hyper-Detailed Seed...")
    
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=True)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        # Cleanup
        stmt = select(User)
        user = (await db.execute(stmt)).scalars().first()
        org = (await db.execute(select(Organization).where(Organization.id == user.organization_id))).scalars().first()
        projects = (await db.execute(select(Project).where(Project.organization_id == org.id))).scalars().all()
        for p in projects: await db.delete(p)
        await db.commit()

        # Project
        pid = uuid.uuid4()
        project = Project(id=pid, name="Virtuoso V3 (Construction Detail)", organization_id=org.id, created_by=user.id)
        db.add(project)
        
        # Floors (2F Only for focus?) No, 1F/2F as before.
        f1_id, f2_id = uuid.uuid4(), uuid.uuid4()
        db.add_all([
            Floor(id=f1_id, project_id=pid, name="1F", elevation=0.0),
            Floor(id=f2_id, project_id=pid, name="2F", elevation=H_FL)
        ])
        await db.commit()

        # Helper with alignment
        members = []
        def add(fid, mtype, name, x, y, level, w, h, d, align='bottom'):
            # align: 'bottom' (level is Z), 'top' (level is Z+H)
            pos_z = level if align == 'bottom' else level - h
            
            members.append(Member(
                id=uuid.uuid4(), floor_id=fid, type=mtype, name=name,
                pos_x=x, pos_y=y, pos_z=pos_z, width=w, height=h, depth=d, is_confirmed=True
            ))

        # Grid
        X_GRIDS = [0.0, 6.5, 13.0, 19.5]
        
        for fid in [f1_id, f2_id]:
            beam_z = H_FL - GIR_H
            
            # 1. MAIN STRUCTURE (RC FRAME)
            for x in X_GRIDS:
                add(fid, 'COL', f'C_Y0_{x}', x, 0.0, 0, COL_W, H_FL, COL_D, 'bottom')
                # Fukashi (Increment) - Base is FL (0)? Yes.
                add(fid, 'OTH', f'C_Zou_{x}', x, -0.4-0.025, 0, COL_W, H_FL, 0.05, 'bottom') 

                add(fid, 'COL', f'C_Y2_{x}', x, SPAN_Y, 0, COL_W, H_FL, COL_D, 'bottom')

            for i in range(len(X_GRIDS)-1):
                xc = (X_GRIDS[i]+X_GRIDS[i+1])/2
                span = X_GRIDS[i+1]-X_GRIDS[i]-COL_W
                add(fid, 'GIR', f'G_Y0_{i}', xc, 0.0, beam_z, span, GIR_H, GIR_W, 'bottom')
                add(fid, 'GIR', f'G_Y2_{i}', xc, SPAN_Y, beam_z, span, GIR_H, GIR_W, 'bottom')

            for x in X_GRIDS:
                yc, span = SPAN_Y/2, SPAN_Y-COL_D
                add(fid, 'GIR', f'G_X_{x}', x, yc, beam_z, GIR_W, GIR_H, span, 'bottom')

            # 2. SLAB DETAILS (Steps & Chin-cntrl)
            for i in range(len(X_GRIDS)-1):
                ux, ucx = X_GRIDS[i], (X_GRIDS[i]+X_GRIDS[i+1])/2
                uw = SPAN_X
                
                # A. Genkan
                y_gen_end = COL_D/2 + 1.5
                # Slab Top at LV_GEN
                # OVERLAP STRATEGY: Extend width by +1.0m (0.5 each side) to GUARANTEE overlap with Columns/Beams
                # The spatial_calculation_service will cut the excess.
                add(fid, 'SLB', f'S_Gen_{i}', ucx, (COL_D/2+y_gen_end)/2, LV_GEN, uw + 1.0, SLAB_T, 1.5, 'top')
                
                # Riser: Sits ON the genkan slab edge.
                # Y position: y_gen_end - (depth/2) = y_gen_end - 0.05
                # This places the outer face of the riser aligned with the genkan slab end.
                # Bottom at LV_GEN (-0.15), Height 0.15 -> Top at 0.0 (floor level). Correct.
                riser_depth = 0.10
                add(fid, 'OTH', f'Riser_Gen_{i}', ucx, y_gen_end - riser_depth/2, LV_GEN, uw + 1.0, 0.15, riser_depth, 'bottom')
                
                # B. Bath
                bath_x = ux + COL_W/2 + 1.0
                y_bath_s, y_bath_e = y_gen_end + 1.2, y_gen_end + 1.2 + 1.6
                # Explicit overlap
                add(fid, 'SLB', f'S_Bath_{i}', bath_x, (y_bath_s+y_bath_e)/2, LV_BATH, 1.6 + 0.2, SLAB_T, 1.6 + 0.2, 'top')
                # Pit Walls (H=0.45 from LV_BATH) -> Top = -0.45 + 0.45 = 0.0. Correct.
                add(fid, 'WAL', f'Pit_Nb_{i}', bath_x, y_bath_s, LV_BATH, 1.6, 0.45, 0.10, 'bottom')
                add(fid, 'WAL', f'Pit_Sb_{i}', bath_x, y_bath_e, LV_BATH, 1.6, 0.45, 0.10, 'bottom')
                add(fid, 'WAL', f'Pit_Eb_{i}', bath_x+0.8, (y_bath_s+y_bath_e)/2, LV_BATH, 0.10, 0.45, 1.6, 'bottom')
                add(fid, 'WAL', f'Pit_Wb_{i}', bath_x-0.8, (y_bath_s+y_bath_e)/2, LV_BATH, 0.10, 0.45, 1.6, 'bottom')

                # C. Balcony
                bal_d = 1.8
                bal_y_c = SPAN_Y + COL_D/2 + bal_d/2
                # Overlap Strategy for Balcony
                # Width: uw + 1.0 (Overlap Cols)
                # Depth: Extend BACKWARDS into the building (towards -Y) to hit the Wall/Beam.
                add(fid, 'SLB', f'S_Bal_{i}', ucx, bal_y_c - 0.25, LV_BAL, uw + 1.0, SLAB_T, bal_d + 0.5, 'top')
                
                # Sash Chin: Bottom at LV_BAL. 
                # Change to OTH for visual clarity.
                add(fid, 'OTH', f'SashChin_{i}', ucx, SPAN_Y, LV_BAL, uw, 0.10, 0.20, 'bottom')
                
                # Internal Slab (Room) - Top at LV_FL
                start_y = y_gen_end
                # S_LDK: Massive Overlap to ensure no gaps at columns or beams
                add(fid, 'SLB', f'S_LDK_{i}', ucx, (start_y+SPAN_Y)/2, LV_FL, uw + 1.0, SLAB_T, (SPAN_Y-start_y) + 0.5, 'top')

                # D. Drainage Ditch
                ditch_w = 0.20
                u_wall_y = SPAN_Y + COL_D/2 + bal_d
                
                # Parapet
                add(fid, 'PAR', f'Para_{i}', ucx, u_wall_y - 0.075, LV_BAL, uw, 1.2, 0.15, 'bottom')
                
                # Ditch: Embed in Slab. Top at LV_BAL, Height = DITCH_D (0.10).
                # Subtracts from Slab due to Priority Rule.
                add(fid, 'OTH', f'Ditch_{i}', ucx, u_wall_y - 0.15 - ditch_w/2, LV_BAL, uw, DITCH_D, ditch_w, 'top')

        db.add_all(members)
        await db.commit()
        logger.info(f"Hyper-Detailed Seed Complete: {len(members)} objects.")

if __name__ == "__main__":
    asyncio.run(seed())
