import asyncio
import sys
import os
from sqlalchemy import select, update

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
from src.db.session import get_db_session
from src.db.models import User, Organization

async def fix():
    async with get_db_session() as db:
        # Get Shin-Ei Org
        res = await db.execute(select(Organization).where(Organization.name == "Shin-Ei Construction"))
        org = res.scalar_one_or_none()
        
        # Get User
        res = await db.execute(select(User).where(User.email == "admin@example.com"))
        user = res.scalar_one_or_none()
        
        if org and user:
            print(f"Moving user {user.email} from {user.organization_id} to {org.id} ({org.name})")
            user.organization_id = org.id
            db.add(user)
            await db.commit()
            print("Done. User migrated.")
        else:
            print("Org or User not found.")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(fix())
