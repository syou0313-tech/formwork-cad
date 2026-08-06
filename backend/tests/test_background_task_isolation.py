"""積算タスクが他系統の background_tasks 行を破壊しないこと（2026-08-06）

実データで実証した破壊: task_record_id なしで起動された積算タスク
（スクリプト直呼び・旧形式メッセージ）が、旧 name-LIKE ("%pid%") フォールバックで
`ai-import-batch-{pid}` / `ai-classify-{pid}` の行に一致し、取込の警告・
中止マーカーを「計算完了」で丸ごと置換していた。
readiness の「直近の取込に警告」チップはこの行の result.warnings を読むため、
破壊されると警告は恒久的に人へ届かなくなる。

固定する仕様:
- task_record_id なし → 更新対象は None（=一切書かない）
- task_record_id あり → その ID の行だけを対象にする（名前は見ない）
- 旧 LIKE パターンが取込行に一致していた事実を、バグの記録として固定する
"""
from uuid import uuid4

from sqlalchemy import select, update

from src.db.models import BackgroundTask, TaskStatus
from src.tasks.calculation_tasks import background_task_update_target


def _import_task_row(pid, *, warnings):
    """取込タスク行（readiness「直近の取込に警告」の情報源）を作る"""
    return BackgroundTask(
        id=uuid4(),
        name=f"ai-import-batch-{pid}",
        status=TaskStatus.COMPLETED,
        result={
            "status": "warning",
            "message": "取込完了（警告あり）",
            "warnings": warnings,
        },
    )


class TestBackgroundTaskUpdateTarget:
    def test_no_record_id_returns_none(self):
        """record 無しの起動は「書かない」（LIKE で書くくらいなら書かない）"""
        assert background_task_update_target(str(uuid4()), None) is None

    def test_record_id_targets_by_id_only(self):
        """record ありは ID 等値。名前ベースの条件を含まない"""
        rec_id = str(uuid4())
        clause = background_task_update_target(str(uuid4()), rec_id)
        assert clause is not None
        sql = str(clause)
        assert "background_tasks.id" in sql
        assert "like" not in sql.lower(), "名前LIKEが復活している（相互汚染の再導入）"

    async def test_old_like_pattern_matched_import_rows(self, async_db_session):
        """旧バグの記録: name-LIKE("%pid%") は取込行に一致していた

        このテストが落ちる形へ命名規約が変わった場合も、
        「積算が名前で他系統の行を特定してはならない」原則は変わらない。
        """
        pid = str(uuid4())
        row = _import_task_row(pid, warnings=[{"code": "W_MODEL_FALLBACK"}])
        async_db_session.add(row)
        await async_db_session.commit()

        hit = (await async_db_session.execute(
            select(BackgroundTask).where(BackgroundTask.name.like(f"%{pid}%"))
        )).scalars().all()
        assert len(hit) == 1, \
            "旧LIKEパターンが取込行に一致しない＝この保護テスト自体の前提が崩れている"

    async def test_targeted_update_leaves_import_row_intact(self, async_db_session):
        """record あり更新は自分の行だけを書き、取込行の警告は無傷で残る"""
        pid = str(uuid4())
        import_row = _import_task_row(
            pid, warnings=[{"code": "W_MODEL_FALLBACK", "page": 3}])
        calc_row = BackgroundTask(
            id=uuid4(),
            name=f"Calculate Quantities for Project {pid}",
            status=TaskStatus.RUNNING,
            result={"progress": 10},
        )
        async_db_session.add_all([import_row, calc_row])
        await async_db_session.commit()
        import_id, calc_id = import_row.id, calc_row.id

        clause = background_task_update_target(pid, str(calc_id))
        await async_db_session.execute(
            update(BackgroundTask).where(clause).values(
                status=TaskStatus.COMPLETED,
                result={"progress": 100, "message": "計算完了",
                        "status": "success", "mode": "optimized"},
            ))
        await async_db_session.commit()

        async_db_session.expire_all()
        imp = (await async_db_session.execute(
            select(BackgroundTask).where(BackgroundTask.id == import_id)
        )).scalar_one()
        calc = (await async_db_session.execute(
            select(BackgroundTask).where(BackgroundTask.id == calc_id)
        )).scalar_one()

        assert calc.status == TaskStatus.COMPLETED
        assert (imp.result or {}).get("warnings"), \
            "積算の完了書込が取込行の警告を消した（2026-08-06 実証バグの再発）"
        assert (imp.result or {}).get("message") == "取込完了（警告あり）"
