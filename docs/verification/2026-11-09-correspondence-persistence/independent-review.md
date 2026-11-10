# Independent correspondence-persistence safety review

## Scope and isolation
Reviewed the persistent sidecar, linked source-byte verifier, legacy observation bridge, and generic harness entry-point guards. The reviewer changed only backend/tests/test_correspondence_persistence_adversarial.py and evidence in this directory. All file inputs are synthetic. Pure execution used an existing image with read-only source mount, tmpfs, no network, and blank AI keys. Database execution belongs to the parent's disposable integration runner. No production data, approval, restart, deployment, commit, or push was performed.

## Findings and fixes

1. **Confirmed candidate-axis inconsistency (P2, fixed).** A legacy field declared local_width while its source candidate declared local_depth, X, unknown, or null. All four cases originally returned transform_ready=True. Independent bridge run: 4 failed / 10 passed. The writer now rejects field/candidate axis disagreement and requires consistent nonempty candidate axes for a mapped observed axis. Independent rerun passed all 14 bridge cases.
2. **Legacy member-kind projection gap (P2, fixed).** Initial code could map an FND observation to column/beam/unknown/other without reporting a semantic mismatch. The writer added explicit supported type mapping and fail-closed unknown handling. All four independent negative cases pass. The writer additionally guards incompatible kinds across type/instance mappings.
3. **Candidate detached columns (design review, implemented).** Payload-only comparison could miss changes to independently stored name, member_type, height, column_role, pos_z, and other adoption-related columns. The new binding validates their initial baseline and includes complete candidate column content in its digest. Independent DB cases cover changes both before and after initial binding.
4. **Concurrent generic access (design review, implemented).** Checking for a sidecar before the project lock alone is insufficient: a concurrent persist can bind the session while generic claim waits. The guard now rechecks after locked populate_existing. An independent deterministic interleaving test exercises this path.
5. **Stale invalidation response state (P2, fixed in review).** _verify previously replaced its local state copy, so invalidation could save a new generation/paused state but return the caller's stale state. It now updates the caller-visible state. An independent DB case compares returned and persisted state.
6. **External lifecycle rewind (P2, fixed in review).** Invalidating a checkpoint must not turn APPLIED/COMMITTING/READY back into INCOMPLETE. The writer preserves externally advanced/terminal session status while invalidating the sidecar. Independent DB cases check all three statuses.
7. **Generic replay entry points (reviewed).** Existing bound sessions are rejected by generic start, inspect, claim, complete, retry and resume. The private dedicated access path verifies every linked source. Six independent DB cases cover these operations.
8. **Unsupported applicability promotion (P2, fixed).** A not_applicable mapping must not hide legacy unknown/candidate dimensions or invent applicability for thickness/diameter. The bridge now accepts only unknown or supported exact observed projections. A positive independent baseline and eight negative applicability/conflict cases passed.

## Independent tests
- Final file and bridge tests: **44 passed**, 33 DB cases deselected, 2 existing dependency warnings, 0.29 seconds.
- Relevant source SHA-256 values were unchanged across that run.
- Evidence: independent-pure-final-output.txt and independent-pure-final-result.json. The preceding 35-case run is retained separately.
- Initial file-only run: 21 passed.
- Initial bridge run exposed the four axis failures described above.
- The complete independent test file contains **77 cases: 44 pure + 33 database**.
- Final parent integration: **887 passed**, 2 existing dependency warnings, 92.19 seconds, exit 0, source SHA before/after unchanged. This includes all 77 independent cases.
- The reviewer read final-test-output.txt and final-test-result.json directly and independently matched the current test file and all three new service hashes to the recorded final hashes.
- First integration is retained: 857 passed / 4 axis failures, source changed during execution. It is not the final acceptance run.
- Independent final AST inspection of the three new services and allocated test file passed. Parent final-source-check.json also records AST success, diff-check exit 0, and no unrelated pre-existing source changes.

Coverage includes same-size byte mutation with restored mtime, identical-byte inode replacement, DB path changes, traversal/prefix escapes, root/parent/leaf symlinks, hardlinks, FIFO refusal, aggregate limits, source metadata disagreement, mutations during hashing, detached snapshot exports, persistent idempotency, revision/scope changes, invalidation latching, authorization, human-column edits, generic-access races, pause/cancel/resume, and legacy tile overlap/touching without forced merge.

## Explicit guarantee boundaries
- Database row locks do not prevent external filesystem writes. Hash/stat/path rechecks detect the tested races; they do not provide an atomic multi-file filesystem transaction or guarantee no change between the final check and commit/return, or afterward. Immutable versioned storage or cooperative writer locks are not implemented.
- Revision/scope/floor applicability semantics are independently supplied, not established by Drawing metadata. Request changes are detected, but there is no authoritative revision registry or automatic external revision-event invalidation.
- A complete match checkpoint does not automatically create the trusted multi-document request. That request is explicit independent input, with no automatic promotion from old AI observations.
- Hashing proves equality to stored bytes, not PDF page decoding, OCR truth, geometric correctness, quantity correctness, human confirmation, or approval.
- This remains an internal proposal-only checkpoint. Production API/Celery/UI integration, downstream geometry/calculation/adoption, real-model evaluation, full CI, and live end-to-end acceptance remain outside this review.

## Independent conclusion
No unresolved reproduced defect remains within the reviewed internal, synthetic-test scope. The frozen-source integration result supports this opt-in proposal-only checkpoint and its fail-closed boundaries. It does not authorize public rollout or claim complete drawing interpretation, atomic filesystem freshness, quantity correctness, or human approval.
