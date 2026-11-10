# Existing ReadingReview regression repair

Changed production files: frontend/src/features/reading-review/ReadingReview.tsx and ReadingDrawing.tsx only. Added two sibling test files. Prior source copies, diffs and final SHA256s are saved here. Other dirty work was preserved.

Review data is bound to project/floor/full member snapshot; cleanup invalidates successes and errors. Project changes remount the scope and old store projects stay hidden. Empty members and changed source/review metadata clear old flags, symbols and images immediately. Quantities use request generations; polling and member reloads use a scope generation so A-B-A navigation cannot revive old work. Failed task polling is not treated as completed calculation. Missing/partial quantities are not shown as a zero total.

Images remount on versioned URL changes, resetting natural dimensions, zoom, drag and visibility state. Overlays require a loaded image; failed images show an error and never fall back to old source pixels. Backend source-hash URL and mismatch rejection are owned by the backend worker.

Final focused Vitest: 27 passed (14 existing model + 11 response-scope + 2 image lifecycle). Targeted lint passed. Initial added fixture type errors were fixed; final local-copy full tsc has only two existing missing user-event errors. Dependency worker owns repaired-copy aggregate checks. git diff --check passed.

Actual React Vite isolated browser checks passed at 1366x900 and 1920x900: unavailable quantity, image failure, delayed obsolete response. Six screenshots; page errors 0; all requests were three local harness GET assets, no API, mutation or external request. Source component/model/image renderer are real; store/hooks/API/EditableCell/Link/conflict dialog are mocked. Not Next layout/authentication or live service E2E. One initial harness scenario did not change the member signature and was corrected before final run.

No service restart, production API/DB/member changes, model calls, commit or push. Remaining: aggregate CI checks and independent review are coordinated by parent; no live integration/precision claim.
