"""図面原本の完全検証バージョンとSHA-256を保存する

既存行は意図的に NULL のままにする。旧版では PNG/JPEG/TIFF の全フレームdecode、
圧縮爆弾上限、終端検査を保存時に通していないため、page_count があっても現行版の
検証済みとはみなせない。初回のプレビュー・AI取込時に実体を再検証して埋める。

Revision ID: 20260826_drawing_validation
Revises: 20260812_uprice_prod
Create Date: 2026-08-26
"""
import sqlalchemy as sa

from alembic import op

revision = "20260826_drawing_validation"
down_revision = "20260812_uprice_prod"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "drawings",
        sa.Column("content_sha256", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "drawings",
        sa.Column("content_validation_version", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("drawings", "content_validation_version")
    op.drop_column("drawings", "content_sha256")
