"""AI設定（組織別 Gemini APIキー）と本番設定検証の回帰テスト（2026-06-12 / 2026-08-03 追加）

固定する仕様:
- 鍵は Fernet 暗号化で DB 保存され、平文も鍵本体も API から返らない（マスクのみ）
- 管理画面（admin role）のみ登録可・組織スコープ（他組織の鍵を見ない/触らない）
- 形式検証（旧形式 AIza / 新形式 AQ. の2系統）
- 取込パイプラインが project→org の登録キーを解決し、未登録なら env フォールバック
- （2026-08-03 段階5-2）DEBUG=false でシークレット未設定なら起動時に名指しのエラー。
  必要な環境変数の一覧が config / compose / .env.prod.example / docs で一致している
"""
import re
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import (
    DEFAULT_DATABASE_URL,
    DEFAULT_JWT_SECRET_KEY,
    DEFAULT_REDIS_URL,
    REQUIRED_PRODUCTION_SETTING_NAMES,
    REQUIRED_PRODUCTION_SETTINGS,
    Settings,
    production_setting_problems,
)
from src.core.crypto import decrypt_secret, encrypt_secret
from src.core.security import create_access_token, get_password_hash
from src.db.models import Organization, User
from src.services.settings_service import GEMINI_API_KEY, SettingsService

# Google AI Studio 形式に似せたダミー（実在しない・テスト専用の文字列）
FAKE_KEY = "AIzaTEST_dummy_key_for_unit_test_000001"


@pytest.fixture(autouse=True)
def isolated_ai_settings(monkeypatch):
    """AI設定の検証へ開発環境の提供元・実キーを持ち込まない。

    Anthropicの検証は各テストで提供元とダミーキーを明示する。
    """
    from src.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY_EXPIRES_AT", "")


class TestAnthropicConfigApi:
    async def test_provider_environment_and_organization(self, client, admin_user, monkeypatch):
        from src.config import settings
        monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")
        monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "sk-ant-dummy-environment-key-for-test")
        monkeypatch.setattr(settings, "ANTHROPIC_API_KEY_EXPIRES_AT", "2026-10-30T15:43:00+09:00")
        client.cookies.update(_cookies(admin_user))
        status = (await client.get("/api/admin/ai-config")).json()
        assert status["provider"] == "anthropic" and status["source"] == "environment"
        assert status["expires_at"] == "2026-10-30T15:43:00+09:00"
        assert status["default_model_pro"] == settings.ANTHROPIC_MODEL_PRO
        wrong = await client.put("/api/admin/ai-config", json={"api_key": FAKE_KEY})
        assert wrong.status_code == 400
        key = "sk-ant-dummy-organization-key-for-test"
        saved = await client.put("/api/admin/ai-config", json={"api_key": key})
        assert saved.status_code == 200 and key not in saved.text
        status = (await client.get("/api/admin/ai-config")).json()
        assert status["source"] == "organization" and status["expires_at"] is None
        assert key not in str(status)
        models = await client.put("/api/admin/ai-config/models", json={"model_pro": "claude-opus-5-5", "model_flash": "claude-sonnet-5-5"})
        assert models.status_code == 200
        status = (await client.get("/api/admin/ai-config")).json()
        assert status["model_pro"] == "claude-opus-5-5"
        deleted = await client.delete("/api/admin/ai-config")
        assert deleted.status_code == 200
        assert (await client.get("/api/admin/ai-config")).json()["source"] == "environment"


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
        self, client: AsyncClient, async_db_session, admin_user: User, monkeypatch,
    ):
        """偽キーでの接続テストは success=False を構造的に返す（500にしない）"""
        import google.generativeai as genai

        configured_keys = []
        monkeypatch.setattr(genai, "configure", lambda **kwargs: configured_keys.append(kwargs["api_key"]))

        def reject_test_key():
            raise RuntimeError("invalid test key")

        monkeypatch.setattr(genai, "list_models", reject_test_key)
        await SettingsService.set_secret(
            async_db_session, admin_user.organization_id, GEMINI_API_KEY, FAKE_KEY, admin_user.id)
        await async_db_session.commit()
        client.cookies.update(_cookies(admin_user))
        r = await client.post("/api/admin/ai-config/test")
        assert r.status_code == 200
        assert r.json()["success"] is False  # 偽キーは認証エラー
        assert configured_keys == [FAKE_KEY]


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


# ============================================================
# 本番設定の検証（2026-08-03 段階5-2）
# ============================================================

