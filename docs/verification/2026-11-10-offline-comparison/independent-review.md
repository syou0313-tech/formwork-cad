# Independent review: offline comparison preparation

Scope: the new synthetic-only replay/explicit-catalog bridge, in-memory usage/budget rehearsal, and pure tile geometry planner. No real AI, customer drawing transmission, billable request, production API, database mutation, service restart, or deployment was performed by this reviewer. Existing dirty work was retained. Product fixes were made by the owners; this reviewer added tests and evidence only.

## Results

- Independent replay tests: **16 passed** in the runner disposable container with network none and read-only mounts. Covers missing catalogs stopping their own stages, source changes, non-finite material, empty review, manifest isolation, and complete mapping/match inventory. Bridge mutations refresh their digest before validation, preventing a stale-digest-only false pass.
- Independent budget tests: **4 passed**. Mixed known/unknown usage keeps the total null; a known subtotal is separate. Repeated HTTP attempts consume distinct reservations, and accounting replay does not release or double-charge the same reservation. Low ambient Decimal precision cannot admit an overspend. Unknown stream event types remain unknown.
- Independent tile tests: **5 passed**. Includes 855 small dimension/overlap geometries, exact single-owner pixel cores and area coverage, budget-blocked full inventory retention, truthy-but-not-boolean cap refusal, a 1e12-tile request rejected before allocation, and Decimal precision 2 retaining the exact ceiling.
- These are **25 independent regression cases**, not reading-accuracy measurements or four-way experiment results. Logs are independent-replay-tests.txt, independent-budget-tests.txt, and independent-tile-tests.txt. Reviewed source hashes are in independent-review-source-hashes.json.

## Findings resolved by owners

1. Budget unknown usage formerly produced a zero-looking estimated total. It now exposes known_estimated_subtotal_usd separately and estimated_total_usd=null while any attempt usage is unknown; actual_billed_usd stays null.
2. Unknown stream event types were ignored. Explicit allowed event kinds now reject unknown events with unknown usage.
3. Budget Decimal arithmetic inherited the ambient context. It now uses an isolated precision-80 Context and bounded supported amounts/token counts.
4. Parent identified unbounded tile planning allocation and Decimal-dependent page extent. The planner now checks extent/total-window resource limits before allocation and uses exact integer-ratio ceiling.
5. Runner initially mounted the entire repo read-only. Owner changed it to narrower required source/test/evidence mounts.

The first independent budget test run encountered an IndentationError during an owner edit. It is preserved in independent-budget-tests-initial-error.txt; the frozen corrected version passed all four tests with the source hash unchanged during execution. No initial failure is counted as success.

## Remaining limitations / interpretation

- All real methods remain unsupported/not_run with null metrics. This is non-billable preparation, not an executable live comparison or rollout gate.
- Stage fixtures construct some source catalog facts from synthetic outputs. Such agreement is not an independently prepared oracle. The explicit supplemental bridge fixture uses fixed synthetic literals; neither fixture certifies real drawing correctness or authenticated independent rereading.
- Bridge supplemental floor/revision/orientation/identity semantics are supplied explicitly, not discovered from original drawings. Full artifacts/catalog are retained, and adoption remains forbidden.
- In-memory budget accounting is neither durable nor an HTTP exactly-once layer. Request upper bounds, model/rate matching and invoice costs require separate verification before transport integration. Failure/unknown reservations remain committed.
- Tile geometry coverage does not establish source-version equivalence, real renderer pixel dimensions/transforms, legible text, semantic object coverage, or absence of model-side resizing. Long-edge/pixel caps do not independently prove a model patch-ceiling/token rule. Real cap verification and image/transform checks remain required; every plan is non-executable.
- No end-to-end production pipeline, real original annotation inventory, full CI, customer correctness, or operating service behavior was validated by this review.

No unresolved blocker was found within the narrow synthetic-only scope after these corrections. This statement does not authorize live AI or production use.
