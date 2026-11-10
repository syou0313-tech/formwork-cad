# Phase 5 geometry-to-quantity rule audit

Date: 2026-11-09. Scope: repository source and saved public-standard text only. No customer drawing, database, model call, live service, network request, restart, commit, or push was used. This audit does not change existing formulas and does not certify the whole estimation engine.

## Result and minimum safe bridge

An initial bridge may call the existing **formula A** methods for an explicitly confirmed, isolated, axis-aligned, rectangular prism. It must not silently convert a matched observation, drawing bounding box, OCR dimension, or missing contact list into approved geometry.

The useful initial subset is COL, GIR/BEM, WAL, SLB, FND and FGB with all required dimensional, floor, unit, exposure and construction context. A smaller COL/SLB/FND-only subset is also safe. All accepted cases require:
- A valid member type, a source-traceable rectangle, explicit scale/unit, positive finite width/depth/height, and an unambiguous vertical datum/floor.
- Human-confirmed input provenance independent of Phase 4 matching, which is evidence of correspondence, not confirmation of physical dimensions.
- Explicitly confirmed absence of adjacent contacts, overlaps and openings. An omitted list is unknown, not an empty confirmed list.
- Explicitly flat/no slope/no haunch and no special construction condition. FND must be a flat rectangular independent footing, not a tapered foundation or foundation slab.
- Correct bottom policy for SLB/FGB, with no invented policy. For GIR/BEM/WAL/FGB isolated means both ends exposed; the existing end-face interpretation is disclosed below.
- STANDARD rule context. Do not reuse this narrow preview for NET/DIFF, custom thresholds, special shapes or special member types.
- An output identified as a fresh formula-A preview with inputs, source references, method/rule version, raw and rounded quantities, and calculation reasons. It is not a saved, adopted, approved or locked project quantity.
- Missing, stale, unsupported, unconfirmed or failed cases retain explicit states and null/unavailable quantities. A zero is allowed only when a fully supported rule establishes zero.

No write path, recalculation of saved quantities or automatic approval belongs in this bridge. Existing production calculations have additional source-evidence, geometry, slope, adoption and lock behavior not provided by a standalone formula call.

## Authorities and limits of authority

1. Repository instructions: `AGENTS.md`, section "この案件で守ること". The published standard governs; unknowns are reported with reasoning rather than outsourced to a practitioner as a substitute for the standard.
2. Saved public text: `docs/verification/2026-11-06-standard-quantities/standard-excerpt.txt:1` records MLIT R5 PDF source and extraction date. Public source: https://www.mlit.go.jp/common/001178206.pdf . This audit did not re-download the PDF.
3. Product explanation: `docs/formwork_calculation_explanation.md:14-23,183-192` explicitly distinguishes reproducibility, clause correspondence and complete drawing correctness; no blanket accuracy guarantee.
4. Bottom reference contract: `docs/bottom-formwork-area.md:3-5,15-39,43-47`.

The saved excerpt includes Chapter 2 concrete/formwork clauses, not the complete General Provisions rounding chapter. Therefore this audit can establish the repository's rounding contract, but cannot independently claim that all of its rounding choices follow the entire published R5 text.

## Dimensional and output contracts

- Formula argument order is **m, w, h, d**: width along X, height vertical, depth along Y. All three are metres. The member box uses centered pos_x/pos_y/pos_z; pos_z is floor-local center: `backend/src/services/estimation_service.py:90-96`. No floor height is inferred from a plan dimension.
- Longitudinal length L = max(width, depth), transverse thickness/beam width t = min(width, depth) in WAL and GIR/BEM/FGB. Width is not always the span: `estimation_service.py:1249-1260,1458-1468,1651-1657`.
- Formwork is m2, concrete is m3. Bottom formwork is a subset in m2 before safety factor, never an additional quantity: `formwork_result.py:11-20`; `bottom_formwork.py:11-20`; `docs/bottom-formwork-area.md:39`.
- Required structural dimensions are positive, finite and non-boolean. Null/zero/negative/non-finite dimensions are missing, not usable zero quantities: `member_input_requirements.py:7-13,41-60`.
- Static methods return raw floats, not contract-rounded totals. The production save rounds net area to 2 and volume to 3 decimals: `estimation_service.py:968-970`. The adoption path rounds each member before aggregation: `estimation_service.py:1014-1020,1058`; `estimation_service.py:443-448`.
- Half-up is implemented with Decimal after a 12-decimal floating noise normalization: `backend/src/utils/jis_round.py:8-27`. The repository's policy is area 0.01 m2, volume 0.001 m3: `docs/formwork_calculation_explanation.md:127-136`. A call with None returning 0 in jis_round is not authorization for the bridge to replace missing quantities with zero.
- Bottom values are aggregated **unrounded** and displayed to 2 decimals. Example: two bottom areas 1.005 each have reference subtotal 2.010 -> display 2.01, while two independently rounded contract areas are 1.01 + 1.01 = 2.02: `docs/bottom-formwork-area.md:47`.
- Optional construction dimensions have mixed units elsewhere: stairs riser/tread/side_depth are mm while landing width/depth are m (`estimation_service.py:327-332`); slope_rise/slope_run are mm (`slope_formwork.py:54-57,82-92`). Those are out of initial scope.