# 本番として妥当な値一式。init 引数は env / .env より優先されるので
# コンテナ側の環境変数に影響されず決定的に検証できる。
GOOD_PRODUCTION_VALUES = {
    "DEBUG": False,
    "DATABASE_URL": "postgresql://postgres:s3cret@db:5432/formwork_prod",
    "REDIS_URL": "redis://redis:6379/0",
    "JWT_SECRET_KEY": "a" * 64,          # openssl rand -hex 32 相当の長さ
    "CORS_ORIGINS": "https://example-0000.ngrok-free.app",
}

# 「未設定＝開発用の既定値のまま／空」を再現する値。1変数ずつ壊して名指しを確かめる
BROKEN_PRODUCTION_VALUES = {
    "DATABASE_URL": DEFAULT_DATABASE_URL,
    "REDIS_URL": DEFAULT_REDIS_URL,
    "JWT_SECRET_KEY": DEFAULT_JWT_SECRET_KEY,
    "CORS_ORIGINS": "",
}


def _settings(**overrides) -> Settings:
    """検証を素通しした Settings（DEBUG=True で作り、検証は純関数側で呼ぶ）"""
    values = {**GOOD_PRODUCTION_VALUES, **overrides, "DEBUG": True}
    return Settings(_env_file=None, **values)


class TestProductionSettingsValidation:
    """固定する仕様（製品監査 段階5-2）:
    - DEBUG=false でシークレット未設定なら起動時に例外（黙って開発既定値で動かない）
    - エラー文が「どの変数を・なぜ・何に設定するか」を名指しする
    - DEBUG=true（開発・テスト）では既定値のまま起動できる
    """

    def test_debug_true_keeps_dev_defaults_working(self):
        """開発・テストは既定値のまま起動できる（既存の全テストの前提を壊さない）"""
        s = Settings(_env_file=None, DEBUG=True,
                     JWT_SECRET_KEY=DEFAULT_JWT_SECRET_KEY,
                     DATABASE_URL=DEFAULT_DATABASE_URL,
                     REDIS_URL=DEFAULT_REDIS_URL)
        assert s.DEBUG is True

    def test_valid_production_values_start(self):
        s = Settings(_env_file=None, **GOOD_PRODUCTION_VALUES)
        assert s.DEBUG is False
        assert production_setting_problems(s) == []

    def test_missing_secret_raises_at_startup(self):
        """DEBUG=false ＋ JWT シークレット未設定 → 起動時に例外"""
        values = {**GOOD_PRODUCTION_VALUES, "JWT_SECRET_KEY": DEFAULT_JWT_SECRET_KEY}
        with pytest.raises(ValidationError) as exc:
            Settings(_env_file=None, **values)
        assert "JWT_SECRET_KEY" in str(exc.value)

    def test_empty_secret_is_rejected(self):
        """空文字も拒否する（旧実装は 'dev-secret-key' 部分一致のみで空を通した）"""
        values = {**GOOD_PRODUCTION_VALUES, "JWT_SECRET_KEY": ""}
        with pytest.raises(ValidationError) as exc:
            Settings(_env_file=None, **values)
        assert "JWT_SECRET_KEY" in str(exc.value)

    def test_short_secret_is_rejected(self):
        values = {**GOOD_PRODUCTION_VALUES, "JWT_SECRET_KEY": "short-but-not-dev-key"}
        with pytest.raises(ValidationError) as exc:
            Settings(_env_file=None, **values)
        assert "JWT_SECRET_KEY" in str(exc.value)

    def test_non_postgres_database_url_is_rejected(self):
        """PostGIS 必須の製品なので sqlite 等は起動前に止める"""
        values = {**GOOD_PRODUCTION_VALUES, "DATABASE_URL": "sqlite:///./data/formwork.db"}
        with pytest.raises(ValidationError) as exc:
            Settings(_env_file=None, **values)
        assert "DATABASE_URL" in str(exc.value)

    @pytest.mark.parametrize("name", REQUIRED_PRODUCTION_SETTING_NAMES)
    def test_each_required_setting_is_detected_individually(self, name):
        """必須変数を1つずつ壊すと、その変数だけが1件として名指しされる"""
        s = _settings(**{name: BROKEN_PRODUCTION_VALUES[name]})
        problems = production_setting_problems(s)
        assert len(problems) == 1, f"{name} を壊したのに検出が {len(problems)} 件"
        assert problems[0].lstrip().startswith(f"- {name}:")

    def test_all_problems_are_reported_at_once(self):
        """1件ずつ落とさない（直す→また落ちる、を人に繰り返させない）"""
        s = _settings(**BROKEN_PRODUCTION_VALUES)
        problems = production_setting_problems(s)
        assert len(problems) == len(REQUIRED_PRODUCTION_SETTING_NAMES)

        with pytest.raises(ValidationError) as exc:
            Settings(_env_file=None, **{**GOOD_PRODUCTION_VALUES, **BROKEN_PRODUCTION_VALUES})
        message = str(exc.value)
        for name in REQUIRED_PRODUCTION_SETTING_NAMES:
            assert name in message, f"{name} がエラー文に出ていない"

    def test_error_message_tells_what_to_set(self):
        """「検証に失敗」で終わらせない: 用途・設定値・手順書の場所を出す"""
        with pytest.raises(ValidationError) as exc:
            Settings(_env_file=None, **{**GOOD_PRODUCTION_VALUES, **BROKEN_PRODUCTION_VALUES})
        message = str(exc.value)
        assert "用途:" in message
        assert "設定値:" in message
        assert "docs/production-deploy.md" in message
        # 積算が終わらない原因（ブローカー未設定）が読んで分かること
        assert "Celery" in message

    def test_every_spec_has_purpose_and_how_to_set(self):
        for spec in REQUIRED_PRODUCTION_SETTINGS:
            assert spec.purpose.strip(), f"{spec.name} に用途の説明が無い"
            assert spec.how_to_set.strip(), f"{spec.name} に設定方法が無い"


