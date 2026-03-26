import asyncio
import sys
import os
sys.path.append(os.getcwd()) # Backend root to sys.path
from sqlalchemy import select
from src.db.session import async_session_maker
from src.db.models import User
from src.core.security import get_password_hash, verify_password

async def check_users():
    async with async_session_maker() as session:
        result = await session.execute(select(User))
        users = result.scalars().all()
        print(f"Total users: {len(users)}")
        for u in users:
            print(f"User: {u.email} (Active: {u.is_active})")
        
        # Check for test user
        target_email = "test_admin@example.com"
        target_user = next((u for u in users if u.email == target_email), None)
        
        if not target_user:
            print(f"User {target_email} NOT FOUND. Creating...")
            new_user = User(
                email=target_email,
                hashed_password=get_password_hash("password123"),
                full_name="Test Admin",
                is_active=True,
                is_superuser=True
            )
            session.add(new_user)
            await session.commit()
            print(f"User {target_email} created successfully.")
        else:
            print(f"User {target_email} FOUND.")
            # Verify password? (Cannot verify hash easily without known plain, but let's reset it to be sure)
            print(f"Resetting password for {target_email} to 'password123' to be sure.")
            target_user.hashed_password = get_password_hash("password123")
            session.add(target_user)
            await session.commit()
            print("Password reset complete.")
        
        # Verify
        is_valid = verify_password("password123", target_user.hashed_password)
        print(f"VERIFICATION: Password 'password123' matches hash? {is_valid}")
        if not is_valid:
            print("CRITICAL: Password mismatch immediately after set!")


if __name__ == "__main__":
    # Windows Selector Loop Policy fix
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(check_users())
