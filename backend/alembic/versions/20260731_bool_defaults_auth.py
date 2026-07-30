"""organizations / users / openings の boolean 列に server_default + NULL バックフィル

2026-06-11 の 20260611_bool_defaults は members だけを直しており、同じ NULL 500 が
組織・ユーザー側に残っていた（2026-07-31 実機検証で顕在化）:
  GET /api/organizations/current       -> 500（OrganizationResponse.is_active が None）
  GET /api/organizations/current/users -> 500（UserResponse.is_active が None・1行でも NULL なら一覧全体が落ちる）
実測 NULL: organizations.is_active 1/1 件・users.is_active 2/5 件・openings.is_deducted 0/0 件。

バックフィル値の判断（重要）:
  users.is_active の NULL は **false** で埋める。認証は `if not user.is_active` で判定しており、
  NULL は「ログイン不可」として機能していた＝ admin@example.com の 2026-06-11 意図的無効化の実体。
  true で埋めると無効化済みアカウントが復活するため、意味を保存する側に倒す。
  organizations.is_active は稼働中の唯一の組織なので true（表示専用・認証ゲートではない）。

Revision ID: 20260731_bool_defaults_auth
Revises: 20260731_drawing_page_roles
Create Date: 2026-07-31
"""
from alembic import op
import sqlalchemy as sa

revision = "20260731_bool_defaults_auth"
down_revision = "20260731_drawing_page_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 組織: 稼働中の組織を無効扱いにしない
    op.execute("UPDATE organizations SET is_active = true WHERE is_active IS NULL")
    op.alter_column("organizations", "is_active",
                    server_default=sa.text("true"), existing_type=sa.Boolean())

    # ユーザー: NULL = 無効化済みの意味を保存する（復活させない）
    op.execute("UPDATE users SET is_active = false WHERE is_active IS NULL")
    op.alter_column("users", "is_active",
                    server_default=sa.text("true"), existing_type=sa.Boolean())

    # 開口: 現時点で NULL 0 件だが server_default が無く同じ地雷を踏み得る
    op.execute("UPDATE openings SET is_deducted = false WHERE is_deducted IS NULL")
    op.alter_column("openings", "is_deducted",
                    server_default=sa.text("false"), existing_type=sa.Boolean())


def downgrade() -> None:
    # server_default の除去のみ（バックフィルした値は安全のため戻さない）
    for table, col in (("organizations", "is_active"), ("users", "is_active"),
                       ("openings", "is_deducted")):
        op.alter_column(table, col, server_default=None, existing_type=sa.Boolean())
