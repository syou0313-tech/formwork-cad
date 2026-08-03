"""再計算が必要な状態（stale）を案件単位で持つ — 2026-08-03 段階4-6

## 直す沈黙
着手時の実測:
    grep -rn "is_dirty" backend/src
      → backend/src/api/projects.py:174 の `getattr(m, 'is_dirty', False)` **1件のみ**
    モデル（db/models.Member）にも既存 migration にも is_dirty 列は無い。
つまり一覧の「計算状況」は `has_dirty` が**常に False** で、入力を何度変えても
「✓ 計算済み」と表示され続けていた。実データで保存値と再計算値が 30.16 m² 違う案件が
「計算済み」と出る状態を確認している。

段階4-2 で帳票が出力時に再計算しなくなったため、この食い違いはそのまま
**元請へ出す数字**になる。だから「古い」という事実を DB に持ち、画面に出す。

## 追加する列（どちらも additive・NULL 許容＝既存行に影響なし）
- projects.calculation_stale_at     … 入力が変わった時刻（NULL = 一致している）
- projects.calculation_stale_reason … 人が読む理由（例「部材の削除」「小口の扱いの変更」）

## 既存案件をどう扱うか
**既存行は NULL のまま**にする（stale を立てない）。
「入力が変わった」という事実を観測していないのに古いと決めつけるのは、
この製品が禁じている推測にあたる。ここから先の変更を正直に記録する。
"""
from alembic import op
import sqlalchemy as sa

revision = "20260803_calc_stale"
down_revision = "20260803_operation_logs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("calculation_stale_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "projects",
        sa.Column("calculation_stale_reason", sa.String(length=200), nullable=True),
    )
    # 一覧（GET /api/projects）は組織の全案件を舐めて計算状況を出す。
    # 「古い案件だけ」を引く用途しか無いので部分索引にする（NULL 行を索引に載せない）
    op.create_index(
        "ix_projects_calculation_stale_at",
        "projects",
        ["calculation_stale_at"],
        postgresql_where=sa.text("calculation_stale_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_projects_calculation_stale_at", table_name="projects")
    op.drop_column("projects", "calculation_stale_reason")
    op.drop_column("projects", "calculation_stale_at")
