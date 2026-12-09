"""通常の取込の AI の費用の上限（作業指示書 W2-b・2026-11-25）。

固定する仕様:
- 4 段（1 要求・1 頁・1 回の取込・1 組織の 1 日）の境界: 直前とちょうどは送る、超えるなら送らない（AI へ 1 件も送らない）
- 送る前に最大の額を取り置き、使用量が分かれば実額に下げる。分からなければ最大の額のまま。断られた要求は 0
- 同じ組織の同時の予約でも、合計は上限を超えない。ほかの組織の費用は数えない
- 止めた頁は失敗として残り、管理者だけが続けられる。続きは止めた頁だけ・置き換え済みの階は足す・済んだ頁は読まない
- 管理者の変更・今日の増額は記録され、明日は元に戻る
"""
import asyncio
import io
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.config import settings
from src.core.security import create_access_token
from src.db.models import BackgroundTask, Drawing, Floor, Member, Organization, Project, TaskStatus, User
from src.services import ai_spend
from src.services.ai_spend import AISpendGuard, CostLimitReached, bind_spend
from src.services.ai_vision_service import AIVisionService
from src.services.anthropic_service import AnthropicService

D = Decimal
MODEL = "claude-fable-5-1"


@pytest.fixture(autouse=True)
def limits(monkeypatch):
    for name, value in (("REQUEST", "4"), ("PAGE", "10"), ("IMPORT", "20"), ("ORG_DAY", "30")):
        monkeypatch.setattr(settings, f"AI_COST_LIMIT_{name}_USD", D(value))
    monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")


@pytest_asyncio.fixture
async def test_user(test_user):
    """要求の中の rollback で期限切れになる ORM の行でなく、素の値で持つ"""
    return SimpleNamespace(id=test_user.id, organization_id=test_user.organization_id, role=test_user.role)


@pytest_asyncio.fixture
async def test_organization(test_organization):
    return SimpleNamespace(id=test_organization.id)


@pytest_asyncio.fixture
async def factory(async_db_session):
    engine = create_async_engine(async_db_session.bind.url, poolclass=NullPool)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def guard(factory, test_organization):
    made = AISpendGuard(factory, test_organization.id)
    made.start_page(1)
    return made


async def rows(db, org, name=None):
    found = (await db.execute(select(BackgroundTask.result).where(
        BackgroundTask.name == (name or f"ai-spend-{org.id}")).order_by(BackgroundTask.created_at))).scalars().all()
    return list(found)


def cookies(user):
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role)}


async def spend(guard, amount, page=None):
    """amount の要求を 1 つ送り、使い切ったことにする"""
    if page is not None:
        guard.start_page(page)
    attempt = await guard.reserve(MODEL, D(amount))
    await attempt.unknown()  # 最大の額のまま
    return attempt


# ---- 1. 上限の境界 ----

async def test_request_limit_boundary(guard):
    assert await spend(guard, "3.999999")
    assert await spend(guard, "4", page=2)  # ちょうど
    guard.start_page(3)
    with pytest.raises(CostLimitReached) as stop:
        await guard.reserve(MODEL, D("4.000001"))
    assert stop.value.info["limit"] == "request" and "1 回の要求 4米ドル" in str(stop.value)


async def test_page_limit_boundary_and_next_page_goes_on(guard):
    for amount in ("4", "4", "1.999999"):
        await spend(guard, amount)
    with pytest.raises(CostLimitReached) as stop:
        await guard.reserve(MODEL, D("0.01"))
    assert stop.value.info["limit"] == "page"
    # 止めた頁の残りの要求には費用をかけない（入る額でも送らない）
    with pytest.raises(CostLimitReached):
        await guard.reserve(MODEL, D("0.000001"))
    assert guard.page_failure()["error_code"] == "E_AI_COST_LIMIT"
    guard.start_page(2)  # 頁の上限は頁ごと
    assert guard.page_failure() is None
    await spend(guard, "4")


async def test_page_limit_exactly_full(guard):
    for amount in ("4", "4", "2"):
        await spend(guard, amount)
    with pytest.raises(CostLimitReached):
        await guard.reserve(MODEL, D("0.000001"))


async def test_import_limit_boundary(guard, factory, test_organization):
    for page, amount in enumerate(("4", "4", "4", "4", "4"), start=1):
        await spend(guard, amount, page=page)  # ちょうど 20
    guard.start_page(9)
    with pytest.raises(CostLimitReached) as stop:
        await guard.reserve(MODEL, D("0.000001"))
    assert stop.value.info == {**stop.value.info, "limit": "import", "limit_usd": "20", "used_usd": "20"}
    other = AISpendGuard(factory, test_organization.id)  # 別の取込には効かない
    await spend(other, "4", page=1)


async def test_org_day_limit_boundary_other_org_and_yesterday(
        guard, factory, async_db_session, test_organization):
    other_org = Organization(id=uuid4(), name="別の会社", slug=f"other-{uuid4()}")
    async_db_session.add(other_org)
    await async_db_session.commit()
    await spend(AISpendGuard(factory, other_org.id), "4", page=1)
    for _ in range(7):
        await spend(AISpendGuard(factory, test_organization.id), "4", page=1)  # 28
    late = AISpendGuard(factory, test_organization.id)
    with pytest.raises(CostLimitReached) as stop:
        await spend(late, "2.01", page=1)
    assert stop.value.info["limit"] == "org_day"
    await spend(late, "2", page=2)  # ちょうど 30
    with pytest.raises(CostLimitReached):
        await spend(late, "0.000001", page=3)
    # 日本時間の昨日の分は数えない
    await async_db_session.execute(update(BackgroundTask).where(
        BackgroundTask.name == f"ai-spend-{test_organization.id}").values(
        created_at=ai_spend.day_start() - timedelta(seconds=1)))
    await async_db_session.commit()
    await spend(AISpendGuard(factory, test_organization.id), "4", page=1)


