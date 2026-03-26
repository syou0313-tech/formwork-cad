"""
アプリケーション設定
環境変数から設定を読み込む
"""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """アプリケーション設定"""

    # Database
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/formwork_db"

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

    # JWT Authentication
    JWT_SECRET_KEY: str = "dev-secret-key-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60  # 1時間に延長（長時間計算対応）
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Invitation
    INVITATION_EXPIRE_HOURS: int = 24
    INVITATION_BASE_URL: str = "http://localhost:3000/invite"

    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()
