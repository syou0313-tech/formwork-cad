# Prepared request to fixed fake HTTP

## Scope

New `backend/src/services/prepared_fake_request.py` and `backend/tests/test_prepared_fake_request.py` only. No existing services, schema, migrations, live DB, real AI, HTTP, customer source, or runtime are changed. The two allowed source byte strings are the existing synthetic correspondence fixture, not PDFs. The fixed mock image is explicitly not a real rendered image. This exercise does not establish large-drawing coverage, ROI completeness, actual rendering fidelity, model image-token cost, or real consent.

## Binding

1. Require an exact two-document source manifest, matching SHA-256 of immutable allowlisted byte snapshots, page counts and explicit revision/scope.
2. Require every declared synthetic page exactly once. Check integer tile bounds, model per-image dimensions, image count and full synthetic pixel coverage; missing pages, partial coverage, duplicate tiles, unknown model caps and real renderer names stop preparation. Overlapping tiles are allowed but do not conceal holes.
3. Require a fixed mock model capability declaration and explicit synthetic USD budget/rate hash/upper bound. Planned attempts must equal the enforced ledger maximum; all upper-bound reservations fit total and per-attempt limits. Unknown costs are never zero. This is not a proof of real provider charges.
4. Canonical immutable preparation includes source hash/length, all render/tile settings, cap, cost plan and fixed mock image digest/count. The digest occupies every arm's preprocessing_sha256 and therefore is part of the frozen comparison contract.
5. Existing synthetic approval pins that contract. Existing fake HTTP binds it and its configuration into the ledger payload digest, which the fixed local recorder records after committed reserve and claim. The adapter reconstructs and validates preparation before dispatch; forged snapshot/mock metadata or a changed prepared contract fails before reservation.
6. Only existing fixed response scenarios are possible. No arbitrary URL, transport, image bytes, source reader, response callable or provider SDK is accepted. Source bytes never enter the recorder or ledger payload, only their committed hashes/lengths. Real methods remain not_run, real metrics/billed cost null, adoption false.

## Limitations

Existing gate verifies current fixture files, approval revocation/expiry, parent generation and budget at reserve and claim. The immutable prepared bytes prevent changing the prepared payload across await boundaries. They do not recall a committed claim: changes to original files, expiry or revocation after claim commit still have the previously documented window. No real transport authorization can be derived from this fixture-only module.

Actual source/render/tile planning and model/pricing evidence need separate explicit contracts. This adapter intentionally rejects those bytes, and does not silently promote a large-drawing plan or partial ROI to verified coverage. Real approval/API, actual model cost proof, production deployment and real HTTP remain unconnected.

## Verification

AST checked on the two new files. Pure preparation and isolated database tests are included in the parent's run_integrated.py. Final execution counts/results belong in the parent integration evidence; no unexecuted tests are claimed as passing here.