# ============================================================
# 必要な環境変数の一覧が漏れていないこと（config / compose / 雛形 / 手順書）
# ============================================================

def _repo_root() -> Path | None:
    """リポジトリ根（docker-compose.prod.yml がある場所）を探す

    dev の backend コンテナは ./backend しかマウントしていないため根が見えない。
    その場合に限り、下のテストは理由つきで skip する。
    根を見せて実行するには:
      docker run --rm -v <repo>/backend:/app -v <repo>:/repo:ro <backend image> \
        pytest tests/test_ai_config.py -k ProductionEnvCoverage
    """
    for candidate in [Path("/repo"), *Path(__file__).resolve().parents]:
        if (candidate / "docker-compose.prod.yml").exists():
            return candidate
    return None


def _compose_service_block(text_body: str, service: str) -> str:
    """docker-compose.prod.yml から1サービス分の定義ブロックを切り出す

    旧実装は `(?:(?:    |\\t|\\n).*\\n)*` で本文を拾っていたが、`\\n` の枝が
    「空行 + 任意の1行」を食うため、**空行を1つ跨ぐと次のサービスまで飲み込んだ**
    （2026-08-04 に backend のブロックが frontend まで伸びているのを実測）。
    その状態だと「backend に X が渡っている」という主張が
    実は celery-worker の行で満たされていた、という取り違えが起きる。
    サービスの区切り（字下げ2）で明示的に切る。
    """
    lines = text_body.splitlines(keepends=True)
    start = None
    for i, line in enumerate(lines):
        if re.match(rf"^  {re.escape(service)}:\s*$", line):
            start = i + 1
            break
    assert start is not None, f"{service} サービスが docker-compose.prod.yml に無い"

    body: list[str] = []
    for line in lines[start:]:
        # トップレベル（volumes: 等）か、次のサービス定義・その直前のコメントで終わり。
        # サービス本文のキーとコメントは字下げ4以上なので巻き込まない
        if re.match(r"^\S", line) or re.match(r"^  \S", line):
            break
        body.append(line)
    return "".join(body)


@pytest.fixture
def repo_root() -> Path:
    root = _repo_root()
    if root is None:
        pytest.skip(
            "リポジトリ根が見えないため skip（dev の backend コンテナは ./backend のみマウント）。"
            "CI と、/repo を read-only マウントした実行では走る"
        )
    return root


