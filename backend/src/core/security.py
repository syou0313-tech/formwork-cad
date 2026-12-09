"""
セキュリティユーティリティ
JWT生成/検証、パスワードハッシュ
"""
import secrets
import hashlib
from datetime import datetime, timedelta
from uuid import UUID

import bcrypt
from jose import JWTError, jwt
from pydantic import BaseModel

from src.config import settings

# JWT設定は settings から取得する
ALGORITHM = "HS256"

# 新たに設定する時だけ適用する。既存のパスワードでのログインは維持する。
_COMMON_PASSWORDS = frozenset({
    "password", "password1", "password123", "password1234", "password!",
    "12345678", "123456789", "1234567890", "12345678910", "87654321",
    "qwerty123", "qwertyuiop", "asdfghjk", "abcdefgh", "abc12345",
    "11111111", "00000000", "aaaaaaaa", "iloveyou", "letmein123",
    "welcome1", "welcome123", "admin123", "admin1234", "changeme",
})


def normalize_email(email: str) -> str:
    """保存・照合に使うメールの正規形（前後の空白を落として小文字化）

    なぜ必要か（2026-08-04 の敵対検証で実測された締め出し）:
        重複判定は `func.lower(User.email)` で大小無視に統一されたのに、
        **ユーザー行に保存する値は招待に入力された表記のまま**だった。
        pydantic の EmailStr はドメイン部だけを小文字化しローカル部の大小を保つため、
        管理者が `Taro.Yamada@Example.com` を招待すると DB には
        `Taro.Yamada@example.com` という「招待した側も招待された側も知らない
        第三の表記」が入る。ログインは完全一致だったので、
        本人が届いた表記で入れても全部小文字で入れても 401 になり、
        文言は「メールアドレスまたはパスワードが正しくありません」でパスワード誤りと
        区別できず、本人にも管理者にも原因が分からず自力で回復できなかった。

    対処は入口での正規化（ここ）と、ログインの大小無視引き（src/api/auth.py）の両方。
    片方だけだと、既に第三の表記で入っている行が救えない／新規で増え続ける。
    """
    return email.strip().lower()


def password_policy_error(password: str) -> str | None:
    if len(password) < 8:
        return "パスワードは8文字以上である必要があります"
    try:
        byte_length = len(password.encode('utf-8'))
    except UnicodeEncodeError:
        return "パスワードに使用できない文字が含まれています"
    if byte_length > 72:
        return "パスワードが長すぎます（半角72文字、日本語はおおむね24文字まで）"
    if password.strip().casefold() in _COMMON_PASSWORDS:
        return "よく使われるパスワードは設定できません。別のパスワードを選んでください"
    return None


class TokenPayload(BaseModel):
    """JWTペイロード"""
    sub: str  # user_id
    org_id: str  # organization_id (IDOR対策)
    role: str
    exp: datetime
    type: str  # "access" or "refresh"
    ver: int = 0  # 世代の無い移行前の通行証は、失効させるまで世代0


def token_digest(token: str) -> str:
    """十分な乱数を含む通行証を、再利用できない照合値にする。"""
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def token_matches_user(payload: TokenPayload, user) -> bool:
    """既存の利用者読み込みに相乗りし、追加のDB問い合わせをしない。"""
    return bool(user and user.is_active
                and payload.sub == str(user.id)
                and payload.org_id == str(user.organization_id)
                and payload.ver == (user.token_version or 0))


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
    expires_delta: timedelta | None = None,
    *, token_version: int = 0,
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
        "type": "access",
        "ver": token_version,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=ALGORITHM)


def create_refresh_token(
    user_id: UUID,
    organization_id: UUID,
    role: str,
    expires_delta: timedelta | None = None,
    *, token_version: int = 0,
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
        "ver": token_version,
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

        version = payload.get('ver', 0)
        if type(version) is not int or version < 0:
            return None
        # 署名済みでも不正なIDは認証失敗とし、依存先で500にしない。
        UUID(payload['sub'])
        UUID(payload['org_id'])

        return TokenPayload(
            sub=payload["sub"],
            org_id=payload["org_id"],
            role=payload["role"],
            exp=datetime.fromtimestamp(payload["exp"]),
            type=payload["type"],
            ver=version,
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
