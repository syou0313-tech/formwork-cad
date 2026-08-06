"""429待機・モデル切替の実行中可視化（2026-08-06 S5）

実測の背景: Gemini 無料枠上限時、15/30/60秒×pro/flash のリトライで1頁最大210秒の
無言待機が発生し、進捗カードは直前の表示のまま止まって見えた（翔さん実運用で発生）。

固定する仕様:
- 429リトライの待機前・フォールバック発生時に on_status で日本語の実況が流れる
- 成功したら None が流れ、表示が消える（「待機中」が残留しない）
- 実況の書込失敗は解析を殺さない
- TaskProgressReporter.note() は result.ai_note だけを差し替え、
  celery_task_id 等の初期フィールドと status を壊さない
"""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select

from src.db.models import BackgroundTask, TaskStatus
from src.services.gemini_service import GeminiService
from src.services.task_progress import TaskProgressReporter


def _ok_response(text='{"members": []}'):
    return SimpleNamespace(
        candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
        text=text,
    )


class _FakeModel:
    """指定回数 429 を投げてから成功する同期 generate_content"""

    def __init__(self, fail_429_times=0, always_fail=False):
        self.fail_429_times = fail_429_times
        self.always_fail = always_fail
        self.calls = 0

    def generate_content(self, *args, **kwargs):
        self.calls += 1
        if self.always_fail or self.calls <= self.fail_429_times:
            raise Exception("429 You exceeded your current quota")
        return _ok_response()


def _service(on_status):
    svc = GeminiService(api_key="dummy-key-for-test", on_status=on_status)
    return svc


class TestGeminiOnStatus:
    async def test_retry_waits_are_announced_then_cleared(self, monkeypatch):
        """429×2→成功: 待機実況が2回流れ、成功で None（表示消し）が流れる"""
        real_sleep = asyncio.sleep  # パッチは共有モジュールを書き換えるため実体を退避
        monkeypatch.setattr(
            "src.services.gemini_service.asyncio.sleep",
            lambda *_a, **_k: real_sleep(0))
        notes: list = []

        async def collect(msg):
            notes.append(msg)

        svc = _service(collect)
        svc.model = _FakeModel(fail_429_times=2)
        svc.flash_model = _FakeModel()

        result = await svc.analyze_with_prompt(b"x", "s", "u", use_pro=True)

        assert result.get("success") is True
        waits = [n for n in notes if n and "待機して再試行" in n]
        assert len(waits) == 2, f"待機実況が流れていない: {notes}"
        assert "15秒" in waits[0] and "30秒" in waits[1]
        assert notes[-1] is None, "成功後に表示消し(None)が流れていない（待機中が残留する）"

    async def test_quota_fallback_is_announced(self, monkeypatch):
        """proのリトライ枯渇→flash切替が「切り替えて続行」として流れる"""
        real_sleep = asyncio.sleep  # パッチは共有モジュールを書き換えるため実体を退避
        monkeypatch.setattr(
            "src.services.gemini_service.asyncio.sleep",
            lambda *_a, **_k: real_sleep(0))
        notes: list = []

        async def collect(msg):
            notes.append(msg)

        svc = _service(collect)
        svc.model = _FakeModel(always_fail=True)   # pro は常に 429
        svc.flash_model = _FakeModel()             # flash は成功

        result = await svc.analyze_with_prompt(b"x", "s", "u", use_pro=True)

        assert result.get("success") is True
        assert result.get("model_fallback") is True
        assert any(n and "切り替えて続行" in n for n in notes), \
            f"フォールバックの実況が流れていない: {notes}"
        assert notes[-1] is None

    async def test_notify_failure_does_not_kill_analysis(self, monkeypatch):
        """実況の書込が失敗しても解析は完走する（表示系が本処理を殺さない）"""
        real_sleep = asyncio.sleep  # パッチは共有モジュールを書き換えるため実体を退避
        monkeypatch.setattr(
            "src.services.gemini_service.asyncio.sleep",
            lambda *_a, **_k: real_sleep(0))

        async def broken(_msg):
            raise RuntimeError("進捗DB死亡")

        svc = _service(broken)
        svc.model = _FakeModel(fail_429_times=1)
        svc.flash_model = _FakeModel()

        result = await svc.analyze_with_prompt(b"x", "s", "u", use_pro=True)
        assert result.get("success") is True


class TestReporterNote:
    async def test_note_merges_without_destroying_initial_fields(
            self, async_db_session, async_session_factory):
        """note() は ai_note だけ差し替え、初期フィールドと status を壊さない"""
        task_id = uuid4()
        async_db_session.add(BackgroundTask(
            id=task_id, name="ai-import-batch-test",
            status=TaskStatus.RUNNING,
            result={"celery_task_id": "abc-123", "total_pages": 8},
        ))
        await async_db_session.commit()

        reporter = TaskProgressReporter(async_session_factory, task_id)
        await reporter.note("AIの利用上限に達したため15秒待機して再試行します（1/3回目）")

        async_db_session.expire_all()
        row = (await async_db_session.execute(
            select(BackgroundTask).where(BackgroundTask.id == task_id)
        )).scalar_one()
        assert row.result.get("ai_note", "").startswith("AIの利用上限")
        assert row.result.get("celery_task_id") == "abc-123", \
            "note() が初期フィールドを消した（中止ボタンの celery_task_id が失われる）"
        assert row.result.get("total_pages") == 8
        assert row.status == TaskStatus.RUNNING

        # None で表示が消える
        await reporter.note(None)
        async_db_session.expire_all()
        row = (await async_db_session.execute(
            select(BackgroundTask).where(BackgroundTask.id == task_id)
        )).scalar_one()
        assert "ai_note" not in (row.result or {})
        assert row.result.get("celery_task_id") == "abc-123"
