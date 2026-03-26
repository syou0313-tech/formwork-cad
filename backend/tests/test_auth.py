"""
認証API テスト
"""
from httpx import AsyncClient

from src.db.models import User


class TestAuthLogin:
    """ログインAPIテスト"""

    async def test_login_success(self, client: AsyncClient, test_user: User):
        """正常ログイン"""
        response = await client.post(
            "/api/auth/login",
            json={
                "email": test_user.email,
                "password": "password123",
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["user"]["email"] == test_user.email
        assert "access_token" in response.cookies

    async def test_login_wrong_password(self, client: AsyncClient, test_user: User):
        """パスワード間違い"""
        response = await client.post(
            "/api/auth/login",
            json={
                "email": test_user.email,
                "password": "wrongpassword",
            }
        )

        assert response.status_code == 401

    async def test_login_nonexistent_user(self, client: AsyncClient):
        """存在しないユーザー"""
        response = await client.post(
            "/api/auth/login",
            json={
                "email": "nonexistent@test.com",
                "password": "password123",
            }
        )

        assert response.status_code == 401


class TestAuthMe:
    """ユーザー情報取得テスト"""

    async def test_me_authenticated(self, client: AsyncClient, test_user: User, auth_cookies: dict):
        """認証済みでユーザー情報取得"""
        response = await client.get(
            "/api/auth/me",
            cookies=auth_cookies
        )

        assert response.status_code == 200
        data = response.json()
        assert data["email"] == test_user.email
        assert data["role"] == "owner"

    async def test_me_unauthenticated(self, client: AsyncClient):
        """未認証でアクセス拒否"""
        response = await client.get("/api/auth/me")

        assert response.status_code == 401


class TestAuthLogout:
    """ログアウトテスト"""

    async def test_logout(self, client: AsyncClient, auth_cookies: dict):
        """正常ログアウト"""
        response = await client.post(
            "/api/auth/logout",
            cookies=auth_cookies
        )

        assert response.status_code == 200
        # Cookie削除確認
        assert response.cookies.get("access_token") == "" or "access_token" not in response.cookies
