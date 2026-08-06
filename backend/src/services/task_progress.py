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
- NullProgressReporter が既定＝同期フォールバック経路・既存テストは無変更で通る
"""
from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy import select, update

from src.db.models import BackgroundTask, TaskStatus

logger = logging.getLogger(__name__)


class NullProgressReporter:
    """進捗を書かない無害な既定実装（同期フォールバック・テスト用）"""

    async def report(self, phase: str, progress: int, message: str,
                     extra: dict | None = None) -> None:
        return None

    async def note(self, ai_note: str | None) -> None:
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
                    .values(
                        status=TaskStatus.RUNNING,
                        result={
                            "progress": int(progress),
                            "phase": phase,
                            "message": message,
                            **(extra or {}),
                        },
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

        現在値を読んでから ai_note だけ差し替える（report() 前に呼ばれても
        celery_task_id・total_pages 等の初期フィールドを消さない）。
        status は触らない（完了済みタスクを RUNNING に戻さない）。
        None を渡すと ai_note を消す（待機が明けたことを示す）。
        """
        try:
            async with self._session_factory() as db:
                current = (await db.execute(
                    select(BackgroundTask.result)
                    .where(BackgroundTask.id == self._task_db_id)
                )).scalar_one_or_none()
                base = dict(current or {})
                if ai_note:
                    base["ai_note"] = ai_note
                else:
                    base.pop("ai_note", None)
                await db.execute(
                    update(BackgroundTask)
                    .where(BackgroundTask.id == self._task_db_id)
                    .values(result=base)
                )
                await db.commit()
        except Exception:
            logger.warning("AI状況メモの書込に失敗（処理は継続）", exc_info=True)
