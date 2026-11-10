"""Persistent opt-in AI budget reservation ledger; no live transport enabled."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB
revision = "20261110_persistent_ai_budget"
down_revision = "20260831_staged_import_sessions"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("ai_budgets",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("session_id", UUID(as_uuid=True), sa.ForeignKey("import_sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("organization_id", UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("authorization_id", sa.String(128), nullable=False),
        sa.Column("binding", JSONB, nullable=False),
        sa.Column("total_limit", sa.Numeric(50,24), nullable=False),
        sa.Column("per_attempt_limit", sa.Numeric(50,24), nullable=False),
        sa.Column("committed", sa.Numeric(50,24), nullable=False),
        sa.Column("max_attempts", sa.Integer, nullable=False),
        sa.Column("blocked", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("session_id", "authorization_id", name="uq_ai_budget_session_authorization"),
        sa.CheckConstraint("total_limit > 0 AND per_attempt_limit > 0 AND per_attempt_limit <= total_limit", name="ck_ai_budget_limits"),
        sa.CheckConstraint("max_attempts > 0 AND committed >= 0", name="ck_ai_budget_counts"))
    op.create_table("ai_budget_attempts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("budget_id", UUID(as_uuid=True), sa.ForeignKey("ai_budgets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("attempt_id", sa.String(128), nullable=False),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("upper_bound", sa.Numeric(50,24), nullable=False),
        sa.Column("estimated", sa.Numeric(50,24)),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("usage", JSONB),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("budget_id", "attempt_id", name="uq_ai_budget_attempt"),
        sa.CheckConstraint("upper_bound > 0 AND (estimated IS NULL OR estimated >= 0)", name="ck_ai_attempt_amounts"),
        sa.CheckConstraint("state IN ('reserved','claimed','unknown','estimated','overrun')", name="ck_ai_attempt_state"))
    op.create_index("ix_ai_attempt_request", "ai_budget_attempts", ["budget_id", "request_id"])

def downgrade():
    op.drop_index("ix_ai_attempt_request", table_name="ai_budget_attempts")
    op.drop_table("ai_budget_attempts")
    op.drop_table("ai_budgets")
