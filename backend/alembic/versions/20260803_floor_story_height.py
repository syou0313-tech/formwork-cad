"""階に階高（story_height）を持たせる — 支保工の階高区分の入力元

2026-08-03 段階3-2: 支保工（型枠を支える仮設）の手間は階高で大きく変わるが、
この製品には階高という概念が1つも無く（着手時の grep 実測で「支保工」「割増」
「転用」が 0 ヒット）、階高 5m の建物と 2.8m の建物が同一単価で拾われていた。
内訳書の単価キーに階高区分を足すため、その入力元となる列を追加する。

## nullable=True で入れる（NOT NULL + 既定値にしない）
既存の階に「とりあえず 3.0」のような値を入れると、その瞬間から全案件が
**根拠のない階高区分の単価**で計上され、しかも画面上は正しく見える。
未入力は未入力のまま残し、内訳書側で「階高未設定」として別掲＋警告する
（src/services/breakdown_axes.py / internal_breakdown_export_service.py）。

## floors.elevation の差から backfill しない
一見 elevation の差＝階高に見えるが、取り込む階が飛び飛びの案件
（2F と RF だけ入力した等）では差が階高にならない。
差で埋めると別の区分の単価が黙って当たるため、機械的な推測はしない。

可逆性: down は列を落とすだけ（人が入力した階高は失われる）。
数量には一切影響しない列で、影響するのは単価キーの選択のみ。

Revision ID: 20260803_floor_sh
Revises: 20260803_aux_override
Create Date: 2026-08-03

## 親を 20260803_aux_override にした理由
同日に段階3-3（補助項目の人による上書き）が 20260803_aux_override を
20260803_uprice_axes の直後に置いている。両方が uprice_axes を親にすると
head が2つに割れて `alembic upgrade head` が
「Multiple head revisions are present」で止まるため、後から入るこちらを
直列につないだ。両者は触るテーブルが違う（floors / auxiliary_item_overrides）ので
順序に依存関係は無い。
"""
import sqlalchemy as sa

from alembic import op

revision = "20260803_floor_sh"
down_revision = "20260803_aux_override"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "floors",
        sa.Column("story_height", sa.Float(), nullable=True),
        # コメントはコード側（models.Floor.story_height）に正典を置く
    )


def downgrade() -> None:
    op.drop_column("floors", "story_height")
