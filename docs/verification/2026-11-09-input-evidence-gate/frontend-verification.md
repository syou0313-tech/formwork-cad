# Evidence-review frontend verification (2026-11-09)

## Implemented

- Existing clear/manual/typed-level input flow remains unchanged. The final server resolution_kind discriminator keeps typed_input items in the dedicated level, basis or shape fields and never offers per-item registration for them; only drawing_evidence items use the second-stage dirty gate. Server-listed unresolved dimension, axis/member, candidate or reference issues use a separate second stage.
- The form shows saved dimensions, the saved source drawing/page, concrete pending or stale items, and whether semantic inputs are dirty. Dirty inputs must be saved before a per-item explanation can be registered. Partial resolution cannot confirm the member.
- Each explanation is sent through the store and services API as a separate PATCH with empty changes/expected, expected_input_fingerprint and evidence_resolutions. It uses the saved drawing/page and does not combine adoption changes or generic confirmation.
- Resolution success requires the returned member id, context, issue state, note and source to match. General check flags do not change the semantic dirty context. Final confirmation appears after the item-specific stage.
- Synchronous action locks prevent repeated submissions. Component identity includes project and member; closed or replaced forms ignore pending responses. Context changes while a request is pending cannot revive the old proof. Store requests are serialized with ordinary member edits and cannot apply a result after navigation away and back.
- Existing field-level merge/conflict handling remains. Conflict records do not offer an overwrite path for evidence registration. Failed saves retain input and do not become confirmation. Failure-triggered project reloads use the existing onlyIfCurrent guard.
- Successful evidence registration invalidates the quantity cache before reading it again, also triggering the independent bottom-formwork panel refresh. The new bottom-formwork reason describes unresolved original-drawing correspondence, including same-floor deduction effects.
- Raw AI/PDF evidence remains read-only, with full raw JSON including schedule/plan records. String or malformed unresolved entries and entries beyond 32 are displayed rather than silently dropped.

No customer dimensions were corrected, no F2-wide substitution was applied, and no blanket direction requirement was introduced. No deployments, service changes, dependency installations, real-data writes, external AI, commits or pushes were performed.

## Tests and quality checks

- Standard WSL Node 22.23.4 / Vitest 4.1.11: **10 files, 142 passed, 0 failed**, 22.18 seconds. See frontend-evidence-vitest-result.json, frontend-evidence-vitest-report.json and frontend-evidence-vitest-output.txt.
- Includes 20 new actual-TSX flow cases, 9 new store cases, 2 additional raw-evidence cases and 1 bottom-panel reason case, plus existing form, modal, save-queue, edit-history and project-read regressions.
- Covered dirty-to-save-to-item-registration, per-item source/context payloads, partial/full resolution, re-edit invalidation, missing source and explanation, save/registration double clicks, null/throw/unchanged failure responses, manual retry, close/reopen, member changes, project away/back, stale context, serialized pending edits, 409 conflict, lock/approval and source/context mismatch.
- Scoped TypeScript: 12 affected frontend files plus transitive imports, **550 source files, zero diagnostics**. See frontend-evidence-review-types.json.
- Scoped ESLint: **0 errors, 0 warnings**. See frontend-evidence-review-eslint.json / .txt.
- Full tsc --noEmit --incremental false: **still fails on exactly 11 pre-existing errors**: 9 stale generated auth-route references and 2 missing @testing-library/user-event imports. No generated files or login files were edited. See frontend-evidence-full-tsc-output.txt.
- git diff --check over frontend/src passed.

The failure-path tests intentionally emit some error logs; two older form cases also emit existing React act warnings. They are not hidden or counted as test failures.

## Offline viewport verification

check-evidence-review-ui.cjs renders actual review-form TSX with synthetic responses and saves six states: dirty, saved, partial, resolved, stale and conflict-result. The store's actual 409 handling is separately tested in Vitest; this renderer uses its null result. Four additional actual-TSX checks verify typed-only level/shape/basis flows and mixed typed/drawing issues.

check-evidence-review-viewports.cjs uses installed headless Chrome, file URLs only, actual Tailwind/global CSS and the trace modal's 420px review-column / 88vh dimensions. It tests each state at **1366×900 and 1920×900**.

- **12 layout cases, 24 screenshots**.
- **0 horizontal/document overflow, 0 out-of-panel controls, 0 page errors, 0 external requests**.
- All save/registration/confirmation actions can be scrolled into the visible viewport.
- Initial and item-stage screenshots are stored as isolated-evidence-*.png. Results: frontend-evidence-review-viewports.json.
- Representative screenshots were visually inspected.

This is actual TSX state testing plus static isolated browser layout, not a live hydrated Next application. The source drawing is a placeholder and contains no customer data. External font imports are removed for the offline run. Full frontend CI/build, live browser-to-API behavior, and original-drawing correctness are not claimed.

## Reproduction

Use installed Node 22 in WSL, repository root:

- node docs/verification/2026-11-09-input-evidence-gate/check-evidence-review-quality.cjs
- node docs/verification/2026-11-09-input-evidence-gate/check-evidence-review-ui.cjs
- The Vitest file list is recorded in frontend-evidence-vitest-result.json.

Run check-evidence-review-viewports.cjs using installed Windows Node against the repository UNC path; it explicitly selects installed Windows Chrome and rejects all non-file requests.

## Existing-change protection

The frontend worker did not edit package.json, package-lock.json, tsconfig.json, next-env.d.ts, generated .next files, or either existing login source/test file. Existing page-coverage and login changes were retained.

A complete start-of-this-stage hash snapshot of those protected files was not taken, so this report does not claim independent before/after hash equality for them. frontend-evidence-protected-current-hashes.json records the final hashes with that limitation. No dependency install, Next type generation, application restart or deployment command was run.

A temporary WSL service timeout interrupted one attempted edit before execution. The unchanged file was checked through the same authorized UNC path, the small typed-input edit was applied there with LF preserved, and WSL later recovered without service intervention. The final 142-test suite and scoped quality checks ran again on WSL. Windows offline actual-TSX/type/lint checks also passed; the portable type harness explicitly includes the already-installed Node declarations.