class TestProductionEnvCoverage:
    """固定する仕様: 必要な環境変数の一覧が実際の本番構成と一致していること

    ここが緑なら「config が要求する変数は本番 compose が全部渡している」
    「雛形と手順書にも全部載っている」が実測で担保される。
    """

    def test_required_names_are_actual_settings_fields(self):
        fields = set(Settings.model_fields)
        for name in REQUIRED_PRODUCTION_SETTING_NAMES:
            assert name in fields, f"{name} は Settings に存在しない（一覧が古い）"

    def test_required_set_is_the_agreed_list(self):
        """本番で「これが無いと動かない」4件。増減時はここも意識して更新する"""
        assert set(REQUIRED_PRODUCTION_SETTING_NAMES) == {
            "DATABASE_URL",    # 保存先
            "REDIS_URL",       # Celery ブローカー（無いと積算が終わらない）
            "JWT_SECRET_KEY",  # ログイン署名 + APIキー暗号鍵
            "CORS_ORIGINS",    # ブラウザからの到達
        }

    def test_prod_compose_has_redis_and_celery_worker(self, repo_root):
        """本番構成に非同期実行の一式があること（2026-07-31 監査時は両方欠けていた）"""
        body = (repo_root / "docker-compose.prod.yml").read_text(encoding="utf-8")
        services = set(re.findall(r"^  ([a-z0-9-]+):$", body, flags=re.MULTILINE))
        assert {"db", "redis", "backend", "celery-worker", "frontend"} <= services, (
            f"本番構成のサービスが足りない: {sorted(services)}")

    @pytest.mark.parametrize("service", ["backend", "celery-worker"])
    def test_prod_compose_injects_every_required_setting(self, repo_root, service):
        """DEBUG=false で起動する全プロセスに必須変数が渡っていること

        celery-worker にも同じ検証が効くため、渡し忘れるとワーカーだけが
        起動できず「タスクが永久に終わらない」に戻る。
        """
        body = (repo_root / "docker-compose.prod.yml").read_text(encoding="utf-8")
        block = _compose_service_block(body, service)
        for name in REQUIRED_PRODUCTION_SETTING_NAMES:
            assert re.search(rf"^\s*- {name}=", block, flags=re.MULTILINE), (
                f"{service} に {name} が渡っていない")
        assert re.search(r"^\s*- DEBUG=false", block, flags=re.MULTILINE), (
            f"{service} が本番モード（DEBUG=false）で起動していない")

    def test_env_example_lists_every_required_setting(self, repo_root):
        """必須の値すべてが雛形から辿れること

        DATABASE_URL / REDIS_URL は compose が組み立てるので運用者は直接設定しないが、
        「どこで決まるか」は雛形に書いておく（一覧から消えると出どころが追えなくなる）。
        """
        composed_by_compose = {"DATABASE_URL", "REDIS_URL"}
        body = (repo_root / ".env.prod.example").read_text(encoding="utf-8")
        assert re.search(r"^POSTGRES_PASSWORD=", body, flags=re.MULTILINE), (
            "DATABASE_URL の材料である POSTGRES_PASSWORD が .env.prod.example に無い")
        for name in REQUIRED_PRODUCTION_SETTING_NAMES:
            assert name in body, f"{name} が .env.prod.example に載っていない"
            if name in composed_by_compose:
                continue
            assert re.search(rf"^{name}=", body, flags=re.MULTILINE), (
                f"{name} が .env.prod.example の設定項目として無い")

    def test_deploy_doc_lists_every_required_setting(self, repo_root):
        doc = (repo_root / "docs" / "production-deploy.md").read_text(encoding="utf-8")
        for name in REQUIRED_PRODUCTION_SETTING_NAMES:
            assert name in doc, f"{name} が本番手順書に無い"

    def test_deploy_doc_warns_restart_both_backend_and_celery(self, repo_root):
        """実際に事故った落とし穴（pytest は緑なのに celery だけ旧コード）が手順書にあること"""
        doc = (repo_root / "docs" / "production-deploy.md").read_text(encoding="utf-8")
        assert "celery-worker" in doc
        assert re.search(r"restart\s+backend\s+celery-worker", doc), (
            "「backend と celery-worker を両方再起動」する具体的コマンドが手順書に無い")

    def test_deploy_doc_tells_prod_needs_rebuild_not_restart(self, repo_root):
        """本番の反映手順が `up -d --build` であること（2026-08-04 実測の誤誘導を固定）

        本番の backend / celery-worker はソースを bind mount しておらず
        Dockerfile の `COPY src ./src` でイメージに焼き込む。
        `restart` はコンテナを作り直すだけなのでコード変更が1文字も入らない。
        手順書がここを `restart` とだけ書いていた頃は、
        「直した・再起動した・直ったはず」で旧コードが動き続ける形になっていた。
        """
        doc = (repo_root / "docs" / "production-deploy.md").read_text(encoding="utf-8")
        assert re.search(r"up -d --build\s+backend\s+celery-worker", doc), (
            "本番へコード変更を反映する `up -d --build backend celery-worker` が手順書に無い")
        assert "bind mount" in doc and "COPY src" in doc, (
            "「本番は bind mount でなくイメージに焼き込む」という理由が手順書に無い"
            "（理由が無いと、次に読んだ人がまた restart に戻す）")

    def test_deploy_doc_backup_before_down_v_targets_production(self, repo_root):
        """`down -v` の前に取るバックアップが本番を指していること

        scripts/db_backup.sh は既定が dev 固定なので、本番に対してそのまま実行すると
        開発DBを退避して `backup ok(DB): formwork_dev_...` と成功報告する。
        本番データを不可逆に消す直前の唯一の関門が空振りしていた（2026-08-04 実測）。
        """
        doc = (repo_root / "docs" / "production-deploy.md").read_text(encoding="utf-8")
        down_v = doc.find("down -v")
        assert down_v > 0, "down -v の節が手順書に無い"
        assert re.search(r"FORMWORK_ENV=prod\s+\S*scripts/db_backup\.sh", doc), (
            "`down -v` の前に取るバックアップが本番構成を指していない"
            "（FORMWORK_ENV=prod が無いと開発DBを退避して成功と報告する）")

    def test_backup_script_supports_production(self, repo_root):
        """バックアップスクリプト側にも本番の分岐が実在すること（手順書だけの空約束にしない）"""
        script = (repo_root / "scripts" / "db_backup.sh").read_text(encoding="utf-8")
        assert "FORMWORK_ENV" in script, "db_backup.sh に構成の切り替えが無い"
        assert "docker-compose.prod.yml" in script and "formwork_prod" in script, (
            "db_backup.sh が本番の compose / DB名を知らない")

    def test_deploy_doc_documents_public_tunnel(self, repo_root):
        """公開経路（ngrok）の張り方が手順書にあること

        「固定ドメインは使わず ngrok で公開する」と決めているのに、本番構成にも
        手順書にもトンネルの張り方が無く、手順どおり起動しても顧客が到達できなかった。
        """
        doc = (repo_root / "docs" / "production-deploy.md").read_text(encoding="utf-8")
        assert re.search(r"--profile\s+tunnel", doc), (
            "本番でトンネルを起動する具体的コマンドが手順書に無い")
        assert "4040" in doc, "払い出された公開URLの確認方法が手順書に無い"


