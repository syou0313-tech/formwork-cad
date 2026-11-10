# Independent adversarial review plan

Scope: synthetic-only, isolated internal Docker services; no live provider, billing, customer file transmission, operational database change, restart, commit or push. Read root AGENTS.md and previous offline-comparison evidence.

## Budget
- Distinct processes/sessions racing the same attempt must yield one dispatch grant; replay is accounting-only.
- Different attempts racing the remaining cap must not over-reserve; retry caps count unknown attempts too.
- Reservation commit followed by death, dispatch claim followed by death, and response followed by death must keep liabilities. A timeout must never make an attempt resendable.
- Scope, source/input digest, provider/model snapshot, rate manifest, currency and upper bound must be immutable under replay. Foreign org/actor cannot inspect or mutate.
- Unknown usage/cache pricing remains null, not zero. Out-of-order/conflicting settlement does not erase data. Overrun blocks new attempts.
- Decimal arithmetic remains exact under a hostile ambient precision. Migration is tested on disposable DB only.

## Renderer
- Test generated asymmetric PDF markers at all four rotations, nonzero crop origin, fractional point extents and non-integer pixel origins.
- Compare every clip to a same-DPI whole-page render on small synthetic pages; independently check transform round trips and pixel/core coverage. Include one-pixel fringe cases.
- Ensure decoded PNG dimensions equal recorded dimensions. No silent resize, tile truncation, DPI fallback, page omissions or invented model-cap guarantee.
- Reject per-tile/total pixel, tile count and output-byte overflow before excessive allocation where possible. Distinguish rendering proof from provider resizing.

## Later stages and comparison
- Four arms preserve fixed common input/model/trials/caps, and only declared deltas differ. Actual execution/precision/cost remain not_run/null.
- Supplied catalog, synthetic observations and self-declared origin are not authenticated independent truth; matching never permits adoption.
- Faces/calc/verify retain unknown, mismatch and unavailable states; correspondence/source/parent/human-edit changes invalidate downstream result.
- Size/unsupported input stops safely. Quantity assertions use independent hand arithmetic rather than copying production formulas.
- Distinguish pure replay/service tests from real API/Celery/HTTP/provider integration; report what remains unconnected.

Freeze-based review: record reviewed source hashes, preserve initial failures, run independent probes then source-rehash. Source fixes go to their owner; this reviewer adds only evidence/tests/docs.
