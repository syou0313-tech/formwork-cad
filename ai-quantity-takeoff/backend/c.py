import sys
sys.path.insert(0, '/app')
from app.db.database import async_session_maker
from app.services.spatial_calculator import SpatialCalculator
import asyncio
from uuid import UUID

PID = UUID("00000000-0000-0000-0000-000000000001")

async def main():
    async with async_session_maker() as s:
        calc = SpatialCalculator(s)
        try:
            res = await calc.calculate_net_geometries(PID)
            print("OK")
            print(res.get("message", "No message"))
        except Exception as e:
            with open("error_c.log", "w") as f:
                f.write(f"Error: {e}\n")
                import traceback
                traceback.print_exc(file=f)
            sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())
