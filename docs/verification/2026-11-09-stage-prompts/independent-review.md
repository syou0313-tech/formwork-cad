# Independent review: staged import grounding

Date: 2026-11-09. Scope: internal phase-3 prompt/adapter contracts and their opt-in persisted harness composition. No production database, AI provider, restart, commit, push, or adoption was used.

## Conclusion

No unresolved high-severity finding remains in the reviewed scope. The internal synthetic adapter is acceptable as an unconfirmed-proposal pipeline; this is not approval for deployment or a claim of drawing-reading accuracy.

Final evidence verified independently:
- 421 tests passed in the disposable internal-network PostGIS run, including the 85 independent adversarial cases (79 pure and 6 DB cases). Exit code 0; source unchanged.
- Independent network-disabled/read-only pure run: 79 passed, 6 DB cases deliberately deselected. Exit code 0; source unchanged.
- Current SHA256 of the three reviewed service modules and the adversarial test file matches the final integration evidence.
- The two integration warnings concern existing Google dependencies, not failed assertions.

## Findings addressed

1. Payload-only completion could not independently bind model evidence to the saved input. The opt-in composition now revalidates direct completion against persisted material, actual source/page bounds, and verified dependencies. Restarting the session without context validation is fenced.
2. Self-consistent artifact/digest edits could otherwise bypass a simple checksum. Cached and successor claims now revalidate completed artifacts against the original catalog and fingerprints.
3. A valid evidence ID does not justify an arbitrary number. Field/entity-specific caller observations are compared as canonical JSON; missing support remains REVIEW_REQUIRED, while invented observed replacements and uncertainty upgrades are rejected.
4. Unknown/conflict and conservative uncertainty downgrades are preserved, with review reasons. No fabricated zero or automatic human approval is introduced.
5. Literal-unit matching initially accepted squared/compound units and certain signed-token fragments. Independent failing reproductions were retained; the reviewed fixes pass the added cases.
6. Known-instance coverage, duplicate/foreign references, role-separated fields, unsupported units, hostile text boundaries, byte/item capacity, and human-correction replay/downstream fences are covered by independent cases.

## Explicit boundaries

- The source evidence/catalog is caller-acquired input. Its OCR correctness, field labelling, and completeness are not proven here. No phase-1 reading-to-catalog transformation is implemented.
- Exact citations and numeric-token checks are lineage/support checks, not proof that a drawing was interpreted correctly. Region-only or uncatalogued proposals remain for review.
- Match is a provisional same-source mark link. Floor/revision applicability, full drawing coverage, and actual AI accuracy remain outside this test scope.
- Faces, calculation, and verification remain deferred. API/Celery/provider wiring and formal Member adoption are absent.
- Byte/item bounds are not token/cost limits. An arbitrary synchronous callback is not forcibly interrupted by asyncio timeouts.
- The independent test counts are included in 421, not additional tests to add to that total.

Evidence: final-test-result.json, final-test-output.txt, independent-final-result.json, independent-final-output.txt. The earlier independent-numeric-output.txt records the five reproducible failures before their fixes.

