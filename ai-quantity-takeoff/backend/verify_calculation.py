
import asyncio
import sys
import uuid
sys.path.insert(0, '/app')

from app.db.database import async_session_maker
from app.services.spatial_calculator import SpatialCalculator

PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

async def verify():
    async with async_session_maker() as session:
        print("🚀 Starting calculation verification...")
        calculator = SpatialCalculator(session)
        
        try:
            results = await calculator.calculate_net_geometries(str(PROJECT_ID))
            print("✅ Calculation successful!")
            print(results)
        except Exception as e:
            with open("verify_error.log", "w") as f:
                f.write(f"❌ Calculation failed: {e}\n")
                import traceback
                traceback.print_exc(file=f)
            sys.exit(1)

if __name__ == "__main__":
    asyncio.run(verify())
