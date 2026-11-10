# Phase 6: isolated independent-observation review UI

## Implemented

Only new frontend files under `src/features/independent-review/` and `src/app/dev/independent-review/page.tsx`. No edits to existing API/store/member-confirmation workflow.

- Read-only renderer accepts the guarded backend preview envelope, validates the outer and inner proposal/unconfirmed flags, exact schema/status/provenance, source-check marker, binding and current/loaded identity.
- Stale, changed session/version/input revision, paused, loading, error, invalid structure, source-check mismatch and unavailable previews hide all prior detail immediately.
- Missing, duplicate, dimension and orientation findings retain candidate/comparison values and their source references. Null remains unknown, not zero. Quantity totals are deliberately not displayed or adopted.
- Evidence navigation uses origin plus evidence ID, preserving shared owners and preventing cross-origin collisions. Page, source SHA-256, original quote and normalized region are displayed. The region graphic explicitly says it is a schematic, not the original drawing. No external URLs, image fetches, unsafe HTML, API or store hooks.
- Supplied observations are not authenticated independent rereading. Even matching synthetic observations remain unresolved/unconfirmed.
- The synthetic development page requires both `NODE_ENV=development` and `FORMWORK_INDEPENDENT_REVIEW_PREVIEW=1`. It is disabled by default and always unavailable in production. No API/Celery/live CAD integration is claimed.
- The local revision token is only an invalidation token. Future integration must change it on source/input/geometry/parent changes, including undo, and must bind actual async results to the captured request identity. The synthetic UI performs no async source fetch or continuous monitoring.

## Final checks

- Vitest: **90 passed** across three files, including **62 independent adversarial tests**. Two tests consume actual backend-serialized synthetic envelopes produced with explicitly mocked source inspections, including shared evidence owners and absent comparison observations. This is a contract check, not HTTP/Celery integration.
- Targeted TypeScript: **passed, 654 source files** including transitive declarations. Targeted ESLint: **0 errors, 0 warnings**.
- Hydrated browser: **16 checks passed**, consisting of 1366×900 and 1920×900 viewports across seven states plus evidence navigation/repeated invalidation. **14 screenshots**, no horizontal overflow, page errors, console errors, write requests or external requests. Actual React TSX bundled with installed Vite, actual project Tailwind/global CSS, external font import omitted. This is not the Next authentication/CAD E2E workflow.
- Final isolated aggregate copy `/tmp/formwork-independent-ui-1gepsdg0`: Next typegen **passed**, full lint **passed with existing warnings**, production build **passed**. Full tsc **failed only on two existing missing @testing-library/user-event imports** in EditableCell and SpreadsheetCellEditing tests. No dependencies were installed.
- Original frontend source/config/package/generated files unchanged throughout aggregate checks by SHA comparison. Existing `.next` was not used or overwritten. Copies retain build evidence; no deployed service or container was rebuilt/restarted.
- Actual Next route gate was tested on an isolated copy using distinct loopback ports and a synthetic local middleware cookie: production with opt-in → **404**; development without opt-in → **404**; development with opt-in → **200**, synthetic demo present. Each test server's own process was stopped. These HTTP response checks do not establish network behavior of a hydrated shared layout or real authentication.
- `git diff --check` passed.

## Evidence

- `frontend-final-vitest.json`, `frontend-final-vitest-output.txt`
- `frontend-preview-verification.json`, `ui-targeted-types.json`, `ui-targeted-lint.json`
- `preview-{issues,matched,unavailable,stale,paused,loading,error}-{1366,1920}x900.png`
- `frontend-aggregate-verification.json`, `aggregate-*-output.txt`
- `next-route-gate-verification.json`, `next-route-*-output.txt`
- Scripts: `check_frontend_preview.cjs`, `run_frontend_aggregate.py`, `check_next_route_gate.py`

The initial Vite harness run failed because its HTML input was outside its configured root. That harness configuration was corrected and the initial log retained. Review findings fixed before final verification included the synthetic-only boundary, inner-state validation, exact digest types, null-safe identity handling, nonexistent ready-for-review status rejection and shared-evidence ownership. No actual customer drawing, external model, live data change, automatic confirmation, adoption, commit or push occurred.

## Remaining boundaries

No independent original-source acquisition/OCR, model execution, source-image viewer, production/API/Celery connection, quantity rendering/adoption, full frontend suite, real-auth CAD/admin E2E or live original-file monitoring was performed. The two missing test dependencies still prevent a full tsc pass. The original source can change after any backend final inspection; this view does not claim continuous freshness.
