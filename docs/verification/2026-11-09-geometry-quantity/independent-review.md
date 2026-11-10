# Independent phase 5 review

Date: 2026-11-09. Worktree: `/home/syou/Projects/formwork-cad`. This review owns only `backend/tests/test_geometry_quantity_adversarial.py` and this report. Product corrections were made by the bridge implementation worker, not this reviewer. Existing product formulas, original drawings, real databases, approved quantities and locks were not edited. No external AI, network lookup, service restart, commit or push was performed.

## Scope and authority

Read `AGENTS.md`, `docs/formwork_calculation_explanation.md`, `docs/bottom-formwork-area.md`, phase-four resolver contracts, existing quantity code and relevant tests. The separate `rules-audit.md` and `synthetic-expectations.json` distinguish the supplied public R5 excerpt, product interpretations and unsupported deductions. This review does not claim that test success proves original-drawing accuracy or full R5 compliance.

The new bridge is an internal, non-persisting, formula-A preview of independently supplied isolated box inputs. It must retain unconfirmed/proposal-only/adoption-not-permitted status even when arithmetic is available. A phase-four match by itself has no valid geometry. Missing inputs, a missing complete cross-floor inventory, unsupported contact conditions or a stale binding must not become a computed zero.

## Independent tests

The fixture builder is independent of the implementation worker's fixtures. Expected quantities are literal handwritten values or Decimal rational arithmetic, never outputs of product formulas. The only product code called is the subject under test. Coverage includes:

- Column, footing, beam, wall, slab and foundation-beam isolated quantities, including free longitudinal ends; explicit slab and foundation-beam bottom exclusions.
- Bottom quantities as unrounded references already included in formwork, never an added total.
- Half-up rounding independently per member, then decimal addition. Two 1.375 m2 / 0.1375 m3 slab members must produce 2.76 m2 / 0.276 m3, while each bottom reference stays 1.375 m2.
- No geometry from a proposed correspondence, no artificial complete-zero empty project, no legacy observed/model value promoted into verified geometry or human approval.
- Unknown dimensions, X/Y/Z, floor elevation, floor, construction, bottom policy, openings, slopes, haunches and special faces remain unavailable rather than defaulted.
- Same XY footprint with proven Z separation may be isolated. Side contact, bottom contact, overlap, a 1 mm gap and a cross-floor contact are withheld. Floor labels never prove noncontact.
- Unknown/unsupported spatial frames, unresolved shape modifications, source dimensions or floor contradictions cannot certify another member's isolation.
- Complete inventory must cover every potential contact across floors; missing members or a current-floor-only inventory are insufficient.
- Exact source digest/page/version binding, evidence references, independent validation IDs, contradictory source axes, preserved source conflicts, explicit section mapping and stale engine hashes.
- An engine/output-validation error cannot leave a ready quantity behind. Source, rule, code and request bindings remain detached and reproducible.

## Execution method

All reviewer tests run in a new `docker run --rm --pull never --network none --read-only --tmpfs /tmp` container using the already installed `formwork-cad-backend` image. The repository backend is bind-mounted read-only. The test file is copied inside the disposable container to `/tmp`, and pytest is invoked with `--confcutdir=/tmp -p no:cacheprovider` to avoid the repository's database fixtures. `DATABASE_URL` points to an invalid localhost port, provider keys are blank, bytecode writes are disabled. No real database or service is consulted.

Core pytest invocation:

```
python -B -c "import shutil,pytest; shutil.copy('/app/tests/test_geometry_quantity_adversarial.py','/tmp/test_geometry_quantity_adversarial.py'); raise SystemExit(pytest.main(['/tmp/test_geometry_quantity_adversarial.py','-q','-p','no:cacheprovider','--confcutdir=/tmp','--tb=short']))"
```

The parent completed the final isolated DB regression described below. The DB-free reviewer runs and that scoped regression are not substitutes for HTTP/Celery integration, full CI, UI acceptance or real-drawing verification.

## Findings and retained run history

1. Initial code inspection found that numeric bounds were used as a box even when shape, coordinate frame or dimension basis was unknown/unsupported. That could falsely certify another member as isolated. It also found a quantity left assigned after output validation failed and an unreachable foundation-beam type mapping. The implementation worker corrected these before the first reviewer run.
2. First full reviewer run: **83 passed**, 1 warning, 1.29 seconds; process exit 0. Bridge SHA before/after was `3ace1c3ef1504914041a070bac80638392c131c50a5297f9563382cf6a4e82e6`; test SHA was `2c138f0c45e88c3cbd182d836c7215230481fef9924ca531516cae3571016eb1`. This was an intermediate check, not final acceptance.
3. Five additional provenance/geometry regressions then **all failed** against the same stable bridge SHA; 83 deselected, 2.36 seconds, process exit 1. Four unsafe cases returned `ready_for_review`: old evidence with the same document ID but a different SHA/revision; stale inventory evidence; unrelated inventory scope; identical source width/depth axis labels. The fifth left another member ready when a neighboring source dimension lacked a mapping. The manifest lookup incorrectly keyed only by document ID, and inventory evidence was not checked against the applicable revision/scope. These failed expectations were retained, not changed to accept the old output.
4. The implementation worker corrected those gates and the floor-context case. A further targeted run against stable bridge SHA `076d0ca26832e86210e10fba3803509fae53f810d47e5498e006750423a898b8` produced **2 passed / 1 failed**, 88 deselected, 0.71 seconds, process exit 1. Both floor-uncertainty cases passed. The independent rounding case exposed an existing formula float issue: 37.995 x 99 x 2.5 = exactly 9403.7625 m3, requiring half-up **9403.763**, but the bridge returned **9403.762**. The dimensions are inside its declared limit. The reviewer did not alter the existing formula or bless its erroneous value. The test requires an exact result or an explicitly withheld quantity.

