"""秘密情報の対称暗号化（Fernet）

2026-06-12 追加: 組織別の Gemini APIキー等を DB に保存する際、平文を置かず
Fernet で暗号化する（feedback_api_key_management: 管理画面UI→DB暗号化）。

鍵の導出: 専用の暗号鍵 env を増やさず、既存の JWT_SECRET_KEY から
SHA-256 で 32 バイト鍵を導出して Fernet 鍵（urlsafe base64）にする。
→ JWT_SECRET_KEY を本番値に変えれば暗号鍵も連動する。
注意: JWT_SECRET_KEY をローテーションすると既存の暗号文は復号できなくなる
（その場合は APIキーを再入力する運用。秘密情報なので失効＝安全側）。
"""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from src.config import settings


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.JWT_SECRET_KEY.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    """平文を暗号化して保存用の文字列を返す"""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(token: str) -> str | None:
    """暗号文を復号する。鍵不一致・破損時は None（復号不能を秘匿失敗扱いにしない）"""
    try:
        return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None
