# Independent review results

2026-11-09. Reviewer changed no product/test source. All inspection was local and offline; no original drawings, real DB, running service or model was used.

## Stage-7 benchmark

Independently ran all 11 scorer unit tests with Python -B: PASS. Reviewed benchmark.py (the scorer is here, not metrics.py), test_metrics.py, run_offline.py and README.md. The distinction between 12 synthetic gate cases, four methods not_run, null reading accuracy/cost/time and unmeasured real-drawing accuracy is appropriate. Per-member comparison rejects cancellation of +1/-1 differences. Fixed quantity expectations are independent literal arithmetic.

Findings communicated to parent:

- Product probe examines only result["members"][0] and replaces its ID with the case name. Extra/duplicate emitted members therefore escape the scorer. Before relying on this as a product gate, assert single-member cardinality and expected correspondence identity (or score all actual members).
- Scorer lacks complete input schema validation. An independently executed calculate quantities={} pair is scored TP=1, as is an empty reading=[] pair. Current fixed synthetic expected quantities are not empty, so this does not invalidate their reported 5/7 split. Before real four-way comparison, reject malformed/incomplete oracles and require complete normalized reading fields and required quantity units.

## Frozen stale/cache patch static review

Reviewed ReadingReview.tsx, ReadingDrawing.tsx and their tests, reading_review.py, drawings.py, test_drawing_read_cache.py, and unchanged drawing-service rendering helpers.

No blocking defect identified in the requested stale/cache scope. Request epochs reject stale review/quantity responses; project-key remount and scope equality hide old payload; scopeGeneration fences ABA task/member reload. URL-keyed image remount resets dimensions/view and failures hide overlays. PDF extraction uses validated captured bytes and full-SHA key. Reading image URL carries the same captured SHA and image GET rejects a later mismatch. Existing disk image cache is content-hash-bound. Both image and thumbnail successful responses are no-store.

Coverage limits: UI quantity/input invalidation depends on store updates; no polling can guarantee immediate detection of an external file replacement after display. GET metadata refresh still commits and is not strict read-only inspection. Previously cached unversioned image URLs in other consumers do not expire retroactively. No browser viewport acceptance, HTTP/Celery end-to-end, full CI or production readiness is asserted by this review. Parent is separately running isolated integrated backend tests; dependency worker owns full frontend quality checks.

## Independent frontend execution

Ran Node 22.23.4 Vitest against the frozen isolated final/frontend copy: ReadingReview 11, ReadingDrawing 2 and readingReviewModel 14 tests, total 27 passed / 3 files. Product/test file SHA-256 equality with repository was checked afterward for these five files. No product source change. Existing Vite native-config future-compatibility warning is non-failing.

## Benchmark re-review: findings closed

Independently reran the revised 16 unit tests offline: all PASS. validate_row now checks nonempty IDs, exact required quantity keys and units, finite nonnegative numbers, hold/null, and complete normalized nine-field reading tuples. validated_probe_member rejects extra, duplicate, missing and wrong-identity product members before the single result is scored. Both original findings are addressed for the limited synthetic scope.

Inspected latest run-evidence.json and synthetic-results.json: test/probe exit 0, synthetic_acceptance_passed=true, source_unchanged=true; 12 cases, calculated TP5 and withheld TP7, no false positives/negatives or dangerous decisions. Four methods remain not_run and reading precision/recall remain null. This reviewer reran the 16 unit tests; the 12-case product rerun was performed by the benchmark worker, with evidence inspected here.

## Isolation caveat

Dependency worker reported that the temporary node_modules overlay originally symlinked .vite, allowing Vitest result-cache writes into the original .vite cache. Product source and installed dependency package content were not changed. The worker has replaced this overlay cache link with an independent directory. Accordingly, the earlier target test run was isolated from runtime/model/DB and product edits, but not wholly isolated from the original test-result cache.

## Security dependency candidate static review

Reviewed official GHSA JSON captured by security worker, source usage, middleware/config/API client and current isolated candidate lock. Source scan independently found no use-server declaration, next/image import, sensitiveHeaders or direct follow-redirects usage. Public image route exclusion in middleware exists; absence of next/image import alone does not prove optimizer endpoint absence.

GHSA-2464-fhr4-w9xw specifies glibc-based Linux image optimization and documents sharp >=0.35.5 as workaround. GHSA-p3m5-59mp-jv5r requires App Router with at least one Server Action. GHSA-mrwp-f3q8-3g9p requires a cross-realm custom sensitiveHeaders array and cross-origin redirect; the advisory explicitly reports Axios 1.20.0 did not reproduce and built-in Authorization/Cookie safeguards remained effective. Thus a version-based audit finding must not be presented as established exploitation. Runtime observations were supplied by the security worker; this reviewer did not operate on running containers.

Candidate versions Next/eslint-config-next 15.5.29 and follow-redirects 1.16.3 exceed the advisory first-fixed releases 15.5.28 and 1.16.2. Independent JSON lock diff found 13 changed package entries, excluding root metadata: 12 Next/eslint-related and follow-redirects. No unrelated package-entry changes remained after metadata normalization. Repository manifest remains Next 15.5.27: candidate is not applied or deployed.

At static review time, final clean install/typegen/tsc/lint had exit 0; final suite/build/audit remained pending. Earlier successful pre-normalization checks cannot be substituted for final candidate checks. Audit zero, if obtained, means no reported dependency advisories in that scan, not complete application security or real-browser/runtime acceptance.

## Security candidate final evidence re-review

Reviewed persisted dependency-security-candidate/README.md and final-results.json: all eight final steps have exit 0, including clean install, typegen, tsc, lint, suite, build, audit and dependency tree. README reports 845 passed / 5 skipped and audit zero, retaining the skip and non-browser/non-Alpine-rebuild limitations. Separate lifecycle-enabled npm ci has exit 0; lifecycle-lock-unchanged.json confirms byte equality to the final lock. source-preservation.json records 254 checked files, zero changed/new; service-preservation.json records six services with no start-timestamp changes.

The final README accurately separates advisory conditions, observed runtime/source evidence, unproven exploitability, remaining verification gaps, and candidate-only status. Earlier pending status above is superseded by this final evidence review. No blocking issue found. This is review of the worker's final evidence, not a second independent rerun of its full install/build pipeline. Repository adoption and deployment remain undone.
