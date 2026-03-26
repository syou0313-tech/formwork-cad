"""Fix password hash for admin user"""
import asyncio
from src.db.session import async_session_maker
from src.core.security import get_password_hash
from sqlalchemy import text

async def fix_password():
    # Generate correct hash
    new_hash = get_password_hash('password')
    print(f"New hash: {new_hash}")
    
    async with async_session_maker() as db:
        # Use parameterized query to avoid escaping issues
        await db.execute(
            text("UPDATE users SET hashed_password = :hash WHERE email = :email"),
            {"hash": new_hash, "email": "admin@example.com"}
        )
        await db.commit()
        print("Password hash updated successfully!")
        
        # Verify
        result = await db.execute(text("SELECT hashed_password FROM users WHERE email = 'admin@example.com'"))
        row = result.fetchone()
        print(f"Stored hash: {row[0]}")

asyncio.run(fix_password())