Paths in the source references below are under `backend/src/services/` unless fully qualified.

## Exact isolated rectangular formulas supported by existing A methods

Let w, d, h be metre dimensions; L=max(w,d), t=min(w,d). These formulas require no openings/contacts/slopes, and free longitudinal ends.

| Type | Existing entrypoint | Raw formwork m2 | Raw concrete m3 | Bottom subset m2 | Source |
|---|---|---|---|---|---|
| COL | EstimationService._calc_column(m,w,h,d,[]) | 2(w+d)h | wdh | 0, excluded | estimation_service.py:1114-1203 |
| GIR/BEM | EstimationService._calc_beam(m,w,h,d,[]) | Lt + 2Lh + 2th | Lth | Lt | estimation_service.py:1249-1260,1416-1434 |
| WAL | EstimationService._calc_wall(m,w,h,d,[],0.5,[]) | 2Lh + 2th | Lth | 0, excluded | estimation_service.py:1458-1468,1501-1513 |
| SLB, bottom counted | EstimationService._calc_slab(m,w,h,d,[],0.5,[]) | wd | wdh | wd | estimation_service.py:1536-1541,1590-1615 |
| SLB, bottom exclude | same method, bottom_face_policy=exclude | 0 | wdh | 0, excluded; excluded area wd | estimation_service.py:1575-1586 |
| FND, flat independent footing | EstimationService._calc_foundation(m,w,h,d) | 2(w+d)h | wdh | 0, excluded | estimation_service.py:1625-1641 |
| FGB, default bottom not counted | EstimationService._calc_foundation_beam(m,w,h,d,[]) | 2Lh + 2th | Lth | 0, excluded; excluded area Lt | estimation_service.py:1645-1681 |
| FGB, explicit bottom include | same method, bottom_face_policy=include | 2Lh + 2th + Lt | Lth | Lt | same |

The methods accept an in-memory member object with id, name, type, dimensions, centered positions and relevant bottom_face_policy. Their own validation is not a replacement for the project input gate. Several catch exceptions and return zeros with has_error=True (for example `estimation_service.py:1204-1209,1515-1519`). The bridge must check this flag and reject invalid/non-finite outputs.

COL/WAL/FND return no bottom payload directly; the production wrapper explicitly assigns NO_BOTTOM_IN_FORMULA for those types: `estimation_service.py:883-892`. Do not claim a standalone method produced an evidence record it did not produce.

Public clause support:
- COL sides: saved excerpt :71-75.
- GIR/BEM sides and bottom: :76-79.
- SLB bottom only, not outer thickness edges: :80-87.
- WAL sides, wall-beam bottom and stair-contact exception: :88-97.
- FND sides and applicable slopes, not bottom: :47-57.
- FGB sides, bottom only when required: :62-65.
- Exposed beam/wall/FGB end faces are a repository **interpretation**, not an explicit quoted end-face sentence: explanation :42-57. Connected portions of an end are omitted regardless of size. Do not conceal that interpretive step.

## Existing deductions and contacts, not promoted into initial bridge scope