def test_day_starts_at_midnight_in_japan():
    before = datetime(2026, 11, 24, 14, 59, 59, tzinfo=timezone.utc)  # 23:59:59 JST
    assert ai_spend.day_start(before).isoformat() == "2026-11-24T00:00:00+09:00"
    assert ai_spend.day_start(before + timedelta(seconds=1)).isoformat() == "2026-11-25T00:00:00+09:00"


async def test_import_crossing_midnight_keeps_its_own_total(guard, async_db_session, test_organization):
    for page in range(1, 6):
        await spend(guard, "4", page=page)
    await async_db_session.execute(update(BackgroundTask).where(
        BackgroundTask.name == f"ai-spend-{test_organization.id}").values(
        created_at=ai_spend.day_start() - timedelta(hours=1)))
    await async_db_session.commit()
    guard.start_page(9)
    with pytest.raises(CostLimitReached) as stop:
        await guard.reserve(MODEL, D("0.01"))
    assert stop.value.info["limit"] == "import"


# ---- 2. 取り置きと実額 ----

async def test_settlement_release_and_unknown(guard, async_db_session, test_organization):
    first = await guard.reserve(MODEL, D("4"))
    await first.settle({"input_tokens": 10_000, "output_tokens": 20_000})  # 0.1 + 1.0
    await first.unknown()  # 済んだ要求は変わらない
    second = await guard.reserve(MODEL, D("3"))
    await second.release()
    third = await guard.reserve(MODEL, D("2"))
    await third.settle({"input_tokens": 5})  # 出力の数が無い
    await third.unknown()
    found = await rows(async_db_session, test_organization)
    assert [(r["state"], r["charged_usd"], r["upper_bound_usd"]) for r in found] == [
        ("estimated", "1.1", "4"), ("released", "0", "3"), ("unknown", "2", "2")]
    assert found[0]["usage"]["output_tokens"] == 20_000 and found[0]["page"] == 1
    assert {r["run_id"] for r in found} == {guard.run_id}


async def test_unknown_model_counts_at_the_highest_price():
    assert ai_spend.rate_for("claude-something-new").output_usd_per_million == D("50")
    assert ai_spend.request_upper_bound(MODEL, text_bytes=1000, image_size=(7500, 1000), max_output_tokens=128000) == (
        D("0.11") + D("6.4"))


async def test_waits_for_its_own_request_in_flight(guard):
    """並んで送る 2 つ目は、1 つ目の最大の額では入らなくても、実額に下がれば入る"""
    first = await guard.reserve(MODEL, D("4"))
    await spend(guard, "3")
    second = asyncio.create_task(guard.reserve(MODEL, D("3.5")))
    await asyncio.sleep(0.2)
    assert not second.done()
    await first.settle({"input_tokens": 0, "output_tokens": 20_000})  # 1.0
    assert await asyncio.wait_for(second, 5)


async def test_concurrent_imports_never_exceed_the_day(factory, async_db_session, test_organization):
    guards = [AISpendGuard(factory, test_organization.id) for _ in range(12)]
    outcomes = await asyncio.gather(*(g.reserve(MODEL, D("4")) for g in guards), return_exceptions=True)
    sent = [o for o in outcomes if not isinstance(o, Exception)]
    assert len(sent) == 7 and all(isinstance(o, CostLimitReached) for o in outcomes if isinstance(o, Exception))
    assert sum(D(r["charged_usd"]) for r in await rows(async_db_session, test_organization)) == 28


async def test_concurrent_reservations_on_the_api_connection(async_db_session, test_organization):
    """API の接続（既定は REPEATABLE READ）でも、鍵を待っている間に確定した予約を見落とさない"""
    engine = create_async_engine(async_db_session.bind.url, isolation_level="REPEATABLE READ", pool_size=12)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with engine.connect() as holder:
            # 全員が鍵を待つ形にしてから放す
            await holder.begin()
            await ai_spend._lock(holder, test_organization.id)
            guards = [AISpendGuard(factory, test_organization.id) for _ in range(10)]
            waiting = [asyncio.create_task(g.reserve(MODEL, D("4"))) for g in guards]
            await asyncio.sleep(0.7)
            await holder.rollback()
        outcomes = await asyncio.gather(*waiting, return_exceptions=True)
        assert sum(not isinstance(o, Exception) for o in outcomes) == 7, outcomes
    finally:
        await engine.dispose()


async def test_no_record_no_request(test_organization):
    def broken():
        raise OSError("db down")
    guard = AISpendGuard(broken, test_organization.id)
    with pytest.raises(CostLimitReached) as stop:
        await guard.reserve(MODEL, D("1"))
    assert stop.value.info["code"] == "E_AI_COST_RECORD"
    assert guard.page_failure()["error_code"] == "E_AI_COST_RECORD" and guard.stop_info() is None


# ---- 3. 実際に送る所（AnthropicService） ----

def png(size=(40, 20)):
    out = io.BytesIO()
    Image.new("RGB", size, "white").save(out, "PNG")
    return out.getvalue()


