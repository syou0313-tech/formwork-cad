"""Persist manually selected local trial preparation, consent and budget scope."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB

revision = "20261110_local_trial_workflow"
down_revision = "20261110_preflight_dispatch"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("local_trial_preparations",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        *[sa.Column(name, UUID(as_uuid=True), sa.ForeignKey(target + ".id", ondelete="RESTRICT"), nullable=False)
          for name, target in (("organization_id", "organizations"), ("actor_id", "users"))],
        *[sa.Column(name, UUID(as_uuid=True), nullable=False)
          for name in ("project_id", "floor_id", "drawing_id")],
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("generation", sa.Integer, nullable=False),
        sa.Column("manifest", JSONB, nullable=False),
        sa.Column("contract_digest", sa.String(64), nullable=False),
        sa.Column("input_fingerprint", sa.String(64), nullable=False),
        sa.Column("source_snapshot", JSONB, nullable=False),
        sa.Column("approval", JSONB), sa.Column("result", JSONB),
        sa.Column("worker_started_at", sa.DateTime(timezone=True)),
        sa.Column("queued_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("generation > 0", name="ck_local_trial_generation"),
        sa.CheckConstraint("status IN ('prepared','approved','running','review_ready','revoked','invalidated','unknown','failed')", name="ck_local_trial_status"))
    op.create_index("ix_local_trial_scope", "local_trial_preparations", ["floor_id", "actor_id"])
    op.create_table("local_trial_cancellations",
        sa.Column("trial_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("actor_id", UUID(as_uuid=True), nullable=False),
        sa.Column("generation", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.alter_column("ai_budgets", "session_id", nullable=True)
    op.add_column("ai_budgets", sa.Column("trial_id", UUID(as_uuid=True), nullable=True))
    op.create_foreign_key("fk_ai_budget_trial", "ai_budgets", "local_trial_preparations", ["trial_id"], ["id"], ondelete="RESTRICT")
    op.create_check_constraint("ck_ai_budget_scope", "ai_budgets", "(session_id IS NOT NULL AND trial_id IS NULL) OR (session_id IS NULL AND trial_id IS NOT NULL)")


def downgrade():
    # A downgrade with persisted trial budgets intentionally requires explicit archival.
    op.drop_constraint("ck_ai_budget_scope", "ai_budgets", type_="check")
    op.drop_constraint("fk_ai_budget_trial", "ai_budgets", type_="foreignkey")
    op.drop_column("ai_budgets", "trial_id")
    op.alter_column("ai_budgets", "session_id", nullable=False)
    op.drop_table("local_trial_preparations")
    op.drop_table("local_trial_cancellations")
