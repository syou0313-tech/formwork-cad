"""拾いの基準（設計図/施工図）と現場紐付け（projects.quantity_basis / related_project_id）

2026-08-10 檀社長ヒアリングで業務構造が判明:
「組（元請）に出すのは設計図（構造寸法）ベース＝数量多い／職人に渡すのは施工図ベース＝数量少ない」。
同じ現場に数量の系統が2つあり両方必要（docs/proposals/2026-08-10-dual-quantity-basis.md）。

P0 = 基準ラベルを今のうちにデータへ焼き込む:
  quantity_basis     … 'design'（設計図＝構造寸法から拾う・組向け）| 'shop'（施工図から拾う・職人向け）。
                       NOT NULL・既定 'design'。**既存案件はサーバ既定で全件 'design' に確定する**
                       （現存データは全て構造図由来＝エースベーカリー・UACJ で実測確認済み。
                       この事実は今しか断言できない＝後付け分類は人の記憶が頼りになる）
  related_project_id … 同じ現場の対になる案件（設計図案件⇔施工図案件）。
                       対の作成手段（案件複製API）は P1＝檀社長ヒアリング後。
                       削除時は SET NULL（対の消滅で案件本体を壊さない）

additive のみ。数量計算はこの列を読まない（ラベル＝宣言であって計算入力ではない）。
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "20260810_quantity_basis"
down_revision = "20260807_opening_shape"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("quantity_basis", sa.String(length=10),
                  nullable=False, server_default="design"),
    )
    op.add_column(
        "projects",
        sa.Column("related_project_id", UUID(as_uuid=True),
                  sa.ForeignKey("projects.id", ondelete="SET NULL"),
                  nullable=True),
    )
    # 値の語彙をDBで固定（アプリのバリデーション迂回でも汚れない）
    op.create_check_constraint(
        "ck_projects_quantity_basis",
        "projects",
        "quantity_basis IN ('design', 'shop')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_projects_quantity_basis", "projects", type_="check")
    op.drop_column("projects", "related_project_id")
    op.drop_column("projects", "quantity_basis")