def stream(text='{"members": []}', output=20_000, final=True, stop="end_turn", final_usage=True):
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": 10_000, "output_tokens": 1}}},
              {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}]
    if final:
        delta = {"type": "message_delta", "delta": {"stop_reason": stop}}
        if final_usage:
            delta["usage"] = {"output_tokens": output}
        events += [delta, {"type": "message_stop"}]
    return httpx.Response(200, text="".join("data: " + json.dumps(e) + "\n\n" for e in events))


@pytest.fixture
def provider(monkeypatch):
    sent, responses = [], []
    original = httpx.AsyncClient

    def handle(request):
        sent.append(request)
        answer = responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr("src.services.anthropic_service.httpx.AsyncClient",
                        lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))

    async def no_wait(_seconds):
        return None
    monkeypatch.setattr("src.services.anthropic_service.asyncio.sleep", no_wait)
    monkeypatch.setattr(settings, "ANTHROPIC_MAX_OUTPUT_TOKENS", 64_000)  # 最大 3.2 米ドル + 入力
    return sent, responses


async def ask(guard, use_pro=True):
    service = AnthropicService(api_key="test-secret", model_pro=MODEL, model_flash="claude-sonnet-5-5")
    service.spend = guard
    return await service.analyze_with_prompt(png(), "system", "user", use_pro=use_pro)


@pytest.mark.parametrize("answers, expected_states, code", [
    ([stream()], ["estimated"], None),
    ([httpx.Response(429), stream()], ["released", "estimated"], None),
    ([httpx.Response(500)], ["released"], "E_AI_PARSE"),
    ([stream(stop="max_tokens")], ["estimated"], "E_AI_TRUNCATED"),
    ([stream(final=False)], ["unknown"], "E_AI_BLOCKED"),
    ([stream(final_usage=False)], ["unknown"], None),
    ([httpx.ReadTimeout("cut")], ["unknown"], "E_AI_PARSE"),
    ([httpx.ConnectError("no route")], ["released"], "E_AI_PARSE"),
    ([stream(text="not json")], ["estimated"], "E_AI_PARSE"),
])
async def test_every_request_is_recorded(guard, provider, async_db_session, test_organization,
                                         answers, expected_states, code):
    sent, responses = provider
    responses.extend(answers)
    result = await ask(guard)
    assert result.get("error_code") == code, result
    found = await rows(async_db_session, test_organization)
    assert [r["state"] for r in found] == expected_states and len(sent) == len(answers)
    if expected_states[-1] == "estimated":
        assert D(found[-1]["charged_usd"]) == D("1.1")
    if expected_states[-1] == "unknown":
        assert found[-1]["charged_usd"] == found[-1]["upper_bound_usd"]
    # 取り置きは、出力の上限いっぱい + 送る文字（最大の額は実額を下回らない）
    assert all(D(r["upper_bound_usd"]) > D("3.2") for r in found)
    stored = json.dumps(found, ensure_ascii=False)
    assert "test-secret" not in stored and "system" not in stored


async def test_over_the_limit_sends_nothing(guard, provider, async_db_session, test_organization, monkeypatch):
    sent, _responses = provider
    monkeypatch.setattr(settings, "AI_COST_LIMIT_REQUEST_USD", D("3"))
    result = await ask(guard)
    assert result["success"] is False and result["error_code"] == "E_AI_COST_LIMIT" and "1 回の要求" in result["error"]
    assert sent == [] and await rows(async_db_session, test_organization) == []


async def test_retries_count_one_by_one(guard, provider, monkeypatch):
    """混雑で送り直す時も、送る前に毎回確かめる"""
    sent, responses = provider
    responses.extend([httpx.Response(429), httpx.Response(529), stream()])
    assert (await ask(guard))["success"] is True and len(sent) == 3


def test_every_reading_of_the_product_has_the_guard():
    """AIVisionService を作る所には、必ず費用の番が付いている（付け忘れると上限なしで送る）"""
    root = Path(ai_spend.__file__).parents[1]
    made = [(path, text) for path in root.rglob("*.py")
            for text in [path.read_text(encoding="utf-8")] if re.search(r"(?<!class )AIVisionService\(", text)]
    assert {path.name for path, _ in made} == {"calculation_tasks.py", "import_pipeline_service.py", "member_schedules.py"}
    for path, text in made:
        assert len(re.findall(r"AIVisionService\(", text)) == len(re.findall(r"bind_spend\(ai\w*, spend\)", text)), path.name


def test_bind_spend_only_to_the_priced_provider(monkeypatch, guard):
    ai = AIVisionService(api_key="sk-ant-test")
    bind_spend(ai, guard)
    assert ai.gemini.spend is guard
    bind_spend(object(), guard)  # 試験の代役
    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    gemini = AIVisionService(api_key="AIza-test")
    bind_spend(gemini, guard)
    assert getattr(gemini.gemini, "spend", None) is None


# ---- 4. 頁と一括取込 ----

async def make_project(db, org, user, tmp_path, floors=2):
    project = Project(id=uuid4(), organization_id=org.id, name="費用の上限", created_by=user.id)
    made = [Floor(id=uuid4(), project_id=project.id, name=f"{n + 1}F", elevation=3.0 * n) for n in range(floors)]
    db.add(project)
    await db.flush()
    db.add_all(made)
    await db.flush()
    path = tmp_path / f"{uuid4()}.tif"
    frames = [Image.new("RGB", (12, 8), "white") for _ in range(6)]
    frames[0].save(path, format="TIFF", save_all=True, append_images=frames[1:])
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="plan.tif", mime="image/tiff",
                      size_bytes=path.stat().st_size, page_count=6, path=str(path))
    db.add(drawing)
    await db.commit()
    plain = SimpleNamespace(id=project.id), [SimpleNamespace(id=floor.id) for floor in made], SimpleNamespace(id=drawing.id)
    return plain


