"""Synthetic preflight fixture record; never production consent."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB

revision = "20261110_preflight_dispatch"
down_revision = "20261110_persistent_ai_budget"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("synthetic_dispatch_approvals",
        sa.Column("authorization_id", sa.String(128), primary_key=True),
        sa.Column("budget_id", UUID(as_uuid=True), sa.ForeignKey("ai_budgets.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("organization_id", UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("synthetic_only", sa.Boolean, nullable=False),
        sa.Column("binding", JSONB, nullable=False),
        sa.Column("limits", JSONB, nullable=False),
        sa.Column("generation", sa.Integer, nullable=False),
        sa.Column("correspondence_digest", sa.String(64), nullable=False),
        sa.Column("dispatch_contract_digest", sa.String(64), nullable=False),
        sa.Column("evidence", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("synthetic_only = true", name="ck_dispatch_synthetic_only"))

def downgrade():
    op.drop_table("synthetic_dispatch_approvals")
