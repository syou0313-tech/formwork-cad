"""AI設定（組織別 Gemini APIキー）の回帰テスト（2026-06-12）

固定する仕様:
- 鍵は Fernet 暗号化で DB 保存され、平文も鍵本体も API から返らない（マスクのみ）
- 管理画面（admin role）のみ登録可・組織スコープ（他組織の鍵を見ない/触らない）
- 形式検証（旧形式 AIza / 新形式 AQ. の2系統）
- 取込パイプラインが project→org の登録キーを解決し、未登録なら env フォールバック
"""
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.crypto import decrypt_secret, encrypt_secret
from src.core.security import create_access_token, get_password_hash
from src.db.models import Organization, User
from src.services.settings_service import GEMINI_API_KEY, SettingsService

# Google AI Studio 形式に似せたダミー（実在しない・テスト専用の文字列）
FAKE_KEY = "AIzaTEST_dummy_key_for_unit_test_000001"


def _cookies(user: User) -> dict:
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role,
    )}


@pytest_asyncio.fixture
async def admin_user(async_db_session: AsyncSession, test_organization: Organization) -> User:
    user = User(
        id=uuid4(), organization_id=test_organization.id,
        email=f"admin-{uuid4()}@test.com",
        hashed_password=get_password_hash("password123"),
        full_name="管理者", role="admin",
    )
    async_db_session.add(user)
    await async_db_session.commit()
    return user


# ============================================================
# 暗号化ユニット
# ============================================================

class TestCrypto:
    def test_roundtrip(self):
        assert decrypt_secret(encrypt_secret(FAKE_KEY)) == FAKE_KEY

    def test_ciphertext_is_not_plaintext(self):
        ct = encrypt_secret(FAKE_KEY)
        assert FAKE_KEY not in ct

    def test_broken_token_returns_none(self):
        assert decrypt_secret("not-a-valid-token") is None


# ============================================================
# SettingsService
# ============================================================

class TestSettingsService:
    async def test_set_get_delete(self, async_db_session, test_organization, test_user):
        oid = test_organization.id
        assert await SettingsService.get_gemini_api_key(async_db_session, oid) is None
        await SettingsService.set_secret(async_db_session, oid, GEMINI_API_KEY, FAKE_KEY, test_user.id)
        await async_db_session.commit()
        assert await SettingsService.get_gemini_api_key(async_db_session, oid) == FAKE_KEY

        # DB には暗号文のみ（平文が入っていない）
        row = (await async_db_session.execute(
            text("SELECT value_encrypted FROM organization_settings WHERE organization_id = :o AND key = :k"),
            {"o": str(oid), "k": GEMINI_API_KEY},
        )).first()
        assert FAKE_KEY not in row[0]

        await SettingsService.delete_secret(async_db_session, oid, GEMINI_API_KEY)
        await async_db_session.commit()
        assert await SettingsService.get_gemini_api_key(async_db_session, oid) is None

    async def test_upsert_overwrites(self, async_db_session, test_organization, test_user):
        oid = test_organization.id
        await SettingsService.set_secret(async_db_session, oid, GEMINI_API_KEY, FAKE_KEY, test_user.id)
        await SettingsService.set_secret(async_db_session, oid, GEMINI_API_KEY, "AIzaSECOND_value_dummy_000002", test_user.id)
        await async_db_session.commit()
        assert await SettingsService.get_gemini_api_key(async_db_session, oid) == "AIzaSECOND_value_dummy_000002"


# ============================================================
# 管理APIエンドポイント
# ============================================================