async def test_page_fails_when_only_the_recheck_was_stopped(
        guard, async_db_session, test_organization, test_user, tmp_path, monkeypatch):
    """部材が読めていても、その頁で 1 つでも要求を止めたら頁ごと失敗にする（読み直し・区画の確かめを黙って省かない）"""
    from src.services.import_pipeline_service import ImportPipelineService
    project, floors, drawing = await make_project(async_db_session, test_organization, test_user, tmp_path)

    # 実読取経路の前提を満たし、通信は下の FakeAI だけで処理する。
    from src.services.settings_service import SettingsService
    await SettingsService.set_secret(async_db_session, test_organization.id,
                                     "anthropic_api_key", "offline-test-only", test_user.id)

    class FakeAI:
        gemini = None

        def __init__(self, **_kwargs):
            pass

        async def extract_anchor_layout(self, *_args, **_kwargs):
            await spend(guard, "4")
            with pytest.raises(CostLimitReached):
                await guard.reserve(MODEL, D("4.5"))  # 読み直しだけが止まる
            return AIVisionService.mock_extraction(None)

    monkeypatch.setattr("src.services.import_pipeline_service.AIVisionService", FakeAI)
    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session, project_id=project.id, image_data=png((200, 100)), floor_id=floors[0].id,
        drawing_id=drawing.id, spend=guard, run_calculation=False)
    assert result["status"] == "FAILED" and result["error_code"] == "E_AI_COST_LIMIT"
    assert result["cost_limit"]["pages"] == [{"page": 1, "role": "FLOOR_PLAN", "floor_id": str(floors[0].id)}]
    assert (await async_db_session.execute(select(Member.id).where(Member.floor_id == floors[0].id))).first() is None


def stub_batch(monkeypatch, guard, calls, stop_at=frozenset(), amount="4"):
    from src.services import plan_vertical_members
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.import_pipeline_service import ImportPipelineService
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    async def pipeline(*, db, page, floor_id, mode, spend, **_kwargs):
        calls.append((page, str(floor_id), mode))
        spend.start_page(page)
        try:
            attempt = await spend.reserve(MODEL, D("99") if page in stop_at else D(amount))
            await attempt.unknown()
        except CostLimitReached:
            return {"status": "FAILED", **spend.page_failure()}
        return {"status": "SUCCESS", "extracted_count": 3, "warnings": []}

    async def calc(_db, _project_id):
        return {"status": "ok"}

    async def none(_db, _project_id):
        return None
    monkeypatch.setattr(ImportPipelineService, "run_import_pipeline", staticmethod(pipeline))
    monkeypatch.setattr(SpatialCalculationServiceV2, "run_full_pipeline", staticmethod(calc))
    monkeypatch.setattr(plan_vertical_members, "suggest_for_project", none)
    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(lambda content, page=1: (b"", "image/png", {})))


class ScheduleAI:
    """断面リストの読取は、費用の番を通して上限で断られた形を返す"""

    def __init__(self, guard, amount="99"):
        self.guard, self.amount = guard, amount

    async def extract_member_schedule(self, *_args, **_kwargs):
        try:
            await self.guard.reserve(MODEL, D(self.amount))
        except CostLimitReached as exc:
            return {"success": False, "error_code": exc.info["code"], "error": str(exc), "schedules": []}


async def run_batch(db, guard, project, floors, drawing, pages, mode="replace", replaced=None, schedule="99"):
    from src.services.batch_import_service import BatchImportService
    from src.services.task_progress import NullProgressReporter
    return await BatchImportService.run(
        db=db, ai=ScheduleAI(guard, schedule), content=b"", project_id=project.id, default_floor_id=floors[0].id,
        drawing_id=drawing.id, mode=mode, pages_plan=pages, reporter=NullProgressReporter(),
        spend=guard, already_replaced_floors=replaced)


def plans(*pairs):
    return [{"page": page, "role": "FLOOR_PLAN", "floor_id": str(floor.id)} for page, floor in pairs]


async def stopped_task(db, org, project, outcome):
    task = BackgroundTask(id=uuid4(), organization_id=org.id, name=f"ai-import-batch-{project.id}",
                          status=TaskStatus[outcome["task_status"]], result=json.loads(json.dumps(outcome["result"])))
    db.add(task)
    await db.commit()
    return SimpleNamespace(id=task.id)


