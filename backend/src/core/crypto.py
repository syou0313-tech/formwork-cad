"""秘密情報の対称暗号化（Fernet）

2026-06-12 追加: 組織別の Gemini APIキー等を DB に保存する際、平文を置かず
Fernet で暗号化する（feedback_api_key_management: 管理画面UI→DB暗号化）。

SECRET_ENCRYPTION_KEY から鍵を導出する。空の場合だけ従来どおり
JWT_SECRET_KEY を使う。署名を替える前に、暗号用設定へ旧値を固定するか、
保存値を新しい暗号鍵で暗号化し直す（docs/production-deploy.md 第8節）。
明示した鍵で読めない時に署名鍵を試すことはしない。
"""
from cryptography.fernet import Fernet, InvalidToken

from src.config import settings
from src.core.secret_cipher import fernet_from_secret


def _fernet() -> Fernet:
    return fernet_from_secret(settings.SECRET_ENCRYPTION_KEY or settings.JWT_SECRET_KEY)


def encrypt_secret(plaintext: str) -> str:
    """平文を暗号化して保存用の文字列を返す"""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(token: str) -> str | None:
    """暗号文を復号する。鍵不一致・破損時は None（復号不能を秘匿失敗扱いにしない）"""
    try:
        return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None
