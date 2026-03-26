#!/usr/bin/env python
"""
初期管理者作成スクリプト

使用方法:
    python -m scripts.create_admin
"""
import asyncio
import sys
import os

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from getpass import getpass
from uuid import uuid4
import re


async def main():
    """初期管理者を作成"""
    print("\n" + "=" * 50)
    print("型枠積算CAD - 初期管理者セットアップ")
    print("=" * 50 + "\n")

    # 入力取得
    org_name = input("組織名を入力してください: ").strip()
    if not org_name:
        print("❌ 組織名は必須です")
        return

    # slugを組織名から生成
    slug = re.sub(r'[^\w\s-]', '', org_name.lower())
    slug = re.sub(r'[-\s]+', '-', slug).strip('-')
    if not slug:
        slug = str(uuid4())[:8]

    email = input("管理者メールアドレス: ").strip()
    if not email or "@" not in email:
        print("❌ 有効なメールアドレスを入力してください")
        return

    password = getpass("パスワード (8文字以上): ")
    if len(password) < 8:
        print("❌ パスワードは8文字以上である必要があります")
        return

    password_confirm = getpass("パスワード (確認): ")
    if password != password_confirm:
        print("❌ パスワードが一致しません")
        return

    full_name = input("氏名 (省略可): ").strip() or None

    print("\n確認:")
    print(f"  組織名: {org_name}")
    print(f"  Slug: {slug}")
    print(f"  メール: {email}")
    print(f"  氏名: {full_name or '(未設定)'}")

    confirm = input("\nこの内容で作成しますか？ (y/N): ").strip().lower()
    if confirm != "y":
        print("キャンセルしました")
        return

    # DBインポート
    from src.db.session import async_session_maker
    from src.db.models import Organization, User
    from src.core.security import get_password_hash

    async with async_session_maker() as db:
        try:
            # 組織作成
            organization = Organization(
                name=org_name,
                slug=slug,
            )
            db.add(organization)
            await db.flush()  # IDを取得

            # 管理者ユーザー作成
            user = User(
                organization_id=organization.id,
                email=email,
                hashed_password=get_password_hash(password),
                full_name=full_name,
                role="owner",
            )
            db.add(user)

            await db.commit()

            print("\n" + "=" * 50)
            print("✅ セットアップ完了！")
            print("=" * 50)
            print(f"\n組織ID: {organization.id}")
            print(f"組織名: {organization.name}")
            print(f"管理者ID: {user.id}")
            print(f"管理者メール: {user.email}")
            print(f"\nログインURL: http://localhost:3000/login")
            print("\n")

        except Exception as e:
            await db.rollback()
            print(f"\n❌ エラーが発生しました: {e}")
            raise


if __name__ == "__main__":
    asyncio.run(main())
