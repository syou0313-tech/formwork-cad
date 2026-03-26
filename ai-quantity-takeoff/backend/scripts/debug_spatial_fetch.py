import asyncio
import sys
import os
from uuid import UUID
from sqlalchemy import select

# Add backend directory to path
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from app.db.database import async_session_maker
from app.models.spatial import SpatialBeam
from app.schemas.spatial_schemas import SpatialBeamResponse

import logging
# Disable SQLAlchemy logging
logging.getLogger('sqlalchemy.engine').setLevel(logging.WARNING)
logging.basicConfig(level=logging.WARNING)

async def debug_spatial_fetch():
    print("🚀 Starting Debug Spatial Fetch (Beams)...")
    project_id = UUID("00000000-0000-0000-0000-000000000001")
    
    async with async_session_maker() as session:
        try:
            print("1. Fetching Beams from DB...")
            stmt = select(SpatialBeam).where(SpatialBeam.project_id == project_id)
            result = await session.execute(stmt)
            beams = result.scalars().all()
            print(f"   ✅ Got {len(beams)} beams.")
            
            if not beams:
                print("   ⚠️ No beams found. Cannot verify serialization.")
                return

            print("2. Serializing Beams via Pydantic...")
            serialized_count = 0
            for b in beams:
                try:
                    # Validate against schema
                    resp_model = SpatialBeamResponse.model_validate(b)
                    # Test JSON Dump
                    _ = resp_model.model_dump_json()
                    serialized_count += 1
                except Exception as e:
                    print(f"   ❌ Error serializing beam {b.id}")
                    with open("error.log", "w") as f:
                         f.write(str(e))
                    break
                    
            print(f"   ✅ Successfully serialized {serialized_count}/{len(beams)} beams.")
            
            if serialized_count == len(beams):
                 print("🎉 Success! All beams serialized correctly.")
            else:
                 print("💥 Some beams failed serialization.")
            
        except Exception as e:
            print("💥 CRITICAL FAILURE in Fetch Logic:")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(debug_spatial_fetch())
