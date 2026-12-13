"""
アプリケーション設定
環境変数から設定を読み込む

本番（DEBUG=false）で必須の環境変数は REQUIRED_PRODUCTION_SETTINGS が正典。
未設定・既定値のままなら起動時に「どの変数を・なぜ・何に設定するか」を名指しして落ちる
（黙って開発用の既定値で動き続けない）。手順は docs/production-deploy.md。
"""
import sys
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Literal
from uuid import UUID

from pydantic import Field, ValidationError, model_validator
from pydantic_settings import BaseSettings

# 開発用の既定値。「未設定＝既定値のまま」を検出するために定数として持つ
# （検証側にリテラルを二重に書くと、既定値を変えたとき検証だけ古くなる）
DEFAULT_DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/formwork_db"
DEFAULT_REDIS_URL = "redis://localhost:6379/0"
DEFAULT_JWT_SECRET_KEY = "dev-secret-key-change-in-production"

# JWT 署名鍵の最低長。openssl rand -hex 32 は 64 文字なのでこれを満たす
MIN_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """アプリケーション設定"""

    # Database
    DATABASE_URL: str = DEFAULT_DATABASE_URL
    # SQL と束縛値の記録は明示した時だけ有効にする。DEBUG には連動させない。
    SQL_ECHO: bool = False

    # Redis（進捗共有・Celery と同一インスタンス。コンテナ環境では compose の
    # REDIS_URL=redis://redis:6379/0 が注入される。このフィールドが無いと
    # ProgressService が localhost へフォールバックし、プロセス間で進捗が共有されない）
    REDIS_URL: str = DEFAULT_REDIS_URL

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

    # デモ用の架空解析（use_mock）。試用環境は DEBUG=true で動くので DEBUG には連動させない
    ALLOW_MOCK_AI_IMPORT: bool = False
    # 隔離環境で新規に作った案件と、その合成図面に対応する回答を明示する。
    READING_V2_PILOT_PROJECT: UUID | None = None
    READING_V2_PILOT_REPLY: str = ""
    # 同じ開発用案件での保存済みの通しの照合。両方絶対パスで明示した時だけ使う。
    READING_V2_SAVED_RUN: str = ""
    READING_V2_SAVED_WORK: str = ""
    # Explicit deployment switch for the separately approved local trial flow.
    LOCAL_TRIAL_LIVE_ENABLED: bool = False
    # Environment credentials may only be used by this explicit organization.
    LOCAL_TRIAL_ENV_ORGANIZATION_ID: str = ""

    # 回数制限の鍵。ngrok → Next.js → backend では X-Forwarded-For に足すのは ngrok の 1 段だけ。
    # 0 は見出しを読まず接続元を鍵にする。HOST はこの名前の接続元からの見出しだけを信頼する
    RATE_LIMIT_TRUSTED_PROXY_HOPS: int = 1
    RATE_LIMIT_TRUSTED_PROXY_HOST: str = "frontend"

    # AI (Phase 6)
    GEMINI_API_KEY: str = ""
    AI_PROVIDER: Literal["gemini", "anthropic"] = "gemini"
    ANTHROPIC_API_KEY: str = ""
    # 2026-12-01 翔さんの決定（板 T-M1）: 図面を読む AI を claude-fable-5-1 → claude-fable-5-2 に替えた（8・40 米ドル／
    # 100 万トークン。5.1 は 10・50）。公式の文書（models/overview）で 5.2 も入力 1M・出力の最大 128K・思考は常時オン
    # （temperature 等と thinking の無効化は受け付けない）で、この製品の要求の形（ストリーム・effort 指定）はそのまま通る
    ANTHROPIC_MODEL_PRO: str = "claude-fable-5-2"
    ANTHROPIC_MODEL_FLASH: str = "claude-sonnet-5-5"
    # AI の答えの長さの上限（出力トークン）。使っているモデル（ANTHROPIC_MODEL_PRO＝claude-fable-5-2）の最大
    # （5.1 は提供元の Models API で 128,000 を確かめた・2026-11-12。5.2 は公式の文書で 128K・2026-12-01）。それまでの 65,536 では、伏図 1 枚（70 部材前後）の読取が
    # 答えの長さによって上限に達して失敗した（同じ図面で 3 回のうち 1 回。10 分 30 秒待った後に「応答が長すぎて途中で
    # 切れました」）。答えが長い時だけ時間と費用が増える（出力 40 米ドル／100 万トークンで、1 頁最大 約 5.1 米ドル）。
    # モデルを変える時は、そのモデルの最大を確かめて合わせる（最大を超えると、提供元が要求を断る）
    ANTHROPIC_MAX_OUTPUT_TOKENS: int = 128000
    ANTHROPIC_API_KEY_EXPIRES_AT: str = ""

    # AI の費用の上限（米ドル・通常の取込。組織ごとに管理画面で変えられる・2026-11-25 W2-b・services/ai_spend.py）。
    # 既定は実測の 3 倍程度: 伏図 1 要求 最大 3.3、伏図 1 頁 平均 3.4（符号の多い頁 4〜5）、岐阜の構造図 14 頁 1 回 22.2、
    # 1 日は 2 案件を 1 回ずつ読む額（約 33）。送る前に「最大の額」（出力の上限いっぱい＋入力・1 要求 約 7〜10）を取り置くので、
    # 要求と頁はその分広い: 頁は、出力の上限で切れた 1 回（約 7）の後に符号の一覧で読み直す（2 つ並べて 約 14）ところまで入る額
    AI_COST_LIMIT_REQUEST_USD: Decimal = Field(default=Decimal("12"), gt=0)
    AI_COST_LIMIT_PAGE_USD: Decimal = Field(default=Decimal("25"), gt=0)
    AI_COST_LIMIT_IMPORT_USD: Decimal = Field(default=Decimal("70"), gt=0)
    AI_COST_LIMIT_ORG_DAY_USD: Decimal = Field(default=Decimal("100"), gt=0)

    # 案内のチャット（製品の使い方を答える窓・2026-12-04・api/support_chat.py）。切ってある時は 404 を返し、画面はボタンを出さない。
    # モデルが空なら ANTHROPIC_MODEL_FLASH。回数は組織ごとの 1 日（日本時間）の上限で、API のプロセスの中で数える（再起動で 0 に戻る）
    SUPPORT_CHAT_ENABLED: bool = False
    SUPPORT_CHAT_MODEL: str = ""
    SUPPORT_CHAT_MAX_OUTPUT_TOKENS: int = 1024
    SUPPORT_CHAT_DAILY_LIMIT: int = 200
    # 送り先。既定は提供元。手元の確認用の環境では、同じ形で答える橋渡し（手元の Claude の契約の枠）に向けられる
    SUPPORT_CHAT_UPSTREAM_URL: str = "https://api.anthropic.com/v1/messages"

    # AI を使う取込（単頁・一括・頁の判定）の時間の上限（秒）。
    # 2026-11-11 翔さん「今の所は時間の制限は設けません」。図面 1 頁の読取に 8〜10 分かかり、
    # 伏図と断面リストが 13 頁ある構造図は、それまでの 60 分の上限に収まらなかった。
    # Celery は処理ごとの「上限なし」を指定できない（None は全体の既定 5 分へ戻る）ので、
    # 実質なしの 24 時間を置く。応答が返らなくなった処理が処理担当の枠を塞ぎ続けないための安全弁でもある。
    IMPORT_TASK_TIME_LIMIT_SECONDS: int = 86400
    # 積算（立体計算）の時間の上限（秒）。取込と同じ考え方で、実質なしの 24 時間（2026-11-11 翔さん
    # 「今の所は時間の制限は設けません」）。それまでは 30 分で、画面は 35 分で打ち切って中止していた。
    # 実務の構造図では 2 階ぶん 904 部材で 18 分 47 秒かかり、6 階ぶんは収まらなかった（実測）。
    # 応答が返らなくなった計算が処理担当の枠を塞ぎ続けないための安全弁でもある（画面の「積算を中止」は使える）。
    CALCULATION_TASK_TIME_LIMIT_SECONDS: int = 86400
    # 積算の間、この秒数ごとに経過を進捗（result.ai_note）へ書く。1 つの段が何分も続く間も、
    # 画面が「止まっていない」と分かるようにする（処理担当が止まれば、この書込も止まる）
    CALCULATION_PROGRESS_NOTE_INTERVAL_SECONDS: int = 30
    # 処理担当の強制終了を検出する。心拍10回分の猶予を持ち、24時間の仕事の上限を待たない。
    # 生きている仕事は別接続の所有ロックでも保護する（tasks/task_recovery.py）。
    TASK_HEARTBEAT_INTERVAL_SECONDS: int = 30
    TASK_RECOVERY_INTERVAL_SECONDS: int = 30
    TASK_RECOVERY_STALE_SECONDS: int = 300
    # 符号の一覧を使う伏図の読取（2026-11-11・label_anchored_extraction_service.py）。
    # 文字の層がある PDF で、符号の候補がこの数以上ある頁だけに使う。従来の読取は 80 部材前後で
    # 応答が上限に達する（66 部材で上限の 82%・実測）。少ない頁は従来の読取のまま（独立基礎・土間も 1 回で読める）
    LABEL_READING_ENABLED: bool = True
    LABEL_READING_MIN_LABELS: int = 90
    # 断面リストの頁が無い図面（符号表にある符号が頁に 1 つも無い）でも、符号の候補が上の数以上ある伏図は、従来の読取の後に
    # 符号の一覧を使う読取で読み直し、断面は従来の読取から符号ごとにそろった値を仮に渡す（板 T-X1 の (2)・ER-DRW-45）
    LABEL_READING_WITHOUT_SCHEDULE: bool = True
    # 1 回に聞く符号の数。271 個を 1 回で聞くと出力が上限の 86% に達した（実測）
    LABEL_READING_LABELS_PER_REQUEST: int = 150
    # 同時に送る要求の数
    LABEL_READING_CONCURRENCY: int = 2
    # 1 頁で AI に聞く符号の数の上限（費用の歯止め）。超える頁は読まずに失敗にする（1,200 個で 8 回の依頼＝約 15 米ドル）。
    # 実務の伏図は 1 頁 130〜310 個だった（2026-11-11 実測）
    LABEL_READING_MAX_LABELS: int = 1200
    # 梁で囲まれた区画ごとの床の有無（吹抜け・階段）と、符号の書かれていない壁を、AI に 1 回で聞く。
    # 止めると、区画はすべて床板になり、符号の無い壁は読まない
    LABEL_READING_REGION_CHECK: bool = True
    # 図ごとの読み（断面・詳細図・軸組図）の指示に、積算士の役と判断表の行を入れる図の種類（板 T-P1・reading/estimator_role.py）。
    # カンマ区切り（section,detail,elevation）・all・空。2026-11-30 に黄金の図の組で前の指示と比べ、3 種類とも
    # 良くならなかった（正しく 21→20・黙って落とした 1,615→1,664・誤って言い切った 2→7）ので、既定は入れない
    READING_ESTIMATOR_ROLE_KINDS: str = ""
    # 図ごとの読みで、読めない値・決められない種類を「仮」（一番確からしい案と理由）で返させる図の種類（板 T-P1 の (3)・
    # 決定 22・reading/provisional.py）。カンマ区切り（section,detail,elevation）・all・空。2026-11-30 に黄金の図の組で
    # 前の指示と比べ、断面で言い切って正しく読めた値が 21→7 に減った（AI がほとんどの形を仮にした・黙って落とした 1,615→1,565・
    # 誤って言い切った 2→0・仮で正しかった 17→40）ので、既定は空（前の指示のまま）
    READING_PROVISIONAL_KINDS: str = ""
    # 図ごとの読みで、図の中から縮尺が決まらない時に、縮尺の手がかり（縮尺の文字・寸法の文字と寸法線の両端）を AI に
    # 候補として返させる図の種類（板 T-P1 の (3)・reading/scale_cues.py。決めるのはコードの照合）。カンマ区切り・all・空。
    # 2026-11-30 に黄金の図の組で前の指示と比べ、黙って落とした値が 1,615→1,642（挙げる形が 469→406 に減った）、仮で違った推奨が
    # 49→174 に増えた（正しく 21→18・誤って言い切った 2→1）ので、既定は空（前の指示のまま）
    READING_SCALE_CUES: str = ""
    # 図ごとの読みで、通りの切り出しが型枠の積算に関係するか（コンクリートの躯体が描かれているか）を AI に理由つきで返させ、
    # 関係しない切り出しは測る段を送らない図の種類（板 T-P1 の (3)・reading/relevance.py）。カンマ区切り・all・空。
    # 2026-11-30 に黄金の図の組で前の指示と比べ、外した切り出し 4 つ（鉄骨の手摺と階段・家具と鋼製床）は合っていたが、
    # 正しく読めた値が 21→10・黙って落とした値が 1,615→1,700 になった（正解は材料を見ずに寸法を数える）ので、既定は空（前の指示のまま）
    READING_RELEVANCE: str = ""
    # AI の応答を受け取っている間、この秒数ごとに経過を進捗へ書く。
    # 画面は進捗が 5 分変わらないと「詰まっている可能性」と表示するので、それより十分短くする。0 以下で止める
    AI_PROGRESS_NOTE_INTERVAL_SECONDS: int = 30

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
    JWT_SECRET_KEY: str = DEFAULT_JWT_SECRET_KEY
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60  # 1時間に延長（長時間計算対応）
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # 管理者が本人へ手渡す、再設定の印。短い期限と永続する回数制限。
    PASSWORD_RESET_TTL_MINUTES: int = Field(default=15, ge=1, le=60)
    PASSWORD_RESET_MAX_ATTEMPTS: int = Field(default=5, ge=1, le=20)
    PASSWORD_RESET_ISSUE_LIMIT_PER_HOUR: int = Field(default=5, ge=1, le=100)

    # Invitation
    INVITATION_EXPIRE_HOURS: int = 24
    INVITATION_BASE_URL: str = "http://localhost:3000/invite"

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"  # ngrok など他コンテナ専用の環境変数を許容
        hide_input_in_errors = True  # 起動失敗の例外文へ環境変数の値を含めない

    @model_validator(mode="after")
    def validate_task_recovery_settings(self) -> "Settings":
        if not 0 < self.TASK_HEARTBEAT_INTERVAL_SECONDS < self.TASK_RECOVERY_STALE_SECONDS:
            raise ValueError("TASK_HEARTBEAT_INTERVAL_SECONDS must be positive and below TASK_RECOVERY_STALE_SECONDS")
        if not 0 < self.TASK_RECOVERY_INTERVAL_SECONDS <= self.TASK_RECOVERY_STALE_SECONDS:
            raise ValueError("TASK_RECOVERY_INTERVAL_SECONDS must be positive and at most TASK_RECOVERY_STALE_SECONDS")
        if self.TASK_RECOVERY_STALE_SECONDS > min(
            self.IMPORT_TASK_TIME_LIMIT_SECONDS, self.CALCULATION_TASK_TIME_LIMIT_SECONDS, 3500,
        ):
            raise ValueError("TASK_RECOVERY_STALE_SECONDS must not exceed the shortest tracked task time limit")
        return self

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        """本番（DEBUG=false）で必須の設定が揃っているか、起動時に全件まとめて検証する

        なぜ全件まとめてか: 1件ずつ落とすと「直す→また落ちる」を人が繰り返すことになる。
        なぜ DEBUG=true では検証しないか: 開発・テストは既定値のまま動くのが正しいため。
        """
        if self.DEBUG:
            return self
        problems = production_setting_problems(self)
        if problems:
            raise ValueError(format_production_setting_error(problems))
        return self


