# Independent regression review plan

Date: 2026-11-09. Static pre-freeze review only; test outcomes are not yet asserted.

## Safety and baseline

Read AGENTS.md, .github/workflows/ci.yml, phase-6 ui-audit.md, ReadingReview/ReadingDrawing, reading_review, drawings and DrawingService. Working tree contains substantial prior work: do not reset, stash, commit, deploy, restart or use production DB/source drawings/models. Tests must run in the separately prepared isolated environment. This reviewer owns this report only.

## Required UI cases

1. Project/floor change hides prior image, overlays, flags, missing candidates and quantities immediately, before a new request resolves.
2. Same-floor changes to source drawing/page, evidence/input_status, position, deletion and dimensions invalidate results, not only the original dimension subset.
3. Old success and old failure arriving after current success cannot overwrite current results or show irrelevant errors.
4. Empty floor, temporarily mismatched project store, unmount and project remount reject outstanding results.
5. Quantity requests obey the same scope/generation rules; calculated zero remains distinct from missing/unavailable quantity.
6. Calculation polling and member reload reject responses across A->B and A->B->A scope changes. Scope-string equality alone does not fence an earlier incarnation of identical input.
7. Recalculation timeout/error clears quantities; stale finally handlers cannot unlock current refresh work.
8. Image replacement/failure does not retain old image dimensions, pan/zoom or wrong-source overlays as current.

## Required backend cases

1. A cached ID/page with changed physical bytes is revalidated and extracts new content even if persisted SHA was not updated by an external writer.
2. Missing/invalid content after cache population never serves cached words; legacy metadata validation is handled explicitly.
3. Identical validated bytes reuse extraction; page and drawing identities remain distinct; empty extraction and bounded LRU work correctly.
4. Concurrent old/new extraction does not contaminate another content digest. Cache consumers cannot mutate shared entries accidentally if downstream code modifies words.
5. Both full-page and thumbnail responses prevent unsafe browser reuse at stable URLs; permission checks and 400/404/410 paths stay intact.
6. GET validated_content may update metadata and commit. This repair must not be described as a strict read-only independent inspector.

## Acceptance boundaries

CI canonical checks: backend full pytest under isolated PostgreSQL/PostGIS/Redis; frontend Node 22 typegen + tsc, production dependency audit, lint, tests, build. Targeted regression results do not equal full CI. UI viewport requirements are 1366x900 and 1920x900 with no page errors or unintended writes; unit tests do not prove these browser outcomes. Stage-7 synthetic benchmark preparation is not original-drawing/model accuracy evidence.

## Pre-freeze observations

The in-progress frontend implementation includes request IDs for reading checks and quantities, and project-key remounting. Poll/member completion uses scope equality and therefore needs explicit ABA review. ReadingDrawing retains natural dimensions/view across URL changes and lacks an image error handler; assess under the agreed scope rather than silently claiming it is covered.
