# Synthetic preflight gate

## Scope
Internal, opt-in fixture service only. No real approval API, user consent, provider client, key lookup, network request or production wiring. The additive migration is not applied to live databases. Real four-arm accuracy and billing remain not_run.

## Contract
PreflightDispatchBudgetService requires the configured DrawingCorrespondenceHarnessService, the identical session factory, actor UUID, explicit complete source_manifest, immutable dispatch_contract_digest and synthetic_only=True.
Fixture approval creation requires explicit generation, correspondence content digest, dispatch contract digest, aware expiry and the exact synthetic-fixture-explicit evidence marker. It stores org/actor/budget/session/source/provider/model/rate/caps/parent generation/checkpoint digest/contract digest/expiry and revocation. This marker is a fixture assertion, never real consent.
reserve and claim require contract_digest. They deep-copy inputs before awaiting. Approval scope and revocation lock, complete parent/human-review/scope checks, linked source actual byte capture/recheck, manifest equality, parent generation and budget scope validation occur in their transaction. The final expiry check uses PostgreSQL clock_timestamp after file IO. Equality with expiry is expired.
Claim is returned only after successful commit. Existing consumed/unknown attempts never authorize another send. Uncertain commit, exceptions and lost responses do not imply retry permission; holds are not released automatically.
The base active ledger lock order is project -> session -> budget, consistent with guarded harness operations. Guarded requests first lock the approval. Accounting-only operations use budget alone. Revocation uses the same approval lock and actor/org scope.

## Limits
Revocation racing with claim is ordered by the approval lock. If claim wins, revocation cannot recall its returned permission. Expiry after the final DB clock check, commit delay, a clock moving backwards, and cancellation after commit cannot be excluded. There is no real HTTP exactly-once guarantee.
Filesystem writers do not honor DB locks. Byte hashes prove only the checked moments and do not retain immutable source bytes. A fake data-only recorder must not read fresh source bytes after claim. A future real transport requires an immutable, bounded payload prepared from the verified source plus a separately reviewed dispatch protocol.
A rejected preflight transaction rolls back correspondence invalidation mutations; it nevertheless blocks and rechecks every subsequent guarded request. Dedicated correspondence.inspect persists its invalidation audit. No event watcher is implemented.
The old PersistentBudgetService remains a rehearsal accounting primitive, not a permission boundary. No real caller may bypass the preflight service or infer consent from an authorization string.
The fixture service binds supplied source revision/scope and comparison contract; it cannot invent an original drawing version, construction rules, model prices or proven cost bounds.

## Validation
Focused synthetic tests are in tests/test_preflight_dispatch.py, including missing approval, consumed claim races, cancellation holds, linked bytes, parent pause, expiry, contract mismatch and low Decimal precision. Parent isolated runner records actual results. AST parse succeeded during implementation; no claim of DB test success until runner reports.
