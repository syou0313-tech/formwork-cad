"""同一組織・案件の走行中積算taskを1件に制限する

並行した再計算requestがそれぞれBackgroundTaskを作ると、worker側のatomic claimは
別々の行なので両方が積算を実行する。既存重複はRUNNINGを優先し、その中で古い
1件だけを残してからpartial unique indexを作る。

Revision ID: 20260827_active_calculation_task
Revises: 20260826_drawing_validation
Create Date: 2026-08-27
"""

import sqlalchemy as sa

from alembic import op

revision = "20260827_active_calculation_task"
down_revision = "20260826_drawing_validation"
branch_labels = None
depends_on = None

ACTIVE_CALCULATION_TASK_INDEX_NAME = (
    "uq_background_tasks_active_calculation_per_org_name"
)
ACTIVE_CALCULATION_TASK_INDEX_PREDICATE = (
    "status IN ('PENDING', 'RUNNING') "
    "AND name LIKE 'Calculate Quantities for Project %'"
)

DEDUPLICATED_ERROR_CODE = "E_DUPLICATE_ACTIVE_CALCULATION_MIGRATION"
DEDUPLICATED_MESSAGE = (
    "同じ案件の走行中積算タスクが重複していたため、先行タスクへ統合しました"
)


def upgrade() -> None:
    # organization_id=NULLの旧行は照会不能なlegacy記録で、PostgreSQLの通常unique
    # indexでもNULL同士は競合しない。APIが作るorganization付き行だけを整理する。
    op.get_bind().execute(sa.text("""
        WITH ranked AS (
            SELECT id,
                   row_number() OVER (
                       PARTITION BY organization_id, name
                       ORDER BY
                           CASE WHEN status = 'RUNNING' THEN 0 ELSE 1 END,
                           created_at ASC,
                           id ASC
                   ) AS active_rank
              FROM background_tasks
             WHERE organization_id IS NOT NULL
               AND status IN ('PENDING', 'RUNNING')
               AND name LIKE 'Calculate Quantities for Project %'
        )
        UPDATE background_tasks AS task
           SET status = 'FAILED',
               error = CAST(:error_message AS text),
               result = COALESCE(task.result, '{}'::jsonb) || jsonb_build_object(
                   'status', 'failed',
                   'progress', 0,
                   'message', CAST(:error_message AS text),
                   'error_code', CAST(:error_code AS text)
               ),
               updated_at = now()
          FROM ranked
         WHERE task.id = ranked.id
           AND ranked.active_rank > 1
    """), {
        "error_message": DEDUPLICATED_MESSAGE,
        "error_code": DEDUPLICATED_ERROR_CODE,
    })

    op.create_index(
        ACTIVE_CALCULATION_TASK_INDEX_NAME,
        "background_tasks",
        ["organization_id", "name"],
        unique=True,
        postgresql_where=sa.text(ACTIVE_CALCULATION_TASK_INDEX_PREDICATE),
    )


def downgrade() -> None:
    # upgradeでFAILEDへ整理した重複行は安全にactiveへ戻せないため、そのまま残す。
    op.drop_index(
        ACTIVE_CALCULATION_TASK_INDEX_NAME,
        table_name="background_tasks",
    )