# ============================================================
# 本番設定の検証（DEBUG=false のときだけ発火）
# ============================================================


@dataclass(frozen=True)
class RequiredProductionSetting:
    """本番で必須の環境変数1件。name / purpose / how_to_set / check が揃って1件"""

    name: str
    purpose: str        # 何に使う値か（人が「なぜ要るか」を判断できるように）
    how_to_set: str     # 何を設定すればよいか（例を名指しする）
    check: Callable[["Settings"], str | None]  # 問題があれば理由、無ければ None


def _check_database_url(s: "Settings") -> str | None:
    if not s.DATABASE_URL.strip():
        return "未設定（空）です"
    if s.DATABASE_URL == DEFAULT_DATABASE_URL:
        return "開発用の既定値（localhost）のままです。コンテナからは到達できません"
    if not s.DATABASE_URL.startswith("postgres"):
        return "PostgreSQL 以外が指定されています。この製品は PostGIS の空間演算に依存します"
    return None


def _check_redis_url(s: "Settings") -> str | None:
    if not s.REDIS_URL.strip():
        return "未設定（空）です"
    if s.REDIS_URL == DEFAULT_REDIS_URL:
        return (
            "開発用の既定値（localhost）のままです。Celery のブローカーに到達できず、"
            "積算・AI取込のタスクが永久に完了しません"
        )
    return None


