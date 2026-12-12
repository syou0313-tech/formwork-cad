"""
データモデル定義
認証・マルチテナント対応版
"""
import enum
import uuid
from datetime import datetime, timedelta
from uuid import uuid4

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Identity,
    Numeric,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, relationship
from sqlalchemy.sql import func


class Base(DeclarativeBase):
    pass


# 符号表（member_schedules）で「階を特定しない行」を表す階スコープ値（2026-08-02 段階2-3）。
# 断面リストが階別に分かれていない図面・階が読み取れなかった頁の行はここに入り、
# 伏図取込では「その階の断面が無いときのフォールバック」として使われる。
FLOOR_SCOPE_COMMON = "共通"

# AI取込で柱を用途別に区別する固定語彙。DB enumにはせず、既存行をNULLのまま
# 保てる文字列列 + CHECK制約で固定する。
COLUMN_ROLE_FOUNDATION = "FOUNDATION_COLUMN"
COLUMN_ROLE_STOREY = "STOREY_COLUMN"
COLUMN_ROLE_TOP = "TOP_COLUMN"
COLUMN_ROLE_UNKNOWN = "UNKNOWN"
COLUMN_ROLE_VALUES = (
    COLUMN_ROLE_FOUNDATION,
    COLUMN_ROLE_STOREY,
    COLUMN_ROLE_TOP,
    COLUMN_ROLE_UNKNOWN,
)
ALLOWED_COLUMN_ROLES = frozenset(COLUMN_ROLE_VALUES)

IMPORT_SESSION_STATUSES = frozenset({
    "PENDING",
    "EXTRACTING",
    "INCOMPLETE",
    "REVIEW_READY",
    "READY",
    "COMMITTING",
    "APPLIED",
    "FAILED",
    "CANCELLED",
    "EXPIRED",
})
IMPORT_SESSION_MODES = frozenset({"replace", "append"})
IMPORT_TILE_CHECKPOINT_STATUSES = frozenset({"PENDING", "COMPLETED", "FAILED"})


class TaskStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


# 計算根拠の表を部材で引く索引（移行 20261112_reasons_member_index と同じ名前）
CALCULATION_REASONS_MEMBER_INDEX_NAME = "ix_calculation_reasons_member_id"

ACTIVE_CALCULATION_TASK_INDEX_NAME = (
    "uq_background_tasks_active_calculation_per_org_name"
)
ACTIVE_CALCULATION_TASK_INDEX_PREDICATE = (
    "status IN ('PENDING', 'RUNNING') "
    "AND name LIKE 'Calculate Quantities for Project %'"
)


class BackgroundTask(Base):
    """非同期処理（積算・AI取込・頁分類）の進捗行

    ## organization_id を持つ理由（2026-08-03 段階5）
    この行は積算・取込という**業務そのもの**の進行状態で、進捗メッセージには
    案件名・部材数・警告文が載る。着手時の実測では列が無く、
    `GET /api/spatial-calc/tasks/{task_id}` と `POST .../cancel` は
    「BackgroundTask に organization_id が無いためテナント単位の絞り込みは現状不可」と
    コメントしたまま **全組織のタスクを読み・中止できた**（実測: A社トークンで
    B社の RUNNING タスクを 200 で FAILED にできた）。
    UUID が推測困難なことは防御ではない（タスクIDは画面・ログ・URLに出る）。

    nullable=True にしてあるのは、列を足す前から走っている行を消さないため。
    NULL の行は照会も中止もできない（見せない側に倒す）。
    """
    __tablename__ = "background_tasks"
    __table_args__ = (
        Index(
            ACTIVE_CALCULATION_TASK_INDEX_NAME,
            "organization_id",
            "name",
            unique=True,
            postgresql_where=text(ACTIVE_CALCULATION_TASK_INDEX_PREDICATE),
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name = Column(String, nullable=False)
    status = Column(Enum(TaskStatus), default=TaskStatus.PENDING, nullable=False)
    result = Column(JSONB, nullable=True)
    error = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        onupdate=func.now(),
        server_default=func.now(),
        nullable=False,
    )


# ============================================================
# 認証・マルチテナントモデル
# ============================================================

class Organization(Base):
    """企業/組織"""
    __tablename__ = "organizations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    name = Column(String(255), nullable=False)
    slug = Column(String(100), unique=True, nullable=False)  # URLフレンドリー識別子
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    # Relationships
    users = relationship("User", back_populates="organization",
                         cascade="all, delete-orphan")
    projects = relationship("Project", back_populates="organization",
                            cascade="all, delete-orphan")
    # 2026-08-04: Invitation から organizations への外部キーが2本になった
    # （organization_id ＝招待した組織 / transferred_from_organization_id ＝移動元）ため、
    # どちらで結ぶかを明示する。省略すると SQLAlchemy がマッパー構成に失敗し、
    # **ORM を使う全APIが 500 になる**（この列を足した直後に実測）
    invitations = relationship("Invitation", back_populates="organization",
                               foreign_keys="Invitation.organization_id",
                               cascade="all, delete-orphan")


class User(Base):
    """ユーザー

    ## 1メール = 1ユーザー = 1組織（2026-08-03 段階5-1）
    このモデルは所属を `organization_id`（NOT NULL・単一列）で持ち、
    中間テーブル（membership）は存在しない。ログイン
    （`src/api/auth.py` の `select(User).where(User.email == ...)`）は
    組織を指定せずメールだけで1行に決め打ちしており、JWT にも
    組織が1つだけ載る（`create_access_token(organization_id=...)`）。
    ＝現行アーキテクチャは「1メール1組織」であり、複数組織所属は表現できない。

    それにもかかわらず `email` には **一意制約が無かった**（非一意の
    `ix_users_email` だけ）。同じメールが2組織に入った瞬間、
    `scalar_one_or_none()` が MultipleResultsFound を投げ、
    **その2人とも 500 でログインできなくなる**（2026-08-03 実測で再現）。
    ここで一意制約を張って DB 側で機械的に防ぐ。

    転職・兼務のような「所属を移したい」正当な運用は、行を増やすのではなく
    招待の転籍モード（`Invitation.allow_transfer` →
    `POST /api/invitations/accept-transfer`）で organization_id を
    付け替えて満たす。複数組織所属へのアーキテクチャ変更はここでは行わない。
    """
    __tablename__ = "users"
    __table_args__ = (
        # 一意制約（非一意の ix_users_email から差し替え）。
        # 制約名は API がエラー種別を判定するのに使うので変えない
        UniqueConstraint("email", name="uq_users_email"),
        # 大文字小文字を無視した一意（2026-08-04 段階5-確定）。
        # uq_users_email は生の列に張られているため Dan@x.jp と dan@x.jp が
        # 両方通り、実測で2組織へ同一人物を入れられた（lower(email) で2行返る＝
        # 招待も転籍も 409 で詰む状態を API を通さずに作れた）。
        # 「1メール＝1ユーザー＝1組織を DB が機械的に保証する」と宣言する以上、
        # ここまで閉じないと宣言が事実にならない
        Index("uq_users_email_lower", text("lower(email)"), unique=True),
        Index("ix_users_organization_id", "organization_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(UUID(as_uuid=True),
                             ForeignKey("organizations.id"), nullable=False)
    email = Column(String(255), nullable=False)
    hashed_password = Column(String(255), nullable=False)
    # NULLは移行前の世代0。変更・無効化時はAlembicのDBトリガで進める。
    token_version = Column(Integer, nullable=True)
    full_name = Column(String(255), nullable=True)
    role = Column(String(50), nullable=False, default="member")
    is_active = Column(Boolean, default=True)
    last_login_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    # OAuth2拡張用（将来）
    oauth_provider = Column(String(50), nullable=True)
    oauth_provider_id = Column(String(255), nullable=True)

    # Relationships
    organization = relationship("Organization", back_populates="users")
    refresh_tokens = relationship("RefreshToken", back_populates="user",
                                  cascade="all, delete-orphan")
    created_projects = relationship("Project", back_populates="creator")
    invitations_sent = relationship("Invitation", back_populates="invited_by_user")


class Invitation(Base):
    """招待

    ## allow_transfer（転籍招待・2026-08-03 段階5-1）
    `users.email` は一意なので、既に別組織に居る人を普通に招待しても
    受諾時に必ず失敗する。「拒否されるだけ」だと転職・異動という正当な運用が詰む。
    そこで招待元の管理者が **明示的に転籍だと宣言した**招待にだけ
    `allow_transfer=true` を立て、受諾側は
    `POST /api/invitations/accept-transfer` で
    **本人が現在のパスワードを入力して同意を示した場合に限り** 所属を移す。
    既定は false ＝ 誰かの所属を黙って引き剥がす経路は作らない。
    """
    __tablename__ = "invitations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(UUID(as_uuid=True),
                             ForeignKey("organizations.id"), nullable=False)
    email = Column(String(255), nullable=False)
    role = Column(String(50), nullable=False, default="member")
    # 既存ユーザーの所属を移す招待か。NULL は false 扱いにせず DB 側の既定値で潰す
    allow_transfer = Column(Boolean, nullable=False, default=False,
                            server_default="false")
    token = Column(String(64), unique=True, nullable=False)
    invited_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    expires_at = Column(DateTime, nullable=False,
                        default=lambda: datetime.utcnow() + timedelta(hours=24))
    used_at = Column(DateTime, nullable=True)  # NULL = 未使用
    created_at = Column(DateTime, server_default=func.now())

    # 転籍が成立したとき、その人がどの組織から来たか（2026-08-04 段階5-確定）。
    # 以前は users.organization_id を上書きするだけで移動の事実がどこにも残らず、
    # 移動元の管理者からは「利用者一覧から人が黙って消える」だけだった。
    # 監査ログ（OperationLog）は project_id が NOT NULL なので受け皿にできない。
    # 移動元の組織はこの列で「うちから抜けた人」を追える
    transferred_from_organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
    )

    # 転籍受諾（POST /api/invitations/accept-transfer）でパスワードを間違えた回数。
    # この経路は認証不要なので、IP単位のレート制限だけだと接続元を変えれば
    # 総当たりできてしまう。招待1枚あたりの試行回数を有限にするための列
    failed_attempts = Column(Integer, nullable=False, default=0, server_default="0")

    # Relationships
    # 外部キーが2本あるので、どちらで結ぶかを明示する（上の Organization 側と対）
    organization = relationship("Organization", back_populates="invitations",
                                foreign_keys=[organization_id])
    # 移動元の組織。組織が消えても記録は残す（FK は ON DELETE SET NULL）ので
    # cascade は付けない
    transferred_from_organization = relationship(
        "Organization", foreign_keys=[transferred_from_organization_id],
        viewonly=True,
    )
    invited_by_user = relationship("User", back_populates="invitations_sent")


