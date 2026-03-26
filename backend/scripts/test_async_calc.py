import asyncio
import sys
import os
import httpx
import time

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

BASE_URL = "http://localhost:8001/api"
# Use the known project ID from debug_db.txt for "Antigravity Showcase (High Density)"
PROJECT_ID = "8bf5e2f3-3491-4ebf-b2cd-4488a99097b6" 

async def main():
    print(f"=== Testing Async Calculation Flow for Project {PROJECT_ID} ===")
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        # 1. Start Calculation
        print("1. Starting calculation...")
        response = await client.post(
            f"{BASE_URL}/spatial-calc/calculate/quantities",
            params={"project_id": PROJECT_ID}
        )
        
        if response.status_code != 202:
            print(f"FAILED: Expected 202 Accepted, got {response.status_code}")
            print(f"Response Body: {response.content}")
            return

        data = response.json()
        task_id = data["task_id"]
        print(f"-> Task started. ID: {task_id}")

        # 2. Poll Status
        print("2. Polling status...")
        start_time = time.time()
        while True:
            status_res = await client.get(f"{BASE_URL}/spatial-calc/tasks/{task_id}")
            task_data = status_res.json()
            status = task_data["status"]
            print(f"   Status: {status}")

            if status == "COMPLETED":
                print("-> Task COMPLETED!")
                print("Result Summary:")
                print(task_data["result"])
                break
            elif status == "FAILED":
                print("-> Task FAILED!")
                print(f"Error: {task_data['error']}")
                break
            
            if time.time() - start_time > 60:
                print("-> TIMEOUT (60s)")
                break
            
            await asyncio.sleep(2)

    print("=== Test Finished ===")

if __name__ == "__main__":
    asyncio.run(main())
