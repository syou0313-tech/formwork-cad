# Independent phase 6 safety and UI review

Date: 2026-11-09. Repository: /home/syou/Projects/formwork-cad.
The reviewer owns the new backend/tests/test_independent_reading_adversarial.py, frontend/src/features/independent-review/IndependentReviewPreview.adversarial.test.tsx, run_independent_review.py, generated synthetic contract fixture and independent-* evidence in this directory. Product corrections were made by the implementation owners. No existing product source was edited by this reviewer. No customer drawings, real database, production services, model calls, restart, commit or push were used.

## Result

No remaining blocker was found within this explicitly limited, unapproved preview scope.

- Independent backend coverage: 100 cases. Combined offline pure run with the implementation's 36 cases: **136 passed in 1.64 seconds**, exit 0, source hashes unchanged. Evidence: independent-backend-final-result.json and independent-backend-final-output.txt.
- Independent frontend: **62 passed**, 2.28 seconds overall, exit 0, source hashes unchanged. Evidence: independent-ui-final-result.json and independent-ui-final-output.txt.
- The parent's final isolated DB regression was directly checked in final-test-result.json and final-test-output.txt: **1,228 passed, 2 dependency warnings, 109.40 seconds, exit 0, source_unchanged=true**. The reviewer did not execute that DB run.
- Python AST parsing and git diff --check on the review-owned tests succeeded. The test files are new/untracked, so diff --check alone is not a content-validation claim. The tests were actually imported and executed.
- The UI owner's final aggregate type, lint, build and browser checks remain separately reported; these independent test results do not replace them.

## Authority and reading accuracy

The new comparison consumes separately supplied observations. It does not open, OCR or independently reread the original source. Origin, method, review ID, coverage and observation declarations remain unauthenticated caller assertions. Renaming a copied candidate or adding a new timestamp cannot establish independence. Matching values remain unresolved, proposal_only, unconfirmed, independent_rereading_verified=false and adoption_permitted=false.

The final implementation preserves candidate values and comparison values separately, including unknown/null, conflict alternatives and not_applicable. It reports exact dimension, orientation, axis, context, source-page, identity, omission and duplicate discrepancies. It never normalizes a different angle, swaps section axes, silently merges repeated observations, creates missing members, or fills unknown values with zero.

A complete source-page coverage assertion is needed for the stronger candidate-not-observed-in-complete-review label. Partial/unknown/missing pages instead report unavailable review observation. Even complete coverage is an assertion, not an authenticated proof that every drawing object was found.

Any comparison, coverage or identity issue prevents calling the quantity engine. A matching comparison with separately supplied supported geometry can retain the phase-5 quantity proposal, but cannot approve either the original reading or quantities. The UI deliberately displays no quantity total.

## Findings corrected during review

1. The initial syntheticOnly UI gate accepted a source-checked non-synthetic envelope while its banner claimed no customer data was used. It now requires both synthetic provenance and the explicit synthetic fixture marker. The fixed development route also only constructs fixed synthetic fixtures, does not load project/store/API data and is gated by development plus a separate explicit flag.
2. Inner comparison safety flags were initially unchecked while only the envelope was validated. The parser now verifies both levels' schema, unresolved status, authority, confirmation, adoption, review and independence flags and consistent provenance. The unsupported ready_for_review outer status is rejected.
3. The component initially dereferenced a null current identity after the model had safely rejected it. Identity binding is now null-safe, retaining the unavailable view rather than crashing.
4. One evidence item could belong to multiple observations. The backend initially duplicated its origin/evidence-ID display key, while the UI rejected duplicate keys. The final backend emits one record per origin/evidence ID and retains every owner in observation_ids; the UI displays that owner list. Candidate and comparison evidence namespaces remain distinct.
5. The real source-binding gate now verifies the session/version/generation/checkpoint/status and exact string SHA fields. Regex coercion of a one-item array into a valid-looking SHA is rejected. Harness generation starts at 1 and only advances, so the UI's generation >= 1 condition matches the backend contract.
6. The backend owner also corrected type-correspondence issues to retain relevant observation IDs and evidence references.

These were code-review findings corrected by the owners before the relevant final executions. Do not describe them as observed failing product tests when no such execution occurred.

## Independent tests

