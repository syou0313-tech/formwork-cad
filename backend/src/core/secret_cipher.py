"""設定の読込みを伴わない暗号の部品。製品と交換の道具で同じ形式を使う。"""
import base64
import hashlib

from cryptography.fernet import Fernet


def fernet_from_secret(secret: str) -> Fernet:
    # 旧版の JWT_SECRET_KEY からの導出と同じ。既存の暗号文を変えない。
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encryption_key_problem(secret: str) -> str | None:
    """乱数の質は判定できない。空・既知の既定値・短い値を拒否する。"""
    if not secret.strip():
        return "未設定（空）です"
    if "dev-secret-key" in secret:
        return "開発用の既定値のままです"
    if len(secret.strip()) < 32:
        return "短すぎます（32文字以上が必要）"
    return None
