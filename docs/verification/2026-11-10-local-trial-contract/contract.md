# Local four-ROI contract: offline preparation only

## Implemented boundary

`backend/src/services/local_trial_contract.py` adds a self-contained reference-only contract. It does not alter existing services, models, migrations, approval records, or running applications. There is no HTTP client, provider SDK, token-count call, credential lookup, external transmission, or live dispatch implementation.

The two selected large PDFs and exactly four 1792 x 1792 PNGs are bound by original SHA-256, byte length, page, pixel bounding box, DPI, original-to-ROI association and local reference. The selected PNG lengths were read locally by the parent and match the previous image hashes. No raw customer image/PDF bytes or base64 payload are stored in the repository. Overview images are not included.

`prepare_local_trial_contract` freezes bytes using canonical JSON and a separate SHA-256. Validation rebuilds the entire fixed definition; changing a field and recomputing its digest cannot silently change system/prompt/schema/model/endpoint/settings/budget. Changing legitimate bound identity/path/expiry inputs creates a different contract digest and does not preserve any authorization.

The exact proposed endpoint, model identifiers, literal system and three prompts, output JSON schema, 8192/2048 output caps, one-image request, retry zero, fallback/repair/continuation zero, no cache/history/tools/compaction, standard global inference, 12-call graph and candidate USD 6 API subtotal are part of the frozen definition. Independent reread receives no candidate answer. These are offline proposed settings, not a verified provider payload. Alias-to-immutable-snapshot behavior and provider schema/serialization support remain unverified.

Organization/actor and expiry can remain null in preparation, but are explicitly reported as unbound. Supplying UUIDs and a future expiry does not authenticate the identities or grant approval. The requested future external scope and the currently permitted local-only scope are distinct. No self-attested approval/proof dictionary is accepted.

## Always-blocked real dispatch

`live_dispatch_blockers` always returns blocking reasons and `require_live_dispatch` always raises. This remains true for complete identity/expiry values and for successful local reference hash inspection.

- Real approval API, authenticated identity, evidence acquisition and durable revocation integration are not implemented.
- Exact full-provider input upper bound of 16,384 tokens has not been proven. Token-count API was not used.
- USD 4.800512 is conditional arithmetic and USD 6 is a proposal, not a guaranteed maximum. Taxes, FX and fees are not bounded.
- A published “1M” context description has not established an exact integer hard billable-input bound. USD 91.35872 is only an alternative calculation assuming exactly 1,000,000 input tokens for every call. It is not accepted as a proof.
- Exact provider serialization, model snapshot identity and the production send/cancel barrier are not implemented.
- There is no real transport.

Approval fixture success is never upgraded to actual authorization. Successful checks do not establish drawing revision, semantic correctness, full-page coverage, real extraction accuracy, quantity correctness or adoption.

## Local integrity inspection

`inspect_local_references` reads and hashes each referenced file, bounds reads by the expected byte size and compares before/after identity metadata. UNC/network/device-style references are rejected before file operations. It writes nothing. It returns hashes/lengths only, never the input bytes. It explicitly returns `snapshot_retained=False` and `real_dispatch_allowed=False`.

This check is not a durable immutable snapshot. External writers can replace files after it returns; same-byte substitution is not a semantic-revision guarantee. The real plan must remain blocked until an actual byte-snapshot/authorization/transport design exists.

## Fixed synthetic rehearsal

`fixed_fixture_contract` and `FixedFixtureDispatcher` form a separate marked fixture. They use only built-in synthetic source bytes and four intentionally non-PNG byte strings. They reject the real-reference contract profile. No transport/client callback is accepted.

Within one dispatcher instance in one process, the fixture's approve, revoke, time advancement, replacement, final validation and fixed in-memory recorder share one process-local lock. Final validation checks contract/identity/expiry/source/image drift, attempt identity, total count and conditional reservation immediately before the recorder, without a yield between them. The fake clock is explicit and monotonic; it is not production database time.

Tests exercise cancellation winning before dispatch, dispatch winning before cancellation, exact expiry, source/PNG replacement, recomputed contract mutation, duplicate and different-call simultaneous requests, and failure/timeout/uncertain-commit behavior. Each call gets at most one local record. Failed/unknown attempts keep their whole conditional reservation and stop the run; an uncertain claim commit emits zero fake records. No automatic retry/release exists.

**Limit:** this closes only the same-dispatcher-instance, same-process fixed-recorder gap. Another instance has an independent ledger and can record the same call again; this is not durable idempotency. It does not close the existing database claim-to-real-HTTP window, implement cross-process exclusion, prove crash durability or provider receipt, or recall a completed send. The existing `preflight_dispatch.py` claim-after-commit limitation remains. A production cancellation/expiry/source-mutation guarantee is not claimed.

## APIs and checks

- `prepare_local_trial_contract(source_refs, roi_refs, created_at, organization_id=None, actor_id=None, expires_at=None)`: reference-only plan; no file reads.
- `validate_local_trial_contract(contract)`: recomputes digest and complete fixed definition.
- `inspect_local_references(contract)`: optional bounded local read/hash only.
- `live_dispatch_blockers(contract, now=...)` / `require_live_dispatch(...)`: diagnostics / unconditional fail-closed guard.
- `fixed_fixture_contract(created_at=..., expires_at=...)`: separate fixed synthetic plan.
- `FixedFixtureDispatcher`: fixture-only lock/replay simulation; no production authorization.

Focused test command, requiring only the Python standard library:

```sh
PYTHONPATH=backend python3 -B backend/tests/test_local_trial_contract.py
```

The parent owns aggregate isolated backend regression and final frozen-source hashes. Focused success does not establish aggregate CI, existing database integration, real HTTP, provider cost or live authorization.

## Files owned in this change

- `backend/src/services/local_trial_contract.py`
- `backend/tests/test_local_trial_contract.py`
- `docs/verification/2026-11-10-local-trial-contract/contract.md`
