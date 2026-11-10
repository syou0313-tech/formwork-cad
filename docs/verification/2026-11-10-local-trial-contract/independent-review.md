# Independent local-trial safety review

## Conclusion and scope

The new real-reference plan remains non-executable. A contract digest, complete UUID/expiry values, matching local-file hashes, a nominal cost estimate, or a successful fixture run cannot authorize real transport. No real dispatch implementation is present. This review did not call a model, token-count API, model metadata API, live application or customer database, and did not transmit drawing bytes.

The review added `backend/tests/test_local_trial_contract_independent.py`, using literal independently selected inputs and no imports from the producer test module. The 18 test methods include multi-case adversarial checks. The final result and exact reviewed code/test hashes are in `independent-test-result.json`; the parent isolated aggregate regression remains a separate required result. Source files remain frozen after that final independent result unless later evidence says otherwise.

## Findings resolved before final freeze

- Local-reference validation initially accepted Windows UNC paths, where filesystem inspection could trigger network access/authentication. The producer rejected UNC and device prefixes. A second review found mixed `/` and backslash prefixes also parse as UNC on Windows; validation was amended to normalize separators before rejection, with independent regression cases. No network path was opened to reproduce this.
- A fixed fixture accepted a null expiry at construction and later raised an inconsistent exception. The fixture factory now requires an explicit expiry; real reference-only preparation may still leave expiry unbound and blocked.
- The recorder lock and record inventory belong to one dispatcher instance, not the whole process. Documentation now limits the guarantee to the same instance and process. An independent test intentionally constructs two instances and demonstrates duplicate records and independent revocation state. This is evidence of the limitation, not production idempotency.

## Contract, payload and authorization boundary

The canonical envelope is immutable bytes with an independently checked SHA-256. Validation rebuilds the entire fixed definition, so recomputing a digest does not permit altered approval flags, input-bound claims, endpoint, requested scope, image provenance, extra calls or cost guarantees. Mutable input dictionaries and returned validation views are detached from the frozen bytes. Malformed JSON, changed hashes, mutable buffer types and extra/changed definition fields are rejected.

The real profile contains references and expected hashes, not retained image bytes or a final serialized provider payload. Preparation/validation perform no path reads. Local inspection checks size/hash and some before/after metadata, then returns `snapshot_retained=false` and `real_dispatch_allowed=false`. It is not a durable file snapshot, semantic revision proof or protection from later file replacement. The parent's `local-integrity-result.json` reports matching two PDF and four PNG references, while preserving these limitations and missing identity/expiry blockers.

The fixed-fixture profile accepts only its built-in non-PNG byte strings. Real profiles and forged real-image markers cannot enter its recorder. There is no transport callback or provider dependency in the current module. Static inspection and an import-surface test confirm only standard-library dependencies; this is a review of the current code, not a sandbox or a guarantee against arbitrary Python monkeypatching.

## Final check, cancellation, expiry and races

Independent tests hold the fixture instance lock, queue dispatch, then expire, revoke or replace source/image fixture state before releasing the lock. The queued call records nothing. UTC-equivalent timestamps and microsecond expiry boundaries are covered. An uncertain claim winning the lock keeps its full conditional reservation, emits no fake record, and blocks a waiting different call. Returned records/snapshots cannot rewrite the instance ledger. Parallel duplicate calls produce one record in that instance.

Completed fixture records are not recallable. A new instance or process has separate state. The explicit fake clock is advanced by tests, not database or wall-clock time. There is no durable budget, actual-user authorization, cross-process coordination, crash recovery, provider receipt guarantee or integration with the existing database claim-to-HTTP boundary. The existing post-claim cancellation/source-replacement gap is not resolved by this work.

## Provider evidence and cost logic

`independent-provider-review.json` pins the reviewed provider evidence and records independent Decimal arithmetic. This reviewer independently opened the official [context-window specification](https://platform.claude.com/docs/en/build-with-claude/context-windows), [pricing](https://platform.claude.com/docs/en/about-claude/pricing), [billing help](https://support.claude.com/en/articles/8977456-how-do-i-pay-for-my-claude-api-usage), [compaction usage](https://platform.claude.com/docs/en/build-with-claude/compaction-threshold), and [fallback billing](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback).

- The USD 4.800512 arithmetic is correct only under the unproved complete 16,384-input-token assumption. USD 6 is not established as a hard cap.
- Assuming exactly 1,000,000 input tokens, the independent arithmetic is USD 10.409600 for one Fable extraction, USD 22.839680 for one ROI with two Fable and one Sonnet calls, and USD 91.358720 for four ROIs with eight Fable and four Sonnet calls. These are conditional API subtotals, not observed bills or approved spending limits.
- The public pages inspected describe a 1M context window, but do not establish its exact integer for these models. No rounding or binary/decimal interpretation was silently promoted to proof. Both 16,384 and 1,000,000 numeric input bounds remain unverified.
- Context holds input and output together. The documented input-alone overflow rejection is different from accepting input plus max_tokens that exceeds the window. Reserving full assumed input context plus output cap is conservative arithmetic, conditional on the assumed context bound being correct.
- A client timeout/disconnect may still be billed. Refusals can be billed. Compaction and fallback can create separately billed sampling iterations within one HTTP request. A request-count limit alone therefore does not prove a cost cap. Excluding these modes must be enforced in a final real adapter before any transmission; a later response audit cannot prevent a charge already incurred.

No exact payload token bound, applicable account rate, tax-inclusive invoice cap, real approval or production enforcement was established. Actual input/output counts, billed cost, real extraction accuracy and quantity adoption remain unknown/not run. Neither candidate budget is executable.