async def test_stopped_import_can_be_continued_from_the_stopped_pages(
        client, guard, async_db_session, test_organization, test_user, tmp_path, monkeypatch):
    project, floors, drawing = await make_project(async_db_session, test_organization, test_user, tmp_path)
    calls: list = []
    stub_batch(monkeypatch, guard, calls, stop_at={3, 4})
    pages = plans((2, floors[0]), (3, floors[0]), (4, floors[1]))
    outcome = await run_batch(async_db_session, guard, project, floors, drawing, pages)
    assert calls == [(2, str(floors[0].id), "replace"), (3, str(floors[0].id), "append"), (4, str(floors[1].id), "replace")]
    assert [p["status"] for p in outcome["result"]["pages"]] == ["done", "failed", "failed"]
    assert [p.get("stop_reason") for p in outcome["result"]["pages"]] == [None, "cost_limit", "cost_limit"]
    stop = outcome["result"]["cost_limit"]
    assert stop["pages"] == pages[1:] and stop["replaced_floors"] == [str(floors[0].id)]
    assert list(stop["floor_members"]) == [str(floors[1].id)] and stop["floor_members"][str(floors[1].id)].startswith("0:")
    assert stop["run_id"] == guard.run_id and stop["limits"] == ["request"] and "上限で止めました" in outcome["result"]["message"]
    task = await stopped_task(async_db_session, test_organization, project, outcome)

    member = User(id=uuid4(), organization_id=test_organization.id, email=f"m-{uuid4()}@test.com",
                  hashed_password="x", full_name="一般", role="member")
    async_db_session.add(member)
    await async_db_session.commit()
    member = SimpleNamespace(id=member.id, organization_id=member.organization_id, role="member")
    url = f"/api/projects/{project.id}/imports/{task.id}/continue"
    assert (await client.post(url, cookies=cookies(member))).status_code == 403
    readiness = (await client.get(f"/api/projects/{project.id}/readiness", cookies=cookies(test_user))).json()
    action = readiness["next_action"]
    assert action["key"] == "continue_import" and action["task_id"] == str(task.id) and "（2頁）" in action["label_ja"]

    with patch("src.tasks.calculation_tasks.import_ai_batch_task") as queued:
        res = await client.post(url, cookies=cookies(test_user))
        assert res.status_code == 202, res.text
        args = queued.apply_async.call_args.kwargs["args"]
        assert args[2] == str(drawing.id) and args[3] == "replace" and args[4] == pages[1:]
        assert args[6] == {"replaced_floors": [str(floors[0].id)], "multiplier": 2, "run_id": guard.run_id}
        again = await client.post(url, cookies=cookies(test_user))
        assert again.status_code == 409
    grants = await rows(async_db_session, test_organization, f"ai-spend-grant-{test_organization.id}")
    assert grants == [{"kind": "ai_spend_grant", "user_id": str(test_user.id), "day_extra_usd": "0",
                       "project_id": str(project.id), "stopped_task_id": str(task.id),
                       "continued_task_id": res.json()["task_id"], "limits": ["request"], "multiplier": 2,
                       "added_usd": {"request": "4"}}]
    # 続きが走る: 置き換え済みの階は足し、済んだ頁は読まない
    calls.clear()
    stub_batch(monkeypatch, guard, calls)
    second = AISpendGuard(guard._session_factory, test_organization.id, run_id=args[6]["run_id"],
                          multiplier=args[6]["multiplier"])
    done = await run_batch(async_db_session, second, project, floors, drawing, args[4],
                           mode=args[3], replaced=set(args[6]["replaced_floors"]))
    assert calls == [(3, str(floors[0].id), "append"), (4, str(floors[1].id), "replace")]
    assert done["result"]["cost_limit"] is None and done["result"]["status"] == "success"


async def test_multiplier_raises_the_inner_limits_once(factory, test_organization):
    guard = AISpendGuard(factory, test_organization.id, multiplier=2)
    await spend(guard, "8", page=1)
    guard.start_page(2)
    with pytest.raises(CostLimitReached):
        await guard.reserve(MODEL, D("8.01"))


async def test_day_stop_extends_the_day_and_schedule_pages_continue_too(
        client, guard, factory, async_db_session, test_organization, test_user, tmp_path, monkeypatch):
    project, floors, drawing = await make_project(async_db_session, test_organization, test_user, tmp_path)
    for _ in range(7):
        await spend(AISpendGuard(factory, test_organization.id), "4", page=1)
    calls: list = []
    stub_batch(monkeypatch, guard, calls)
    outcome = await run_batch(async_db_session, guard, project, floors, drawing,
                              [{"page": 1, "role": "SCHEDULE", "floor_id": None}, *plans((2, floors[0]))], schedule="3")
    stop = outcome["result"]["cost_limit"]
    # 断面リストを止めたら、伏図も読まない（寸法の無いまま入れると、後から断面が埋まらない）
    assert outcome["task_status"] == "FAILED" and calls == []
    assert [p["stop_reason"] for p in outcome["result"]["pages"]] == ["cost_limit", "cost_limit"]
    assert stop["limit"] == "org_day" and [p["page"] for p in stop["pages"]] == [1, 2]
    task = await stopped_task(async_db_session, test_organization, project, outcome)
    with patch("src.tasks.calculation_tasks.import_ai_batch_task") as queued:
        res = await client.post(f"/api/projects/{project.id}/imports/{task.id}/continue", cookies=cookies(test_user))
        assert res.status_code == 202, res.text
        assert queued.apply_async.call_args.kwargs["args"][6]["multiplier"] == 1
        # 依頼を出せずに押し直しても、今日の上限は 1 回分しか増えない
        new_task = await async_db_session.get(BackgroundTask, UUID(res.json()["task_id"]))
        new_task.status, new_task.result = TaskStatus.FAILED, {"error_code": "E_TASK_DISPATCH", "status": "failed"}
        await async_db_session.commit()
        assert (await client.post(f"/api/projects/{project.id}/imports/{task.id}/continue",
                                  cookies=cookies(test_user))).status_code == 202
    late = AISpendGuard(factory, test_organization.id)
    await spend(late, "4", page=1)  # 28 + 4 は、増やす前の 30 では入らない
    await async_db_session.rollback()
    summary = (await client.get("/api/admin/ai-cost", cookies=cookies(test_user))).json()
    assert summary["today_limit_usd"] == 60 and summary["today_usd"] == 32
    # 増やした分は今日だけ
    await async_db_session.execute(update(BackgroundTask).where(
        BackgroundTask.name.like("ai-spend%")).values(created_at=ai_spend.day_start() - timedelta(seconds=1)))
    await async_db_session.commit()
    summary = (await client.get("/api/admin/ai-cost", cookies=cookies(test_user))).json()
    assert summary["today_limit_usd"] == 30 and summary["today_usd"] == 0


