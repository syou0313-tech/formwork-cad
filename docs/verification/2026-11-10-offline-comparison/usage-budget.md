# Offline usage and budget component

## Scope and safety boundary

New `backend/src/services/ai_usage_budget.py` is an offline, standard-library-only component. No production/live provider service, API, Celery task, credentials or database is connected or changed. It does not enforce the existing live service budget. Existing Anthropic streaming usage remains unchanged. No real model, customer drawing, or real invoice was used.

`RateManifest` records an explicit version and exact model identifier plus USD per-million token rates. No current market price is hardcoded as a permanent default. Tests use a clearly synthetic manifest. A live integration must separately freeze and validate the approved model, rate source/date, tier, cache TTL and non-token charges. Unknown or unsupported usage fields and missing applicable cache prices fail closed.

## Accounting semantics

- `Usage` rejects bool, fractional, missing required, negative and non-integer counts. Money/rates require finite nonnegative Decimal, not float. Supported values are bounded at USD 10^12 and 24 fractional decimal places, tokens at 10^12. Local precision 80 prevents ambient Decimal precision from weakening reservation comparisons; larger inputs fail closed.
- `parse_stream_usage` is a pure parser for event dictionaries. It requires a valid start, final usage delta and terminal stop; truncated/error/malformed streams return None. Output token deltas are cumulative snapshots and are not added together.
- Each physical attempt requires a unique attempt ID and a positive independently validated upper bound. A request ID groups retries; every retry consumes the cap and another reservation. Duplicate accounting events are idempotent; conflicting duplicate identifiers or usage/rate settlements reject.
- Reservation precedes any hypothetical transport. Whole-attempt and total limits are checked under one in-process lock. Tests exercise concurrent reservations.
- Timeout, interruption, cancellation or uncertain response cannot release funds. `mark_unknown` holds the full reservation. Late authoritative usage may update the estimate but still does not release the unused reservation.
- Token-rate products are estimates, NOT actual invoices. `actual_billed_usd` is always null. `known_estimated_subtotal_usd` includes known estimates only; `estimated_total_usd` is null while any attempt lacks usage. Reserved and unknown-held amounts are reported separately. `committed_upper_bound_usd` includes completed reservations too and must not be added again to the other accounting fields.
- A cost estimate above its reservation records an overrun and blocks every new reservation. No refund/release API exists in this rehearsal.

## Deliberate remaining limits

The ledger is volatile, single-process and intended only for offline rehearsal. Model and rate are caller-supplied and are not bound at reservation time; the ledger cannot guarantee that a supplied estimate reflects the model actually used or enforce any live budget. It is not durable, does not coordinate multiple workers, does not authenticate provider usage/model identity, and does not supply a real HTTP dispatch-once token. An idempotent reserve return is NOT permission to resend an HTTP request under the same attempt ID. A production implementation requires durable transactional reservations with fencing/idempotent dispatch, crash recovery, trusted request/rate binding, validated token ceilings covering all billing categories, provider reconciliation, and placement on every retry/network path. Merely inserting the class into a runner does not satisfy those requirements.

## Synthetic verification

Run from repository root, without pytest/conftest or database initialization:

`PYTHONDONTWRITEBYTECODE=1 python3 backend/tests/test_ai_usage_budget_offline.py -v`

17 standalone unittest cases cover parsing, invalid values, cumulative stream usage, interrupted streams, retries, duplicate/conflicting accounting, cache pricing gaps, unknown-held budgets, late usage, overspending, and multithread reservation races. Full backend CI and live provider integration are not claimed.
