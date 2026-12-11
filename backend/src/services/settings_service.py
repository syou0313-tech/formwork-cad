"""組織設定サービス（秘密情報の暗号化保存・取得）

2026-06-12 追加: Gemini APIキーを組織単位で安全に保管・解決する。
- 保存: 管理画面（admin role）から平文を受け取り、Fernet 暗号化して upsert
- 取得: 復号して返す。鍵未設定なら None（呼び出し側が env フォールバック）
"""
import logging
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.crypto import decrypt_secret, encrypt_secret
from src.config import settings

logger = logging.getLogger(__name__)

# 設定キー（DBの organization_settings.key）
GEMINI_API_KEY = "gemini_api_key"
# モデル名（秘密情報ではないが、既存の key-value 基盤に相乗りして
# 組織別上書きを可能にする。未設定なら None → config の env/既定値へフォールバック）
GEMINI_MODEL_PRO = "gemini_model_pro"
GEMINI_MODEL_FLASH = "gemini_model_flash"


class SettingsService:
    @staticmethod
    def ai_setting_keys() -> tuple[str, str, str]:
        prefix = "anthropic" if settings.AI_PROVIDER == "anthropic" else "gemini"
        return f"{prefix}_api_key", f"{prefix}_model_pro", f"{prefix}_model_flash"

    @staticmethod
    async def get_ai_api_key(db: AsyncSession, organization_id: UUID) -> str | None:
        return await SettingsService.get_secret(db, organization_id, SettingsService.ai_setting_keys()[0])

    @staticmethod
    async def get_drawing_ai_api_key(
        db: AsyncSession, organization_id: UUID | None,
    ) -> str | None:
        """Drawing operations must never charge a shared Anthropic key."""
        key = (await SettingsService.get_ai_api_key(db, organization_id)
               if organization_id is not None else None)
        if settings.AI_PROVIDER == "anthropic" and not (key or "").strip():
            from src.core.error_codes import DrawingAIKeyMissing
            raise DrawingAIKeyMissing()
        return key.strip() if key else None

    @staticmethod
    async def get_ai_models(db: AsyncSession, organization_id: UUID) -> tuple[str | None, str | None]:
        _, pro, flash = SettingsService.ai_setting_keys()
        return (await SettingsService.get_secret(db, organization_id, pro),
                await SettingsService.get_secret(db, organization_id, flash))

    @staticmethod
    async def get_secret(db: AsyncSession, organization_id: UUID, key: str) -> str | None:
        """組織の暗号化済み設定値を復号して返す（未設定・復号不能は None）"""
        row = (await db.execute(
            text("""
                SELECT value_encrypted FROM organization_settings
                WHERE organization_id = :oid AND key = :key
            """),
            {"oid": str(organization_id), "key": key},
        )).first()
        if not row:
            return None
        return decrypt_secret(row[0])

    @staticmethod
    async def set_secret(
        db: AsyncSession, organization_id: UUID, key: str, plaintext: str, updated_by: UUID,
    ) -> None:
        """組織の設定値を暗号化して upsert する（commit は呼び出し側）"""
        await db.execute(
            text("""
                INSERT INTO organization_settings
                    (organization_id, key, value_encrypted, updated_by, updated_at)
                VALUES (:oid, :key, :val, :uid, now())
                ON CONFLICT (organization_id, key)
                DO UPDATE SET value_encrypted = EXCLUDED.value_encrypted,
                              updated_by = EXCLUDED.updated_by,
                              updated_at = now()
            """),
            {
                "oid": str(organization_id),
                "key": key,
                "val": encrypt_secret(plaintext),
                "uid": str(updated_by),
            },
        )

    @staticmethod
    async def delete_secret(db: AsyncSession, organization_id: UUID, key: str) -> None:
        await db.execute(
            text("""
                DELETE FROM organization_settings
                WHERE organization_id = :oid AND key = :key
            """),
            {"oid": str(organization_id), "key": key},
        )

    @staticmethod
    async def get_gemini_api_key(db: AsyncSession, organization_id: UUID) -> str | None:
        """組織の Gemini APIキーを取得（管理画面で登録した値）"""
        return await SettingsService.get_secret(db, organization_id, GEMINI_API_KEY)

    @staticmethod
    async def get_gemini_models(
        db: AsyncSession, organization_id: UUID,
    ) -> tuple[str | None, str | None]:
        """組織別のモデル名上書き（pro, flash）。未設定は None＝config へフォールバック"""
        pro = await SettingsService.get_secret(db, organization_id, GEMINI_MODEL_PRO)
        flash = await SettingsService.get_secret(db, organization_id, GEMINI_MODEL_FLASH)
        return pro, flash
