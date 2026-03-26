"""
招待API テスト
"""
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security import generate_invitation_token
from src.db.models import Invitation, Organization, User


class TestInvitationCreate:
    """招待作成テスト"""

    async def test_create_invitation_success(
        self, client: AsyncClient, test_user: User, auth_cookies: dict
    ):
        """招待作成成功（URLがレスポンスに含まれる）"""
        response = await client.post(
            "/api/invitations",
            cookies=auth_cookies,
            json={
                "email": "newuser@test.com",
                "role": "member",
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "newuser@test.com"
        assert data["role"] == "member"
        assert "invitation_link" in data  # UX要件: URLがレスポンスに含まれる
        assert "expires_at" in data

    async def test_create_invitation_admin_only(
        self, client: AsyncClient, member_auth_cookies: dict
    ):
        """管理者のみ招待作成可能"""
        response = await client.post(
            "/api/invitations",
            cookies=member_auth_cookies,
            json={
                "email": "newuser@test.com",
                "role": "member",
            }
        )

        # memberは招待作成不可
        assert response.status_code == 403


class TestInvitationVerify:
    """招待検証テスト"""

    @pytest.fixture
    async def valid_invitation(
        self, async_db_session: AsyncSession, test_organization: Organization, test_user: User
    ) -> Invitation:
        """有効な招待"""
        from datetime import datetime, timedelta

        invitation = Invitation(
            id=uuid4(),
            organization_id=test_organization.id,
            email="invited@test.com",
            role="member",
            token=generate_invitation_token(),
            invited_by=test_user.id,
            expires_at=datetime.utcnow() + timedelta(hours=24),
        )
        async_db_session.add(invitation)
        await async_db_session.commit()
        await async_db_session.refresh(invitation)
        return invitation

    @pytest.fixture
    async def expired_invitation(
        self, async_db_session: AsyncSession, test_organization: Organization, test_user: User
    ) -> Invitation:
        """期限切れ招待"""
        from datetime import datetime, timedelta

        invitation = Invitation(
            id=uuid4(),
            organization_id=test_organization.id,
            email="expired@test.com",
            role="member",
            token=generate_invitation_token(),
            invited_by=test_user.id,
            expires_at=datetime.utcnow() - timedelta(hours=1),  # 過去
        )
        async_db_session.add(invitation)
        await async_db_session.commit()
        await async_db_session.refresh(invitation)
        return invitation

    async def test_verify_valid_invitation(
        self, client: AsyncClient, valid_invitation: Invitation
    ):
        """有効な招待の検証成功"""
        response = await client.get(
            f"/api/invitations/verify/{valid_invitation.token}"
        )

        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is True
        assert data["email"] == "invited@test.com"

    async def test_verify_expired_invitation(
        self, client: AsyncClient, expired_invitation: Invitation
    ):
        """期限切れ招待は無効"""
        response = await client.get(
            f"/api/invitations/verify/{expired_invitation.token}"
        )

        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is False

    async def test_verify_nonexistent_invitation(self, client: AsyncClient):
        """存在しない招待"""
        response = await client.get(
            "/api/invitations/verify/nonexistent_token"
        )

        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is False


class TestInvitationAccept:
    """招待受諾テスト"""

    @pytest.fixture
    async def valid_invitation(
        self, async_db_session: AsyncSession, test_organization: Organization, test_user: User
    ) -> Invitation:
        """有効な招待"""
        from datetime import datetime, timedelta

        invitation = Invitation(
            id=uuid4(),
            organization_id=test_organization.id,
            email="accept@test.com",
            role="member",
            token=generate_invitation_token(),
            invited_by=test_user.id,
            expires_at=datetime.utcnow() + timedelta(hours=24),
        )
        async_db_session.add(invitation)
        await async_db_session.commit()
        await async_db_session.refresh(invitation)
        return invitation

    async def test_accept_invitation_success(
        self, client: AsyncClient, valid_invitation: Invitation
    ):
        """招待受諾成功"""
        response = await client.post(
            "/api/invitations/accept",
            json={
                "token": valid_invitation.token,
                "password": "newpassword123",
                "full_name": "新規ユーザー",
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "access_token" in response.cookies  # 自動ログイン

    async def test_accept_invitation_twice(
        self, client: AsyncClient, valid_invitation: Invitation
    ):
        """同じ招待を2回受諾できない"""
        # 1回目
        await client.post(
            "/api/invitations/accept",
            json={
                "token": valid_invitation.token,
                "password": "newpassword123",
                "full_name": "ユーザー1",
            }
        )

        # 2回目
        response = await client.post(
            "/api/invitations/accept",
            json={
                "token": valid_invitation.token,
                "password": "anotherpassword",
                "full_name": "ユーザー2",
            }
        )

        assert response.status_code == 400  # 使用済み
