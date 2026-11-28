"""確かめ（読みの確かめ・図面の質疑）と現場ごとの決めごとの表（板 T-Q0 の (2)(3)・2026-11-29）。

表を足すだけで、今の行は変えない（今の答えは案件の設定の JSON に残り、移すのは T-Q0 の (5)）。
下げると 2 つの表とその行が消える。(5) で答えを移した後に下げる時は、先に読む側を JSON へ戻すこと
（docs/confirmations-foundation.md「戻し方」）。
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = '20261129_confirmations'
down_revision = '20261125_password_resets'
branch_labels = None
depends_on = None

# モデル（src/db/models.py）と同じ値。試験 test_confirmations_schema.py が食い違いを見る
CONFIRMATION_KINDS = ("reading", "drawing_query")
CONFIRMATION_STATUSES = ("open", "answered", "stale", "withdrawn")
CONVENTION_SCOPES = ("organization", "contractor", "project")


def _in_list(column, values):
    return f"{column} IN (" + ", ".join(f"'{value}'" for value in values) + ")"


def upgrade():
    uuid = postgresql.UUID(as_uuid=True)
    op.create_table(
        'confirmations',
        sa.Column('id', uuid, primary_key=True),
        sa.Column('project_id', uuid, sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(16), nullable=False),
        sa.Column('source', sa.String(64), nullable=False),
        sa.Column('stage', sa.Integer(), nullable=True),
        sa.Column('member_id', uuid, sa.ForeignKey('members.id', ondelete='SET NULL'), nullable=True),
        sa.Column('value_key', sa.String(64), nullable=True),
        sa.Column('target_key', sa.Text(), nullable=False),
        sa.Column('fingerprint', sa.Text(), nullable=False),
        sa.Column('basis_digest', sa.String(64), nullable=True),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('proposal', postgresql.JSONB(), nullable=True),
        sa.Column('options', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('evidence', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('status', sa.String(16), nullable=False, server_default='open'),
        sa.Column('answer', postgresql.JSONB(), nullable=True),
        sa.Column('answered_by', uuid, sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('answered_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('project_id', 'kind', 'source', 'fingerprint', name='uq_confirmations_identity'),
        sa.CheckConstraint(_in_list('kind', CONFIRMATION_KINDS), name='ck_confirmations_kind'),
        sa.CheckConstraint(_in_list('status', CONFIRMATION_STATUSES), name='ck_confirmations_status'),
        sa.CheckConstraint('stage IS NULL OR stage BETWEEN 1 AND 7', name='ck_confirmations_stage'),
        sa.CheckConstraint("status <> 'answered' OR (answer IS NOT NULL AND answered_at IS NOT NULL)",
                           name='ck_confirmations_answered'),
    )
    op.create_index('ix_confirmations_project_status', 'confirmations', ['project_id', 'status'])
    op.create_index('ix_confirmations_member', 'confirmations', ['member_id'])

    op.create_table(
        'estimating_conventions',
        sa.Column('id', uuid, primary_key=True),
        sa.Column('organization_id', uuid, sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('scope', sa.String(16), nullable=False),
        sa.Column('contractor', sa.String(200), nullable=True),
        sa.Column('project_id', uuid, sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=True),
        sa.Column('key', sa.String(64), nullable=False),
        sa.Column('value', postgresql.JSONB(), nullable=False),
        sa.Column('standard_value', postgresql.JSONB(), nullable=True),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('confirmation_id', uuid, sa.ForeignKey('confirmations.id', ondelete='SET NULL'), nullable=True),
        sa.Column('decided_by', uuid, sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(_in_list('scope', CONVENTION_SCOPES), name='ck_estimating_conventions_scope'),
        sa.CheckConstraint(
            "(scope = 'organization' AND contractor IS NULL AND project_id IS NULL)"
            " OR (scope = 'contractor' AND contractor IS NOT NULL AND project_id IS NULL)"
            " OR (scope = 'project' AND contractor IS NULL AND project_id IS NOT NULL)",
            name='ck_estimating_conventions_target'),
    )
    op.create_index('uq_estimating_conventions_org', 'estimating_conventions', ['organization_id', 'key'],
                    unique=True, postgresql_where=sa.text("scope = 'organization'"))
    op.create_index('uq_estimating_conventions_contractor', 'estimating_conventions',
                    ['organization_id', 'contractor', 'key'], unique=True,
                    postgresql_where=sa.text("scope = 'contractor'"))
    op.create_index('uq_estimating_conventions_project', 'estimating_conventions', ['project_id', 'key'],
                    unique=True, postgresql_where=sa.text("scope = 'project'"))


def downgrade():
    op.drop_table('estimating_conventions')
    op.drop_table('confirmations')
