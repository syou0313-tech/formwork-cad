# Drawing read cache regression, 2026-11-09

## Changes

- PDF word cache checks physical bytes before every lookup and keys entries by drawing ID, page and full SHA-256. Missing/corrupt sources and invalid pages cannot reuse a warm cache. Eight-entry LRU remains bounded.
- Reading review shares one validated byte snapshot between word extraction and the image URL SHA query. Unavailable sources return drawing=null rather than an old image URL.
- Original-image GET accepts an optional source_sha256 query and rejects mismatched captured bytes with HTTP 409. Existing unversioned calls remain supported. This avoids a later replacement being silently displayed against earlier text.
- Image and thumbnail success responses use Cache-Control: private, no-store. Existing hash-keyed disk cache and metadata-refresh behavior are unchanged. Pre-existing delete-gate changes in drawings.py were preserved.

## Verification

`run_drawing_cache.py cachefinal`: 24 passed (nine new cache regressions and 15 existing reading checks), source_unchanged=true. See cachefinal-test-output.txt and cachefinal-test-result.json. New cases use generated PDF/PNG bytes, mocked DB only for helper tests, and real disposable PostGIS plus in-process authenticated HTTP ASGI for image/thumbnail endpoints. Covers warm hits, replacements, missing/corrupt originals, invalid pages, bounded cache, changed URL SHA, missing-source URL suppression, cache headers, and old-SHA 409.

Runner uses unique containers on an internal Docker network, no published ports, --pull never, blank AI keys, read-only backend source mount and root filesystem, temporary synthetic file storage, and disposable database. Containers/network are removed in finally. No real project DB, original drawing, live service/API, model request, restart, commit or push was used.

## Limits

The existing validated_content helper can update Drawing metadata and commit on legacy/changed content. These GET paths are not strict read-only independent inspectors; this patch does not change that contract. Snapshot validation holds for bytes captured by each request; it cannot stop the original file changing afterward. The optional SHA query fails closed when the image request sees a different snapshot.

No-store does not retroactively evict already-stored 24-hour browser entries. The new SHA-query URL bypasses old unversioned cache for ReadingReview. Other legacy consumers using unversioned URLs can retain their old browser entry until expiry or explicit reload/cache eviction. A real-browser/live acceptance run and full backend CI were not performed by this worker.
