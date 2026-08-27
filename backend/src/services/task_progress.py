"""background_tasks への中間進捗ライター（2026-07-30 import-trust WS-C）

背景（実測）:
- 旧実装の進捗は celery の update_state（Redis 結果バックエンド）に書かれ、
  UI がポーリングする DB の background_tasks 行には完了時まで何も反映されなかった
  → 8分23秒の解析中、画面は PENDING/0% のまま（「進んでいるか分からない」の根因）

設計:
- 業務トランザクションと **別セッション** で即時 commit する。
  パイプライン本体のセッションで書くと (a) 失敗時 rollback が進捗行まで巻き戻す
  (b) 業務 commit 境界と混線する
- 進捗書込の失敗で本処理を殺さない（握り潰してログのみ）
- NullProgressReporter が既定＝タスク行を持たない直呼び・既存テストは無変更で通る
"""
from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy import func, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB

from src.db.models import BackgroundTask, TaskStatus

logger = logging.getLogger(__name__)


class TaskInactiveError(RuntimeError):
    """進捗行が中止済み・終端済みで、業務処理を続けてはいけない。"""

    def __init__(self, status: TaskStatus | None, result: dict | None = None):
        self.status = status
        self.result = dict(result or {})
        self.cancelled = self.result.get("status") == "cancelled"
        label = status.value if isinstance(status, TaskStatus) else "MISSING"
        super().__init__(f"background task is no longer active: {label}")


def _merged_result(patch: dict):
    """既存JSONBを保持したままpatchを右勝ちで重ねるSQL式。"""
    return func.coalesce(
        BackgroundTask.result,
        literal({}, type_=JSONB),
    ).op("||")(literal(patch, type_=JSONB))


class NullProgressReporter:
    """進捗を書かない無害な既定実装（タスク行なしの直呼び・テスト用）"""

    async def report(self, phase: str, progress: int, message: str,
                     extra: dict | None = None) -> None:
        return None

    async def note(self, ai_note: str | None) -> None:
        return None

    async def ensure_active(self) -> None:
        return None


class TaskProgressReporter(NullProgressReporter):
    def __init__(self, session_factory, task_db_id: UUID):
        self._session_factory = session_factory
        self._task_db_id = task_db_id

    async def report(self, phase: str, progress: int, message: str,
                     extra: dict | None = None) -> None:
        try:
            async with self._session_factory() as db:
                await db.execute(
                    update(BackgroundTask)
                    .where(BackgroundTask.id == self._task_db_id)
                    .where(BackgroundTask.status.in_([
                        TaskStatus.PENDING, TaskStatus.RUNNING,
                    ]))
                    .values(
                        status=TaskStatus.RUNNING,
                        result=_merged_result({
                            "progress": int(progress),
                            "phase": phase,
                            "message": message,
                            **(extra or {}),
                        }),
                    )
                )
                await db.commit()
        except Exception:
            logger.warning("進捗更新に失敗（処理は継続）", exc_info=True)

    async def note(self, ai_note: str | None) -> None:
        """進捗段階はそのまま、result.ai_note だけを差し替えて即時反映する（2026-08-06 S5）。

        429リトライ待機・モデル切替など「今なぜ待っているか」を、result を丸ごと
        置換する report() の契約を壊さずに伝える追記口。
        実測の背景: 無料枠上限時は 15/30/60秒×pro/flash で1頁最大210秒の待機が
        発生するが、その間 report() は呼ばれず進捗カードが無言で止まって見えた。

        JSONBへ ai_note だけをCAS追記する（report() 前に呼ばれても
        celery_task_id・total_pages 等の初期フィールドを消さない）。
        status は触らない（完了済みタスクを RUNNING に戻さない）。
        None を渡すと ai_note を消す（待機が明けたことを示す）。
        """
        try:
            async with self._session_factory() as db:
                if ai_note:
                    next_result = _merged_result({"ai_note": ai_note})
                else:
                    next_result = func.coalesce(
                        BackgroundTask.result,
                        literal({}, type_=JSONB),
                    ).op("-")("ai_note")
                await db.execute(
                    update(BackgroundTask)
                    .where(BackgroundTask.id == self._task_db_id)
                    .where(BackgroundTask.status.in_([
                        TaskStatus.PENDING, TaskStatus.RUNNING,
                    ]))
                    .values(result=next_result)
                )
                await db.commit()
        except Exception:
            logger.warning("AI状況メモの書込に失敗（処理は継続）", exc_info=True)

    async def ensure_active(self) -> None:
        """タスク行が実行可能か検査し、cancelled/terminalなら処理を止める。

        report/noteは表示系なので失敗を握るが、このcheckpointは破壊的commitを
        止めるための業務制御である。DB障害も「activeと仮定」せず呼び出し側へ伝播する。
        """
        async with self._session_factory() as db:
            row = (await db.execute(
                select(BackgroundTask.status, BackgroundTask.result)
                .where(BackgroundTask.id == self._task_db_id)
            )).first()
        if row is None or row.status not in (TaskStatus.PENDING, TaskStatus.RUNNING):
            raise TaskInactiveError(
                row.status if row is not None else None,
                row.result if row is not None else None,
            )