async def test_continue_refuses_when_the_project_moved_on(
        client, guard, async_db_session, test_organization, test_user, tmp_path, monkeypatch):
    project, floors, drawing = await make_project(async_db_session, test_organization, test_user, tmp_path)
    stub_batch(monkeypatch, guard, [], stop_at={4})
    outcome = await run_batch(async_db_session, guard, project, floors, drawing, plans((2, floors[0]), (4, floors[1])))
    task = await stopped_task(async_db_session, test_organization, project, outcome)
    url = f"/api/projects/{project.id}/imports/{task.id}/continue"

    async def offered():
        body = (await client.get(f"/api/projects/{project.id}/readiness", cookies=cookies(test_user))).json()
        return next(i for i in body["items"] if i["key"] == "drawing_stored")["cost_stop"]
    assert (await offered())["pages"] == [4]
    # 止めた後に人がまだ読んでいない階へ足した部材を、置き換えで消さない
    async_db_session.add(Member(id=uuid4(), floor_id=floors[1].id, type="COLUMN", name="手入力"))
    await async_db_session.commit()
    with patch("src.tasks.calculation_tasks.import_ai_batch_task") as queued:
        res = await client.post(url, cookies=cookies(test_user))
        assert res.status_code == 409 and "部材が変わって" in res.json()["error"]["message"]
        assert not queued.apply_async.called
    assert await offered() is None  # 続けられない物は、案内にも出さない
    await async_db_session.execute(update(Member).where(Member.floor_id == floors[1].id).values(is_deleted=True))
    later = BackgroundTask(id=uuid4(), organization_id=test_organization.id, name=f"ai-import-{project.id}",
                           status=TaskStatus.COMPLETED, result={"status": "success"},
                           created_at=datetime.now(timezone.utc) + timedelta(seconds=5))
    later_id = later.id
    async_db_session.add(later)
    await async_db_session.commit()
    res = await client.post(url, cookies=cookies(test_user))
    assert res.status_code == 409 and "別の取込" in res.json()["error"]["message"]
    assert await offered() is None
    # 承認済みの案件・他の組織の取込・止めていない取込
    other = User(id=uuid4(), organization_id=(await _other_org(async_db_session)).id, email=f"o-{uuid4()}@test.com",
                 hashed_password="x", full_name="他社", role="owner")
    async_db_session.add(other)
    await async_db_session.commit()
    other = SimpleNamespace(id=other.id, organization_id=other.organization_id, role="owner")
    assert (await client.post(url, cookies=cookies(other))).status_code == 404
    assert (await client.post(f"/api/projects/{project.id}/imports/{later_id}/continue",
                              cookies=cookies(test_user))).status_code == 404


async def _other_org(db):
    org = Organization(id=uuid4(), name="別の会社", slug=f"other-{uuid4()}")
    db.add(org)
    await db.commit()
    return org


async def test_failed_dispatch_can_be_retried(
        client, guard, async_db_session, test_organization, test_user, tmp_path, monkeypatch):
    project, floors, drawing = await make_project(async_db_session, test_organization, test_user, tmp_path)
    stub_batch(monkeypatch, guard, [], stop_at={4})
    outcome = await run_batch(async_db_session, guard, project, floors, drawing, plans((4, floors[1])))
    task = await stopped_task(async_db_session, test_organization, project, outcome)
    url = f"/api/projects/{project.id}/imports/{task.id}/continue"
    with patch("src.tasks.calculation_tasks.import_ai_batch_task") as queued:
        queued.apply_async.side_effect = RuntimeError("broker down")
        assert (await client.post(url, cookies=cookies(test_user))).status_code == 503
        readiness = (await client.get(f"/api/projects/{project.id}/readiness", cookies=cookies(test_user))).json()
        assert readiness["next_action"]["key"] == "continue_import"
        queued.apply_async.side_effect = None
        assert (await client.post(url, cookies=cookies(test_user))).status_code == 202


@pytest.mark.parametrize("result, again", [
    ({"status": "failed", "pages": [{"page": 4, "status": "failed"}]}, 202),
    ({"status": "cancelled", "data_may_be_partial": False}, 202),
    # 部材を残したかもしれない終わり方は、続きを使ったとみなす（同じ頁を二重に入れない）
    ({"status": "cancelled", "data_may_be_partial": True}, 409),
    ({"status": "failed", "progress": 0}, 409),
    ({"status": "warning", "pages": [{"page": 4, "status": "done"}]}, 409),
])
async def test_a_continuation_that_left_nothing_can_be_retried(
        client, guard, async_db_session, test_organization, test_user, tmp_path, monkeypatch, result, again):
    project, floors, drawing = await make_project(async_db_session, test_organization, test_user, tmp_path)
    stub_batch(monkeypatch, guard, [], stop_at={4})
    outcome = await run_batch(async_db_session, guard, project, floors, drawing, plans((4, floors[1])))
    task = await stopped_task(async_db_session, test_organization, project, outcome)
    url = f"/api/projects/{project.id}/imports/{task.id}/continue"
    with patch("src.tasks.calculation_tasks.import_ai_batch_task"):
        first = await client.post(url, cookies=cookies(test_user))
        child = await async_db_session.get(BackgroundTask, UUID(first.json()["task_id"]))
        assert (await client.post(url, cookies=cookies(test_user))).status_code == 409  # 動いている間
        child.status, child.result = (TaskStatus.COMPLETED if result["status"] == "warning" else TaskStatus.FAILED), result
        await async_db_session.commit()
        assert (await client.post(url, cookies=cookies(test_user))).status_code == again


