"""Password verification check script"""
import asyncio
from src.db.session import async_session_maker
from src.core.security import verify_password
from sqlalchemy import text

async def check_password():
    async with async_session_maker() as db:
        result = await db.execute(text("SELECT email, hashed_password FROM users WHERE email = 'admin@example.com'"))
        row = result.fetchone()
        if row:
            print(f"Email: {row[0]}")
            print(f"Hash (first 30 chars): {row[1][:30]}...")
            print(f"Hash length: {len(row[1])}")
            is_valid = verify_password('password', row[1])
            print(f"Password 'password' valid: {is_valid}")
        else:
            print("User not found!")

asyncio.run(check_password())
