"""background_tasks に organization_id を足してテナント境界を引く

2026-08-03 段階5（組織スコープの掃討）。

## なぜ要るか（実測）
`background_tasks` は積算・AI取込・頁分類の進捗行で、`result` には案件名・
部材数・警告文が入る。着手時点でこの表には組織を示す列が1つも無く、
`GET /api/spatial-calc/tasks/{task_id}` と `POST /api/spatial-calc/tasks/{task_id}/cancel`
は「organization_id が無いため絞り込みは現状不可（UUID は推測困難）」という
コメントを付けたまま **全組織のタスクを読み・中止できる**状態だった。

2組織のフィクスチャで実測（tests/test_org_scope.py::TestBackgroundTaskIsolation）:
  A社のトークンで B社の RUNNING タスクへ cancel → 200「中止しました」、
  DB の行が RUNNING → FAILED / error='cancelled by user' に変わった。
取込・積算はこの行の status を見て動くため、他社の取込を黙って殺せる。
UUID の推測困難性は防御ではない（タスクIDは画面・URL・ログに出る）。

## nullable=True にした理由
列を足す前から走っている行を消さないため。既存行は下の backfill で
名前に埋まっている project_id から組織を引く。引けなかった行は NULL のまま残り、
**照会も中止もできない**（見せない側に倒す）。行は消さない。

## backfill の根拠
タスク名は生成側（api/calculation.py・api/spatial_calc.py・api/import_routes.py）で
以下の4形式に固定されている:
    'Calculate Quantities for Project {project_id}'
    'ai-import-{project_id}' / 'ai-import-batch-{project_id}' / 'ai-classify-{project_id}'
いずれも UUID が1つだけ含まれるので、正規表現で取り出して projects と突き合わせる。
形式が違う行・案件が既に消えている行は NULL のまま（推測で埋めない）。

可逆性: down は列と索引を落とすだけ（進捗行そのものは消さない）。
"""
import sqlalchemy as sa

# sqlalchemy.dialects.postgresql は遅延サブモジュールで、誰かが先に import して
# いない限り `sa.dialects.postgresql.UUID` は AttributeError になる。
#   docker exec ... python -c "import sqlalchemy as sa; print(sa.dialects.postgresql.UUID)"
#   → AttributeError: module 'sqlalchemy.dialects' has no attribute 'postgresql'
# いまは alembic/env.py が src.db.models を読む副作用で通っているだけで、
# env.py の import を整理した瞬間に本番移行が落ちる（2026-08-04 指摘）。明示 import で切る
from sqlalchemy.dialects import postgresql  # noqa: F401  (sa.dialects.postgresql を有効化)

from alembic import op

revision = "20260803_bg_task_org"
down_revision = "20260803_users_email_uq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("background_tasks")}
    if "organization_id" not in cols:
        op.add_column(
            "background_tasks",
            sa.Column("organization_id", sa.dialects.postgresql.UUID(as_uuid=True),
                      nullable=True),
        )
        op.create_foreign_key(
            "background_tasks_organization_id_fkey", "background_tasks",
            "organizations", ["organization_id"], ["id"], ondelete="CASCADE",
        )
        op.create_index("ix_background_tasks_organization_id", "background_tasks",
                        ["organization_id"])

    # 既存行の埋め戻し（名前に埋まっている案件IDから引く。引けない行は NULL のまま）
    op.execute("""
        UPDATE background_tasks bt
        SET organization_id = p.organization_id
        FROM projects p
        WHERE bt.organization_id IS NULL
          AND p.id::text = substring(
                bt.name from '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-'
                            '[0-9a-fA-F]{4}-[0-9a-fA-F]{12}')
    """)

    # 埋め戻せなかった行を **黙って残さない**（2026-08-04 追加）。
    # NULL のまま残った行は _own_task_or_404 の仕様どおり作成者本人にも 404 になる。
    # 実行中(RUNNING)の行がここに落ちると、利用者は自分のジョブがなぜ見えないのか
    # を知る手段が無い。件数と status 内訳を出して、運用側が
    # 「この行は捨てる／このRUNNINGは作り直す」を判断できるようにする
    conn = op.get_bind()
    leftovers = conn.execute(sa.text(
        "SELECT status::text AS status, count(*) AS cnt FROM background_tasks "
        "WHERE organization_id IS NULL GROUP BY status ORDER BY status"
    )).fetchall()
    if leftovers:
        total = sum(row.cnt for row in leftovers)
        breakdown = " / ".join(f"{row.status}={row.cnt}" for row in leftovers)
        print(
            f"[注意] background_tasks のうち {total} 行は組織を特定できず "
            f"organization_id=NULL のまま残りました（{breakdown}）。\n"
            "        これらの行は作成者本人にも 404 になります"
            "（誰のものか分からない行を見せない側に倒す設計）。\n"
            "        RUNNING が含まれる場合、その処理は裏で走り続けますが"
            "画面からは追えません。作り直してください。\n"
            "        一覧: SELECT id, name, status, created_at FROM background_tasks "
            "WHERE organization_id IS NULL;",
            flush=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("background_tasks")}
    if "organization_id" in cols:
        op.drop_index("ix_background_tasks_organization_id",
                      table_name="background_tasks")
        op.drop_constraint("background_tasks_organization_id_fkey",
                           "background_tasks", type_="foreignkey")
        op.drop_column("background_tasks", "organization_id")