async def test_every_stopped_limit_is_raised(guard, async_db_session, test_organization, test_user, tmp_path, client):
    """頁の上限と 1 日の上限の両方で止めた取込は、両方を増やす（片方だけだと、続けてもまた同じ所で止まる）"""
    from src.services.import_resume import stopped_import
    project, floors, drawing = await make_project(async_db_session, test_organization, test_user, tmp_path)
    info = {"limit_name": "x", "limit_usd": "1", "used_usd": "1"}
    stop = await stopped_import(async_db_session, guard, drawing_id=drawing.id, mode="append", default_floor_id=floors[0].id,
                                pages=plans((2, floors[0])), stops=[{**info, "limit": "org_day"}, {**info, "limit": "page"}])
    assert stop["limit"] == "org_day" and stop["limits"] == ["page", "org_day"] and stop["floor_members"] == {}
    task = await stopped_task(async_db_session, test_organization, project, {
        "task_status": "FAILED", "result": {"status": "failed", "cost_limit": stop}})
    with patch("src.tasks.calculation_tasks.import_ai_batch_task") as queued:
        res = await client.post(f"/api/projects/{project.id}/imports/{task.id}/continue", cookies=cookies(test_user))
        assert res.status_code == 202, res.text
        assert queued.apply_async.call_args.kwargs["args"][6]["multiplier"] == 2
    [grant] = await rows(async_db_session, test_organization, f"ai-spend-grant-{test_organization.id}")
    assert grant["day_extra_usd"] == "30" and grant["added_usd"] == {"page": "10"}


async def test_worker_passes_the_resume_to_the_guard(
        async_db_session, test_organization, test_user, tmp_path, monkeypatch):
    """処理担当の依頼（import_ai_batch）が、続きの倍率・取込の番号・置き換え済みの階を、費用の番と読取へ渡す"""
    from src.services.batch_import_service import BatchImportService
    from src.services.settings_service import SettingsService
    from src.tasks.calculation_tasks import import_ai_batch_task
    project, floors, drawing = await make_project(async_db_session, test_organization, test_user, tmp_path)
    task = BackgroundTask(id=uuid4(), organization_id=test_organization.id, name=f"ai-import-batch-{project.id}",
                          status=TaskStatus.PENDING, result={})
    await SettingsService.set_secret(async_db_session, test_organization.id,
                                     "anthropic_api_key", "offline-test-only", test_user.id)
    async_db_session.add(task)
    await async_db_session.commit()
    seen: dict = {}

    async def run(**kwargs):
        seen.update(kwargs)
        await spend(kwargs["spend"], "7", page=1)  # 倍率 2 でだけ入る額
        return {"task_status": "COMPLETED", "result": {"status": "success"}}

    monkeypatch.setattr(BatchImportService, "run", staticmethod(run))
    monkeypatch.setattr(settings, "DATABASE_URL", async_db_session.bind.url.render_as_string(
        hide_password=False).replace("+asyncpg", ""))
    run_id = str(uuid4())
    await asyncio.to_thread(import_ai_batch_task.run, str(project.id), str(floors[0].id), str(drawing.id), "replace",
                            plans((1, floors[0])), str(task.id),
                            {"replaced_floors": [str(floors[0].id)], "multiplier": 2, "run_id": run_id})
    assert seen["already_replaced_floors"] == {str(floors[0].id)}
    assert seen["spend"].run_id == run_id and seen["spend"].multiplier == 2
    assert seen["ai"].gemini.spend is seen["spend"]
    [row] = await rows(async_db_session, test_organization)
    assert row["run_id"] == run_id and row["project_id"] == str(project.id) and row["charged_usd"] == "7"


async def test_project_with_members_keeps_its_next_action(
        client, guard, async_db_session, test_organization, test_user, tmp_path, monkeypatch):
    """部材が入っている案件では、次の一手を押しのけず、続きの目印だけを出す"""
    project, floors, drawing = await make_project(async_db_session, test_organization, test_user, tmp_path)
    stub_batch(monkeypatch, guard, [], stop_at={4})
    outcome = await run_batch(async_db_session, guard, project, floors, drawing, plans((2, floors[0]), (4, floors[1])))
    task = await stopped_task(async_db_session, test_organization, project, outcome)
    async_db_session.add(Member(id=uuid4(), floor_id=floors[0].id, type="COLUMN", name="C1", width=0.5, depth=0.5, height=3.0))
    await async_db_session.commit()
    body = (await client.get(f"/api/projects/{project.id}/readiness", cookies=cookies(test_user))).json()
    assert body["next_action"]["key"] != "continue_import"
    stored = next(i for i in body["items"] if i["key"] == "drawing_stored")
    assert stored["cost_stop"] == {"task_id": str(task.id), "drawing_id": str(drawing.id), "pages": [4], "schedule": False, "limit": "request",
                                   "limit_name": "1 回の要求", "limit_usd": "4", "used_usd": "0"}


