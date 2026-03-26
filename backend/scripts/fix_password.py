"""
SQLAlchemyで正しいパスワードハッシュを設定
"""
import asyncio
import sys
sys.path.insert(0, '/app')

import bcrypt
from sqlalchemy import select, update

from src.db.session import async_session_maker
from src.db.models import User


async def main():
    # 正しいbcryptハッシュを生成
    password = b'password123'
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(password, salt).decode()
    print(f"Hash generated (len={len(hashed)}): {hashed}")
    
    async with async_session_maker() as db:
        # 更新
        stmt = (
            update(User)
            .where(User.email == "admin@example.com")
            .values(hashed_password=hashed)
        )
        await db.execute(stmt)
        await db.commit()
        
        # 確認
        result = await db.execute(
            select(User.email, User.hashed_password).where(User.email == "admin@example.com")
        )
        row = result.fetchone()
        if row:
            print(f"Updated: email={row[0]}, hash_len={len(row[1])}")
            print(f"Hash prefix: {row[1][:30]}...")
        else:
            print("User not found!")


if __name__ == "__main__":
    asyncio.run(main())
