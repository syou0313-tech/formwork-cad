# Independent correspondence review

## Result

The current pure resolver and read-only adapter preserve the stated proposal-only boundary. No additional blocking defect was identified within that limited scope.

Independent synthetic adversarial tests: **84 passed**, exit 0, 0.25 seconds in the final independent run after the adapter UUID correction. The isolated runner used the existing backend image, `--pull never --network none --read-only`, a read-only source mount, temporary scratch storage, and `--noconftest`. It did not connect to a database. The resolver, adapter and independent test file hashes were unchanged during this run. See `finalindependent-adversarial-result.json` and `finalindependent-adversarial-output.txt`. The earlier 84-case run is retained separately.

The parent subsequently ran the final disposable-DB integration suite: **622 passed**, 2 dependency warnings, exit 0, 50.97 seconds, source hashes unchanged. This reviewer directly checked `second-test-output.txt` and `second-test-result.json`. That run includes the independent cases; test counts across runs must not be added.

## Cases covered

- Separate type observation IDs, type entity IDs, instance observation IDs and instance entity IDs. Missing entity identity cannot be replaced by an observation ID to select a type.
- Exact F2 versus F2A, F20, punctuation, case, whitespace and full-width variants. Explicit wrong references remain visible with rejection reasons.
- Observed floor, common design-release and applicability-scope mismatch. Unknown, conflicting or not-applicable context never becomes a successful fallback.
- Manifest revision/scope unknowns or disagreement cannot be repaired by a plausible observation.
- Multiple possible types, unresolved competitors, dangling and repeated candidate references, repeated type or instance entities from different observations.
- All original observations, source SHA/page, evidence registry and page regions remain present. Duplicate source evidence, source mismatch and out-of-range pages are rejected.
- Rotated F2 retains width 800 mm, depth 1600 mm and thickness 450 mm. No dimension swap, geometry or quantity is generated.
- Unknown orientation, grid reference and section axes remain explicit review reasons. Rotation cannot fill an unknown section axis.
- Unknown/conflicting section dimensions remain null with their alternatives rather than becoming zero.
- Extra dimension, quantity, human-correction or approval fields in instances are rejected. Boolean and nonfinite numeric orientation values are rejected.
- Returned observations are detached copies. Drawing text cannot grant approval.
- Input ordering is preserved independently of deterministic reference decisions.

## Adapter code review

Inspected `drawing_correspondence_adapter.py` end to end:

- Each propose and explicit replay validates canonical drawing IDs and a bounded manifest.
- Authorization and source checks query the project organization, active actor and allowed role, floor membership, and every linked drawing in the same project.
- Shared locks are acquired in project, actor, floor and ordered drawing order and held through deterministic proposal/replay comparison.
- Missing sources, changed SHA/page counts and duplicate document IDs are rejected.
- Replay recomputes the complete artifact from a separately supplied original request and compares the full output. Recomputing a digest over altered output alone does not make it acceptable.
- No ImportSession, ImportCandidate, Member, review or approval writes occur.

The adapter author's new DB tests were read by this reviewer and executed by the parent in the disposable DB runner. The final evidence was directly checked: all 24 DB cases that initially stopped at UUID validation now pass, including authorization, linked-source changes and replay checks. The parent found the initial UUID compatibility issue during the first isolated DB run; see the correction below.

## Important limits

1. This remains a standalone proposal function and read-only snapshot adapter. The persisted import harness, API/Celery, UI, formal adoption and downstream geometry/calculation are not connected.
2. The source check covers database metadata, not file bytes. Direct file replacement without registered SHA update is outside this check.
3. Trusted field observations are supplied independently by the caller. This layer does not verify OCR or infer accurate fields from raw drawings.
4. A shared `revision_id` must mean an independently established common design/applicability release. Equal local revision labels on two drawings do not establish compatibility. This semantic mapping is not verified by the DB adapter.
5. A valid `floor_id` proves project membership, not the depicted floor. Semantic floor/scope assertions remain caller inputs.
6. Hashes are equality checks, not authenticity signatures. Replay requires an independently retained original request. There is no automatic invalidation after return or persistent stale-human-review fence in this standalone adapter.
7. Unconfirmed identity proposals may be returned with unknown orientation. They remain review-required and geometry-unavailable; no geometry adoption should consume them.
8. Real drawings, external AI, accuracy/cost, running services, full CI and HTTP-to-Celery acceptance were not tested.

## Initial test expectation correction

The first independent run returned 71 passed and one failed assertion. The test had required no proposal when a supplied F2A reference coexisted with an independently compatible F2 observation. The implementation preserved both candidates, marked F2A incompatible with `mark_mismatch`, and proposed only F2. That is consistent with the declared reference-only behavior. The assertion was corrected to require the exact F2 choice and retained F2A rejection. No product defect or product fix is claimed for that failure. Twelve more adversarial cases were then added, leading to the 84-case run.

## Changes owned by this review

- `backend/tests/test_drawing_correspondence_adversarial.py`
- This review and `run_adversarial.py` plus generated results in this evidence directory.

No existing product file, live database, running service, model endpoint, commit or push was changed by this reviewer.


## Parent-found integration issue and independent correction check

The parent's first isolated integrated run returned 587 passed and 24 failed with source hashes unchanged. The failed adapter cases stopped at scope-ID validation because asyncpg returns a UUID subclass and the initial adapter required `type(value) is UUID`. These failures did not exercise the intended DB authorization/source-change checks and must not be counted as their success.

The adapter author corrected this to `isinstance(value, UUID)` and reconstructs a standard UUID from its bytes. Canonical string validation and the JSON manifest's string-only contract remain unchanged. This reviewer read the initial failure traces, reviewed the fix, then independently executed all 11 focused regressions with actual asyncpg UUID objects in a read-only, network-none container: **11 passed, 46 deselected**, exit 0, 0.55 seconds, source hashes unchanged. See `independent-uuid-result.json` and `independent-uuid-output.txt`.

The independent 84-case adversarial suite was also rerun against the corrected code and passed with stable hashes. No additional review blocker remains within the documented standalone proposal/snapshot scope. The parent-owned final DB rerun is complete and its evidence was directly verified: 622 passed, exit 0, source hashes unchanged in `second-test-result.json` and `second-test-output.txt`. No source or test files were changed during this document-only update.
