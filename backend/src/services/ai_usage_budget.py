"""Offline-only usage accounting. No provider, database, credentials or network imports.

Single-process/thread-safe rehearsal, NOT a production budget enforcement layer.
Amounts derived from token counts are estimates, never invoice actuals. Unknown
attempts retain their whole reservation; retries require new attempt identifiers.
"""
from dataclasses import dataclass, replace
from decimal import Context, Decimal, localcontext
from threading import RLock
from typing import Mapping


def money(value: Decimal) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ValueError("amount must be a finite nonnegative Decimal")
    if value > Decimal("1e12") or value.as_tuple().exponent < -24:
        raise ValueError("unsupported amount magnitude or precision")
    return value


def identifier(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("nonempty identifier required")
    return value


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0

    def __post_init__(self):
        for value in vars(self).values():
            if type(value) is not int or not 0 <= value <= 10**12:
                raise ValueError("tokens must be integers between zero and 10**12")


@dataclass(frozen=True)
class RateManifest:
    version: str
    model: str
    input_usd_per_million: Decimal
    output_usd_per_million: Decimal
    cache_creation_usd_per_million: Decimal | None = None
    cache_read_usd_per_million: Decimal | None = None

    def __post_init__(self):
        identifier(self.version)
        identifier(self.model)
        for field in (self.input_usd_per_million, self.output_usd_per_million):
            money(field)
        for field in (self.cache_creation_usd_per_million, self.cache_read_usd_per_million):
            if field is not None:
                money(field)


def parse_usage(raw: Mapping) -> Usage:
    """Parse one completed provider usage block; missing primary counts are unknown.

    Non-token billing (server tools, nonstandard tiers/cache TTLs) is deliberately
    unsupported and fails closed rather than being priced as an ordinary request.
    """
    if not isinstance(raw, Mapping):
        raise ValueError("usage mapping required")
    allowed = set(Usage.__dataclass_fields__)
    if set(raw) - allowed:
        raise ValueError("unsupported usage fields require explicit billing review")
    if not {"input_tokens", "output_tokens"} <= set(raw):
        raise ValueError("incomplete usage")
    return Usage(**raw)


def parse_stream_usage(events: list[dict]) -> Usage | None:
    """Anthropic cumulative counts: replace updates, never sum delta snapshots.

    Requires start, final message_delta usage and message_stop in that order.
    Interrupted/error/malformed streams return None, never a zero-cost result.
    """
    current = None
    final = False
    stopped = False
    try:
        for event in events:
            kind = event.get("type")
            if stopped or kind == "error":
                return None
            if kind == "message_start":
                if current is not None:
                    return None
                current = dict(event["message"]["usage"])
                parse_usage(current)
            elif kind == "message_delta":
                if current is None or final:
                    return None
                update = event.get("usage")
                if not isinstance(update, dict) or "output_tokens" not in update:
                    return None
                candidate = {**current, **update}
                parse_usage(candidate)
                if any(candidate[k] < current[k] for k in current if k in candidate):
                    return None
                current = candidate
                final = True
            elif kind == "message_stop":
                if not final:
                    return None
                stopped = True
            elif kind not in {"content_block_start", "content_block_delta", "content_block_stop", "ping"}:
                return None
        return parse_usage(current) if stopped else None
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def rated_cost(usage: Usage, rate: RateManifest) -> Decimal:
    pairs = ((usage.input_tokens, rate.input_usd_per_million),
             (usage.output_tokens, rate.output_usd_per_million),
             (usage.cache_creation_input_tokens, rate.cache_creation_usd_per_million),
             (usage.cache_read_input_tokens, rate.cache_read_usd_per_million))
    with localcontext(Context(prec=80)):
        total = Decimal(0)
        for tokens, price in pairs:
            if tokens and price is None:
                raise ValueError("missing applicable cache rate")
            if price is not None:
                total += tokens * price / Decimal(1000000)
        return money(total)



@dataclass(frozen=True)
class Attempt:
    attempt_id: str
    request_id: str
    upper_bound_usd: Decimal
    state: str = "reserved"
    usage: Usage | None = None
    rate: RateManifest | None = None
    estimated_usd: Decimal | None = None


class OfflineBudgetLedger:
    """An in-memory reservation ledger, lost on process exit.

    Caller must independently prove each upper bound covers all billable tokens,
    tools, retries and pricing categories BEFORE any real transport integration.
    No automatic release on cancellation, timeout or HTTP failure is permitted.
    A usage estimate is not trusted to release unused reserve without an invoice.
    There is intentionally no API to record unverified invoice actuals or refunds.
    """
    def __init__(self, total_limit: Decimal, per_attempt_limit: Decimal, max_attempts: int):
        self.total_limit = money(total_limit)
        self.per_attempt_limit = money(per_attempt_limit)
        if type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        self.max_attempts = max_attempts
        self._attempts: dict[str, Attempt] = {}
        self._lock = RLock()

    def reserve(self, attempt_id: str, request_id: str, upper_bound_usd: Decimal) -> Attempt:
        identifier(attempt_id)
        identifier(request_id)
        money(upper_bound_usd)
        if upper_bound_usd == 0:
            raise ValueError("positive independently validated upper bound required")
        with self._lock, localcontext(Context(prec=80)):
            prior = self._attempts.get(attempt_id)
            if prior:
                if (prior.request_id, prior.upper_bound_usd) != (request_id, upper_bound_usd):
                    raise ValueError("conflicting attempt replay")
                return prior  # accounting idempotency, NOT permission to resend
            if any(a.state == "overrun" for a in self._attempts.values()):
                raise ValueError("budget bound violated; all new attempts blocked")
            count = sum(a.request_id == request_id for a in self._attempts.values())
            if count >= self.max_attempts:
                raise ValueError("retry attempt cap exceeded")
            used = sum((a.upper_bound_usd for a in self._attempts.values()), Decimal(0))
            if upper_bound_usd > self.per_attempt_limit or used + upper_bound_usd > self.total_limit:
                raise ValueError("budget limit exceeded")
            attempt = Attempt(attempt_id, request_id, upper_bound_usd)
            self._attempts[attempt_id] = attempt
            return attempt

    def mark_unknown(self, attempt_id: str) -> Attempt:
        with self._lock, localcontext(Context(prec=80)):
            prior = self._attempts[attempt_id]
            if prior.state in ("estimated", "overrun"):
                raise ValueError("completed accounting cannot become unknown")
            result = replace(prior, state="unknown")
            self._attempts[attempt_id] = result
            return result

    def settle(self, attempt_id: str, usage: Usage, rate: RateManifest) -> Attempt:
        amount = rated_cost(usage, rate)
        with self._lock, localcontext(Context(prec=80)):
            prior = self._attempts[attempt_id]
            if prior.usage is not None:
                if prior.usage != usage or prior.rate != rate:
                    raise ValueError("conflicting settlement replay")
                return prior
            result = replace(prior, state="overrun" if amount > prior.upper_bound_usd else "estimated",
                             usage=usage, rate=rate, estimated_usd=amount)
            self._attempts[attempt_id] = result
            return result

    def snapshot(self) -> dict:
        with self._lock, localcontext(Context(prec=80)):
            attempts = tuple(self._attempts.values())
            return {
                "currency": "USD", "actual_billed_usd": None,
                "known_estimated_subtotal_usd": sum((a.estimated_usd for a in attempts if a.estimated_usd is not None), Decimal(0)),
                "estimated_total_usd": (None if any(a.usage is None for a in attempts) else sum((a.estimated_usd for a in attempts), Decimal(0))),
                "reserved_usd": sum((a.upper_bound_usd for a in attempts if a.state == "reserved"), Decimal(0)),
                "unknown_held_usd": sum((a.upper_bound_usd for a in attempts if a.state == "unknown"), Decimal(0)),
                "committed_upper_bound_usd": sum((max(a.upper_bound_usd, a.estimated_usd or Decimal(0)) for a in attempts), Decimal(0)),
                "has_unknown_usage": any(a.usage is None for a in attempts),
                "blocked_by_overrun": any(a.state == "overrun" for a in attempts),
                "attempts": attempts,
            }