class TestAiConfigApi:
    async def test_status_none_then_configured(self, client: AsyncClient, admin_user: User):
        client.cookies.update(_cookies(admin_user))
        # 初期は未設定（env も test では未設定想定）
        r0 = await client.get("/api/admin/ai-config")
        assert r0.status_code == 200
        assert r0.json()["configured"] in (True, False)  # env依存。configured判定だけ確認

        # 登録
        r1 = await client.put("/api/admin/ai-config", json={"api_key": FAKE_KEY})
        assert r1.status_code == 200, r1.text
        assert FAKE_KEY not in r1.text, "応答に平文の鍵を含めない"
        assert r1.json()["masked"].endswith(FAKE_KEY[-4:])

        # 状態は organization ソース・マスク表示
        r2 = await client.get("/api/admin/ai-config")
        body = r2.json()
        assert body["configured"] is True
        assert body["source"] == "organization"
        assert FAKE_KEY not in r2.text, "状態取得でも鍵本体を返さない"

    async def test_invalid_format_rejected(self, client: AsyncClient, admin_user: User):
        client.cookies.update(_cookies(admin_user))
        r = await client.put("/api/admin/ai-config", json={"api_key": "wrong-format"})
        assert r.status_code == 400

    async def test_new_format_aq_accepted(self, client: AsyncClient, admin_user: User):
        # Google が 2026 年時点で発行する新形式キーは "AQ." 始まり（旧 "AIza" のみの検証だと実キーを弾く）
        new_key = "AQ.Test_dummy_new_format_key_for_unit_test_0001"
        client.cookies.update(_cookies(admin_user))
        r = await client.put("/api/admin/ai-config", json={"api_key": new_key})
        assert r.status_code == 200, r.text
        assert new_key not in r.text, "応答に平文の鍵を含めない"
        assert r.json()["masked"].endswith(new_key[-4:])

    async def test_member_forbidden(self, client: AsyncClient, test_member_user: User):
        # member は admin 未満 → 403（owner/admin は許可）
        client.cookies.update(_cookies(test_member_user))
        r = await client.get("/api/admin/ai-config")
        assert r.status_code == 403

    async def test_org_scoped(
        self, client: AsyncClient, async_db_session, admin_user: User,
        other_organization: Organization,
    ):
        # 他組織に admin を作り鍵を登録
        other_admin = User(
            id=uuid4(), organization_id=other_organization.id,
            email=f"oadmin-{uuid4()}@other.com",
            hashed_password=get_password_hash("password123"),
            full_name="他社管理者", role="admin",
        )
        async_db_session.add(other_admin)
        await async_db_session.commit()
        await SettingsService.set_secret(
            async_db_session, other_organization.id, GEMINI_API_KEY, FAKE_KEY, other_admin.id)
        await async_db_session.commit()

        # admin_user（自組織は未登録）からは configured=organization にならない
        client.cookies.update(_cookies(admin_user))
        r = await client.get("/api/admin/ai-config")
        assert r.json()["source"] != "organization", "他組織の鍵は自組織の状態に出ない"

    async def test_delete(self, client: AsyncClient, async_db_session, admin_user: User):
        await SettingsService.set_secret(
            async_db_session, admin_user.organization_id, GEMINI_API_KEY, FAKE_KEY, admin_user.id)
        await async_db_session.commit()
        client.cookies.update(_cookies(admin_user))
        r = await client.delete("/api/admin/ai-config")
        assert r.status_code == 200
        assert await SettingsService.get_gemini_api_key(async_db_session, admin_user.organization_id) is None

    async def test_connection_test_with_fake_key_fails_gracefully(
        self, client: AsyncClient, async_db_session, admin_user: User,
    ):
        """偽キーでの接続テストは success=False を構造的に返す（500にしない）"""
        await SettingsService.set_secret(
            async_db_session, admin_user.organization_id, GEMINI_API_KEY, FAKE_KEY, admin_user.id)
        await async_db_session.commit()
        client.cookies.update(_cookies(admin_user))
        r = await client.post("/api/admin/ai-config/test")
        assert r.status_code == 200
        assert r.json()["success"] is False  # 偽キーは認証エラー


# ============================================================
# モデル設定（2026-07-30 import-trust WS-A: use_pro 実効化）
# ============================================================