The backend fixture uses literal synthetic facts rather than the implementation owner's fixture or calculated product output. Tests cover:
- Unauthenticated original-source labels, synthetic inputs, candidate replay and renamed copies.
- Stale request/source-manifest binding withholding all old observations, evidence and quantities.
- Exact evidence document/SHA/page binding, invalid page types/ranges, missing evidence and coverage, duplicate coverage, cross-page field evidence.
- Complete versus partial omissions, extra review observations, both-side duplicate and unknown identities.
- Exact dimension, orientation, axis, mark, floor, revision and scope discrepancies with both values and origin-qualified evidence.
- Unknown, conflicting and not-applicable facts remaining distinct; detached inputs/outputs.
- Before/after authorization-context calls, pause/cancel/invalidation/source/version/generation/checkpoint changes, version conflicts and no old result after changes.
- Shared evidence owners and quantity-engine suppression on ambiguous or absent review.

The frontend tests independently exercise rerender transitions, late old identities, loading/error/empty states, malformed payloads and summary values, inner/outer safety flags, source binding, null identity, source namespace collisions, text-only rendering, read-only actions, no totals or default zeros, and development-route gate combinations.

The actual backend serializer is also tested against the actual frontend parser and component. run_independent_review.py generates synthetic-backend-envelopes.json with two cases:
- A shared evidence item owned by two observations.
- No comparison packet, preserving review_instances=null.

The generator invokes the real IndependentReadingReviewService and comparison serializer with explicitly mocked guarded source inspections. This tests Python-to-TypeScript contract compatibility, not real source-byte verification, database authorization or genuine independent reading. Both generated envelopes pass parser and render assertions. The unconfirmed/independence labels stay visible.

## Run history retained

- independent-backend-first-*: 91 passed, source unchanged. Intermediate, before added coverage and owner changes.
- independent-backend-combined-first-*: collection stopped because the offline runner had not exposed the existing test fixture module. No application assertion failed. The corrected runner adds the read-only /app/tests import path while retaining --confcutdir=/tmp.
- independent-backend-final-*: 136 passed, source unchanged. Disposable --network none --read-only container; backend bind mount read-only; invalid DB address, blank provider keys and disabled bytecode writes.
- independent-ui-first-*: Vitest startup failed because direct non-login WSL Python inherited an old Node path without node:util styleText. No app test executed. The already installed Node 22.23.4 was then used explicitly; no software was installed.
- independent-ui-second-*: 54 passed, source unchanged, before the cross-contract and exact-type additions.
- independent-ui-third-*: 60 passed / 2 failed. Both cross-contract parsers were visible as expected, but the reviewer incorrectly asserted that no role=status could exist. A legitimate provenance status note violated that overly broad selector. The test was corrected to target the withheld-result headings while retaining positive parser/render checks. This was a test-selector correction, not relaxed safety behavior or an application defect.
- independent-ui-final-*: all 62 passed, source unchanged. Vite's existing future-config-loader warning is retained.

## Visual inspection

The reviewer directly viewed the UI owner's saved screenshots:
- preview-issues-1366x900.png
- preview-matched-1920x900.png
- preview-stale-1366x900.png

The shown screen clearly distinguishes synthetic data, unconfirmed comparison, unknown values and hidden totals. The location diagram is explicitly labeled as a schematic, not the original drawing. Matched observations still say correctness is unverified. The stale view removes old issue/evidence/quantity content. No approval/adoption control or customer content was visible. Screenshot generation and browser-side interaction/network assertions are the UI owner's work, not this reviewer's. These screenshots use the standalone Vite synthetic surface, not the actual Next.js route with its shared layout/providers. They do not prove that shared Next.js components make zero requests or that the production route was exercised.

## Remaining boundaries

- Real original-image navigation, original-source reading acquisition/authentication, OCR/model accuracy, real customer/project integration, API registration, Celery wiring, quantity persistence/adoption and full project acceptance are not implemented by this preview.
- Source checks occur at operation boundaries. They do not prevent an external source change after the final inspection. The UI viewRevision token depends on a future caller correctly invalidating on source/input/geometry changes, including undo; it is not an authenticated source proof.
- The dedicated inspection service may persist its existing invalidation/pause audit state. Calling this wrapper read-only does not mean those source-protection audit writes are impossible.
- The existing ReadingReview route remains unchanged. Its early return on empty members, retained data after failed refresh, and unguarded quantity requests can retain old results. This new isolated preview must not be presented as fixing that existing route.
- Pure/mocked tests, one scoped isolated DB run and synthetic UI screenshots do not establish actual drawing accuracy, complete R5 compliance, real-world performance or production readiness.

