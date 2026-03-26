import asyncio
import sys
import logging

# Set path BEFORE imports
sys.path.append('/app')

from sqlalchemy import text
from src.db.session import async_session_maker

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("GapCheck")

async def main():
    async with async_session_maker() as db:
        # 1. Get Floating Beams (WARNING status) on 2F
        stmt = text("""
            SELECT m.id, m.name, m.type, m.pos_x, m.pos_y, 
                   ST_AsText(m.geometry) as wkt
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.name = '2F'
            AND m.integrity_status = 'WARNING'
            AND m.type IN ('GIR', 'BEM')
            LIMIT 5
        """)
        floaters = (await db.execute(stmt)).fetchall()

        if not floaters:
            logger.info("No floating beams found to analyze.")
            return

        logger.info(f"Analyzing {len(floaters)} floating beams...")

        for beam in floaters:
            logger.info(f"--- Beam {beam.name} ({beam.type}) ---")
            
            # 2. Find nearest Column (Any distance)
            stmt_near = text("""
                SELECT m.name, m.pos_x, m.pos_y,
                       ST_Distance(m.geometry, ST_GeomFromText(:beam_wkt)) as dist_wkt,
                       ST_Distance(ST_MakePoint(m.pos_x, m.pos_y), ST_MakePoint(:bx, :by)) as dist_center
                FROM members m
                JOIN floors f ON m.floor_id = f.id
                WHERE f.name = '2F'
                AND m.type = 'COL'
                ORDER BY dist_wkt ASC
                LIMIT 1
            """)
            
            nearest = (await db.execute(stmt_near, {
                "beam_wkt": beam.wkt,
                "bx": beam.pos_x,
                "by": beam.pos_y
            })).fetchone()

            if nearest:
                logger.info(f"   Nearest Column: {nearest.name}")
                dist = nearest.dist_wkt if nearest.dist_wkt is not None else 999.0
                logger.info(f"   Gap Distance (Geometry): {dist:.4f}m")
                logger.info(f"   Center-to-Center: {nearest.dist_center:.4f}m")
                
                if dist > 0.001:
                    logger.warning(f"   => NO CONTACT! (Gap > 1mm)")
                else:
                    logger.info(f"   => TOUCHING. (Why is it floating?)")
            else:
                logger.warning("   => NO COLUMN FOUND ON FLOOR.")

if __name__ == "__main__":
    asyncio.run(main())
