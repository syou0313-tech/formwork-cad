"""
アプリケーション設定モジュール

環境変数からアプリケーション設定を読み込む
"""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """アプリケーション設定クラス"""
    
    # アプリケーション基本設定
    app_name: str = "型枠工事積算ソフト"
    app_version: str = "1.0.0"
    debug: bool = True
    
    # データベース設定
    database_url: str = "sqlite:///./formwork_estimation.db"
    
    # CORS設定
    cors_origins: str = '["http://localhost:3000", "http://localhost:8000"]'

    # API Keys
    google_api_key: str | None = None
    
    @property
    def get_cors_origins(self) -> list[str]:
        """CORS originsをリストとして取得"""
        import json
        return json.loads(self.cors_origins)
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False


# グローバル設定インスタンス
settings = Settings()
