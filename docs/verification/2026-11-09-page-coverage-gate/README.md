# Page coverage safety gate (2026-11-09)

## Scope and acceptance boundary

This stage makes existing drawing coverage a page-by-page human review. It does not read or correct any customer drawing. Branch `codex/cad-preflight-bottom-audit`, starting HEAD `3ef8316`; existing dirty changes were retained. No migration, deployment, service restart, dependency installation, commit or push was performed for this stage.

- States are `pending`, `reviewed`, `excluded`, `failed`. AI classification is independent and never proves a human review. Failure remains visible until explicitly reviewed with evidence.
- Every current drawing/page must be submitted exactly once. Reviewed/excluded/failed entries need a reason. A page with linked members cannot be excluded. Partial work can be saved without claiming completion.
- Whole-scope confirmation requires terminal states, a global reason, valid page counts/content hashes and valid member source links. Changes to content, page count, classification, members or quantity basis invalidate review. A review-save token also prevents overwriting another reviewer's changes.
- Old one-checkbox reviews are retained but never upgraded automatically. Existing approval settings, saved quantities and locks remain untouched by reads. Legacy AI members without usable provenance remain partial, which can change their display from total to known subtotal.
- A missing source page or drawing cannot escape through a zero member count. Deleting the last drawing through the API leaves an invalidation record; retained source/AI provenance also keeps the gate active. A genuinely manual project without drawing evidence or review history retains its earlier contract.

## Propagation

The shared completion is used by normal/net/diff quantity reads, direct estimation responses, project cards and report readers. Safe member quantities remain a subtotal; page counts are not mixed into member counts. Submitted and preview exports retain draft/subtotal labels and page-review warnings. Long generic PDF and MLIT Excel notices wrap without changing quantities.

The separate bottom-formwork API returns the page coverage state too. Until drawing review is complete, project/floor totals are null while known areas remain available as subtotals. Its panel explains the missing review. The ordinary calculation dialog also distinguishes page review from missing member quantities.

## Evidence

- `baseline.json`: pre-stage hashes and existing change boundary.
- `before-tests.txt`: fail-first proof before the new validation function existed.
- `run_pure_tests.py`, `pure-tests-output.txt`, `pure-tests-result.json`: DB-unreachable synthetic regression suite. Final: **255 passed**, 15.85 s, exit 0 (31 new page-gate cases plus previous focused cases).
- `backend/tests/test_page_coverage_integration.py`: independent 1×1×1 m synthetic column with fixed 4 m² / 1 m³ expectation; actual HTTP/SQL/export paths, concurrent review tokens, read-only physical row versions, legacy approvals and source loss.
- `run_related_integration.py`, `related-integration-output.txt`, `related-integration-result.json`: dedicated PostGIS integration and related regressions. Final: **253 passed / 3 deselected**, 216.16 s, exit 0. Includes all 15 new page-coverage integration cases plus existing human review, drawing storage/deletion, bottom quantity, report, project, approval and cross-organization regressions. Do not add these counts to pure tests as a unique total; some tests overlap.
- `isolated-database-created.json`: unique test DB. The runner verifies the exact connection, disables stale-connection termination and allows fixture table cleanup only inside that DB. The database itself is retained, not dropped. Final size 38,292,627 bytes; two synthetic member snapshot rows remain, zero other connections. File fixtures use a newly created `formwork-page-gate-*` temporary directory, never the product upload directory. See `isolated-database-retained.json`.
- [Frontend validation](frontend-verification.md): actual TSX with synthetic API/auth, 23 DOM cases plus 9 save/cache synchronization cases; targeted typecheck of 555 sources and lint succeed; isolated 1366/1920 viewports: 10 cases / 14 screenshots. These are not a live deployed application.
- `frontend-vitest-result.json`, `frontend-vitest-output.txt`: after WSL was restored independently, existing Linux Node 22.23.4 / Vitest 4.1.11 ran the 6 affected test files: **54 passed**, 8.56 s, exit 0. This supersedes the earlier Windows-specific runner blocker; no dependency installation was required.
- `frontend-full-tsc-output.txt`: full `tsc --noEmit --incremental false` rerun on WSL: still exactly 11 existing errors (9 stale generated auth route references, 2 missing user-event imports), nonzero (execution wrapper exit 1). No new typecheck errors from this stage.
- `backend-critical-lint.txt`: syntax/undefined-name critical Ruff rules pass on all selected backend changes. New coverage module and its pure test also pass configured Ruff rules. Other legacy file style warnings are not claimed as a full-lint pass.
- `protected-files-result.json`: login source/tests, package/lock, tsconfig, next-env and existing generated type files retain previous hashes. `backend-frozen-source-hashes.json` matches the source used for final integration.

Initial integration was **237 passed / 16 failed / 3 deselected**. The first result is preserved as `first-related-integration-*`: two new tests used FastAPI's old error key instead of the repository's `error.message`; five old exact-dictionary expectations did not include the new coverage object; nine drawing storage tests reached a non-writable product uploads directory. Expected errors (422/409) already occurred correctly. Expectations were made explicit and the file fixture boundary moved to a newly created test-only temporary directory. No permissions were loosened and no writes were retried against the restricted product upload path.

## Still unverified / deliberately excluded

- Full backend CI, full frontend test suite, Next build and live app/browser-to-Celery flow are not accepted by these focused results. The six targeted standard Vitest files passed on WSL; the earlier Windows runner blocker remains an environment-specific result. Full tsc still fails on the same 11 pre-existing generated-route/dependency errors. Dependencies and generated build output were not changed.
- Three pre-existing PDF regression cases require absent `pdftotext` on Windows and remain explicitly deselected. New PDF cases use already-installed PyMuPDF.
- No actual all-page comparison or correction of the Yellow Hat project's 66 members was performed. Missing reference relationships, conflicting section schedules and general `unresolved_fields` need their own next scoped design; this stage does not infer dimensions or automatically resolve them.
- Source records lost before this change with no remaining provenance at all cannot be reconstructed. Actual drawing hash integrity against files still relies on the existing upload/validated-content path; no bulk file migration/read was performed.
