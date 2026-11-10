# Phase 6 existing review interface audit

Date: 2026-11-09. Repository: WSL Ubuntu /home/syou/Projects/formwork-cad. Branch: codex/cad-preflight-bottom-audit, HEAD: 3ef8316.

## Scope and outcome

Read-only static audit of the existing frontend review routes, evidence confirmation gates, and phase 4/5 services. No runtime calls, database access, production operations, restarts, model/network requests, code changes, commit, or push were performed. This document is the only file owned by this audit. Findings are code observations, not live reproduction or acceptance evidence.

Safest phase 6 UI integration: an explicitly enabled, non-production, synthetic preview route with a pure renderer and no project loader, live API request, Member mutation, confirmation, quantity save, or adoption. Keep its UI contract separate from MemberInputStatus. A later live integration must go through services/api.ts and useProjectStore and preserve all backend source/version bindings.

## Existing frontend entry points

- frontend/src/app/projects/[id]/page.tsx:164-166 links the CAD header to /projects/{projectId}/review.
- frontend/src/app/projects/[id]/review/page.tsx:6-11 mounts ReadingReview after hydration.
- frontend/src/features/reading-review/ReadingReview.tsx:48-58 mounts project loading, undo/redo, Member update/confirmation/delete functions, and calculation.
- ReadingReview.tsx:69-89 fetches floor checks after input changes and clears selection on floor changes. It is a normal editable workflow, not an independent inspection harness.
- ReadingReview.tsx:205-233 confirms rows and creates missing-symbol Members. Reusing this component would introduce mutation capabilities into a preview.
- frontend/src/features/reading-review/ReadingDrawing.tsx:27-32 derives displayed boxes from stored Member XY and dimensions. The image overlay is comparison assistance, not independently measured geometry.
- frontend/src/components/DrawingTraceModal.tsx:65-79 picks the Member source and image URL; :110-124 separates imported, derived, and current values. It mounts the normal Member input review form and is not a safe pure preview component.
- frontend/src/components/MemberInputEvidence.tsx:43-58 labels AI/PDF data as unconfirmed candidates, preserves alternatives, and warns that section axes and page-normalized boxes are not world geometry. Useful presentation semantics, not independent validation.

## Existing API and store paths

- frontend/src/services/api.ts:619-625 defines MemberPatchBody, including expected_input_fingerprint and separate evidence_resolutions.
- api.ts:659-669 defines ReadingReviewData and readingReviewApi.get(floorId).
- api.ts:672-680 routes Member mutation via membersApi.patch/batchPatch.
- frontend/src/store/useProjectStore.ts:678-740 registers evidence in a separate serialized operation. It blocks locked/deleted/approved scopes, binds the saved fingerprint, checks server issue IDs, state, note, source and page, then invalidates calculation.
- frontend/src/types/inputReview.ts:10-29 separates pending/resolved/stale evidence state and quantity_blocking.
- frontend/src/components/MemberInputReviewForm.tsx:111-125 checks read-only state, dirty input, pending evidence, and matching saved context; :198-203 refuses confirmation before the separate evidence step.

Do not route preview results through resolveMemberEvidence, submitMemberReview, confirmReadings, or normal is_confirmed. An independent inspection result is not the user's input confirmation.

## Backend confirmation gates

- backend/src/services/member_evidence_review.py:197-209 requires a source context with valid drawing/page/SHA.
- member_evidence_review.py:212-246 accepts evidence only when the saved context fingerprint and source context still match, otherwise preserves pending/stale and quantity_blocking.
- member_evidence_review.py:250-302 requires current saved input, a valid source, a known drawing-evidence issue, and a human note/actor registration. Stale fingerprint returns 409; absent source returns 422.
- member_evidence_review.py:368-426 hydrates context from Drawing DB metadata only. It does not rehash original file bytes.
- backend/src/services/member_input_review.py:114-157 combines missing inputs, basis, position/level, shape, and evidence issues. :160-170 refuses confirmation if any issue remains and writes a fingerprinted v2 human confirmation.
- backend/src/api/members.py:786 onward invalidates evidence/confirmation after input changes. Preserve these gates unchanged.

## Existing read endpoints are unsuitable as independent proof

### Reading-review checks are member-dependent and can reuse old text

