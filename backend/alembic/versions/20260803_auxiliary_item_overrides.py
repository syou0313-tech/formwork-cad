"""補助項目の数量を人が上書きできるようにする（上書き値・理由・上書き者・日時）

2026-08-03 段階3-3。

## なぜ要るか
補助項目（運搬費・躯体補修費・打継目地棒・誘発目地棒・止水板）の数量は
コア型枠面積・壁延長からの自動算出で、係数は **暫定 1.0**
（auxiliary_items_service の冒頭に「暫定で1.0（後で調整）」と明記）。
打継目地棒と誘発目地棒はどちらも壁の水平延長そのままで、実データでも同値になる。
それにもかかわらず **編集する手段が存在しなかった**（上書きAPI 0 件）。
＝間違っていると分かっていても人が直せない数量が、そのまま金額になっていた。

正しい係数は檀社長へのヒアリング待ち。値を推測で決めることはしないが、
「人が直せる」構造だけは先に作る（自動値は既定であって固定ではない）。

## additive のみ。既存データは1行も書き換えない
新規テーブル 1 つの追加だけで、既存テーブルの列・値・制約には触れない。
上書き行が 1 件も無い状態＝全項目が従来どおり自動算出値のまま
（この migration を当てただけでは、どのプロジェクトの数量も金額も動かない）。

## 自動算出値をこのテーブルに保存しない理由
保存するのは人が入れた値だけ。自動算出値は毎回その場で計算する。
両方を保存すると、部材が増えて自動値が変わったときに
「保存済みの古い自動値」と「今の自動値」のどちらが正なのか決められなくなる。

## reason を NOT NULL にした理由
理由なしの上書きを **構造として作れない**ようにする。金額を動かす操作の根拠が
残らない状態は、この製品が潰してきた「沈黙」そのもの。

可逆性: down はテーブルごと削除する＝人が入れた上書き値と理由が消える。
上書きが 1 件でもある状態で落とすと復元できないため、件数を数えて例外で止める
（黙って消さない）。

Revision ID: 20260803_aux_override
Revises: 20260803_uprice_axes
Create Date: 2026-08-03
"""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "20260803_aux_override"
down_revision = "20260803_uprice_axes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auxiliary_item_overrides",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", UUID(as_uuid=True),
                  sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        # 補助項目名。正典は services/auxiliary_items_service.AUXILIARY_ITEM_NAMES
        sa.Column("item_name", sa.String(64), nullable=False),
        sa.Column("quantity_override", sa.Float(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        # ユーザーを消しても「誰が入れたか不明」として履歴自体は残す
        sa.Column("overridden_by", UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("overridden_at", sa.DateTime(), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(),
                  nullable=False),
    )
    # 1 プロジェクト × 1 項目につき上書きは 1 件。
    # 重複行があると「どちらの上書きが効いているか」がクエリ順に依存して決まる
    op.create_index("uq_aux_overrides_project_item", "auxiliary_item_overrides",
                    ["project_id", "item_name"], unique=True)


def downgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT count(*) FROM auxiliary_item_overrides")).scalar_one()
    if rows:
        raise RuntimeError(
            f"人が入力した補助項目の上書きが {rows} 件あります。"
            "このテーブルを落とすと上書き値と理由が復元できません。"
            "内容を控えて該当行を削除してから downgrade してください"
        )
    op.drop_index("uq_aux_overrides_project_item",
                  table_name="auxiliary_item_overrides")
    op.drop_table("auxiliary_item_overrides")
