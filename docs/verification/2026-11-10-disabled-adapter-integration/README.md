# Disabled adapter integration (synthetic only)

## Result and execution boundary

New `backend/src/services/disabled_ai_adapter.py` joins the immutable local-trial
fixture to the existing correspondence/source verifier, synthetic approval row,
and durable budget. It adds no route, provider client, credential reader, HTTP
callback, model/count call, schema or migration. `dispatch_real` always refuses,
including when called with the reference-only real contract or a synthetic one.
A successful fixture is not real approval, a cost proof, model extraction, a
quantity result, or permission to adopt any candidate.

The UI remains local-only, with no request to this fixture service. Its normal
project display must not infer real readiness from the fixture results.

## Binding and invalidation

- Frozen canonical envelope contains the entire local contract digest, explicit
  organization/actor, complete two-document source manifest, source mapping,
  fixed mock rate/model/limits, and a fixed-only transport designation.
- Immutable source and image snapshots are exactly the built-in synthetic byte
  strings. They are not PDFs/PNGs, cannot be replaced by customer data, and are
  checked again on each operation. No customer raw bytes were saved in the repo.
- The two fixture files in the disposable test directory must match the local
  contract source hashes and page inventory. The existing authorized
  correspondence verifier checks all linked Drawing records, actual bytes,
  human corrections, harness state/generation and source scope.
- A changed contract, prompt/settings, ROI, snapshot, scope, actor, model/rate,
  limits or authorization binding cannot reuse the old approval. Mutated frozen
  objects are rebuilt and compared, rather than trusting caller proof flags.
- Approval expiry and contract validity use database clock time after source
  checks. Authorization is checked at reserve, claim and the final fixed-record
  operation. Existing approval/project/session/budget lock order is preserved.

## Budget and concurrency

Every one of the twelve fixed call IDs has exactly one deterministic request and
attempt ID. No caller may supply another attempt ID, payload, retry, arbitrary
transport or upper bound. Fixture accounting reserves USD 1 per call, USD 12 total,
with a deliberately artificial fixed mock rate. These numbers are *not* a live
cost estimate or replacement for the unproven USD 6 candidate in the real plan.

A claimed/unknown/overrun attempt blocks all subsequent calls while holding the
budget row lock. This check is not a stale snapshot outside the transaction.
Other adapter instances see the same durable state. Existing reserved calls stay
reserved; claims, timeout, 429/529, cancellation and unknown commit outcomes never
release their reservations. No automatic retry or lease recovery is introduced.

Claim commit precedes a second locked validation. The final operation then calls
only the closed data recorder under those DB locks and stores fixed synthetic
usage or unknown state. A failed/cancelled final transaction leaves the durable
claim held. `commit_unknown` is a rehearsal that deliberately records nothing and
stores unknown. Results return only after commit acknowledgement. A response
outcome is not part of the payload digest and cannot authorize a second attempt.

## What remains unimplemented

- Real identity/consent API, user approval persistence and invoice/billing policy.
- Proven input/whole-request cost upper bound, exact provider model snapshot,
  applicable rates/taxes/fees and payload/transport serialization.
- Durable real-file immutable snapshots and real ROI generation/verification.
- Production dispatch, authenticated HTTP, distributed real-send revocation,
  provider idempotency and reconciliation of ambiguous external side effects.
- API/Celery/product wiring, read DTO endpoint and live UI readiness.

DB locks serialize fixture gates but cannot block unrelated filesystem writers.
The recorder consumes fixed in-memory synthetic content, so this does not solve
an external write after the final real-file check or real HTTP commit window.
The module is a trusted-in-process rehearsal, not a sandbox against monkeypatching
or use of legacy ledger methods by other application code. Source invalidation
inside a rejected preflight transaction still rolls back its audit, as documented
in the existing gate; the dedicated correspondence inspect operation can persist
invalidation. Repeated attempts continue to reject the changed source.

## Verification

Producer tests: `backend/tests/test_disabled_ai_adapter.py`.
Independent review/tests and the parent's isolated regression results are recorded
alongside this file when complete. The producer static AST and `git diff --check`
checks succeeded. No test result is claimed before the isolated runner finishes.

Only new service/test/document files were added by the adapter worker. Existing
models, migrations and source files were not modified. No real AI, external send,
keys, Models/count API, installation, live database change, running-stack restart,
commit or push was performed.

## 最終結果（親確認）

- backend隔離全回帰1588成功、source SHA一致、exit0。新規producer28+独立32=60件を含む。
- UIは通常ReadingReview内の局所試験限定パネル。契約/費用/実承認未取得を明示、実送信ボタンなし、既存AI取込停止の意味ではないと説明。新API/fixture状態接続なし。
- 独立レビューで旧project/member遅延応答のstore書戻しを修正。auth/project readinessとcleanupで旧画面表示を抑止。
- UI最終focused63、全体881成功/5skip、Node22 typegen/tsc/lint/build成功。隔離コピーでsource SHA一致、既存依存再利用・新installなし。実稼働画面/browser E2Eは未実施。ui-verification.json/ui.md参照。
- 今回既存変更はfrontend4ファイルのみ。backend新service1/test2、frontend新5ファイル。source-diff.json参照。稼働へは未反映。
