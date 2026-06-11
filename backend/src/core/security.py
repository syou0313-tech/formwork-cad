"""
セキュリティユーティリティ
JWT生成/検証、パスワードハッシュ
"""
import secrets
from datetime import datetime, timedelta
from uuid import UUID

import bcrypt
from jose import JWTError, jwt
from pydantic import BaseModel

from src.config import settings

# JWT設定は settings から取得する
ALGORITHM = "HS256"


class TokenPayload(BaseModel):
    """JWTペイロード"""
    sub: str  # user_id
    org_id: str  # organization_id (IDOR対策)
    role: str
    exp: datetime
    type: str  # "access" or "refresh"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """パスワード検証"""
    try:
        # DBなどがbytes型でなくstr型でハッシュを返してきた場合に対応
        if isinstance(hashed_password, str):
            hashed_bytes = hashed_password.encode('utf-8')
        else:
            hashed_bytes = hashed_password

        return bcrypt.checkpw(
            plain_password.encode('utf-8'),
            hashed_bytes
        )
    except Exception:
        return False


def get_password_hash(password: str) -> str:
    """パスワードハッシュ化"""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')


def create_access_token(
    user_id: UUID,
    organization_id: UUID,
    role: str,
    expires_delta: timedelta | None = None
) -> str:
    """アクセストークン生成"""
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    payload = {
        "sub": str(user_id),
        "org_id": str(organization_id),
        "role": role,
        "exp": expire,
        "type": "access"
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=ALGORITHM)


def create_refresh_token(
    user_id: UUID,
    organization_id: UUID,
    role: str,
    expires_delta: timedelta | None = None
) -> str:
    """リフレッシュトークン生成"""
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    payload = {
        "sub": str(user_id),
        "org_id": str(organization_id),
        "role": role,
        "exp": expire,
        "type": "refresh",
        # jti: トークン一意化。exp は秒精度のため、同一秒内の発行・ローテーションで
        # 同一文字列となり「旧トークン失効」が機能しなくなるのを防ぐ
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=ALGORITHM)


def verify_token(token: str, expected_type: str = "access") -> TokenPayload | None:
    """トークン検証

    Args:
        token: JWTトークン
        expected_type: "access" or "refresh"

    Returns:
        TokenPayload if valid, None if invalid
    """
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[ALGORITHM])

        # トークンタイプチェック
        if payload.get("type") != expected_type:
            return None

        return TokenPayload(
            sub=payload["sub"],
            org_id=payload["org_id"],
            role=payload["role"],
            exp=datetime.fromtimestamp(payload["exp"]),
            type=payload["type"]
        )
    except JWTError as e:
        import logging
        logging.getLogger("auth_debug").error(f"JWT Verification failed: {str(e)}")
        return None
    except Exception as e:
        import logging
        logging.getLogger("auth_debug").error(f"Unexpected token verification error: {str(e)}")
        return None


def generate_invitation_token() -> str:
    """招待トークン生成（64文字のURLセーフランダム文字列）"""
    import secrets
    return secrets.token_urlsafe(48)  # 64文字