### Openings
- Saved R5 excerpt :26-28 and :36-39: openings with face area <=0.5 m2 are not deducted; >0.5 are deducted. Reveal formwork is not counted.
- A implements WAL deduction = 2a and volume deduction = a times wall thickness once: `estimation_service.py:1473-1499`. SLB deducts a from bottom and a times slab thickness from volume: :1543-1573.
- SLB bottom exclusion does not suppress its concrete opening deduction: :1575-1586; `backend/tests/test_rule_acceptance.py:94-99`.
- For openings, explicit stored area is the existing source of truth; otherwise width*height. Circle is supported through its stored analytic area: `calculation_constants.py:52-57`; `backend/tests/test_rule_acceptance.py:47-55`.
- Opening integration is limited to WAL and SLB, not every geometric solid: `calculation_constants.py:143-151`; `estimation_service.py:866-879`.
- Current project settings can override 0.5: `calculation_constants.py:34-49`; `estimation_service.py:726-732`. Such a setting is not automatically an R5-compliant exception.
- Excess opening area flags error; a bounded internal zero is not a confirmed quantity: `estimation_service.py:1487-1513,1563-1581`; `backend/tests/test_rule_acceptance.py:58-67`.
- Openings are outside this initial bridge because presence, size, position, count and interactions require separate confirmed evidence. A geometrically absent annotation is not proof of no opening.

### Contacts and overlapping volumes
- Saved R5 excerpt :7-14 orders the structural portions; :33-35 specifies special contacts (beam/slab, foundation beam/base slab, equal-width column/beam, wall/slab in wall structures) deducted on the preceding part, with general contacts <=1.0 m2 not deducted.
- Product side-contact interpretation: per measured face times counterpart member, excluding stair/wall contact and unioning overlaps on a face: explanation :62-87; A helpers `estimation_service.py:99-194`; tests `backend/tests/test_estimation_standard_rules.py:40-99`.
- Equal-width column/beam also requires matching transverse location within 1e-6; contact proximity uses 1 mm: `estimation_service.py:1133-1177`.
- A beam/slab computes actual side overlap, not a floor-wide automatic slab deduction: `estimation_service.py:1218-1246`; `backend/tests/test_estimation_precision.py:77-101,116-150`.
- A slab bottom excludes beam/foundation overlap unconditionally when crossing its bottom; other eligible bottom contacts use the general threshold: `estimation_service.py:1590-1615`.
- Global solid priority is FND -> FGB -> COL -> GIR -> BEM -> SLB -> WAL. Same-type beam order is an explicit deterministic interpretation, not specified by the standard: `calculation_constants.py:87-118`; explanation :89-95.
- The slab/base slab concrete-column exception is in `calculation_constants.py:116-118` and is used by `backend/src/db/queries/spatial_queries.py:585-602,617-625`. No slab-column concrete cut is intended; bottom contact deduction is a separate question.
- Production concrete volume is overlaid using actual outline/overlap evidence, rather than always keeping rectangular A volume: `estimation_service.py:199-292,893`. Mixed openings and overlaps or non-rectangular openings may be rejected instead of guessed: :250-280.
- Consequently calling A with nonempty adjacency alone is **not** complete connected-member quantity calculation. FND A has no adjacency argument at all.

## Contradictions, interpretations and unresolved requirements

1. **General-contact threshold precision.** Saved R5 excerpt :35 says <=1.0 m2, but A rounds to 0.01 before the comparison (`estimation_service.py:69-81`), and B tests explicitly keep 1.001/1.004 while deducting 1.005 (`backend/tests/test_contact_threshold_rounding.py:13-38`). The source explains numerical-noise repair, not a published threshold-rounding clause. The saved excerpt is insufficient to certify this interpretation. Preserve existing behavior; exclude contacts from the new bridge. The JSON has a reference-only disputed case rather than an accepted bridge oracle.
2. **A beam-column aggregation.** Documentation says one measured face times counterpart (:67); A combines side and bottom coverage for each column before threshold qualification (`estimation_service.py:1360-1378`). That is materially different if each face <=1.0 but their sum >1.0. No new connected-member support until this is reconciled.
3. **Stale slab-column statement.** Explanation :69 still says column volume is deducted and unresolved as of Nov 6. Its :94 and current NO_SUBTRACTION_PAIRS say not to deduct, matching saved excerpt :68,:81-83. Treat :69 as historical/stale, not as current contract.
4. **Omitted free ends in a published product example.** Explanation :78 quotes beam gross 9.72 and result 8.64 for a wall contact, but current free-end test uses gross 10.28 and result 9.20 for a 5.4 x .4 x .7 isolated-ended beam with 1.08 bottom contact (`backend/tests/test_estimation_standard_rules.py:58-63`). This is a different end condition, or a stale example; it cannot be used without stating the end condition.
5. **Fixed standard versus overrides.** Opening threshold and slope n can be project-modified although supplied R5 gives .5 and 3/10 (`calculation_constants.py:34-49`; `slope_formwork.py:63-79`; excerpt :26-28,:36-41). Initial bridge must identify the standard configuration rather than quietly copy custom settings.
6. **Stairs volume unresolved.** Explanation :125 explicitly retains width*horizontal*rise/2 while saved R5 excerpt :99-100 requires plate thickness times clear area. Exclude STR; do not infer thickness from overall rise.
7. **Slopes and special faces.** FND taper is not supported by the slope helper (`slope_formwork.py:47-52`); its isolated box formula cannot certify a sloping foundation. Intermediate wall-attached beam tops and wall-beam undersides also require explicit construction context (saved excerpt :42-43,:95-97). No inference from a rectangular plan.
8. **Rounding provenance.** Area2/volume3 half-up per member is established product behavior, not independently re-proved against the complete R5 General Provisions in this audit. Do not repeat the helper docstring's broad JIS-conformance claim as a new certification.
9. **A preview versus adopted B.** HYBRID_B_TYPES includes the common members (`calculation_constants.py:121-126`); production adoption preserves locks and normally prefers saved B (`estimation_service.py:1014-1058`). A preview does not establish equality with adopted B on arbitrary geometry.
10. **Timestamp determinism.** Bottom evidence includes a current calculation_run timestamp (`bottom_formwork.py:85`). Quantities can be deterministic without byte-for-byte equality of complete evidence payloads.