class TestProductionComposeFragileLines:
    """本番を実際に「起動しない／機能しない」状態にしていた compose の行を固定する

    2026-08-04 の敵対検証で、下の3行はどれも変異させても既存テストが全部緑のまま
    通過した（＝誰かが元に戻しても誰も気づけない）。いずれも実測で起きた事故:

      1. backend の healthcheck を `/health` に戻す
         → ルータは prefix=/api でマウントされているので常に404。
           backend が永久に healthy にならず、frontend も celery-worker も起動しない
      2. celery-worker から `uploads_prod` の共有を外す
         → 取込タスクが図面の実体を読めない（backend が保存した先が見えない）
      3. frontend の `HOSTNAME=0.0.0.0` を消す
         → Next standalone の server.js が Docker 既定のコンテナIDにバインドし、
           コンテナ内から localhost:3000 に繋がらず healthcheck が通らない
    """

    def _body(self, repo_root: Path) -> str:
        return (repo_root / "docker-compose.prod.yml").read_text(encoding="utf-8")

    def test_backend_healthcheck_hits_an_existing_path(self, repo_root):
        block = _compose_service_block(self._body(repo_root), "backend")
        # コメント文中の "/health" に引っかからないよう、healthcheck の test 行だけを見る
        probes = [ln for ln in re.findall(r"^\s*test:.*$", block, flags=re.MULTILINE)]
        assert len(probes) == 1, f"backend の healthcheck が1つでない: {probes}"
        probe = probes[0]
        assert "/api/health" in probe, (
            f"backend の healthcheck が /api/health を叩いていない: {probe}\n"
            "ルータは prefix=/api でマウントされているので /health は常に404で、"
            "backend が永久に healthy にならず frontend も celery-worker も起動しない")
        assert re.search(r"8000/health\b", probe) is None, (
            f"存在しない /health を叩く旧設定が残っている: {probe}")

    @pytest.mark.parametrize("service", ["backend", "celery-worker"])
    def test_uploads_volume_is_shared_by_backend_and_worker(self, repo_root, service):
        block = _compose_service_block(self._body(repo_root), service)
        assert re.search(r"^\s*- uploads_prod:/app/uploads", block, flags=re.MULTILINE), (
            f"{service} が uploads_prod を /app/uploads に共有していない。"
            "backend が保存した図面の実体を取込タスクが読めなくなる"
            "（片方だけだと『実体ファイルが見つかりません』になる）")

    def test_uploads_volume_is_declared(self, repo_root):
        body = self._body(repo_root)
        assert re.search(r"^volumes:$", body, flags=re.MULTILINE)
        assert re.search(r"^  uploads_prod:$", body, flags=re.MULTILINE), (
            "uploads_prod が名前付きボリュームとして宣言されていない。"
            "宣言が無いとコンテナ作り直しで図面原本が消える")

    def test_frontend_binds_all_interfaces(self, repo_root):
        block = _compose_service_block(self._body(repo_root), "frontend")
        assert re.search(r"^\s*- HOSTNAME=0\.0\.0\.0", block, flags=re.MULTILINE), (
            "frontend に HOSTNAME=0.0.0.0 が無い。Next standalone の server.js は "
            "process.env.HOSTNAME にバインドするため、Docker 既定のコンテナIDのままだと "
            "コンテナ内から localhost:3000 に繋がらず healthy にならない")

    def test_tunnel_is_optional_so_the_five_services_stay_the_check(self, repo_root):
        """ngrok を足したことで「5サービスが healthy」の判定が変わっていないこと"""
        block = _compose_service_block(self._body(repo_root), "ngrok")
        assert "profiles:" in block and "tunnel" in block, (
            "ngrok が任意サービス（profiles: [tunnel]）になっていない。"
            "既定で起動すると §3 の『5サービスすべて healthy』が成立しなくなる")
        assert re.search(r"NGROK_AUTHTOKEN=\$\{NGROK_AUTHTOKEN:\?", block) is None, (
            "NGROK_AUTHTOKEN を ${VAR:?...} にしてはいけない。"
            "compose の変数展開は profiles と無関係にファイル全体へ効くため、"
            "トンネルを使わない通常の up -d まで止まる")


