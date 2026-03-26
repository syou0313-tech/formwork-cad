#!/usr/bin/env python3
"""
ユーザー管理用CLIスクリプト
使用法:
  python scripts/manage_users.py create-superuser --email <email> --password <pass>
"""
import sys
import os
import asyncio
import argparse
from sqlalchemy import select

# パス設定: backendルート(/app)をPYTHONPATHに追加してsrcをインポート可能にする
# このファイルは backend/scripts/manage_users.py にあると仮定
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from src.db.session import async_session_maker
from src.db.models import User, Organization
from src.core.security import get_password_hash


async def create_superuser(email, password):
    """管理者ユーザーを作成または更新する"""
    print(f"Connecting to database...")
    async with async_session_maker() as db:
        # 1. 組織の確認・作成
        res = await db.execute(select(Organization).limit(1))
        org = res.scalar_one_or_none()
        
        if not org:
            print("Organization not found. Creating default organization...")
            org = Organization(name="Default Org", slug="default")
            db.add(org)
            await db.commit()
            await db.refresh(org)
        else:
            print(f"Using existing organization: {org.name} ({org.id})")
        
        # 2. ユーザーの確認・作成
        res = await db.execute(select(User).where(User.email == email))
        user = res.scalar_one_or_none()
        
        hashed = get_password_hash(password)
        
        if user:
            print(f"User {email} exists. Updating password and role...")
            user.hashed_password = hashed
            user.role = "admin"
            user.is_active = True
        else:
            print(f"Creating new superuser: {email}")
            user = User(
                email=email,
                hashed_password=hashed,
                full_name="Super User",
                role="admin",
                organization_id=org.id,
                is_active=True
            )
            db.add(user)
        
        await db.commit()
        print(f"Successfully configured superuser: {email}")


def main():
    parser = argparse.ArgumentParser(description="Formwork CAD User Management CLI")
    subparsers = parser.add_subparsers(dest="command", required=True, help="Command to run")
    
    # create-superuser command
    p_create = subparsers.add_parser("create-superuser", help="Create or update a superuser")
    p_create.add_argument("--email", required=True, help="Admin email address")
    p_create.add_argument("--password", required=True, help="Admin password")
    
    args = parser.parse_args()
    
    if args.command == "create-superuser":
        try:
            asyncio.run(create_superuser(args.email, args.password))
        except Exception as e:
            print(f"Error: {e}")
            sys.exit(1)


if __name__ == "__main__":
    main()
