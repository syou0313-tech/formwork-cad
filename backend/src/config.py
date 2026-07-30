"""
アプリケーション設定
環境変数から設定を読み込む
"""
from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """アプリケーション設定"""

    # Database
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/formwork_db"

    # Redis（進捗共有・Celery と同一インスタンス。コンテナ環境では compose の
    # REDIS_URL=redis://redis:6379/0 が注入される。このフィールドが無いと
    # ProgressService が localhost へフォールバックし、プロセス間で進捗が共有されない）
    REDIS_URL: str = "redis://localhost:6379/0"

    # Server
    BACKEND_HOST: str = "0.0.0.0"
    BACKEND_PORT: int = 8000
    DEBUG: bool = True
    
    # Logging
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "json"  # json or text


    # CORS
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:3001,http://localhost:3002,http://localhost:3003"

    # Migration Safety
    MIGRATION_ENV: str = "development"

    # File Storage
    UPLOAD_DIR: str = "./uploads"

    # Monitoring
    SENTRY_DSN: str = ""

    # AI (Phase 6)
    GEMINI_API_KEY: str = ""

    # AI モデル（解決順: DB(organization_settings) > env > この既定値。
    # 固定版 2.0/2.5 は新規キーで quota 0 / 404 の実測（2026-07）があるため
    # ローリングエイリアスを既定にする。pro が利用不可の環境では
    # GeminiService が flash へ自動フォールバックする）
    GEMINI_MODEL_PRO: str = "gemini-pro-latest"
    GEMINI_MODEL_FLASH: str = "gemini-flash-latest"
    # 応答トークン上限。未指定だと大きい図面で JSON が途中で切れ
    # 「JSONパースエラー」として表面化していた（2026-07-30 実測）
    GEMINI_MAX_OUTPUT_TOKENS: int = 65536

    # AI取込の受け入れ検証ゲート閾値（2026-07-30 実測1日分に基づく暫定値。
    # 実案件での実測を積んで調整する前提で config に置く）
    IMPORT_DIM_MISMATCH_RATIO: float = 0.20   # AI申告寸法と配置実測の乖離率がこれ超で要確認
    IMPORT_GRID_UNRESOLVED_RATIO: float = 0.30  # 通り芯参照の未解決率がこれ超で取込却下

    # JWT Authentication
    JWT_SECRET_KEY: str = "dev-secret-key-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60  # 1時間に延長（長時間計算対応）
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    @field_validator("JWT_SECRET_KEY")
    @classmethod
    def validate_jwt_secret(cls, v: str, info) -> str:
        debug = info.data.get("DEBUG", True)
        if not debug and "dev-secret-key" in v:
            raise ValueError(
                "本番環境では JWT_SECRET_KEY を安全な値に変更してください（.env で設定）"
            )
        return v

    # Invitation
    INVITATION_EXPIRE_HOURS: int = 24
    INVITATION_BASE_URL: str = "http://localhost:3000/invite"

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"  # ngrok など他コンテナ専用の環境変数を許容


settings = Settings()
