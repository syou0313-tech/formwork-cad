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

    # 支保工の階高区分（2026-08-03 段階3-2）
    #
    # ⚠ **暫定値（仮）**。刻みは檀社長の単価表ヒアリング（G-4）が未回答のため確定していない。
    # 確定するまで勝手に「これが正しい刻み」として振る舞わせないよう、
    # 値を設定として外に出し、画面には「仮」と明記する
    # （frontend/src/app/admin/page.tsx の単価マスタタブ / BreakdownPanel の注記）。
    #
    # 区切りの高さ（m）を小さい順にカンマ区切りで並べる。
    # 既定 "3.5,4.5" は 〜3.5m / 3.5〜4.5m / 4.5m〜 の3区分（境界は下の区分に含む）。
    # 例: "3.0,4.0,5.0" と書けば4区分になる（単価キーもカタログも自動で追随する）。
    # 解釈の正典は src/services/breakdown_axes.py（parse_band_thresholds / support_height_bands）。
    # 値を変えると単価キー（CORE:…:H3500 等）が変わるため、旧区分で登録した単価は
    # 引かれなくなり、部位別キーへフォールバックして内訳書の備考にその旨が出る
    # （黙って別の区分の単価が当たることはない）。
    SUPPORT_HEIGHT_BANDS_M: str = "3.5,4.5"

    # 部材寸法の受け入れ範囲（2026-08-03 段階4-7）
    #
    # ⚠ **暫定値（仮）**。積算基準ではない。ここで弾くのは
    # 「建物の部材として物理的にあり得ない値」だけ ── 具体的には
    # 単位の取り違え（mm のつもりで 900 と打つ ＝ 幅 900 m）と桁の打ち間違いを
    # 入口で止めるためのものであって、「この部材にこの断面は妥当か」は判定しない。
    # 単位は m（DB・API・画面すべて m。2026-08-03 に画面の mm 表記を廃止）。
    #
    # 書式: JSON。キーは部材型（"*" が既定）、値は列名→上限(m)。
    #   例 '{"*": {"width": 200, "depth": 200, "height": 100}, "COL": {"height": 50}}'
    # 空文字なら src/api/members.py の既定表（_DEFAULT_DIMENSION_MAX_M）を使う。
    # 指定した型・列だけが既定表を上書きする（未指定は既定のまま）。
    # 下限は常に 0（負の寸法は不可）。0 は「未入力」として通し、
    # MasterDataService がマスター値で補完する既存挙動を壊さない。
    # 解釈の正典は src/api/members.py の _load_dimension_max()。
    # 書式が壊れていれば起動時に例外で落とす（黙って既定値へ戻さない）。
    MEMBER_DIMENSION_MAX_M: str = ""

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