11. **A valid isolated box can still cross a decimal rounding boundary through binary floating error.** Independent review reproduced SLB w=37.995, d=99, h=2.5 m: exact area 37.995*99 = 3761.505 m2 and exact volume 3761.505*2.5 = 9403.7625 m3. Contract HALF_UP values are 3761.51 m2 and 9403.763 m3. The reviewed formula/bridge path instead produced raw volume 9403.762499999999 and rounded 9403.762. All dimensions are integral millimetres and below the bridge's declared 1000 m bound, so existing finite/precision/bounds validation cannot rule this out. Evidence is the independent test `backend/tests/test_geometry_quantity_adversarial.py:439-453`; the reviewer reported one failure and two passes against bridge source fingerprint beginning 076d0ca. This audit did not execute that test. The 12-decimal normalization in `backend/src/utils/jis_round.py:23-27` does not guarantee correct half-up at every magnitude.

### Narrow decimal verification policy for the bridge

Preserve the existing estimation formulas and returned quantities. Before exposing a supported isolated-box result, independently derive exact decimal reference quantities from the **validated original decimal dimensions**, using the closed-form formulas in this audit, and compare at contract precision (area 0.01 m2; volume 0.001 m3). Apply this check to every allowed type and bottom policy, not only SLB. If existing-engine rounded output differs from the independent rounded reference, retain a clear precision-mismatch reason and **withhold the member quantities**. Do not silently replace the engine's result with a second calculator's value, loosen a tolerance, or adopt the result as approved quantity. Totals must remain partial/unavailable when a contributing member is withheld.

For the reproduced case, a bridge response may expose 9403.763 only if the unchanged selected engine path genuinely returns that contract-rounded value and the independent guard agrees. In the observed failing path it must withhold. An exact reference used for verification is not a new saved or adopted quantity. The JSON's `precision_guard_cases` records independently derived values separately from the reported observed incorrect result.

An additional cross-type sentinel uses the same dimensions for COL or flat FND: 2*(37.995+99)*2.5 = 684.975 m2 -> 684.98 m2, and volume remains 9403.7625 -> 9403.763 m3. This is a hand-derived candidate, not a separately executed product reproduction.

## Independent synthetic oracle

`synthetic-expectations.json` contains manually derived decimal constants and written arithmetic; no product function, database output or engine result generated these expectations. It separates:
- recommended initial accepted formula cases;
- unsupported/missing-context states with null quantities;
- existing-rule reference cases that the initial bridge must withhold;
- a disputed contact-boundary example with the literal-clause value separated from current implementation behavior;
- exact decimal precision-guard cases, separating manually derived expectations from a reviewer-reported existing-engine failure.

The fixtures are not a schema mandate for the bridge. Map only explicitly corresponding fields. Check each member, units, state and reason, not only aggregate sums. Tests executed by other workers must record their own run evidence; this audit records source inspection and clearly attributed independent reviewer findings, not its own product test execution.
