"""承認の不変性 — 承認由来ロックの分離と、安全率適用前の元値の保持

2026-08-03 段階4-3 / 4-4。

## なぜ列を足すのか
承認（＝元請へ出す数量の確定）は次の2つを同時にやっていて、両方が壊れていた。

1. **全部材に is_locked=true を立てる**
   is_locked は「人が個別に確定させた値」という意味の列だった。承認がここを乗っ取るため、
   承認取消の一括解除で**人が確定させたロックまで外れ**、次の再計算でその値が消えた。
   → 承認由来のロックを is_locked_by_approval へ分離し、is_locked は人手ロック専用に固定する。

2. **安全率を保存値に乗算し、取消で一律除算して戻す**
   除算は元値に戻る保証が無い（float の往復誤差）うえ、承認後に増えた部材にも
   無条件で 1/1.1 が掛かり約9%過小になった。
   → 承認直前の値を pre_approval_* に退避し、取消は**代入で書き戻す**。

## 冪等トークンを兼ねる
安全率の乗算は `WHERE COALESCE(is_locked_by_approval, false) = false` の 1 文で
「元値退避・乗算・ロック」を同時に行う。2 回目は 0 行にしか当たらないため、
同時に2本の承認が走っても係数が2回掛かる（×1.21）ことが構造的に起きない。

## backfill しない（推測で値を動かさない）
既存の承認済み案件があっても is_locked_by_approval は false のままにする。
既に立っている is_locked が「人が掛けたもの」か「旧承認が掛けたもの」かは
DB のどこにも記録が無く、機械的に判別できない。ここで推測して振り分けると
人の確定値が黙って解除される（このマイグレーションが直そうとしている事故そのもの）。
本マイグレーション以前の承認は取消時に 409 で明示的に止め、提出版スナップショットからの
復元を促す（src/api/projects.py revoke_approval）。
なお 2026-08-03 時点の開発DBに承認済み案件は 0 件・ロック部材も 0 件（実測）。

可逆性: down は 3 列を落とす。落とすと承認取消に必要な元値が失われるため、
承認中の案件がある状態で downgrade してはいけない。

Revision ID: 20260803_approval_lock
Revises: 20260803_uprice_labor
Create Date: 2026-08-03
"""
import sqlalchemy as sa

from alembic import op

revision = "20260803_approval_lock"
down_revision = "20260803_uprice_labor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "members",
        sa.Column("is_locked_by_approval", sa.Boolean(),
                  nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "members",
        sa.Column("pre_approval_formwork_area", sa.Float(), nullable=True),
    )
    op.add_column(
        "members",
        sa.Column("pre_approval_formwork_area_sfcgal", sa.Float(), nullable=True),
    )
    # 承認ロックの判定は全書込ガード（積算・幾何計算・取込）が毎回通る述語なので、
    # 立っている部材だけを拾う部分インデックスを置く（false が大多数のため）
    op.create_index(
        "ix_members_locked_by_approval",
        "members",
        ["is_locked_by_approval"],
        postgresql_where=sa.text("is_locked_by_approval"),
    )


def downgrade() -> None:
    op.drop_index("ix_members_locked_by_approval", table_name="members")
    op.drop_column("members", "pre_approval_formwork_area_sfcgal")
    op.drop_column("members", "pre_approval_formwork_area")
    op.drop_column("members", "is_locked_by_approval")