def _check_jwt_secret_key(s: "Settings") -> str | None:
    if not s.JWT_SECRET_KEY.strip():
        return "未設定（空）です"
    if "dev-secret-key" in s.JWT_SECRET_KEY:
        return "開発用の既定値のままです。誰でもログイントークンを偽造できます"
    if len(s.JWT_SECRET_KEY) < MIN_JWT_SECRET_LENGTH:
        return f"短すぎます（{len(s.JWT_SECRET_KEY)}文字・{MIN_JWT_SECRET_LENGTH}文字以上が必要）"
    return None


def _check_cors_origins(s: "Settings") -> str | None:
    if not s.CORS_ORIGINS.strip():
        return "未設定（空）です。ブラウザからのAPI呼び出しが全て遮断されます"
    return None


REQUIRED_PRODUCTION_SETTINGS: tuple[RequiredProductionSetting, ...] = (
    RequiredProductionSetting(
        name="DATABASE_URL",
        purpose="部材・数量・単価の保存先（PostGIS）",
        how_to_set="postgresql://postgres:<DBパスワード>@db:5432/formwork_prod",
        check=_check_database_url,
    ),
    RequiredProductionSetting(
        name="REDIS_URL",
        purpose="Celery のブローカーと進捗共有（積算・AI取込は非同期タスク）",
        how_to_set="redis://redis:6379/0",
        check=_check_redis_url,
    ),
    RequiredProductionSetting(
        name="JWT_SECRET_KEY",
        purpose="ログイントークンの署名鍵。組織別 Gemini APIキーの暗号鍵もこれから導出する"
                "（src/core/crypto.py）",
        how_to_set="openssl rand -hex 32 の出力をそのまま設定する"
                   "（変更すると保存済みAPIキーは復号できなくなり再入力が必要）",
        check=_check_jwt_secret_key,
    ),
    RequiredProductionSetting(
        name="CORS_ORIGINS",
        purpose="ブラウザからのAPI呼び出しを許可する配信元。カンマ区切り",
        how_to_set="https://<ngrokのURL>（ngrok は起動ごとにURLが変わるため毎回設定し直す）",
        check=_check_cors_origins,
    ),
)

