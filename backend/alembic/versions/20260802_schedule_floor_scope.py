"""符号表を階別断面に対応させる（一意キーへ floor_scope を追加）

2026-08-02 段階2-3: 実図面の柱リストは同一符号が階ごとに違う断面を持つ
（UACJ p36: C1 が 9F=900×900 / 2F=900×1000 / 1F=1000×1050）。
旧 uq_member_schedules_project_symbol は (project_id, symbol) 一意のため
階別断面を保持できず、複数階ぶんの一括保存が一意制約違反で落ちていた。

移行:
  - floor_scope 列を追加（NOT NULL・既定 '共通'）。**既存行は全て '共通' になる**
    ＝これまでどおり全階から引き当てられる（数量は動かない）
  - 一意インデックスを (project_id, floor_scope, symbol) へ張り替える

可逆性: down は '共通' 以外の行があると (project_id, symbol) 一意へ戻せない。
その場合は「どの階の断面を残すか」を人が決める必要があるため、
黙って捨てずに例外で止める（推測でデータを消さない）。

Revision ID: 20260802_sched_floor
Revises: 20260801_member_props
Create Date: 2026-08-02
"""
from alembic import op
import sqlalchemy as sa

revision = "20260802_sched_floor"
down_revision = "20260801_member_props"
branch_labels = None
depends_on = None

FLOOR_SCOPE_COMMON = "共通"


def upgrade() -> None:
    # NULL を許さない: 一意制約は NULL 同士を重複と見なさないため、階不明の行を
    # NULL にすると同じ符号が何行でも入り、引当が曖昧になる
    op.add_column(
        "member_schedules",
        sa.Column("floor_scope", sa.String(16), nullable=False,
                  server_default=FLOOR_SCOPE_COMMON),
    )
    # 既存行の移行（server_default で埋まるが、明示的に確定させる）
    op.execute(
        "UPDATE member_schedules SET floor_scope = '共通' "
        "WHERE floor_scope IS NULL OR floor_scope = ''"
    )
    op.drop_index("uq_member_schedules_project_symbol", table_name="member_schedules")
    op.create_index("uq_member_schedules_project_floor_symbol", "member_schedules",
                    ["project_id", "floor_scope", "symbol"], unique=True)


def downgrade() -> None:
    conn = op.get_bind()
    dup = conn.execute(sa.text(
        "SELECT count(*) FROM member_schedules WHERE floor_scope <> :common"
    ), {"common": FLOOR_SCOPE_COMMON}).scalar() or 0
    if dup:
        raise RuntimeError(
            f"階別断面の行が {dup} 件あります。(project_id, symbol) 一意へ戻すと"
            "どの階の断面を残すかを機械的に決められません。"
            "残す階を人が決めて他を削除してから down を実行してください"
        )
    op.drop_index("uq_member_schedules_project_floor_symbol", table_name="member_schedules")
    op.create_index("uq_member_schedules_project_symbol", "member_schedules",
                    ["project_id", "symbol"], unique=True)
    op.drop_column("member_schedules", "floor_scope")
