# Independent review: persistent comparison rehearsal

## Outcome

No unresolved defect found in the reviewed, explicitly offline rehearsal scope after owner fixes. This is NOT approval for real model calls, production billing enforcement, customer-drawing accuracy or rollout. Final integrated regression completed: 1401 passed, exit0 and source_unchanged=true. Reviewed backend/source/test hashes match both current files and final-test-result.json. The migration source is outside the runner hash inventory but its current hash matches the reviewed snapshot. See independent-final-backend-check.json. Do not sum overlapping test counts.

## Findings and fixes

1. Comparison wrapper initially imported the wrong persistent-service module. Owner corrected the import.
2. Frozen model/budget/trial/protocol conditions initially accepted arbitrary nonempty dictionaries, and the persisted ledger was not bound to the declared provider/model/rate/source/limits. Owner added strict condition shapes and pre-reservation ledger checks.
3. The crosscheck arm initially allowed a different extraction prompt/schema than the staged arm. Owner now requires identical prompt/schema for that pair. Independent regressions cover both differences.
4. Async wrapper initially retained mutable caller input across its first await. Owner now snapshots contract/configuration/context/response before awaiting; owner added a mutation-during-await regression.
5. Rounded pdfinfo consistency is not exact raster geometry. Reviewer reproduced 72.004pt actual width becoming 73px while supplied72pt expected width is72px. A crop covering expected72px can report full_page_coverage=True, but the manifest explicitly records actual_full_page_extent_verified=False, caller-only coverage_basis and executable=False. This is an accepted offline limitation, NOT complete customer-source coverage.

## Independent evidence

- independent-renderer-result.json/output: 14 unittest cases (12 owner, 2 independent), all passed, frozen renderer/test source unchanged. The independent case covers16 fractional-CropBox/DPI/rotation configurations, full-render versus crop RGB bytes, last-pixel strips, and transformed known blue marker locations. A separate case proves the rounded-geometry limitation above.
- independent-adapter-initial-result.json/output: 10 independent cases passed in network-none/read-only Docker, reviewed source unchanged. Despite the filename, these results were collected after owner fixes. Cases reject staged/crosscheck extraction changes, placeholder conditions, stale source/geometry and non-synthetic packets; output mutation cannot certify another replay.
- test_persistent_ai_budget_independent.py: 11 independent cases cover10-session cap contention, conflicting simultaneous settlements, unknown cache billing, hostile Decimal precision, cancellation with retained accounting, and provider/model/rate/source/authorization/organization binding changes. Parent budgetfirst output confirmed all26 combined budget tests passed but detected concurrent unrelated adapter edits. Final1401 integrated rerun includes all11 independent cases and has unchanged-source evidence, superseding that initial run.
- migration-result.json and six named logs show heads/upgrade/current/downgrade/reupgrade/finalcurrent exit0 in the parent's disposable migration test. This reviewer read the results but did not execute that migration.
- independent-review-source-hashes.json records reviewed code hashes. Reconciled successfully with final integrated/current hashes in independent-final-backend-check.json.

## Remaining boundaries

Persistent claim is consumed before a transport could run; crash after commit can lose delivery or leave its outcome unknown. No HTTP exists here, so exactly-once delivery is unproved. Unknown liabilities remain held and estimated settlement never refunds reservation. The reservation amount is a caller assertion, not a token/image/tool/pricing upper-bound proof.

Budget service scope is a single budget/session/authorization binding. Actor authorization, consent/grant verification/revocation, live provider keys, organization-wide caps, independent request identity, original file bytes, linked-source/harness generation and parent/human-edit guards are not integrated. DB session version/SHA fences do not certify actual source freshness. These limitations are explicit in persistent-budget.md.

Later stages are pure supplied-geometry/correspondence/observation replays. They do not persist harness faces/calculate/verify checkpoints or inspect live DB/parent/human edits. Matching synthetic observations never establishes independent rereading or truth. Final quantities are withheld on missing, stale or mismatching review, and all results remain unconfirmed and non-adoptable.

Renderer verifies bounded clips, not end-to-end planner core ownership or model resizing. Customer exact geometry, actual full-page dimensions, unchanged12-tile budget versus25-tile large-page requirement, immutable source snapshots, and model/version input limits remain gates. No silent DPI reduction, first12-only success or automatic batching was introduced.

No live AI, billing, customer external transmission, operational DB mutation, service restart, commit or push was performed by this reviewer. Added only independent tests and verification documentation.

## Renderer follow-up (completed)

Owner added a Windows installed-pypdf metadata bridge for bounded synthetic input, source-SHA and geometry checks, and optional small-page actual raster-extent verification. full_page_coverage is now false unless actual extent is verified, independently of expected_extent_coverage. This supersedes the earlier accepted weak-name coverage limitation. An independent hostile Decimal-context regression found the new geometry arithmetic depended on ambient precision. Owner fixed extent calculation with exact integer-ratio ceiling. Final independent rerun passed22 tests (13 base, 3 independent, 6 Windows bridge), source SHA unchanged. See independent-renderer-final-result.json/output. This final run supersedes the earlier14-case renderer evidence; do not add the counts. No new packages/customer inputs/network were used.

Final renderer acceptance is limited to these synthetic fixtures. Source metadata is a caller-supplied assertion bound to SHA, not cryptographic authentication of parser execution. Windows parser floating representation is not token-exact arbitrary precision; optional actual full-raster extent check is limited to small synthetic pages. Large real drawings remain unverified and non-executable. No unresolved issue remains within this disclosed offline scope.