class RefreshToken(Base):
    """リフレッシュトークン"""
    __tablename__ = "refresh_tokens"
    __table_args__ = (UniqueConstraint('token_hash', name='uq_refresh_tokens_token_hash'),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    # 旧列は移行の入口として残す。製品は平文を書かない。
    token = Column(String(512), unique=True, nullable=True)
    token_hash = Column(String(64), nullable=True)
    device_info = Column(String(255), nullable=True)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    # Relationships
    user = relationship("User", back_populates="refresh_tokens")


class PasswordResetToken(Base):
    """管理者が本人へ手渡す印。原文は保存せず、使い切り・失敗・発行回数を残す。"""
    __tablename__ = "password_reset_tokens"
    __table_args__ = (
        Index('ix_password_reset_issuer_created', 'issued_by', 'created_at'),
        Index('ix_password_reset_user_created', 'user_id', 'created_at'),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    organization_id = Column(UUID(as_uuid=True), ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False)
    issued_by = Column(UUID(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    token_hash = Column(String(64), nullable=False)
    token_version = Column(Integer, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    failed_attempts = Column(Integer, nullable=False, default=0, server_default='0')
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    used_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)


# ============================================================
# ビジネスモデル
# ============================================================

class Project(Base):
    """プロジェクト（マルチテナント対応）"""
    __tablename__ = "projects"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    # マルチテナント: 組織所有
    organization_id = Column(UUID(as_uuid=True),
                             ForeignKey("organizations.id"), nullable=True)
    created_by = Column(UUID(as_uuid=True),
                        ForeignKey("users.id"), nullable=True)

    # Phase 9: Human-in-the-Loop 設定
    # {
    #   "safety_factor": 1.0,  // 安全率係数（デフォルト1.0）
    #   "status": "draft" | "approved",  // 承認状態
    #   "approved_by": null | "user_id",  // 承認者
    #   "approved_at": null | "2026-01-17T12:00:00Z"  // 承認日時
    # }
    settings = Column(JSONB, nullable=True)

    # 再計算が必要な状態（2026-08-03 段階4-6）。
    # NULL = 保存されている数量が現在の入力（部材・開口・通り芯・案件設定）と一致している。
    # 値が入っている = **その時刻に入力が変わったのに、まだ計算し直していない**。
    #
    # なぜ列で持つか:
    #     着手時の実測では `is_dirty` という名前が projects.py の
    #     `getattr(m, 'is_dirty', False)` 1箇所にしか無く、モデルにも migration にも
    #     存在しなかった＝**常に False**。そのため一覧の計算状況は
    #     どんなに入力を変えても「✓ 計算済み」と出続けた。
    #     実データで保存値と再計算値が 30.16 m² 食い違ったまま「計算済み」と
    #     表示される状態を確認している。帳票が再計算しなくなった以上（段階4-2）、
    #     この食い違いは黙って提出物へ乗るので、事実として記録する。
    #
    # なぜ部材単位（members.is_dirty）ではなく案件単位か:
    #     立てる契機の半分は案件設定（安全率）で、部材の列では表せない。
    #     設定変更のたびに全部材へ UPDATE を打つのは、意味も性能も悪い。
    #     「この案件の保存値は古い」は案件単位の事実である。
    #
    # 下ろすのは再計算の完了時だけ。しかも **計算開始時刻より古い印だけ**を消す
    # （計算中に人が部材を触ったら、その印は残す。消すと最も危ない沈黙になる）。
    # 正典: src/services/calculation_staleness.py
    calculation_stale_at = Column(DateTime, nullable=True)
    # 何をしたから再計算が要るのか（人が読む短い日本語。例「部材の削除」「安全率の変更」）。
    # 理由を出さないバッジは「とりあえず押しておく」になって形骸化する。
    calculation_stale_reason = Column(String(200), nullable=True)

    # 拾いの基準（2026-08-10 P0・docs/proposals/2026-08-10-dual-quantity-basis.md）。
    #   'design' = 設計図（構造寸法）から拾う＝組（元請）への見積・請求用（数量多い側）
    #   'shop'   = 施工図から拾う＝職人への作業指示用（数量少ない側）
    # ラベル＝宣言であって計算入力ではない（数量計算はこの列を読まない・stale も立てない）。
    # 既定 'design'。既存案件は migration の server_default で全件 'design' に確定
    # （現存データは全て構造図由来＝この断言は 2026-08-10 時点でしかできない）。
    # 値の語彙は DB の CHECK 制約でも固定（ck_projects_quantity_basis）
    quantity_basis = Column(String(10), nullable=False, server_default="design")
    # 同じ現場の対になる案件（設計図案件⇔施工図案件）。対を作る手段（案件複製API）は
    # P1＝檀社長ヒアリング後。SET NULL＝対が消えても案件本体は壊さない
    related_project_id = Column(UUID(as_uuid=True),
                                ForeignKey("projects.id", ondelete="SET NULL"),
                                nullable=True)

    # Relationships
    organization = relationship("Organization", back_populates="projects")
    creator = relationship("User", back_populates="created_projects")
    # 階の順は標高の低い順で固定する（順の指定が無いと実行ごとに変わり、最初に開く階も変わる）
    floors = relationship("Floor", back_populates="project",
                          order_by="(Floor.elevation, Floor.name)",
                          cascade="all, delete-orphan")
    histories = relationship("CalculationHistory", back_populates="project",
                             cascade="all, delete-orphan")
    snapshots = relationship("Snapshot", back_populates="project",
                             cascade="all, delete-orphan")
    anchors = relationship("Anchor", back_populates="project",
                           cascade="all, delete-orphan")


class Floor(Base):
    """階"""
    __tablename__ = "floors"
    __table_args__ = (
        Index("ix_floors_project_id", "project_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id = Column(UUID(as_uuid=True),
                        ForeignKey("projects.id"), nullable=False)
    name = Column(String, nullable=False)
    elevation = Column(Float, nullable=False)

    # 階高（m）＝支保工が受け持つ高さ。下の床から当該階の床（スラブ上端）まで。
    # 2026-08-03 段階3-2 で追加。支保工の手間は階高で変わるため、内訳書の単価キーに
    # 階高区分（〜3.5m / 3.5〜4.5m / 4.5m〜・刻みは仮）を足すのに使う。
    #
    # **nullable=True のままにする**。elevation の差から自動で埋めない：
    # 取り込む階が飛び飛び（2F と RF だけ等）の案件では差が階高にならず、
    # 黙って別の区分の単価が当たる。未入力は未入力として内訳書に
    # 「階高未設定」で別掲し、単価区分が効いていないことを警告する
    # （正典: src/services/breakdown_axes.py の支保工の階高区分の節）。
    story_height = Column(Float, nullable=True)

    project = relationship("Project", back_populates="floors")
    members = relationship("Member", back_populates="floor",
                           cascade="all, delete-orphan")
    grids = relationship("Grid", back_populates="floor", cascade="all, delete-orphan")


class Grid(Base):
    """通り芯 (Axis/Grid Line)"""
    __tablename__ = "grids"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    floor_id = Column(UUID(as_uuid=True), ForeignKey("floors.id"), nullable=False)

    axis_type = Column(String(10), nullable=False) # X or Y
    label = Column(String(50), nullable=False) # X1, Y1, 1, A, etc.
    # X coordinate for Vertical(X) grid, Y for Horizontal(Y)
    coordinate = Column(Float, nullable=False)

    # Optional: Line Geometry for visual verification
    geometry = Column(Geometry('LINESTRING', srid=0), nullable=True)

    floor = relationship("Floor", back_populates="grids")
    # members = relationship("Member", back_populates="grid") # Ambiguous


class Snapshot(Base):
    """スナップショット"""
    __tablename__ = "snapshots"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id = Column(UUID(as_uuid=True),
                        ForeignKey("projects.id"), nullable=False)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    data = Column(JSONB, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    project = relationship("Project", back_populates="snapshots")


# ============================================================
# Enums & Types
# ============================================================

class IntegrityStatus(str, enum.Enum):
    VALID = "VALID"
    WARNING = "WARNING"
    INVALID = "INVALID"


class FormworkType(str, enum.Enum):
    """型枠の仕上げ種別（檀社長社内フォーマット用・2026-05-12 追加）"""
    NORMAL = "NORMAL"      # 普通型枠（一般部・打設後仕上げ前提）
    EXPOSED = "EXPOSED"    # 打放型枠（化粧コンクリート・見えがかり）


class LocationType(str, enum.Enum):
    """型枠の部位種別（檀社長社内フォーマット用・2026-05-12 追加）"""
    FOUNDATION = "FOUNDATION"                      # 基礎部
    ABOVE_GROUND = "ABOVE_GROUND"                  # 地上部
    EQUIPMENT_FOUNDATION = "EQUIPMENT_FOUNDATION"  # 設備基礎


# ============================================================
# Modified Models
# ============================================================

class Member(Base):
    """部材 (Parametric & strict)"""
    __tablename__ = "members"
    __table_args__ = (
        Index("ix_members_floor_id", "floor_id"),
        Index("ix_members_type", "type"),
        Index("ix_members_floor_id_is_deleted", "floor_id", "is_deleted"),
        CheckConstraint(
            "column_role IS NULL OR column_role IN "
            "('FOUNDATION_COLUMN', 'STOREY_COLUMN', 'TOP_COLUMN', 'UNKNOWN')",
            name="ck_members_column_role",
        ),
        CheckConstraint(
            "(bottom_elevation IS NULL AND top_elevation IS NULL) OR "
            "(bottom_elevation IS NOT NULL AND top_elevation IS NOT NULL)",
            name="ck_members_column_elevation_bounds_paired",
        ),
        CheckConstraint(
            "bottom_elevation IS NULL OR top_elevation > bottom_elevation",
            name="ck_members_column_elevation_bounds_ordered",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    floor_id = Column(UUID(as_uuid=True),
                      ForeignKey("floors.id"), nullable=False)

    # Parametric Positioning (Source of Truth)
    grid_id_x = Column(UUID(as_uuid=True), ForeignKey("grids.id"), nullable=True)
    grid_id_y = Column(UUID(as_uuid=True), ForeignKey("grids.id"), nullable=True)

    # Relative offsets from the Grid intersection (or Origin if no grid)
    offset_x = Column(Float, nullable=False, default=0.0)
    offset_y = Column(Float, nullable=False, default=0.0)
    offset_z = Column(Float, nullable=False, default=0.0)

    # Absolute Coordinates (READ-ONLY / Computed by Trigger)
    # App should NOT write to these directly.
    pos_x = Column(Float, nullable=False, default=0.0)
    pos_y = Column(Float, nullable=False, default=0.0)
    pos_z = Column(Float, nullable=False, default=0.0)

    type = Column(String, nullable=False)
    name = Column(String, nullable=False)

    width = Column(Float, nullable=True)
    height = Column(Float, nullable=True)
    depth = Column(Float, nullable=True)

    # 柱の用途と上下端（対象階FL基準・m）。既存行は判定不能なのでNULLのまま保つ。
    column_role = Column(String(32), nullable=True)
    bottom_elevation = Column(Float, nullable=True)
    top_elevation = Column(Float, nullable=True)
    elevation_reference = Column(String(64), nullable=True)

    # Safety & Workflow flags
    is_confirmed = Column(Boolean, default=False)
    # 人が個別に掛けたロック（＝この部材の値は人が決めた確定値）。
    # 承認・承認取消はこの列を**一切触らない**（2026-08-03 段階4-4）。
    # 旧実装は承認時に全部材へ true を立て、取消時に条件なしで全解除していたため、
    # 人が確定させた値のロックまで一括で外れ、次の再計算で黙って上書きされていた。
    is_locked = Column(Boolean, default=False)
    # 承認由来のロック（＝案件が確定済みなので全部材が凍結されている）。
    # 人手ロック（is_locked）と意味が違うので別列にする。
    #   - 書込ガードは 2 列の OR（どちらかが立っていれば再計算・取込は書かない）
    #   - 採用値の系統選択（locked / geometry_b / estimation_a）は is_locked だけを見る
    #     ＝承認しても採用する系統は変わらない（承認の瞬間に数量が動かない）
    #   - 承認取消はこの列だけを下ろす（人手ロックは残る）
    # 安全率を適用したかどうかの冪等トークンも兼ねる（下の pre_approval_* 参照）。
    is_locked_by_approval = Column(Boolean, default=False, server_default="false",
                                   nullable=False)
    is_deleted = Column(Boolean, default=False)
    is_snapped = Column(Boolean, default=False)
    confidence_score = Column(Float, default=1.0)

    # 要レビューの出所（2026-08-06 実案件投入の教訓）。
    #   'human' … 人が立てた要レビュー。積算(A式/B式)は needs_review/review_reason を消さない
    #             （spatial_queries.HUMAN_REVIEW_PREDICATE）
    #   NULL   … システム由来（積算・取込が立てたもの）。従来どおり積算が管理する
    # 2値のみ。多値の出所enumにしない（増やす必然が3回出るまで）。
    review_source = Column(String(10), nullable=True)

    # 耐圧盤・土間の底面型枠ポリシー（2026-08-06 実案件投入の教訓 S3）。
    #   'exclude' … 底面の型枠を計上しない（捨てコン直打ち・人が部材ごとに選ぶ）。順序は床板のまま
    #   'base'    … 底盤（2026-11-12・床板だけ）。底面の型枠を計上せず、区分の順序で基礎として先に計る
    #   NULL     … 自動＝従来どおり計上する（基準は檀社長未決のため既定を変えない）
    # A式(_calc_slab)・B式(面SQL is_excluded_bottom)の両方が読む。concrete_volume は不変。
    # nullable ポリシー列。2つ目が要る時は
    # 面ポリシーの一般化リファクタを先に払う（プラン明記の宿題）
    bottom_face_policy = Column(String(10), nullable=True)

    # Integrity Status (Enum enforced)
    integrity_status = Column(Enum(IntegrityStatus), default=IntegrityStatus.VALID, nullable=False)
    integrity_message = Column(String(255), nullable=True)

    rebar_size = Column(String(10), default="D10", nullable=True)

    # 型枠区分（檀社長社内フォーマット用・2026-05-12 追加）
    formwork_type = Column(
        Enum(FormworkType),
        default=FormworkType.NORMAL,
        server_default=FormworkType.NORMAL.value,
        nullable=False,
    )
    location_type = Column(
        Enum(LocationType),
        default=LocationType.ABOVE_GROUND,
        server_default=LocationType.ABOVE_GROUND.value,
        nullable=False,
    )
    # 面ごとの型枠の区分（2026-11-11・計画の追記 2 の確認 3-1）。案件の区分の一覧（face_classes）のコード。
    #   side_class   … 側面の区分。NULL＝今までどおり（formwork_type の値）
    #   bottom_class … 底面の区分。NULL＝側面と同じ
    # 面積の計算は変えない（採用済みの面積を、内訳のどの行へ入れるかだけを決める）。
    # 上の bottom_face_policy の注記にある「2 つ目の面の列を足す前に一般化する」は採らなかった
    # （既存の値の作り替えが要る・まとめての変更と検証が難しくなるため。翔さん 2026-11-11 承認）
    side_class = Column(String(32), nullable=True)
    bottom_class = Column(String(32), nullable=True)

    # 2D geometry (PostGIS)
    geometry = Column(Geometry('POLYGON', srid=0), nullable=True)

    # 3D Solid Geometry (SFCGAL)
    # Changed to generic GeometryZ to support both POLYHEDRALSURFACEZ and MULTIPOLYGONZ
    solid_geometry = Column(Geometry('GEOMETRYZ', srid=0), nullable=True)
    net_geometry = Column(Geometry('GEOMETRYZ', srid=0), nullable=True)

    # Quantitative Results (ReadOnly / Computed by Trigger)
    concrete_volume = Column(Float, nullable=True)
    solid_volume = Column(Float, nullable=True)
    formwork_area = Column(Float, nullable=True)
    formwork_area_sfcgal = Column(Float, nullable=True)
    effective_area = Column(Float, nullable=True)

    # 承認直前の元値（2026-08-03 段階4-3）。承認時に安全率を掛ける前の値をそのまま退避し、
    # 承認取消では**代入で書き戻す**（除算で戻さない）。
    # なぜ除算ではだめか:
    #   1. float の乗除は往復で元値に戻る保証が無い（x*1.1/1.1 ≠ x になる部材が出る）
    #   2. 旧実装の取消は条件なしの一律除算で、掛かっていない部材まで 1/1.1 され約9%過小になった
    # NULL = 承認による安全率適用を受けていない（＝戻すべき元値が無い）。
    # is_locked_by_approval と対で書き込まれ、対で NULL に戻る。
    pre_approval_formwork_area = Column(Float, nullable=True)
    pre_approval_formwork_area_sfcgal = Column(Float, nullable=True)

    needs_review = Column(Boolean, default=False)
    review_reason = Column(String(255), nullable=True)
    geometry_hash = Column(String(64), nullable=True)

    # Parent-Child Relationship
    parent_member_id = Column(UUID(as_uuid=True), ForeignKey("members.id"),
                              nullable=True)

    # Offsets from Parent (If attached to parent)
    offset_from_parent_x = Column(Float, nullable=True)
    offset_from_parent_y = Column(Float, nullable=True)
    offset_from_parent_z = Column(Float, nullable=True)

    # Anchor System: アンカーベース座標系
    is_anchor = Column(Boolean, default=False)
    relative_x = Column(Float, nullable=True)
    relative_y = Column(Float, nullable=True)
    pickup_order = Column(Integer, nullable=True)

    # 図面出所（2026-07-30 フェーズ3-3 視覚トレーサビリティ）
    # 「この数量はどの図面の何頁のどこから読んだ値か」を保持する。
    # 職人が数量を目で検算できる状態＝±3%を信じられる条件（ロードマップ 3-3）。
    # 手入力・DXF取込の部材は NULL（出所なし）＝辿れないことを正直に表す。
    source_drawing_id = Column(UUID(as_uuid=True),
                               ForeignKey("drawings.id", ondelete="SET NULL"), nullable=True)
    source_page = Column(Integer, nullable=True)       # 読み取り元ページ番号（1始まり）
    # AI が示した図面上の外接矩形。[x_min, y_min, x_max, y_max]・頁画像に対する 0.0-1.0 正規化。
    # 画像サイズに依存しないため、後から解像度を変えても枠がずれない
    source_bbox = Column(JSONB, nullable=True)
    # 取込時点の AI 読取値（寸法 m・確信度）。現在値と並べて「AIは何と読んだか」を示す。
    # 人間が寸法を直した後も取込時の値が残るため、修正の履歴が消えない
    ai_extracted = Column(JSONB, nullable=True)

    # 部材固有の属性（2026-08-01 段階1-2）
    # 寸法3列（width/height/depth）に収まらない部材型固有の値を入れる袋。
    # 数量に効くキーは estimation_service が読む（現在は階段の step_count / riser / tread）。
    # 画面 StairSection.tsx と AI 抽出（STEP11）が書き込むキー名と一致させること。
    properties = Column(JSONB, nullable=True)

    floor = relationship("Floor", back_populates="members", foreign_keys=[floor_id])
    grid_x = relationship("Grid", foreign_keys=[grid_id_x])
    grid_y = relationship("Grid", foreign_keys=[grid_id_y])
    openings = relationship("Opening", back_populates="member",
                            cascade="all, delete-orphan")
    parent = relationship("Member", remote_side=[id], foreign_keys=[parent_member_id],
                          backref="children")


class ImportSession(Base):
    """AI図面取込を、再読取せず保留・再開するための作業単位。"""

    __tablename__ = "import_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'EXTRACTING', 'INCOMPLETE', 'REVIEW_READY', "
            "'READY', 'COMMITTING', 'APPLIED', 'FAILED', 'CANCELLED', 'EXPIRED')",
            name="ck_import_sessions_status",
        ),
        CheckConstraint(
            "mode IN ('replace', 'append')",
            name="ck_import_sessions_mode",
        ),
        CheckConstraint("page > 0", name="ck_import_sessions_page_positive"),
        CheckConstraint("version > 0", name="ck_import_sessions_version_positive"),
        Index(
            "ix_import_sessions_organization_status",
            "organization_id",
            "status",
        ),
        Index(
            "ix_import_sessions_project_created_at",
            "project_id",
            "created_at",
        ),
        Index("ix_import_sessions_floor_status", "floor_id", "status"),
    )

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=func.gen_random_uuid(),
    )
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "organizations.id",
            name="fk_import_sessions_organization_id_organizations",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    project_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "projects.id",
            name="fk_import_sessions_project_id_projects",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    floor_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "floors.id",
            name="fk_import_sessions_floor_id_floors",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    drawing_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "drawings.id",
            name="fk_import_sessions_drawing_id_drawings",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    extraction_task_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "background_tasks.id",
            name="fk_import_sessions_extraction_task_id_background_tasks",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    commit_task_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "background_tasks.id",
            name="fk_import_sessions_commit_task_id_background_tasks",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    created_by = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_import_sessions_created_by_users",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    status = Column(String(32), nullable=False, default="PENDING", server_default="PENDING")
    mode = Column(String(16), nullable=False, default="replace", server_default="replace")
    page = Column(Integer, nullable=False, default=1, server_default="1")
    source_sha256 = Column(String(64), nullable=False)
    rendered_sha256 = Column(String(64), nullable=True)
    source_path = Column(Text, nullable=True)
    owns_source = Column(Boolean, nullable=False, default=False, server_default="false")
    input_fingerprint = Column(String(64), nullable=True)
    extraction_summary = Column(JSONB, nullable=True)
    warnings = Column(JSONB, nullable=True)
    building_dimensions = Column(JSONB, nullable=True)
    tile_plan = Column(JSONB, nullable=True)
    extraction_metadata = Column(JSONB, nullable=True)
    version = Column(Integer, nullable=False, default=1, server_default="1")
    expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ImportCandidate(Base):
    """AI抽出後、正式な部材へ反映する前に確認する候補。"""

    __tablename__ = "import_candidates"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "ordinal",
            name="uq_import_candidates_session_ordinal",
        ),
        CheckConstraint(
            "column_role IS NULL OR column_role IN "
            "('FOUNDATION_COLUMN', 'STOREY_COLUMN', 'TOP_COLUMN', 'UNKNOWN')",
            name="ck_import_candidates_column_role",
        ),
        CheckConstraint(
            "(bottom_elevation IS NULL AND top_elevation IS NULL) OR "
            "(bottom_elevation IS NOT NULL AND top_elevation IS NOT NULL)",
            name="ck_import_candidates_elevation_bounds_paired",
        ),
        CheckConstraint(
            "bottom_elevation IS NULL OR top_elevation > bottom_elevation",
            name="ck_import_candidates_elevation_bounds_ordered",
        ),
        CheckConstraint("version > 0", name="ck_import_candidates_version_positive"),
        Index(
            "ix_import_candidates_session_review",
            "session_id",
            "requires_review",
        ),
    )

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=func.gen_random_uuid(),
    )
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "import_sessions.id",
            name="fk_import_candidates_session_id_import_sessions",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    ordinal = Column(Integer, nullable=False)
    member_type = Column(String(16), nullable=False)
    name = Column(String(255), nullable=False)
    original_payload = Column(JSONB, nullable=False)
    candidate_payload = Column(JSONB, nullable=False)
    column_role = Column(String(32), nullable=True)
    bottom_elevation = Column(Float, nullable=True)
    top_elevation = Column(Float, nullable=True)
    height = Column(Float, nullable=True)
    pos_z = Column(Float, nullable=True)
    elevation_reference = Column(String(64), nullable=True)
    requires_review = Column(Boolean, nullable=False, default=False, server_default="false")
    review_reasons = Column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    human_corrected = Column(Boolean, nullable=False, default=False, server_default="false")
    version = Column(Integer, nullable=False, default=1, server_default="1")
    reviewed_by = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_import_candidates_reviewed_by_users",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ImportTileCheckpoint(Base):
    """タイル単位の再開点。画像やAIの生応答は保存しない。"""

    __tablename__ = "import_tile_checkpoints"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "page",
            "tile_id",
            name="uq_import_tile_checkpoints_session_page_tile",
        ),
        CheckConstraint("page > 0", name="ck_import_tile_checkpoints_page_positive"),
        CheckConstraint(
            "tile_id >= 0",
            name="ck_import_tile_checkpoints_tile_id_nonnegative",
        ),
        CheckConstraint("row >= 0", name="ck_import_tile_checkpoints_row_nonnegative"),
        CheckConstraint("col >= 0", name="ck_import_tile_checkpoints_col_nonnegative"),
        CheckConstraint(
            "status IN ('PENDING', 'COMPLETED', 'FAILED')",
            name="ck_import_tile_checkpoints_status",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_import_tile_checkpoints_attempt_count_nonnegative",
        ),
        Index(
            "ix_import_tile_checkpoints_session_status",
            "session_id",
            "status",
        ),
    )

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=func.gen_random_uuid(),
    )
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "import_sessions.id",
            name="fk_import_tile_checkpoints_session_id_import_sessions",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    page = Column(Integer, nullable=False)
    tile_id = Column(Integer, nullable=False)
    row = Column(Integer, nullable=False)
    col = Column(Integer, nullable=False)
    tile_metadata = Column(JSONB, nullable=False)
    normalized_result = Column(JSONB, nullable=True)
    result_sha256 = Column(String(64), nullable=True)
    status = Column(String(16), nullable=False, default="PENDING", server_default="PENDING")
    attempt_count = Column(Integer, nullable=False, default=0, server_default="0")
    error_code = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CalculationHistory(Base):
    """積算履歴"""
    __tablename__ = "calculation_histories"
    __table_args__ = (
        Index("ix_calculation_histories_project_id", "project_id"),
        Index("ix_calculation_histories_created_at", "created_at"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id = Column(UUID(as_uuid=True),
                        ForeignKey("projects.id"), nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    total_formwork_area = Column(Float, nullable=False)
    total_concrete_volume = Column(Float, nullable=False)
    detail_json = Column(JSONB, nullable=False)

    project = relationship("Project", back_populates="histories")


class Opening(Base):
    """
    開口部
    Standardized to use PostGIS Geometry
    """
    __tablename__ = "openings"
    __table_args__ = (
        Index("ix_openings_member_id", "member_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    member_id = Column(UUID(as_uuid=True),
                       ForeignKey("members.id", ondelete="CASCADE"),
                       nullable=False)

    type = Column(String(10), nullable=False)
    name = Column(String(50), nullable=True)

    width = Column(Float, nullable=False)
    height = Column(Float, nullable=False)

    # Position is relative to Member
    offset_x = Column(Float, nullable=False, default=0.0)
    offset_z = Column(Float, nullable=False, default=0.0)

    # 控除面積の SSoT（2026-08-07 S9）。circle は π/4·d² をサーバが計算して保存。
    # rect は NULL のまま＝計算式は COALESCE(area, width*height) で従来値と不変
    area = Column(Float, nullable=True)
    is_deducted = Column(Boolean, default=False)
    edge_area = Column(Float, nullable=True)

    # 形状（2026-08-07 S9: 円形開口・マンホール対応）。
    # 'rect' | 'circle'。NULL は従来どおり矩形扱い。
    # circle は width=height=diameter も併せて保存（2D/3D 描画・境界枠の互換）
    shape = Column(String(10), nullable=True)
    diameter = Column(Float, nullable=True)

    # 3D Geometry (PostGIS) - Replacing WKT
    # Changed to generic GeometryZ to support POLYHEDRALSURFACEZ
    geometry = Column(Geometry('GEOMETRYZ', srid=0), nullable=True)

    # 2D Geometry for frontend rendering/editing
    geometry_2d = Column(Geometry('POLYGON', srid=0), nullable=True)

    created_at = Column(DateTime, server_default=func.now())

    member = relationship("Member", back_populates="openings")


class CalculationReason(Base):
    """
    計算根拠ログ

    全ての演算ステップを記録し、
    「なぜこの数字になったのか」を検証可能にする
    """
    __tablename__ = "calculation_reasons"
    # 部材ごとに「最新の根拠 1 件」を引く問い合わせ（積算の読み出し・内訳・積算の前の点検）のための索引。
    # 無いと、部材 1 件ごとに表を全部読む（2,093 部材で 27〜53 秒。2026-11-12 の移行で足した）
    __table_args__ = (
        Index(CALCULATION_REASONS_MEMBER_INDEX_NAME, "member_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id = Column(UUID(as_uuid=True),
                        ForeignKey("projects.id"), nullable=False)
    member_id = Column(UUID(as_uuid=True),
                       ForeignKey("members.id", ondelete="CASCADE"),
                       nullable=True)

    # 計算種別
    calculation_type = Column(String(50), nullable=False)  # formwork, opening_deduction, rebar

    # 適用したルール
    rule_applied = Column(String(255), nullable=False)  # 例: "公共建築数量積算基準 0.5㎡ルール"

    # 計算詳細
    input_values = Column(JSONB, nullable=False)   # 入力値
    output_value = Column(Float, nullable=False)   # 計算結果
    reasoning = Column(String(500), nullable=True)  # 日本語での説明

    created_at = Column(DateTime, server_default=func.now())


class Rebar(Base):
    """
    鉄筋

    定着長さ、継手位置の自動計算に使用
    """
    __tablename__ = "rebars"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    member_id = Column(UUID(as_uuid=True),
                       ForeignKey("members.id", ondelete="CASCADE"),
                       nullable=False)

    # 鉄筋情報
    position = Column(String(20), nullable=False)  # main=主筋, stirrup=せん断補強筋
    diameter = Column(Integer, nullable=False)  # 径（mm）: 10, 13, 16, 19, 22, 25, 29, 32
    quantity = Column(Integer, nullable=False)  # 本数
    length = Column(Float, nullable=False)  # 長さ（m）

    # 定着・継手
    anchorage_length = Column(Float, nullable=True)  # 定着長さ（m）: d * 40等
    lap_splice_length = Column(Float, nullable=True)  # 重ね継手長さ（m）
    splice_count = Column(Integer, nullable=True)  # 継手箇所数

    # 計算結果
    weight = Column(Float, nullable=True)  # 質量（kg）

    created_at = Column(DateTime, server_default=func.now())

    # Relationships
    member = relationship("Member", backref="rebars")


class Anchor(Base):
    """
    アンカー（基準寸法線）
    AIが図面から抽出した「全体の幅・奥行」などの確定寸法。
    これを基準(0,0)として、相対座標系を構築する。
    """
    __tablename__ = "anchors"
    __table_args__ = (
        UniqueConstraint("project_id", "floor_id", "source_key", "type", name="uq_anchors_source"),
    )
    # 旧版の建物全体の記録は NULL のまま。新規の伏図は階と出所ごとに持つ。
    floor_id = Column(UUID(as_uuid=True), ForeignKey("floors.id", name="fk_anchors_floor", ondelete="CASCADE"))
    source_key = Column(String(64))
    # 範囲を選択した図の寸法は、その範囲の部材と照合する。階全体の通り芯とは比較しない。
    is_partial = Column(Boolean, nullable=False, default=False, server_default="false")

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id = Column(UUID(as_uuid=True),
                        ForeignKey("projects.id"), nullable=False)

    # アンカーの種類 (WIDTH, DEPTH, DIAGONAL, COMPOSITE)
    type = Column(String(50), nullable=False)

    # 始点と終点 (正規化座標または相対位置)
    start_x = Column(Float, nullable=False)
    start_y = Column(Float, nullable=False)
    end_x = Column(Float, nullable=False)
    end_y = Column(Float, nullable=False)

    # 確定された長さ（AI読み取り値 -> ユーザー修正値）
    length = Column(Float, nullable=False)

    # オリジナル読み取り値（信頼度判定用）
    original_length = Column(Float, nullable=True)
    confidence = Column(Float, default=1.0)

    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    project = relationship("Project", back_populates="anchors")


class MemberSchedule(Base):
    """部材符号表（断面リストの読み取り結果）

    2026-07-28 フェーズ1-2: 実図面は伏図に符号（C1/G1等）のみ・断面寸法は
    別ページの断面リストに載るのが標準。断面リスト頁のAI読み取り結果を
    符号→寸法の対応表として保持し、伏図取込時に符号で引当てる。
    人間が管理UIから上書き可能（AI読取値は既定であって固定でない）。

    2026-08-02 段階2-3: 実図面の柱リストは**同一符号が階ごとに違う断面**を持つ
    （UACJ p36: C1 が 9F=900×900 / 2F=900×1000 / 1F=1000×1050）。
    一意キーが (project_id, symbol) のままだと階別断面を保持できず、
    複数階ぶんの一括保存が一意制約違反で落ちる。
    一意キーを (project_id, floor_scope, symbol) にして階別に保持する。
    """
    __tablename__ = "member_schedules"
    __table_args__ = (
        Index("ix_member_schedules_project_id", "project_id"),
        Index("uq_member_schedules_project_floor_symbol",
              "project_id", "floor_scope", "symbol", unique=True),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id = Column(UUID(as_uuid=True),
                        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)

    # 断面が適用される階（Floor.name と同じ表記・"2F" 等）。
    # 階を特定しない行（全階共通の断面表・階が読み取れなかった頁）は "共通"。
    # NULL を使わない: 一意制約は NULL 同士を重複と見なさないため、
    # 「階不明の同一符号」が何行でも入ってしまい、引当が曖昧になる
    floor_scope = Column(String(16), nullable=False,
                         server_default=FLOOR_SCOPE_COMMON, default=FLOOR_SCOPE_COMMON)
    symbol = Column(String(32), nullable=False)      # 正規化済み符号（C1, G1, B2 …）
    member_type = Column(String(10), nullable=False)  # COL/GIR/BEM/WAL/SLB/OTH
    width = Column(Float, nullable=True)              # m（断面 b）
    depth = Column(Float, nullable=True)              # m（断面 D）
    height = Column(Float, nullable=True)             # m（部材高さ・壁/スラブ厚等の補助）
    remarks = Column(String(255), nullable=True)      # 図面注記（例: 600×600 主筋…）
    source_page = Column(Integer, nullable=True)      # 読み取り元ページ番号
    confidence = Column(Float, default=1.0)           # AI確信度（人間上書きで1.0）
    is_manual = Column(Boolean, default=False)        # 人間が上書きした行=再読取で消さない

    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class Drawing(Base):
    """図面ファイルの保管（2026-07-28 フェーズ1-3）

    UACJ 級（129MB・202頁）の図面を毎回アップロードし直さず、一度保管して
    取込・寸法表読取・ページプレビューから参照するための台帳。
    実体ファイルは uploads/drawings/{project_id}/{id} に置く（DBにはパスのみ）。
    """
    __tablename__ = "drawings"
    __table_args__ = (
        Index("ix_drawings_project_id", "project_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id = Column(UUID(as_uuid=True),
                        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    filename = Column(String(255), nullable=False)   # 元のファイル名（表示用）
    # JWW・PDF と Pillow で検証/PNG正規化できる画像形式
    mime = Column(String(64), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    page_count = Column(Integer, nullable=False, default=1)
    path = Column(String(512), nullable=False)       # サーバ内の実体パス
    # 旧保管データと、現行の「全画像フレームを完全decode」検証済みデータを
    # 区別する。version が現行かつ sha256 が実体と一致する場合だけ、頁ごとの
    # 再処理で全フレーム検証を省略してよい（旧行は NULL → 初回利用時に再検証）。
    content_sha256 = Column(String(64), nullable=True)
    content_validation_version = Column(String(64), nullable=True)
    # AI頁役割分類の保存（WS-E・2026-07-31）。分類は既定値であって固定でない
    # （一括取込ウィザードで人間が上書きした値が実行計画になる）
    page_roles = Column(JSONB, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class UnitPrice(Base):
    """単価マスタ（2026-07-28 フェーズ1-5）

    内訳書の単価列を自動で埋めるための組織別マスタ。
    item_key の体系:
        CORE:{型枠種別}:{部位区分}
            ← 部位を問わない既定（旧キー・廃止しない）
        CORE:{型枠種別}:{部位区分}:{部位グループ}              ← 部位別（2026-08-03 段階3-1）
        CORE:{型枠種別}:{部位区分}:{部位グループ}:{階高区分}   ← 支保工の階高別（段階3-2）
        SPECIAL:{型} / AUX:{名称} / HW:{名称}
    キーの組み立てとフォールバックの規則は services/breakdown_axes.py が持つ。
    出力後のExcel手修正も引き続き可能（マスタは既定値であって固定でない）。

    item_key の長さは 64 → 128 へ拡張（2026-08-03・段階3-2 以降が軸を足せるように）。
    正典は breakdown_axes.ITEM_KEY_MAX_LEN。超えた値は upsert_bulk が保存しない。

    labor_ratio（2026-08-03 段階3-5）で、材工共の単価を労務・材料へ分解できるようにした。
    法定福利費は「労務費 × 率」で出すのが標準見積書の作法で、労務費を分離する項目が
    無いままでは率だけ直しても正しくならない（製品監査 major「法定福利費が総額×率」）。
    """
    __tablename__ = "unit_prices"
    __table_args__ = (
        Index("uq_unit_prices_org_key", "organization_id", "item_key", unique=True),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(UUID(as_uuid=True),
                             ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    item_key = Column(String(128), nullable=False)
    label = Column(String(64), nullable=False)
    unit = Column(String(16), nullable=False, default="m²")
    price = Column(Float, nullable=True)   # 円。未設定は None（内訳書では手入力欄のまま）
    # 労務比率（2026-08-03 段階3-5）: price（材工共）のうち **労務費が占める割合** 0〜1。
    # 労務費 = 金額 × labor_ratio / 材料費 = 金額 × (1 - labor_ratio)。
    # **未設定は None**。0.0 と None は別物で、None は「まだ誰も入れていない」＝
    # 労務費を算出せず、法定福利費も計上しない（0 円で黙って通さない）。
    # 労務単価を絶対額でもう1列持つ道は採らなかった: 材工共 < 労務 の値が入ると
    # 材料費が負になり、その矛盾が誰にも見えないまま金額へ流れるため。
    # 比率なら 0〜1 の範囲検査（api/admin.py）だけで矛盾が起きない。
    labor_ratio = Column(Float, nullable=True)
    # 歩掛（2026-08-12 G-3 訂正3）: この行の単位 1 あたりに要る人工（人日/㎡ 等）。
    # 国土交通省「労務費・必要経費等を内訳明示した見積りの普及に向けて」は
    # 労務費額を **技能者の労務の単価 × 歩掛 × 作業量** で算出することを基本とし、
    # 「単に労務費の総額を記載するだけでなく歩掛を合わせて示す」ことを求めている。
    # 労務比率（金額 × 比率）は制度が基本とする式ではないため、歩掛を持つ行は
    # 歩掛式で労務費を出す（比率は歩掛が無い行の従来経路として残す）。
    # **未設定は None**（labor_ratio と同じ。既定値を置くと誰も決めていない
    # 人工数で労務費と法定福利費が動き出す）。
    # 労務単価（円/人日）は行ごとに持たず、組織で 1 行（item_key=LABOR:標準）。
    # 上の「絶対額の労務単価を持たない」註は労務比率の設計理由で、歩掛式では
    # 労務単価が式の一部として必須になる。材工共 < 労務 の矛盾は範囲検査では
    # 防げないため、内訳書が「労務費が金額を超えた」件数として申告する。
    productivity = Column(Float, nullable=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class AuxiliaryItemOverride(Base):
    """補助項目の数量を人が上書きした記録（2026-08-03 段階3-3）

    補助項目（運搬費・躯体補修費・打継目地棒・誘発目地棒・止水板）の数量は
    コア型枠面積・壁延長からの**自動算出**で、係数は暫定 1.0
    （auxiliary_items_service の冒頭に「暫定で1.0（後で調整）」と明記されている）。
    打継目地棒と誘発目地棒に至っては、どちらも壁の水平延長そのままで同値になる。

    正解の係数は檀社長へのヒアリング待ちだが、**人が直せる構造だけは先に作る**
    （自動値は既定であって固定ではない）。

    ## 自動算出値はここに保存しない
    保存するのは「人が入れた値」だけ。自動算出値は毎回その場で計算する。
    両方を保存すると、部材が増えて自動値が変わったときに
    「保存済みの古い自動値」と「今の自動値」のどちらが正なのか決められなくなる。
    実効値 = この行があれば quantity_override、無ければ自動算出値（1か所で判定する）。

    ## 行が消える = 上書き解除
    上書きの解除は行の削除で表す。解除の記録は operation_logs（監査ログ）に残る。

    reason は NOT NULL（理由なしの上書きを構造として作れないようにする）。
    金額を動かす操作に根拠が残らないのは、この製品が潰してきた「沈黙」そのもの。
    """
    __tablename__ = "auxiliary_item_overrides"
    __table_args__ = (
        Index("uq_aux_overrides_project_item", "project_id", "item_name", unique=True),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id = Column(UUID(as_uuid=True),
                        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    # 補助項目名（"打継目地棒" 等）。正典は auxiliary_items_service.AUXILIARY_ITEM_NAMES
    item_name = Column(String(64), nullable=False)
    quantity_override = Column(Float, nullable=False)
    reason = Column(Text, nullable=False)
    # 誰が上書きしたか。ユーザー削除で履歴が消えないよう SET NULL
    overridden_by = Column(UUID(as_uuid=True),
                           ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    overridden_at = Column(DateTime, server_default=func.now(), nullable=False)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)


class OperationLog(Base):
    """人が数量を直した記録（監査ログ・2026-08-03 段階4-5）

    ゼネコンへ出す数字を扱う製品なので「誰が・いつ・何を・いくつからいくつへ」変えたかが
    残っていなければならない。それまでこのテーブルは **alembic に存在せず**、
    operation_log_service の `CREATE TABLE IF NOT EXISTS` が初回書き込み時に作る設計だった
    （＝正式なスキーマでも制約でも無い状態）。ここで正式なテーブルとして定義する。

    ## 追記専用（append-only）
    このテーブルへ UPDATE / DELETE を出すコードを書かない。
    取り消し（undo）も **元の行を消さずに** 取り消し1件を追記して表す
    （履歴を消す取り消しは監査にならない）。
    唯一の削除経路は project 削除時の ON DELETE CASCADE で、
    これは案件そのものが消える場合に限られる。

    ## seq がある理由
    created_at の既定は now()＝**トランザクション開始時刻**なので、一括更新のように
    1トランザクションで N 行入れると created_at が全て同値になり「直前の操作」を
    時刻では決められない。挿入順を機械的に保つ連番を別に持つ。

    ## user_id が NULL 許容な理由
    利用者を削除しても履歴を消さない（ON DELETE SET NULL）。
    誰か分からなくなるが、操作があった事実と前後の値は残る方が監査上正しい。
    """
    __tablename__ = "operation_logs"
    __table_args__ = (
        # 案件の履歴を新しい順に引く（GET /api/operation-logs）
        Index("ix_operation_logs_project_seq", "project_id", "seq"),
        # 「この部材に何があったか」を引く
        Index("ix_operation_logs_target", "target_table", "target_id"),
    )

    # 記録は生SQLの INSERT で入る（列を1箇所に揃えるため）。Python 側の default は
    # ORM 経由でしか効かないので、DB 側の既定値を必ず持たせる
    # （alembic の定義と同じ形。ここがずれると本番だけ id が NULL で落ちる）
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4,
                server_default=func.gen_random_uuid())
    seq = Column(BigInteger, Identity(always=False), nullable=False, unique=True)
    # 操作者。削除されても履歴は残す
    user_id = Column(UUID(as_uuid=True),
                     ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    project_id = Column(UUID(as_uuid=True),
                        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    # UPDATE / INSERT / DELETE / BULK_UPDATE / UNDO / AUX_OVERRIDE / AUX_OVERRIDE_CLEAR 等
    action_type = Column(String(50), nullable=False)
    # 対象テーブル名（members / openings / grids / auxiliary_item_overrides）。
    # target_id は複数テーブルを指すため FK は張らない（削除済みの行の履歴も残す）
    target_table = Column(String(50), nullable=False)
    target_id = Column(UUID(as_uuid=True), nullable=True)
    target_name = Column(String(255), nullable=True)
    old_value = Column(JSONB, nullable=True)
    new_value = Column(JSONB, nullable=True)
    ai_instruction = Column(Text, nullable=True)
    # 取り消し行がどのログを取り消したか。同じログを二重に取り消さないための印でもある
    undone_log_id = Column(UUID(as_uuid=True),
                           ForeignKey("operation_logs.id", ondelete="CASCADE"),
                           nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)


class OrgAuditLog(Base):
    """組織スコープの監査証跡＝案件削除に耐える1枚（2026-08-06 S6）

    operation_logs は projects.id へ ON DELETE CASCADE で繋がっており、
    案件を削除すると記録ごと消える（設計どおり）。その結果
    「誰がいつどの案件を消したか」だけはどこにも残らなかった。
    2026-08-06 の実案件投入でも、旧案件の削除操作が demo アカウントとしか
    分からず、誰が消したかをログから区別できなかった。

    operation_logs の追記専用設計は壊さず、CASCADE の外に組織スコープの
    テーブルを1枚だけ足す。監査が2テーブルに分裂するのは意図的コスト。

    ## project_id に FK を張らない（このテーブルの存在理由）
    FK を張ると CASCADE で共倒れになるか削除自体を妨げるかの二択で、
    どちらも「削除の記録が削除後に残る」目的と矛盾する。
    案件名は project_name に文字列で複製して残す。

    ## 追記専用（append-only）
    operation_logs と同じ規律。UPDATE / DELETE を出すコードを書かない。
    唯一の削除経路は組織そのものの削除（ON DELETE CASCADE・テナント消滅時のみ）。
    """
    __tablename__ = "org_audit_logs"
    __table_args__ = (
        # 組織の履歴を新しい順に引く（GET /api/audit/organizations/audit-events）
        Index("ix_org_audit_logs_org_seq", "organization_id", "seq"),
    )

    # 記録は生SQLの INSERT で入る（operation_logs と同じ）。DB 側の既定値を必ず持たせる
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4,
                server_default=func.gen_random_uuid())
    # 挿入順の正典（created_at はトランザクション開始時刻で同値になり得る）
    seq = Column(BigInteger, Identity(always=False), nullable=False, unique=True)
    # テナント境界。組織そのものが消えるときだけ記録も消える
    organization_id = Column(UUID(as_uuid=True),
                             ForeignKey("organizations.id", ondelete="CASCADE"),
                             nullable=False)
    # 操作者。利用者を削除しても履歴は残す
    user_id = Column(UUID(as_uuid=True),
                     ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # PROJECT_DELETE（他イベント種の追加は S6 スコープ外・必要になってから）
    action_type = Column(String(50), nullable=False)
    # ⚠ FK を張らない: 案件削除（CASCADE）後も残ることがこのテーブルの存在理由
    project_id = Column(UUID(as_uuid=True), nullable=True)
    # 案件が消えた後も人が読めるよう名前を複製して残す
    project_name = Column(String(255), nullable=True)
    # 消えた内容の要約（件数サマリ・作成者・部材一覧など）
    detail = Column(JSONB, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)


class OrganizationSetting(Base):
    """組織ごとの設定値（暗号化が必要な秘密情報を含む）

    2026-06-12 追加: Gemini APIキー等を組織単位で保管する。
    value_encrypted は Fernet で暗号化して保存し、平文を DB に置かない
    （feedback_api_key_management: 管理画面UI→DB暗号化 の組織標準パターン）。
    """
    __tablename__ = "organization_settings"
    __table_args__ = (
        Index("ix_organization_settings_org", "organization_id"),
    )

    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    key = Column(String(64), primary_key=True)
    value_encrypted = Column(Text, nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    updated_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)


# Persistent, opt-in rehearsal budget. No provider integration is enabled here.
class LocalTrialPreparation(Base):
    """Immutable local images, explicit consent and monotonic trial lifecycle."""
    __tablename__ = "local_trial_preparations"
    __table_args__ = (
        CheckConstraint("generation > 0", name="ck_local_trial_generation"),
        CheckConstraint("status IN ('prepared','approved','running','review_ready','revoked','invalidated','unknown','failed')", name="ck_local_trial_status"),
        Index("ix_local_trial_scope", "floor_id", "actor_id"),
    )
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    # Retain trial evidence when a user deletes its original project/floor/drawing.
    # Authorization and every send verify those parents still exist. A preparation
    # must not permanently prevent the existing authorized deletion operations.
    project_id = Column(UUID(as_uuid=True), nullable=False)
    floor_id = Column(UUID(as_uuid=True), nullable=False)
    drawing_id = Column(UUID(as_uuid=True), nullable=False)
    actor_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    status = Column(String(24), nullable=False, default="prepared")
    generation = Column(Integer, nullable=False, default=1)
    manifest = Column(JSONB, nullable=False)
    contract_digest = Column(String(64), nullable=False)
    input_fingerprint = Column(String(64), nullable=False)
    source_snapshot = Column(JSONB, nullable=False)
    approval = Column(JSONB, nullable=True)
    result = Column(JSONB, nullable=True)
    worker_started_at = Column(DateTime(timezone=True), nullable=True)
    queued_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LocalTrialCancellation(Base):
    """Nonblocking cancellation tombstone, retained independently of a worker lock.

    No FK to the preparation: FK key-share acquisition would wait for an in-flight
    HTTP transaction's row lock. API authorization establishes the relationship.
    """
    __tablename__ = "local_trial_cancellations"
    trial_id = Column(UUID(as_uuid=True), primary_key=True)
    actor_id = Column(UUID(as_uuid=True), nullable=False)
    generation = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AIBudget(Base):
    __tablename__ = "ai_budgets"
    __table_args__ = (
        UniqueConstraint("session_id", "authorization_id", name="uq_ai_budget_session_authorization"),
        CheckConstraint("total_limit > 0 AND per_attempt_limit > 0 AND per_attempt_limit <= total_limit", name="ck_ai_budget_limits"),
        CheckConstraint("max_attempts > 0 AND committed >= 0", name="ck_ai_budget_counts"),
        CheckConstraint("(session_id IS NOT NULL AND trial_id IS NULL) OR (session_id IS NULL AND trial_id IS NOT NULL)", name="ck_ai_budget_scope"),
    )
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    session_id = Column(UUID(as_uuid=True), ForeignKey("import_sessions.id", ondelete="RESTRICT"), nullable=True)
    trial_id = Column(UUID(as_uuid=True), ForeignKey("local_trial_preparations.id", ondelete="RESTRICT"), nullable=True)
    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    authorization_id = Column(String(128), nullable=False)
    binding = Column(JSONB, nullable=False)
    total_limit = Column(Numeric(50, 24), nullable=False)
    per_attempt_limit = Column(Numeric(50, 24), nullable=False)
    committed = Column(Numeric(50, 24), nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False)
    blocked = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AIBudgetAttempt(Base):
    __tablename__ = "ai_budget_attempts"
    __table_args__ = (
        UniqueConstraint("budget_id", "attempt_id", name="uq_ai_budget_attempt"),
        CheckConstraint("upper_bound > 0 AND (estimated IS NULL OR estimated >= 0)", name="ck_ai_attempt_amounts"),
        CheckConstraint("state IN ('reserved','claimed','unknown','estimated','overrun')", name="ck_ai_attempt_state"),
        Index("ix_ai_attempt_request", "budget_id", "request_id"),
    )
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    budget_id = Column(UUID(as_uuid=True), ForeignKey("ai_budgets.id", ondelete="RESTRICT"), nullable=False)
    attempt_id = Column(String(128), nullable=False)
    request_id = Column(String(128), nullable=False)
    payload_sha256 = Column(String(64), nullable=False)
    upper_bound = Column(Numeric(50, 24), nullable=False)
    estimated = Column(Numeric(50, 24), nullable=True)
    state = Column(String(16), nullable=False, default="reserved")
    usage = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    claimed_at = Column(DateTime(timezone=True), nullable=True)


class SyntheticDispatchApproval(Base):
    """Isolated fixture authorization only. Not evidence of real user consent."""
    __tablename__ = "synthetic_dispatch_approvals"
    __table_args__ = (CheckConstraint("synthetic_only = true", name="ck_dispatch_synthetic_only"),)
    authorization_id = Column(String(128), primary_key=True)
    budget_id = Column(UUID(as_uuid=True), ForeignKey("ai_budgets.id", ondelete="RESTRICT"), nullable=False, unique=True)
    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    actor_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    synthetic_only = Column(Boolean, nullable=False)
    binding = Column(JSONB, nullable=False)
    limits = Column(JSONB, nullable=False)
    generation = Column(Integer, nullable=False)
    correspondence_digest = Column(String(64), nullable=False)
    dispatch_contract_digest = Column(String(64), nullable=False)
    evidence = Column(String(64), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


# ============================================================
# 確かめの土台（板 T-Q0・2026-11-29 翔さん「イレギュラーがあった時の仕組みのデータベースと裏の部分」）
# 対応表と状態の移り方は docs/confirmations-foundation.md。移行は alembic/versions/20261129_confirmations.py
# ============================================================

# 確かめの種類。reading＝読みの確かめ（AI の読み違いの恐れ・使う人へ）、drawing_query＝図面の質疑（図面そのものが
# 食い違う・支えが無いなど・案件の責任者へ）。2 つを混ぜない（図面の不備を読みの誤りとして黙って直さない・決定 21）
CONFIRMATION_KINDS = ("reading", "drawing_query")
# 状態。open＝未回答、answered＝答えた、stale＝答えた後に図面・部材が変わった（聞き直す）、withdrawn＝取り下げ
# （疑いが消えた・人が外した。行は消さずに残す）
CONFIRMATION_STATUSES = ("open", "answered", "stale", "withdrawn")
# 現場ごとの決めごとの範囲。organization＝組織全体、contractor＝元請ごと、project＝案件ごと（狭い方が勝つ）
CONVENTION_SCOPES = ("organization", "contractor", "project")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{value}'" for value in values) + ")"


class Confirmation(Base):
    """確かめ 1 件（読みの確かめ・図面の質疑）。見張り・読取が作り、画面が段ごとに出し、人の答えが値の契約の
    状態「答え」になって計算に渡る。

    - fingerprint は図面の版が変わっても同じ物に付く鍵（梁なら階・種類・符号・通りの区間＝revision_match の鍵）。
      同じ案件・種類・出どころ・指紋の行は 1 つだけ（同じ確かめを重ねない）。
    - basis_digest は聞いた時の材料（部材・読んだ文字）の指紋。答えた後に変わったら状態を stale にして聞き直す。
    - proposal は AI の案（ContractValue の JSON）。answer は人の答え（選んだ値・直した値）。
    """
    __tablename__ = "confirmations"
    __table_args__ = (
        UniqueConstraint("project_id", "kind", "source", "fingerprint", name="uq_confirmations_identity"),
        CheckConstraint(_in_list("kind", CONFIRMATION_KINDS), name="ck_confirmations_kind"),
        CheckConstraint(_in_list("status", CONFIRMATION_STATUSES), name="ck_confirmations_status"),
        CheckConstraint("stage IS NULL OR stage BETWEEN 1 AND 7", name="ck_confirmations_stage"),
        # 答えた行には答えと答えた時刻がある（答えの無い「答えた」を作らない）
        CheckConstraint("status <> 'answered' OR (answer IS NOT NULL AND answered_at IS NOT NULL)",
                        name="ck_confirmations_answered"),
        Index("ix_confirmations_project_status", "project_id", "status"),
        Index("ix_confirmations_member", "member_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(16), nullable=False)
    source = Column(String(64), nullable=False)        # 出どころ（"watch:beam_framing"・"reading:section" など）
    stage = Column(Integer, nullable=True)             # 質問の一覧の段（question_list.STAGES の 1〜7）
    member_id = Column(UUID(as_uuid=True), ForeignKey("members.id", ondelete="SET NULL"), nullable=True)
    value_key = Column(String(64), nullable=True)      # 値の契約の項目（level・width など）。部材に寄らない確かめは None
    # 鍵は長さに上限を置かない（図面の割り当ての疑いの鍵は階の数だけ伸びる・watches/drawing_set.py）
    target_key = Column(Text, nullable=False)          # 今の答えの置き場の鍵（見張りの key・壁の区間の鍵など）
    fingerprint = Column(Text, nullable=False)
    basis_digest = Column(String(64), nullable=True)
    question = Column(Text, nullable=False)            # 使う人の言葉の質問
    proposal = Column(JSONB, nullable=True)
    options = Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    evidence = Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    status = Column(String(16), nullable=False, default="open", server_default="open")
    answer = Column(JSONB, nullable=True)
    answered_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    answered_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class EstimatingConvention(Base):
    """現場ごとの決めごと（例: 土間と基礎梁の取り合いを引くか・内訳書の数量の丸め）。

    既定は積算基準どおりでコードが持つ（この表に行が無ければ既定）。人が一度答えた決めごとは、同じ範囲の次の案件で
    既定になり、同じ質問を繰り返さない。狭い範囲が勝つ（案件 → 元請 → 組織 → 基準の既定）。
    standard_value は答えた時の基準の既定（画面で「基準どおりと違う」を出すため）、confirmation_id は根拠の答え。
    """
    __tablename__ = "estimating_conventions"
    __table_args__ = (
        CheckConstraint(_in_list("scope", CONVENTION_SCOPES), name="ck_estimating_conventions_scope"),
        # 範囲ごとに要る相手だけを持つ（元請の範囲は元請の名前、案件の範囲は案件）
        CheckConstraint(
            "(scope = 'organization' AND contractor IS NULL AND project_id IS NULL)"
            " OR (scope = 'contractor' AND contractor IS NOT NULL AND project_id IS NULL)"
            " OR (scope = 'project' AND contractor IS NULL AND project_id IS NOT NULL)",
            name="ck_estimating_conventions_target"),
        Index("uq_estimating_conventions_org", "organization_id", "key", unique=True,
              postgresql_where=text("scope = 'organization'")),
        Index("uq_estimating_conventions_contractor", "organization_id", "contractor", "key", unique=True,
              postgresql_where=text("scope = 'contractor'")),
        Index("uq_estimating_conventions_project", "project_id", "key", unique=True,
              postgresql_where=text("scope = 'project'")),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    scope = Column(String(16), nullable=False)
    contractor = Column(String(200), nullable=True)
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    key = Column(String(64), nullable=False)
    value = Column(JSONB, nullable=False)
    standard_value = Column(JSONB, nullable=True)
    reason = Column(Text, nullable=True)
    confirmation_id = Column(UUID(as_uuid=True), ForeignKey("confirmations.id", ondelete="SET NULL"), nullable=True)
    decided_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