## Final result

**113 passed**, 1 warning, 1.87 seconds, process exit **0** in the final independent DB-free run. All three source/test hashes were identical before and after:

- `backend/src/services/geometry_quantity_bridge.py`: `21ad616e06e527e1bf84a2bd47af0b080c60f8844cfb36ab03e5298b0a5ce477`
- `backend/src/services/geometry_quantity_preview.py`: `60ba921f9116b332c5ec50039eb138a3520026b39ba4f005856d2d8eb1725a16`
- `backend/tests/test_geometry_quantity_adversarial.py`: `804b8f04e3aca33d4adb37e43ab9e9e3acea4e1f7da0b6a835bdb2f57fdd46a3`

The five failing provenance/geometry regressions now pass. A narrow exact-decimal guard compares the already rounded existing-engine result with the separately derived supported-box expectation. Disagreement yields null with `legacy_formula_decimal_rounding_mismatch`; it does not replace the engine result. Cross-type sentinels cover all seven supported types plus both foundation-beam bottom policies. Existing product formulas and the global rounding helper remain unchanged.

Additional final coverage proves that calculation identities change with rule versions, reviewed engine hashes and rule-document hashes while the correspondence digest remains stable. Twelve DB-free wrapper tests cover the same authorization context on both inspections, unusable/paused/cancelled/invalidated snapshots, version/generation/payload changes during work, and the absence of automatic geometry creation. These tests use explicit mocked inspections and are not a claim of DB authorization verification.

The integration test source and final execution evidence were independently inspected. The parent ran the scoped isolated database regression: **1,076 passed**, 2 existing warnings, **104.52 seconds**, exit **0**, `source_unchanged: true`. These values were read directly from `final-test-result.json` and `final-test-output.txt`, not inferred from a status message. The recorded command includes `test_geometry_quantity_adversarial.py`, `test_geometry_quantity_bridge.py` and `test_geometry_quantity_integration.py`. The final bridge source SHA is `93d683206977d93aa735deda22231e3f8e6fb1ba946798c537192463f30db7a0`; the preview wrapper and independent test hashes remain those recorded above. This final regression follows the bridge's additional input-type correction and supersedes the earlier bridge snapshot for scoped integration acceptance.

`test_geometry_quantity_integration.py` includes actual synthetic source replacement during calculation and interleaved persistent parent pause, human-candidate edits and parent status changes. These cases passed: the preview is withheld, with existing invalidation/pause behavior preserved. The reviewer verified the saved execution evidence; the parent performed the database run. No source or test file was edited while making this documentation-only update.

The preview wrapper itself never saves quantities or advances a stage. Its dedicated inspection service may save the existing invalidation/audit/pause state when a source becomes stale; this is distinct from quantity persistence. No current independent blocker remains within the declared preview scope. This does not authorize adoption, deployment, full-project quantities or expansion to connected geometry.

## Remaining boundaries

- Independent fact validation IDs and inventory completeness are caller attestations, not authenticated human approvals. The caller must establish source authorization, current bytes, common frame and meaningful revision/scope. This function does not do that acquisition.
- Beam source kind in phase four cannot itself distinguish GIR/BEM/FGB. The more specific member type depends on separate independently verified evidence.
- Contacts, general threshold interpretation, openings, slopes, haunches, exceptional construction faces, net geometry B, volume ownership and arbitrary shapes are withheld. Two-dimensional overlap is not a contact-area proof.
- Existing 1.004 m2 contact rounding and face aggregation ambiguities stay outside this bridge. No deduction-rule rewrite or total-project certification is authorized by this review.


## Final static checks

Python AST parsing of the independent test succeeded. `git diff --check -- backend/tests/test_geometry_quantity_adversarial.py docs/verification/2026-11-09-geometry-quantity/independent-review.md` exited 0; both review-owned files are new/untracked, so this diff check alone is not a content check. The final test source was actually imported and executed by pytest. Existing Pydantic configuration and pytest-asyncio fixture-scope deprecation warnings remain, without test failures.

## Additional deployment boundary

Pinned code hashes identify files read from disk, not the identity of already imported modules in a long-lived Python process. No live service was restarted or reflected in this task. A future deployment must establish that the intended source version was actually loaded, following the repository's separate runtime procedure. Source files may also change after the final inspection; the wrapper explicitly does not claim to eliminate that external-write race.
