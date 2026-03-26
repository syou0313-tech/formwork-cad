"""
シンプルなユーザー作成スクリプト
"""
import asyncio
import sys
sys.path.insert(0, '/app')

import bcrypt
from sqlalchemy import select, text
from src.db.session import async_session_maker
from src.db.models import User, Organization


async def main():
    # bcryptで直接ハッシュ生成
    password = "password123"
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    print(f"ハッシュ生成: {hashed[:30]}... (len={len(hashed)})")
    
    async with async_session_maker() as db:
        # 組織ID取得
        result = await db.execute(select(Organization.id).limit(1))
        org_id = result.scalar_one_or_none()
        if not org_id:
            print("組織が見つかりません")
            return
        print(f"組織ID: {org_id}")
        
        # 既存ユーザー削除 & 新規作成（SQL直接）
        await db.execute(
            text("DELETE FROM users WHERE email = :email"),
            {"email": "admin@example.com"}
        )
        await db.execute(
            text("""
                INSERT INTO users (email, hashed_password, full_name, role, organization_id, is_active)
                VALUES (:email, :hash, :name, :role, :org_id, true)
            """),
            {
                "email": "admin@example.com",
                "hash": hashed,
                "name": "テスト管理者",
                "role": "admin",
                "org_id": str(org_id),
            }
        )
        await db.commit()
        
        # 確認
        result = await db.execute(
            text("SELECT email, LENGTH(hashed_password) FROM users WHERE email = :email"),
            {"email": "admin@example.com"}
        )
        row = result.fetchone()
        print(f"作成完了: {row[0]}, ハッシュ長={row[1]}")
        print("ログイン: admin@example.com / password123")


if __name__ == "__main__":
    asyncio.run(main())
