"""案件削除に耐える組織スコープの監査証跡（org_audit_logs）

2026-08-06 S6（plan-joyful-reddy）。

## なぜ要るか
operation_logs は projects.id へ ON DELETE CASCADE で繋がっており、
案件を削除すると「誰が何を直したか」の記録ごと消える（設計どおり）。
その結果「誰がいつどの案件を消したか」だけは**どこにも残らない**。
2026-08-06 の実案件投入でも、旧案件（7/30 作成・取込3回失敗）の削除操作が
demo アカウントとしか分からず、翔さんか檀社長かをログから区別できなかった。

operation_logs の追記専用設計は壊さず、CASCADE の**外**に組織スコープの
監査テーブルを1枚だけ足す。監査が2テーブルに分裂するのは
operation_logs 温存と引き換えの意図的コスト（プラン明記）。

## project_id に FK を張らない（このテーブルの存在理由）
案件削除の記録は案件が消えた**後**に残らなければ意味が無い。
FK を張ると CASCADE で共倒れ（operation_logs と同じ運命）になるか、
削除自体を妨げるかの二択になる。どちらも目的と矛盾するため張らない。
案件名は project_name に文字列で複製して残す。

## 追記専用（append-only）
operation_logs と同じ規律。UPDATE / DELETE を出すコードを書かない。
唯一の削除経路は組織そのものの削除（ON DELETE CASCADE・テナント消滅時のみ）。

可逆性: down はテーブルごと削除する＝削除の証跡が消える。
1 件でも記録がある状態では例外で止める（黙って消さない・operation_logs と同型）。

Revision ID: 20260806_org_audit_logs
Revises: 20260806_bottom_face_policy
Create Date: 2026-08-06
"""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from alembic import op

revision = "20260806_org_audit_logs"
down_revision = "20260806_bottom_face_policy"
branch_labels = None
depends_on = None


TABLE = "org_audit_logs"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        # 挿入順の正典（created_at はトランザクション開始時刻で同値になり得る・
        # operation_logs.seq と同じ理由）
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=False),
                  nullable=False, unique=True),
        # テナント境界。組織そのものが消えるときだけ記録も消える
        sa.Column("organization_id", UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                  nullable=False),
        # 操作者。利用者を削除しても履歴は残す（operation_logs と同じ規律）
        sa.Column("user_id", UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action_type", sa.String(50), nullable=False),
        # ⚠ FK を張らない: 案件削除（CASCADE）後も残ることがこのテーブルの存在理由
        sa.Column("project_id", UUID(as_uuid=True), nullable=True),
        # 案件が消えた後も人が読めるよう名前を複製して残す
        sa.Column("project_name", sa.String(255), nullable=True),
        # 消えた内容の要約（件数サマリ・作成者・部材一覧など）
        sa.Column("detail", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(),
                  nullable=False),
        comment="組織スコープの監査証跡（案件削除に耐える）。追記専用",
    )
    op.execute(
        "COMMENT ON COLUMN org_audit_logs.project_id IS "
        "'FK を張らない: 案件削除（CASCADE）後も残ることがこのテーブルの存在理由'"
    )
    # 組織の履歴を新しい順に引く（GET /api/audit/organizations/audit-events）
    op.create_index("ix_org_audit_logs_org_seq", TABLE, ["organization_id", "seq"])


def downgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT count(*) FROM org_audit_logs")).scalar_one()
    if rows:
        raise RuntimeError(
            f"組織監査ログが {rows} 件あります。このテーブルを落とすと"
            "「誰がいつどの案件を消したか」が復元できません。"
            "内容を退避してから downgrade してください"
        )
    op.drop_index("ix_org_audit_logs_org_seq", table_name=TABLE)
    op.drop_table(TABLE)
