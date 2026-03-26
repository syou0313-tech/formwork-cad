import asyncio
import json
from shapely.geometry import shape
from httpx import AsyncClient, ASGITransport
from app.main import app

async def verify_api():
    print("[INFO] Setting up AsyncClient with ASGITransport...")
    transport = ASGITransport(app=app)
    
    # テストデータ: 2つの重なる矩形
    target_geojson = {
        "type": "Polygon",
        "coordinates": [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]
    }
    
    tool_geojson = {
        "type": "Polygon",
        "coordinates": [[[5, 5], [15, 5], [15, 15], [5, 15], [5, 5]]]
    }
    
    print(f"[INFO] Target Area: {shape(target_geojson).area}")
    
    payload = {
        "target": target_geojson,
        "tool": tool_geojson
    }
    
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        print("[INFO] Sending Request to /api/spatial-calc/calculate/difference ...")
        response = await client.post("/api/spatial-calc/calculate/difference", json=payload)
    
        if response.status_code != 200:
            print(f"[ERROR] API Request Failed: {response.status_code}")
            print(response.text)
            return

        data = response.json()
        result_geojson = data.get("result")
        
        if not result_geojson:
            print("[WARN] Result is empty")
            return
            
        res_shape = shape(result_geojson)
        print(f"[INFO] Result Geometry Type: {res_shape.geom_type}")
        print(f"[INFO] Result Area: {res_shape.area}")
        
        if abs(res_shape.area - 75.0) < 0.001:
            print("✅ Verification SUCCESS!")
        else:
            print(f"❌ Verification FAILED. Expected 75.0, got {res_shape.area}")

if __name__ == "__main__":
    asyncio.run(verify_api())
