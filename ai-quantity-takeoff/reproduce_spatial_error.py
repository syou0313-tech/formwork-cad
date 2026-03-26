import asyncio
from uuid import UUID
import sys
import os

# Add backend directory to path
sys.path.append(os.path.join(os.getcwd(), "backend"))

from app.db.database import get_db, async_session_maker
from app.api.spatial import get_beams
from app.models.spatial import SpatialBeam
from sqlalchemy import select

async def main():
    print("Testing get_beams...")
    project_id = "00000000-0000-0000-0000-000000000001"
    
    async with async_session_maker() as session:
        try:
            # Simulate the API call logic
            print(f"Fetching beams for project {project_id}")
            # we can call the service function or just run the query logic to be closer to "MissingGreenlet" source
            # Calling the API function directly is hard due to Depends.
            # So I copy the logic from api/spatial.py
            
            from sqlalchemy.orm import selectinload
            
            stmt = select(SpatialBeam).options(selectinload(SpatialBeam.member_master)).where(SpatialBeam.project_id == UUID(project_id))
            result = await session.execute(stmt)
            beams = result.scalars().all()
            print(f"Fetched {len(beams)} beams")
            
            # Now simulate Pydantic validation (which triggers attribute access)
            from app.schemas.spatial_schemas import SpatialBeamResponse
            
            for beam in beams:
                # Trigger loading
                try:
                    pydantic_model = SpatialBeamResponse.model_validate(beam)
                    # print(f"Beam {beam.id} validated ok")
                except Exception as e:
                    print(f"Error validating beam {beam.id}: {e}")
                    raise e
                    
            print("All beams validated successfully!")
            
        except Exception as e:
            print(f"Caught exception: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        
    asyncio.run(main())