class TestGeminiModelConfig:
    """固定する仕様:
    - pro/flash が別モデルとして初期化される（旧実装は両方 flash で use_pro が無効）
    - モデル名の優先順: 明示引数（DB・組織別）> config（env）> ハードコード既定
    - max_output_tokens が generation_config に常時入る（未指定は JSON 途中切れの主因）
    """

    def test_pro_and_flash_models_distinct_by_default(self, monkeypatch):
        import src.services.gemini_service as gs
        created = []

        class FakeModel:
            def __init__(self, name):
                self.model_name = name
                created.append(name)

        monkeypatch.setattr(gs.genai, "configure", lambda **kw: None)
        monkeypatch.setattr(gs.genai, "GenerativeModel", FakeModel)
        svc = gs.GeminiService(api_key="AIzaTEST_dummy")
        assert svc.enabled
        assert svc.model_pro_name != svc.model_flash_name
        assert created == [svc.model_pro_name, svc.model_flash_name]

    def test_explicit_args_override_settings(self, monkeypatch):
        import src.services.gemini_service as gs
        monkeypatch.setattr(gs.genai, "configure", lambda **kw: None)
        monkeypatch.setattr(gs.genai, "GenerativeModel", lambda name: name)
        svc = gs.GeminiService(api_key="AIzaTEST_dummy",
                               model_pro="org-pro", model_flash="org-flash")
        assert svc.model_pro_name == "org-pro"
        assert svc.model_flash_name == "org-flash"

    def test_max_output_tokens_configured(self):
        from src.config import settings
        assert settings.GEMINI_MAX_OUTPUT_TOKENS >= 8192


class TestGeminiResponseGuards:
    """応答実体検査: 空応答→E_AI_BLOCKED / MAX_TOKENS→E_AI_TRUNCATED（日本語文言）"""

    @staticmethod
    def _service(monkeypatch, response):
        import src.services.gemini_service as gs
        monkeypatch.setattr(gs.genai, "configure", lambda **kw: None)

        class FakeModel:
            def __init__(self, name):
                self.name = name

            def generate_content(self, *a, **kw):
                return response

        monkeypatch.setattr(gs.genai, "GenerativeModel", FakeModel)
        return gs.GeminiService(api_key="AIzaTEST_dummy")

    @pytest.mark.asyncio
    async def test_empty_candidates_returns_blocked(self, monkeypatch):
        class R:
            candidates = []
        svc = self._service(monkeypatch, R())
        out = await svc.analyze_with_prompt(b"img", "sys", "user")
        assert out["success"] is False
        assert out["error_code"] == "E_AI_BLOCKED"
        assert "AI" in out["error"] and "NoneType" not in out["error"]

    @pytest.mark.asyncio
    async def test_max_tokens_returns_truncated(self, monkeypatch):
        class FR:
            name = "MAX_TOKENS"

        class Cand:
            finish_reason = FR()

        class R:
            candidates = [Cand()]
        svc = self._service(monkeypatch, R())
        out = await svc.analyze_with_prompt(b"img", "sys", "user")
        assert out["success"] is False
        assert out["error_code"] == "E_AI_TRUNCATED"
        assert "切れ" in out["error"]

    @pytest.mark.asyncio
    async def test_pro_unavailable_falls_back_to_flash(self, monkeypatch):
        """pro が 404 → flash で完走し model_fallback=True が返る"""
        import src.services.gemini_service as gs
        monkeypatch.setattr(gs.genai, "configure", lambda **kw: None)

        class GoodResponse:
            text = '{"members": []}'

            class _C:
                finish_reason = None
            candidates = [_C()]

        class FakeModel:
            def __init__(self, name):
                self.name = name

            def generate_content(self, *a, **kw):
                if "pro" in self.name:
                    raise Exception("404 models/gemini-pro-latest is not found")
                return GoodResponse()

        monkeypatch.setattr(gs.genai, "GenerativeModel", FakeModel)
        svc = gs.GeminiService(api_key="AIzaTEST_dummy",
                               model_pro="fake-pro", model_flash="fake-flash")
        out = await svc.analyze_with_prompt(b"img", "sys", "user", use_pro=True)
        assert out["success"] is True
        assert out["model_fallback"] is True
        assert out["model_used"] == "fake-flash"