class TestGeminiModelOverrides:
    """S11（2026-08-07）: モデル名上書きの書込API蘇生

    固定する仕様:
    - PUT /api/admin/ai-config/models で pro/flash を組織別に上書きできる
    - 空文字/None は上書きを解除して既定（config）へ戻す
    - GET /api/admin/ai-config に現在値と既定値が載る（UIの表示用）
    - 不正なモデル名（記号・空白入り）は 400
    - 読み経路（SettingsService.get_gemini_models）が保存値を返す＝取込に効く
    """

    async def test_save_and_clear_models(
            self, client: AsyncClient, async_db_session, admin_user: User):
        cookies = _cookies(admin_user)
        r = await client.put("/api/admin/ai-config/models",
                             json={"model_pro": "gemini-2.5-pro",
                                   "model_flash": "gemini-flash-latest"},
                             cookies=cookies)
        assert r.status_code == 200, r.text
        assert r.json()["model_pro"] == "gemini-2.5-pro"

        # GET に現在値と既定値が載る
        status = (await client.get("/api/admin/ai-config",
                                   cookies=cookies)).json()
        assert status["model_pro"] == "gemini-2.5-pro"
        assert status["model_flash"] == "gemini-flash-latest"
        assert status["default_model_pro"], "既定値が空＝UIのプレースホルダが出せない"

        # 読み経路（取込パイプラインが使う解決）に効いている
        pro, flash = await SettingsService.get_gemini_models(
            async_db_session, admin_user.organization_id)
        assert (pro, flash) == ("gemini-2.5-pro", "gemini-flash-latest")

        # 空文字で解除 → None（config フォールバック）
        r2 = await client.put("/api/admin/ai-config/models",
                              json={"model_pro": "", "model_flash": ""},
                              cookies=cookies)
        assert r2.status_code == 200
        pro2, flash2 = await SettingsService.get_gemini_models(
            async_db_session, admin_user.organization_id)
        assert (pro2, flash2) == (None, None)

    async def test_invalid_model_name_rejected(
            self, client: AsyncClient, admin_user: User):
        r = await client.put("/api/admin/ai-config/models",
                             json={"model_pro": "gemini pro; DROP TABLE"},
                             cookies=_cookies(admin_user))
        assert r.status_code == 400
        assert "形式" in r.json()["error"]["message"]

    async def test_member_forbidden(
            self, client: AsyncClient, test_member_user: User):
        r = await client.put("/api/admin/ai-config/models",
                             json={"model_pro": "gemini-2.5-pro"},
                             cookies=_cookies(test_member_user))
        assert r.status_code == 403
