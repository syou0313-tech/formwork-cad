import asyncio
import os
import sys
from uuid import UUID
from dotenv import load_dotenv

# Add parent dir to path to import app modules
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Find .env file (Traverse up)
current_dir = os.path.dirname(os.path.abspath(__file__))
# Aim for ai-quantity-takeoff/.env
# script is in backend/scripts
# backend is in ai-quantity-takeoff
# so ../../.env
correct_env_path = os.path.normpath(os.path.join(current_dir, "..", "..", ".env"))

if os.path.exists(correct_env_path):
    print(f"Loading .env from: {correct_env_path}")
    load_dotenv(correct_env_path)
else:
    print(f"Warning: .env file not found at {correct_env_path}")
    # Fallback traversal
    env_path = None
    for i in range(5):
        candidate = os.path.join(current_dir, ".env")
        if os.path.exists(candidate):
            env_path = candidate
            break
        current_dir = os.path.dirname(current_dir)
    if env_path: load_dotenv(env_path)

from app.db.supabase_client import get_supabase

# Fixed Demo Project ID
DEMO_PROJECT_ID = "00000000-0000-0000-0000-000000000001"

async def seed_data():
    client = get_supabase()
    print("Connecting to Supabase...")

    # 1. Create Demo Project
    print(f"Upserting Demo Project: {DEMO_PROJECT_ID}")
    project_data = {
        "id": DEMO_PROJECT_ID,
        "name": "Demo Project (Otemachi)",
        "description": "Auto-generated demo project for estimation testing",
        "status": "active"
    }
    
    # Try insert, if fail assume exists (Supabase doesn't have native upsert in simple client wrapper maybe? 
    # The client method is `client.table(...).upsert(...)`)
    try:
        res = client.table("projects").upsert(project_data).execute()
        print("Project Upserted:", res.data)
    except Exception as e:
        print("Project Creation Error (might exist):", e)

    # 2. Clear existing items for this project to avoid dups
    try:
        client.table("estimation_items").delete().eq("project_id", DEMO_PROJECT_ID).execute()
        print("Cleared old items.")
    except Exception as e:
        print("Clear Items Error:", e)

    # 3. Create Hierarchical Items
    # Structure:
    # - Concrete Works (Root)
    #   - 1F Slab (Child)
    #   - 1F Wall (Child)
    # - Formwork (Root)
    
    # Root 1
    root1_data = {
        "project_id": DEMO_PROJECT_ID,
        "name": "01. Concrete Works",
        "unit": "ls",
        "quantity": 1,
        "unit_price": 0,
        "is_locked": True, # Folder
    }
    res = client.table("estimation_items").insert(root1_data).execute()
    root1_id = res.data[0]['id']
    print(f"Created Root 1: {root1_id}")

    # Child 1.1
    child1_1_data = {
        "project_id": DEMO_PROJECT_ID,
        "parent_id": root1_id,
        "name": "1F Slab Concrete (24-18-20)",
        "unit": "m3",
        "quantity": 150.5,
        "unit_price": 18500
    }
    
    # Child 1.2
    child1_2_data = {
        "project_id": DEMO_PROJECT_ID,
        "parent_id": root1_id,
        "name": "1F Wall Concrete",
        "unit": "m3",
        "quantity": 85.0,
        "unit_price": 18500
    }
    
    client.table("estimation_items").insert([child1_1_data, child1_2_data]).execute()
    print("Created Children for Root 1")

    # Root 2
    root2_data = {
        "project_id": DEMO_PROJECT_ID,
        "name": "02. Formwork Works",
        "unit": "ls",
        "quantity": 1,
        "unit_price": 0,
        "is_locked": True
    }
    res = client.table("estimation_items").insert(root2_data).execute()
    root2_id = res.data[0]['id']
    
    # Child 2.1
    child2_1_data = {
        "project_id": DEMO_PROJECT_ID,
        "parent_id": root2_id,
        "name": "General Formwork (Plywood)",
        "unit": "m2",
        "quantity": 1200.0,
        "unit_price": 4500
    }
    client.table("estimation_items").insert(child2_1_data).execute()
    print("Created hierarchy successfully.")

if __name__ == "__main__":
    asyncio.run(seed_data())