async def test_deleting_the_project_keeps_the_spending(
        client, factory, async_db_session, test_organization, test_user, tmp_path):
    project, _floors, _drawing = await make_project(async_db_session, test_organization, test_user, tmp_path)
    await spend(AISpendGuard(factory, test_organization.id, project_id=project.id), "4", page=1)
    assert (await client.delete(f"/api/projects/{project.id}", cookies=cookies(test_user))).status_code == 200
    assert len(await rows(async_db_session, test_organization)) == 1


# ---- 5. 管理画面の API ----

async def test_admin_limits(client, factory, async_db_session, test_organization, test_user):
    member = User(id=uuid4(), organization_id=test_organization.id, email=f"m-{uuid4()}@test.com",
                  hashed_password="x", full_name="一般", role="member")
    async_db_session.add(member)
    await async_db_session.commit()
    member = SimpleNamespace(id=member.id, organization_id=member.organization_id, role="member")
    for method, url in (("GET", "/api/admin/ai-cost"), ("PUT", "/api/admin/ai-cost/limits"),
                        ("POST", "/api/admin/ai-cost/extend-today")):
        res = await client.request(method, url, cookies=cookies(member), **({"json": {}} if method == "PUT" else {}))
        assert res.status_code == 403, url
    start = (await client.get("/api/admin/ai-cost", cookies=cookies(test_user))).json()
    assert start["limits"] == {"request": 4, "page": 10, "import": 20, "org_day": 30} and start["overrides"] == {}
    for bad in ({"page": "0"}, {"page": "abc"}, {"org_day": "10000.01"}, {"page": "1.005"}, {"page": True}, {"page": [12]}, {"page": "NaN"},
                {"page": "3"}, {"import": "31"}):  # 最後の 2 つは、段の順が逆になる
        res = await client.put("/api/admin/ai-cost/limits", json=bad, cookies=cookies(test_user))
        assert res.status_code in (400, 422), bad
    saved = await client.put("/api/admin/ai-cost/limits", json={"page": "12.5", "import": ""}, cookies=cookies(test_user))
    assert saved.status_code == 200 and saved.json()["overrides"] == {"page": 12.5} and saved.json()["limits"]["page"] == 12.5
    guard = AISpendGuard(factory, test_organization.id)
    for amount in ("4", "4", "4"):
        await spend(guard, amount) if guard.page else await spend(guard, amount, page=1)
    extended = (await client.post("/api/admin/ai-cost/extend-today", cookies=cookies(test_user))).json()
    assert extended["today_limit_usd"] == 60 and extended["today_extension_usd"] == 30 and extended["month_requests"] == 3
    assert extended["month_unconfirmed_requests"] == 3 and extended["today_usd"] == 12
    back = await client.put("/api/admin/ai-cost/limits", json={}, cookies=cookies(test_user))
    assert back.json()["overrides"] == {} and back.json()["limits"]["page"] == 10


async def test_unreadable_override_is_reported_and_counts_at_the_default(
        client, async_db_session, test_organization, test_user):
    from src.db.models import OrganizationSetting
    async_db_session.add(OrganizationSetting(organization_id=test_organization.id, key=ai_spend.SETTING_KEY,
                                             value_encrypted="broken"))
    await async_db_session.commit()
    body = (await client.get("/api/admin/ai-cost", cookies=cookies(test_user))).json()
    assert body["overrides_unreadable"] is True and body["limits"]["page"] == 10


async def test_normal_import_stays_under_the_shipped_defaults():
    """出荷時の既定は、実測（1 要求 3.3・1 頁 3.4・岐阜 1 回 22.2 米ドル）の取込を止めない"""
    fresh = type(settings)(_env_file=None)
    request, page, whole, day = (fresh.AI_COST_LIMIT_REQUEST_USD, fresh.AI_COST_LIMIT_PAGE_USD,
                                 fresh.AI_COST_LIMIT_IMPORT_USD, fresh.AI_COST_LIMIT_ORG_DAY_USD)
    assert (request, page, whole, day) == (D(12), D(25), D(70), D(100))
    # 8000×8000 の画像・文字の候補の上限（2,000 語・約 300KB の JSON）・出力の上限いっぱいでも、1 要求の上限に入る
    largest = ai_spend.request_upper_bound(MODEL, text_bytes=340_000, image_size=(8000, 8000),
                                           max_output_tokens=fresh.ANTHROPIC_MAX_OUTPUT_TOKENS)
    assert largest <= request
    # 出力の上限で切れた 1 回（約 7.1）の後、通り芯（0.2）と符号の一覧 2 つ（並べて 1 つ 約 7）での読み直しまで、1 頁に入る
    labels = ai_spend.request_upper_bound(MODEL, text_bytes=15_000, image_size=(6622, 4677),
                                          max_output_tokens=fresh.ANTHROPIC_MAX_OUTPUT_TOKENS)
    assert D("7.1") + D("0.2") + labels * 2 <= page
    # その 2 つが実額（1 つ 2.5）に下がった後、読み直しと区画の確かめも入る
    assert D("7.1") + D("0.2") + D("2.5") * 3 + labels <= page
    # 岐阜の 2 倍を読んだ後の要求も、1 日の中の 1 回の取込の残りも入る
    assert D("22.2") * 2 + largest <= whole and whole + largest <= day