backend/src/api/reading_review.py:68-89 selects the most common source drawing/page, derives an overlay from grid labels or existing Members, then runs checks. It does not independently inspect every linked original page.

Its _page_words cache (:26-40) is keyed only by drawing ID and page, without the content SHA. A cache hit returns before revalidating bytes. Do not treat these flags, missing-symbol guesses, or overlays as independent original-source observations.

### Original-image GET can write and can be served from browser cache

backend/src/api/drawings.py:120-148 serves the original page. The URL has no content hash and the response allows private max-age=86400 browser caching.

The endpoint calls DrawingService.validated_content. backend/src/services/drawing_service.py:201-238 reads and hashes bytes; when metadata is legacy or changed, it can remove image caches, update Drawing MIME/size/page count/SHA/validation version, and commit. Therefore a GET/render of this existing image is not a strict read-only operation. The same helper is called by reading-review's PDF text extraction.

For a future live independent inspector, use explicitly captured, hash-bound source bytes and a purpose-built read-only rendering path, not the existing image/text helpers. A synthetic preview should use embedded synthetic artwork and clearly label it.

## Phase 4/5 bindings and intentional audit writes

- backend/src/services/drawing_correspondence_harness.py:143-166 verifies all linked Drawing DB hashes/page counts and captures bounded physical-file snapshots under locks.
- :238-265 checks saved content, parent binding, source snapshots, regenerated resolver content, and a final physical source recheck.
- :204-218 invalidates the correspondence checkpoint, advances generation, pauses the parent, and interrupts running units while preserving an externally advanced lifecycle state.
- :221-235 returns payload only for a verified, unpaused, uncancelled UNCONFIRMED checkpoint.
- :308-317 inspect is NOT strictly read-only: its stale/corrupt path persists the above audit/pause state.
- backend/src/services/import_harness_service.py:82-101 and :204 contain the generic-path correspondence guard. Do not bypass it.
- backend/src/services/geometry_quantity_preview.py:30-40 requires the guarded unconfirmed/pending snapshot.
- :42-51 withholds preview=null and returns unresolved with adoption_permitted=false.
- :56-79 calls inspect both before and after proposal computation and refuses binding/version changes.
- :80-89 still labels available results proposal_only, unconfirmed, and not adoptable. It explicitly notes that source files can change after the final check and that independent geometry validation is not authenticated.
- backend/src/services/geometry_quantity_bridge.py:455-470 represents calculation failure as quantities=null with reasons, never completed zero.
- :477-489 only returns totals when every member is ready_for_review. It sums rounded member quantities. ready_for_review is not confirmed or adopted.

Any future API exposing the existing guarded inspect/preview must accurately account for intentional invalidation writes rather than present it as a pure read-only GET.

## Recommended renderer contract and regression cases

- Explicit preview-only/unconfirmed/not adopted label, and prominent synthetic-data label for the isolated fixture route.
- Separate original source identity/page/SHA, observed literal values, comparison result, proposed geometry, and proposed quantities.
- Keep all unresolved/conflicting/unknown alternatives and their individual reasons visible.
- Render missing/null/withheld quantity as unavailable or unresolved, not 0. Do not compute a new total when the backend totals is null.
- Never show stale, invalidated, cancelled, paused, wrong-version, or wrong-binding preview values as current. Hide old payload on failure and explain the reason.
- Preserve document/page/observation identifiers and normalized bounding-box units; never relabel an observation rectangle as world geometry.
- No accept/apply/confirm/save/recalculate buttons. No existing Member form or project hook mounted by the synthetic route.
- If asynchronous live loading is introduced later, clear on project/session/source/version changes and reject late prior-scope results in the store.
- Unknown response versions, malformed/empty evidence, partial candidate sets, stale source checks, and contradictory readiness flags should fail closed.
- Tests should include current-unconfirmed, partial unresolved, source invalidation, paused/cancelled, changed generation/version, absent preview, null totals, empty evidence, unknown schema, and available quantity that remains not adoptable.

## Remaining verification

This audit does not validate newly authored phase 6 code, browser behavior at 1366x900/1920x900, request counts, runtime isolation, full CI, or original-drawing/model accuracy. The audit findings were sent promptly to the backend and frontend phase 6 owners.