# 一覧の抜け漏れをテストから照合するための名前だけの並び（docs / compose と突き合わせる）
REQUIRED_PRODUCTION_SETTING_NAMES: tuple[str, ...] = tuple(
    s.name for s in REQUIRED_PRODUCTION_SETTINGS
)


def production_setting_problems(values: "Settings") -> list[str]:
    """本番設定の問題を全件返す（問題が無ければ空リスト）。1要素＝1変数の説明ブロック"""
    problems: list[str] = []
    for spec in REQUIRED_PRODUCTION_SETTINGS:
        reason = spec.check(values)
        if reason:
            problems.append(
                f"  - {spec.name}: {reason}\n"
                f"      用途: {spec.purpose}\n"
                f"      設定値: {spec.how_to_set}"
            )
    return problems


def format_production_setting_error(problems: list[str]) -> str:
    """人がそのまま直せる形の起動エラー文（何を設定すればよいかを名指しする）"""
    return (
        "本番設定（DEBUG=false）で必須の環境変数が正しくありません。"
        f"{len(problems)}件を修正してから再起動してください。\n"
        + "\n".join(problems)
        + "\n  設定手順: docs/production-deploy.md"
        + "\n  ※ 開発用の既定値のままでは起動しません（黙って開発設定で動かないための意図的な停止）"
    )


def _load_settings() -> Settings:
    """設定を読み込む。本番設定の不備は stderr に読める形で出してから落とす

    pydantic の ValidationError はスタックトレースに埋もれて人が読み飛ばすため、
    起動ログの先頭に何を直せばよいかを出す。握りつぶしはしない（そのまま再送出）。
    """
    try:
        return Settings()
    except ValidationError as exc:
        sys.stderr.write(
            "\n" + "=" * 72 + "\n"
            "[起動中止] 設定の検証に失敗しました\n"
            + "=" * 72 + "\n"
            + str(exc) + "\n"
            + "=" * 72 + "\n"
        )
        raise


settings = _load_settings()
