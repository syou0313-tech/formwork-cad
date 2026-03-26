import asyncio
# import uuid
from src.db.session import async_session_maker
from src.api.members import MemberCreate
from src.db.models import Floor, Member
from sqlalchemy import select, delete

async def test_bulk_create():
    async with async_session_maker() as db:
        # 0. Ensure Project and Floor exist
        # Check Project
        from src.db.models import Project
        result = await db.execute(select(Project).limit(1))
        project = result.scalar_one_or_none()
        
        if not project:
            print("Creating dummy project...")
            project = Project(name="Test Project")
            db.add(project)
            await db.commit()
            await db.refresh(project)
            
        project_id = project.id
        
        # Check Floor
        result = await db.execute(select(Floor).where(Floor.project_id == project_id).limit(1))
        floor = result.scalar_one_or_none()
        
        if not floor:
            print("Creating dummy floor...")
            floor = Floor(name="1F", level=0, height=3.0, project_id=project_id)
            db.add(floor)
            await db.commit()
            await db.refresh(floor)

        print(f"Using Floor: {floor.id}")
        floor_id = floor.id
        
        # 2. Prepare Data
        
        # 2. Prepare Data
        bulk_data = [
            MemberCreate(type="COL", name="Test_COL_1", width=0.5, depth=0.5, pos_x=0, pos_y=0, pos_z=0),
            MemberCreate(type="GIR", name="Test_GIR_1", width=0.3, depth=0.6, pos_x=2, pos_y=0, pos_z=0),
        ]
        
        # 3. Call Logic (mimic API handler)
        # Import handler directly or just use logic. 
        # Ideally using httpx to call running API is better for E2E.
        # But here I want to test the db logic quickly or use Client.
        pass

if __name__ == "__main__":
    # Use httpx to test the running server
    import httpx
    import asyncio
    
    # Run the seeding/test logic first
    asyncio.run(test_bulk_create())
    
    async def run_api_test():
        async with httpx.AsyncClient(base_url="http://localhost:8000") as client:
            # Get a floor
            # Assuming project exists from previous tests or seed.
            # List projects
            resp = await client.get("/api/projects")
            if resp.status_code != 200:
                print("Failed to get projects")
                return
            
            projects = resp.json()
            if not projects:
                print("No projects found")
                return
            
            project_id = projects[0]['id']
            floor_id = projects[0]['floors'][0]['id']
            
            print(f"Testing with Floor ID: {floor_id}")
            
            payload = [
                {"type": "COL", "name": "Bulk_COL", "width": 0.6, "depth": 0.6, "pos_x": 10, "pos_y": 0, "pos_z": 10},
                {"type": "WAL", "name": "Bulk_WAL", "width": 0.2, "depth": 2.0, "pos_x": 12, "pos_y": 0, "pos_z": 12}
            ]
            
            resp = await client.post(f"/api/members/floors/{floor_id}/members/bulk", json=payload)
            print(f"Status: {resp.status_code}")
            print(f"Response: {resp.json()}")
            
            if resp.status_code == 200:
                print("Bulk create success!")
                
    asyncio.run(run_api_test())
