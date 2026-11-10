# Fixed comparison contracts and synthetic later-stage adapters

## Scope

New files only: `backend/src/services/offline_comparison_adapters.py`, `backend/tests/test_offline_comparison_adapters.py`, `backend/tests/test_offline_comparison_budget.py`. Existing dirty services and tests are not overwritten. No real provider imports/calls, HTTP transport, credentials, original drawing submission, production DB, published service changes, commit or push.

Four real methods remain **not_run**, metrics null. Fixed mock responses are explicitly unvalidated synthetic fixtures, not a frozen execution of legacy production extraction or evidence of model accuracy. A supplied contract is an assertion, not authenticated capture of the legacy code/configuration, original source or independent oracle.

## Contract and durable mock boundary

- Require exactly four arms. Source SHA/page-count/revision/scope, oracle hash, model snapshot/parameters, budget/rate hash, repetition/order, blinded review protocol, calculation rules, preprocessing and extraction semantics must match across arms.
- Current bulk versus prompt/schema-only differs only in prompt/schema digest. At least one format digest differs. The staged and staged-plus-independent arms use identical extraction prompt/schema digests; the independent-check flag differs.
- Run configuration must match its frozen contract and digest. Structural placeholder configurations are rejected. Caller-owned inputs are copied before the first await.
- The persistent fixed mock adapter checks ledger provider/model, rate hash, source SHA and all caps before reservation. Then reserve -> committed claim -> fixed JSON response -> fixed Usage(100,20) settlement. A non-winning/repeated claim returns no response. No callable or transport is supplied. Four methods exercise this mock boundary; these are **not** four real extraction implementations.
- Fixed usage is not measured token use; rate is synthetic, real billed amount remains null. The ledger binding currently has one source SHA; the adapter rejects a contract containing other source SHAs rather than claiming multi-document persistence.
- The model parameters and source semantic metadata are frozen comparison assertions, not authenticated by the ledger or independently verified. Runtime safety is provided by the isolated runner, not by importing this module in an arbitrary process.

## Connected synthetic later stages

The replay executes prepare/schedule/plan/match, validates the explicit catalog binding, and passes the resulting correspondence request plus separately supplied geometry and review assertions to the existing geometry and independent-reading services.

`faces.status=supplied_geometry_only` means the narrow existing geometry bridge accepted explicit isolated, axis-aligned geometry and construction assertions. It does **not** mean face extraction, contact CSG or a production faces handler was implemented. Unsupported/missing/contact/inventory inputs remain unresolved with null quantities. No geometry, construction conditions, revisions, physical identities or independent observations are inferred from stage candidates.

`calculate` is an unconfirmed proposal audit artifact using the existing bridge and its formula/reason/source hashes. `verify` compares separately supplied synthetic observations. `final_quantity_preview` is withheld if observations are absent, stale, contradictory, incomplete or ambiguously identified. A matched synthetic comparison is still unconfirmed and not verified independent rereading. Earlier calculation proposals may remain in the audit result even when verify withholds the final preview; callers must use the explicit final field.

A connected literal B1 example supplies FGB dimensions 0.8 x 1.2 x 0.45 m and excludes the bottom. Independent arithmetic yields 2*(0.8+1.2)*0.45 = 1.80 m2 and 0.8*1.2*0.45 = 0.432 m3. The synthetic chain matches these values. Changing the separate width assertion or its digest withholds the final preview.

No source-file freshness watcher, parent/candidate mutation guard, DB quantity persistence, API/Celery handler, formal import-harness stage advancement or adoption is added here. `source_freshness=unverified_synthetic_snapshot_only`, `harness_stage_progress=False`, `adoption_permitted=False`. Existing real harness faces remains deferred. Durable budget session binding is separate from this in-memory synthetic geometry replay.

## Validation

`adapter-tests.txt` and `adapter-test-evidence.json` record the network-none, read-only, no-DB run of new pure tests plus relevant existing regressions, with before/after hashes. The first run found an invalid unknown-inventory fixture that retained a validation ID; corrected to null rather than weakening validation. PostgreSQL fixed-mock tests use the parent's disposable internal-network integration runner and existing `durable_budget` synthetic fixture. The DB tests cover all four contract arms, parallel/repeated claims, changed payload, model/rate/source/cap mismatch before reservation, and caller mutation across await.

The independent review prompted strict metadata schemas, ledger/contract binding, extraction-format equality for the independent arm, and pre-await input detachment. Neither component test counts nor mock successes are real comparison scores. See the parent README/results for final integrated counts and migration evidence.
