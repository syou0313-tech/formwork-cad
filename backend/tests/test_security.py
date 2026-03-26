"""
セキュリティユーティリティ ユニットテスト (DB不要)
"""
import pytest
from datetime import datetime, timedelta
from uuid import uuid4


class TestPasswordHashing:
    """パスワードハッシュテスト"""

    def test_password_hash_and_verify(self):
        """ハッシュ化と検証が正しく動作"""
        from src.core.security import get_password_hash, verify_password
        
        password = "testpassword123"
        hashed = get_password_hash(password)
        
        assert hashed != password
        assert verify_password(password, hashed) is True
        assert verify_password("wrongpassword", hashed) is False

    def test_different_passwords_produce_different_hashes(self):
        """異なるパスワードは異なるハッシュを生成"""
        from src.core.security import get_password_hash
        
        hash1 = get_password_hash("password1")
        hash2 = get_password_hash("password2")
        
        assert hash1 != hash2


class TestJWTTokens:
    """JWTトークンテスト"""

    def test_create_and_verify_access_token(self):
        """アクセストークン生成と検証"""
        from src.core.security import create_access_token, verify_token
        
        user_id = uuid4()
        org_id = uuid4()
        
        token = create_access_token(
            user_id=user_id,
            organization_id=org_id,
            role="admin"
        )
        
        payload = verify_token(token, expected_type="access")
        
        assert payload is not None
        assert payload.sub == str(user_id)
        assert payload.org_id == str(org_id)
        assert payload.role == "admin"
        assert payload.type == "access"

    def test_create_and_verify_refresh_token(self):
        """リフレッシュトークン生成と検証"""
        from src.core.security import create_refresh_token, verify_token
        
        user_id = uuid4()
        org_id = uuid4()
        
        token = create_refresh_token(
            user_id=user_id,
            organization_id=org_id,
            role="member"
        )
        
        payload = verify_token(token, expected_type="refresh")
        
        assert payload is not None
        assert payload.type == "refresh"

    def test_wrong_token_type_fails(self):
        """間違ったトークンタイプは検証失敗"""
        from src.core.security import create_access_token, verify_token
        
        token = create_access_token(
            user_id=uuid4(),
            organization_id=uuid4(),
            role="admin"
        )
        
        # accessトークンをrefreshとして検証
        payload = verify_token(token, expected_type="refresh")
        assert payload is None

    def test_invalid_token_fails(self):
        """無効なトークンは検証失敗"""
        from src.core.security import verify_token
        
        payload = verify_token("invalid_token")
        assert payload is None


class TestInvitationToken:
    """招待トークンテスト"""

    def test_generate_invitation_token(self):
        """招待トークン生成"""
        from src.core.security import generate_invitation_token
        
        token1 = generate_invitation_token()
        token2 = generate_invitation_token()
        
        assert len(token1) == 64
        assert token1 != token2  # 毎回異なるトークン


class TestPermissions:
    """権限テスト"""

    def test_role_hierarchy(self):
        """ロール階層が正しく機能"""
        from src.core.permissions import Role, has_permission
        
        # owner は全権限を持つ
        assert has_permission("owner", Role.OWNER) is True
        assert has_permission("owner", Role.ADMIN) is True
        assert has_permission("owner", Role.MEMBER) is True
        assert has_permission("owner", Role.VIEWER) is True
        
        # admin は owner 権限を持たない
        assert has_permission("admin", Role.OWNER) is False
        assert has_permission("admin", Role.ADMIN) is True
        assert has_permission("admin", Role.MEMBER) is True
        
        # member は admin 権限を持たない
        assert has_permission("member", Role.ADMIN) is False
        assert has_permission("member", Role.MEMBER) is True
        
        # viewer は最小権限
        assert has_permission("viewer", Role.MEMBER) is False
        assert has_permission("viewer", Role.VIEWER) is True
