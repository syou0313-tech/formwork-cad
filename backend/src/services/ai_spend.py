"""通常の取込（頁の判定・断面リスト・伏図）の AI の費用の上限と、要求ごとの記録（2026-11-25・作業指示書 W2-b）。

段は 4 つ（設定 AI_COST_LIMIT_*・組織ごとに上書き可）: 1 要求 / 1 頁 / 1 回の取込 / 1 組織の 1 日（日本時間）。
- 送る前に「この要求で最大いくらになるか」（入力の上限＋出力の上限いっぱい）を予約し、応答の使用量で実額に置き換える。
  予約を足して上限を超える要求は送らない。だから、合計が上限を超えることはない。結果が分からない要求
  （通信の途中で切れた等）は、最大の額のまま数える（課金されたかもしれないため）。
- 費用の計算・単価の形は既にある ai_usage_budget をそのまま使う。persistent_ai_budget の台帳（ai_budgets）は、
  取込の会話（import_sessions）か試読の行を必ず要り、外部キーが RESTRICT のため案件の削除を止めてしまう。移行なしでは
  通常の取込に使えないので、記録は組織の処理の記録（background_tasks・案件を消しても残る）に 1 要求 1 行で書く。
- 進捗と同じく、業務の取引とは別のセッションで即時に確定する（途中で失敗しても、使った費用は消えない）。
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4

from sqlalchemy import literal, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import SQLAlchemyError

from src.config import settings
from src.core.error_codes import user_message
from src.db.models import BackgroundTask, TaskStatus
from src.services.ai_usage_budget import RateManifest, Usage, rated_cost

logger = logging.getLogger(__name__)

ERROR_CODE = "E_AI_COST_LIMIT"
RECORD_ERROR_CODE = "E_AI_COST_RECORD"
SETTING_KEY = "ai_cost_limits"
JST = timezone(timedelta(hours=9))

# 上限の段（内側から）。名前は画面と記録に出る
LIMIT_NAMES = {"request": "1 回の要求", "page": "1 頁", "import": "1 回の取込", "org_day": "1 日（会社全体）"}

# 公式の料金の頁（2026-11-24 に確かめた・米ドル／100 万トークン）。表に無いモデルは、表の一番高い単価で数える
RATE_VERSION = "official-2026-11-24"


def _rate(model: str, input_usd: str, output_usd: str) -> RateManifest:
    # 要求の中でキャッシュは使っていないが、使われた時に「単価が無い」で止まらないよう、公式の倍率（書き 1.25・読み 0.1）を置く
    price = Decimal(input_usd)
    return RateManifest(RATE_VERSION, model, price, Decimal(output_usd),
                        cache_creation_usd_per_million=price * Decimal("1.25"),
                        cache_read_usd_per_million=price * Decimal("0.1"))


RATES = {rate.model: rate for rate in (
    _rate("claude-fable-5-1", "10", "50"), _rate("claude-fable-5-2", "8", "40"),
    _rate("claude-opus-5-5", "4", "20"), _rate("claude-sonnet-5-5", "2", "10"),
    _rate("claude-haiku-5-5", "0.1", "0.5"))}


def rate_for(model: str) -> RateManifest:
    known = RATES.get(model)
    if known is not None:
        return known
    highest = max(RATES.values(), key=lambda rate: rate.output_usd_per_million)
    return _rate(model, str(highest.input_usd_per_million), str(highest.output_usd_per_million))


def request_upper_bound(model: str, *, text_bytes: int, image_size: tuple[int, int] | None,
                        max_output_tokens: int) -> Decimal:
    """1 要求の最大の費用。文字は 1 バイト 1 トークン（必ずこれ以下）、画像は 750 画素 1 トークン（縮めない大きさ）。
    画素の分からない資料（PDF のまま送る等）は 20 万トークンと見る。"""
    image_tokens = math.ceil(image_size[0] * image_size[1] / 750) if image_size else 200_000
    return rated_cost(Usage(text_bytes + image_tokens, max_output_tokens), rate_for(model))


def parse_limit(value) -> Decimal:
    """上限の値（米ドル）。0 より大きく 1 万以下・小数 2 桁まで"""
    if isinstance(value, bool):
        raise ValueError("上限は数で入力してください")
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("上限は数で入力してください") from exc
    if not amount.is_finite() or not 0 < amount <= 10000 or amount != round(amount, 2):
        raise ValueError("上限は 0.01〜10,000 米ドル（小数 2 桁まで）で入力してください")
    return amount


def default_limits() -> dict[str, Decimal]:
    return {"request": settings.AI_COST_LIMIT_REQUEST_USD, "page": settings.AI_COST_LIMIT_PAGE_USD,
            "import": settings.AI_COST_LIMIT_IMPORT_USD, "org_day": settings.AI_COST_LIMIT_ORG_DAY_USD}


async def organization_limits(db, organization_id: UUID) -> tuple[dict[str, Decimal], dict[str, Decimal], bool]:
    """(効いている上限, 会社が変えた分, 変えた値を読めないか)。読めない時は既定に戻し、そのことを返す（黙って変えない）"""
    from src.core.crypto import decrypt_secret
    from src.db.models import OrganizationSetting

    row = (await db.execute(select(OrganizationSetting.value_encrypted).where(
        OrganizationSetting.organization_id == organization_id, OrganizationSetting.key == SETTING_KEY))).scalar_one_or_none()
    limits = default_limits()
    if row is None:
        return limits, {}, False
    try:
        saved = json.loads(decrypt_secret(row) or "")
        overrides = {key: parse_limit(saved[key]) for key in LIMIT_NAMES if saved.get(key) is not None}
    except (ValueError, TypeError, AttributeError):
        logger.warning("組織の AI の費用の上限を読めないため、既定で数える: organization=%s", organization_id)
        return limits, {}, True
    return {**limits, **overrides}, overrides, False


def day_start(now: datetime | None = None) -> datetime:
    now = (now or datetime.now(timezone.utc)).astimezone(JST)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _ledger_name(organization_id: UUID) -> str:
    return f"ai-spend-{organization_id}"


def _grant_name(organization_id: UUID) -> str:
    return f"ai-spend-grant-{organization_id}"


def _money(value: Decimal) -> str:
    return format(value.normalize(), "f")


def usd(value: Decimal) -> str:
    """画面に出す金額（切り上げ・小数 2 桁）"""
    return format((value * 100).to_integral_value(rounding="ROUND_CEILING") / 100, "f")


async def _lock(db, organization_id: UUID) -> None:
    """同じ組織の予約を 1 つずつにする（処理担当が 2 つ同時に読んでも、合計が上限を超えない）"""
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                     {"key": _ledger_name(organization_id)})


_CHARGED = "coalesce((result->>'charged_usd')::numeric, 0)"


async def _totals(db, organization_id: UUID, run_id: str, page: int | None, start: datetime) -> dict[str, Decimal]:
    row = (await db.execute(text(f"""
        SELECT coalesce(sum({_CHARGED}) FILTER (WHERE result->>'run_id' = :run
                        AND result->>'page' IS NOT DISTINCT FROM :page), 0) AS page,
               coalesce(sum({_CHARGED}) FILTER (WHERE result->>'run_id' = :run), 0) AS import,
               coalesce(sum({_CHARGED}) FILTER (WHERE created_at >= :start), 0) AS org_day
        FROM background_tasks
        WHERE organization_id = :org AND name = :name
          AND (created_at >= :start OR result->>'run_id' = :run)
    """), {"run": run_id, "page": None if page is None else str(page), "start": start,
           "org": organization_id, "name": _ledger_name(organization_id)})).one()
    return {"page": row.page, "import": getattr(row, "import"), "org_day": row.org_day}


async def day_extension(db, organization_id: UUID, start: datetime) -> Decimal:
    """今日、管理者が増やした 1 日の上限の合計"""
    return (await db.execute(text("""
        SELECT coalesce(sum((result->>'day_extra_usd')::numeric), 0) FROM background_tasks
        WHERE organization_id = :org AND name = :name AND created_at >= :start
    """), {"org": organization_id, "name": _grant_name(organization_id), "start": start})).scalar_one()


async def grant(db, organization_id: UUID, *, user_id: UUID, day_extra_usd: Decimal = Decimal(0),
                detail: dict | None = None) -> UUID:
    """管理者が上限を増やした記録（誰が・いつ・どの段を・いくら）。確定は呼び出し側"""
    row = BackgroundTask(id=uuid4(), organization_id=organization_id, name=_grant_name(organization_id),
                         status=TaskStatus.COMPLETED,
                         result={"kind": "ai_spend_grant", "user_id": str(user_id),
                                 "day_extra_usd": _money(day_extra_usd), **(detail or {})})
    db.add(row)
    await db.flush()
    return row.id


async def day_extended_for(db, organization_id: UUID, stopped_task_id: UUID) -> bool:
    """この取込の続きのために、今日の上限をもう増やしたか（依頼を出せずに押し直した時、二重に増やさない）"""
    return (await db.execute(text("""
        SELECT count(*) FROM background_tasks
        WHERE organization_id = :org AND name = :name AND created_at >= :start
          AND result->>'stopped_task_id' = :task AND (result->>'day_extra_usd')::numeric > 0
    """), {"org": organization_id, "name": _grant_name(organization_id), "start": day_start(),
           "task": str(stopped_task_id)})).scalar_one() > 0


async def extend_day(db, organization_id: UUID, *, user_id: UUID, detail: dict | None = None) -> Decimal:
    """今日の上限を、1 日の上限 1 回分増やす。増やした額を返す"""
    limits, _, _ = await organization_limits(db, organization_id)
    await grant(db, organization_id, user_id=user_id, day_extra_usd=limits["org_day"], detail=detail)
    return limits["org_day"]


async def summary(db, organization_id: UUID) -> dict:
    """管理画面に出す、会社の AI の費用と上限（費用は使用量 × 定価の計算値。請求書の額ではない）"""
    start = day_start()
    month = start.replace(day=1)
    limits, overrides, unreadable = await organization_limits(db, organization_id)
    row = (await db.execute(text(f"""
        SELECT coalesce(sum({_CHARGED}) FILTER (WHERE created_at >= :start), 0) AS today,
               coalesce(sum({_CHARGED}) FILTER (WHERE created_at >= :month), 0) AS month,
               count(*) FILTER (WHERE created_at >= :month) AS requests,
               count(*) FILTER (WHERE created_at >= :month AND result->>'state' IN ('reserved', 'unknown')) AS held
        FROM background_tasks
        WHERE organization_id = :org AND name = :name AND created_at >= :month
    """), {"start": start, "month": month, "org": organization_id, "name": _ledger_name(organization_id)})).one()
    extension = await day_extension(db, organization_id, start)
    return {
        "enforced": settings.AI_PROVIDER == "anthropic",
        "today_usd": float(row.today), "month_usd": float(row.month),
        "month_requests": row.requests, "month_unconfirmed_requests": row.held,
        "today_limit_usd": float(limits["org_day"] + extension), "today_extension_usd": float(extension),
        "limits": {key: float(value) for key, value in limits.items()},
        "defaults": {key: float(value) for key, value in default_limits().items()},
        "overrides": {key: float(value) for key, value in overrides.items()},
        "names": LIMIT_NAMES, "overrides_unreadable": unreadable,
    }


class CostLimitReached(RuntimeError):
    """上限に達するので送らない。ValueError ではない（応答の解釈の失敗と混ぜない）"""

    def __init__(self, info: dict):
        self.info = info
        super().__init__(info["message"])


class CostRecordFailed(CostLimitReached):
    """費用を記録できないので送らない（記録なしで課金しない）"""


class _Attempt:
    """送った 1 要求。settle（使用量が分かった）か release（課金されない断り）が無ければ、最大の額のまま残る"""

    def __init__(self, guard: "AISpendGuard", row_id: UUID, bound: Decimal, model: str):
        self._guard, self._row_id, self._bound, self._model = guard, row_id, bound, model
        self.closed = False

    async def settle(self, usage: dict) -> None:
        try:
            parsed = Usage(**usage)
            amount = rated_cost(parsed, rate_for(self._model))
        except (TypeError, ValueError):
            return  # 使用量が欠けている。最大の額のまま残す
        await self._close("overrun" if amount > self._bound else "estimated", amount, usage=asdict(parsed))

    async def release(self) -> None:
        await self._close("released", Decimal(0))

    async def unknown(self) -> None:
        await self._close("unknown", self._bound)

    async def _close(self, state: str, charged: Decimal, usage: dict | None = None) -> None:
        if self.closed:
            return
        self.closed = True
        await self._guard._finish(self._row_id, self._bound, state, charged, usage)


class AISpendGuard:
    """1 回の取込（頁の判定・断面リスト 1 頁の読取も 1 回と数える）の費用の番。AnthropicService が送る前に聞く"""

    def __init__(self, session_factory, organization_id: UUID, *, project_id: UUID | None = None,
                 run_id: UUID | str | None = None, purpose: str = "import", multiplier: int = 1):
        self._session_factory = session_factory
        self.organization_id = organization_id
        self.project_id = project_id
        self.run_id = str(run_id or uuid4())
        self.purpose = purpose
        # 管理者が「続きを読み取る」を押した回数 + 1。要求・頁・取込の上限に掛ける（1 日の上限は、別に増やした分を足す）
        self.multiplier = max(1, int(multiplier))
        self.page: int | None = None
        self.refusal: dict | None = None
        self._in_flight: dict[UUID, Decimal] = {}
        self._changed = asyncio.Condition()

    def start_page(self, page: int | None) -> None:
        """頁の始まり。前の頁が上限で止まったことは、この頁に引き継がない（1 頁の上限は頁ごと）"""
        self.page = page
        self.refusal = None

    async def reserve(self, model: str, bound: Decimal) -> _Attempt:
        async with self._changed:
            while True:
                if self.refusal is not None:
                    # 止めた頁の残りの要求には費用をかけない（頁ごと読み直すことになる）
                    raise (CostRecordFailed if self.refusal["code"] == RECORD_ERROR_CODE else CostLimitReached)(self.refusal)
                try:
                    row_id, refused = await self._try(model, bound)
                except (SQLAlchemyError, OSError) as exc:
                    logger.exception("AI の費用の記録に失敗（要求は送らない）")
                    self.refusal = {"code": RECORD_ERROR_CODE, "message": user_message(RECORD_ERROR_CODE)}
                    raise CostRecordFailed(self.refusal) from exc
                if row_id is not None:
                    self._in_flight[row_id] = bound
                    return _Attempt(self, row_id, bound, model)
                # 同じ取込で送っている最中の要求は最大の額で数えている。終われば実額に下がるので、入るかもしれない間は待つ
                waiting = sum(self._in_flight.values(), Decimal(0))
                if waiting and refused["limit"] != "request" and refused["used"] - waiting + bound <= refused["cap"]:
                    await self._changed.wait()
                    continue
                self.refusal = self._refusal_info(refused)
                logger.warning("AI の費用の上限で要求を止めた: run=%s page=%s limit=%s used=%s bound=%s cap=%s",
                               self.run_id, self.page, refused["limit"], refused["used"], bound, refused["cap"])
                raise CostLimitReached(self.refusal)

    def _refusal_info(self, refused: dict) -> dict:
        info = {"code": ERROR_CODE, "limit": refused["limit"], "limit_name": LIMIT_NAMES[refused["limit"]],
                "limit_usd": usd(refused["cap"]), "used_usd": usd(refused["used"])}
        return {**info, "message": user_message(ERROR_CODE, name=info["limit_name"], limit=info["limit_usd"],
                                                used=info["used_usd"])}

    async def _try(self, model: str, bound: Decimal) -> tuple[UUID | None, dict]:
        async with self._session_factory() as db, db.begin():
            # 組織の鍵を待った後に、待っている間に確定した予約が見えなければならない（API の接続の既定は REPEATABLE READ で、
            # 待つ前の写しを見てしまう）
            await db.connection(execution_options={"isolation_level": "READ COMMITTED"})
            await _lock(db, self.organization_id)
            start = day_start()
            limits, _, _ = await organization_limits(db, self.organization_id)
            caps = {key: limits[key] * self.multiplier for key in ("request", "page", "import")}
            caps["org_day"] = limits["org_day"] + await day_extension(db, self.organization_id, start)
            used = {"request": Decimal(0),
                    **await _totals(db, self.organization_id, self.run_id, self.page, start)}
            for key in LIMIT_NAMES:
                if used[key] + bound > caps[key]:
                    return None, {"limit": key, "cap": caps[key], "used": used[key]}
            row_id = uuid4()
            db.add(BackgroundTask(
                id=row_id, organization_id=self.organization_id, name=_ledger_name(self.organization_id),
                status=TaskStatus.COMPLETED,
                result={"kind": "ai_spend", "state": "reserved", "run_id": self.run_id, "purpose": self.purpose,
                        "project_id": str(self.project_id) if self.project_id else None, "page": self.page,
                        "model": model, "rate": RATE_VERSION, "rate_known": model in RATES,
                        "upper_bound_usd": _money(bound), "charged_usd": _money(bound)}))
        return row_id, {}

    async def _finish(self, row_id: UUID, bound: Decimal, state: str, charged: Decimal, usage: dict | None) -> None:
        try:
            patch = {"state": state, "charged_usd": _money(charged), **({"usage": usage} if usage is not None else {})}
            async with self._session_factory() as db, db.begin():
                await db.execute(update(BackgroundTask).where(
                    BackgroundTask.id == row_id, BackgroundTask.organization_id == self.organization_id).values(
                    result=BackgroundTask.result.op("||")(literal(patch, type_=JSONB))))
        except Exception:
            # 書けなければ最大の額のまま残る（少なく数えない）。取込は止めない
            logger.warning("AI の費用の実額の記録に失敗（最大の額のまま数える）", exc_info=True)
        finally:
            async with self._changed:
                self._in_flight.pop(row_id, None)
                self._changed.notify_all()

    def page_failure(self) -> dict | None:
        """この頁で要求を止めていれば、頁ごと失敗にするための結果（読み直しや確かめだけが止まった時も、黙って質を落とさない）"""
        if self.refusal is None:
            return None
        return {"success": False, "error_code": self.refusal["code"], "error": self.refusal["message"],
                "error_detail": f"ai_cost:{self.refusal.get('limit', 'record')}", "step": "AI_COST_LIMIT"}

    def stop_info(self) -> dict | None:
        if self.refusal is None or self.refusal["code"] != ERROR_CODE:
            return None
        return {key: self.refusal[key] for key in ("limit", "limit_name", "limit_usd", "used_usd")}


def bind_spend(ai_service, guard: AISpendGuard | None) -> None:
    """読取の AI（AIVisionService）に費用の番を付ける。Gemini と試験の代役には付かない（単価の表が無い・送らない）"""
    from src.services.anthropic_service import AnthropicService

    provider = getattr(ai_service, "gemini", None)
    if isinstance(provider, AnthropicService):
        provider.spend = guard
