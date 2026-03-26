import asyncio
import sys
import argparse
from sqlalchemy import select
from src.db.session import get_db_session
from src.db.models import User
from src.core.security import get_password_hash

async def main():
    parser = argparse.ArgumentParser(description="Set user password")
    parser.add_argument("email", help="User email")
    parser.add_argument("password", help="New password")
    args = parser.parse_args()

    async with get_db_session() as session:
        result = await session.execute(select(User).where(User.email == args.email))
        user = result.scalar_one_or_none()
        
        if not user:
            print(f"Error: User {args.email} not found.")
            return

        print(f"Updating password for {user.email}...")
        user.hashed_password = get_password_hash(args.password)
        user.is_active = True # Ensure active
        
        await session.commit()
        print(f"Success: Password for {args.email} has been updated.")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
