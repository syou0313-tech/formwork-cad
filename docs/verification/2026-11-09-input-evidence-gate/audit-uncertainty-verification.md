# Audit PDF uncertainty repair (2026-11-09)

## Scope

Changed `backend/src/services/audit_report_service.py` and added `backend/tests/test_audit_report_uncertainty.py`. No quantity formula, rounding helper, valid-source label, database schema, or customer data was changed. No database test, restart, install, deploy, commit, or push was performed by this worker.

## Repair

- An excluded, erroneous, or input-blocked member retains `adopted_area: null` in audit display data. The aggregation sentinel 0 is not presented as a measured zero and old A/B quantities are not used as a fallback or calculation basis.
- Exclusion reasons and input-review notices are visible per member. Excluded-source counts carry no numeric quantity and do not contribute to the detail subtotal.
- Common export notices preserve completion and page-coverage information. Partial cover/detail sums are explicitly calculated subtotals, including page-only partial reports with no excluded member.
- Partial and draft footers do not claim contractual quantities. Complete approved reports retain the existing wording. Existing approval history is retained without overriding the current uncertainty notice.

## Verification

- Dedicated pure test file: **15 passed**, 5.25 seconds, exit 0. Pytest ran with `--noconftest -p no:cacheprovider`; `QuantityReadService` was monkeypatched and a synthetic database accepted only expected SELECT statements. No real DB connection.
- Coverage: 0/null/old nonzero excluded sentinels; each exclusion signal; retained failure reason; all three valid sources and unchanged half-up rounding/safety factor; extracted partial/complete/draft PDF text; page-only incomplete coverage.
- Actual generated synthetic PDFs: excluded report 2 pages; page-partial report 1 page; complete approved report 1 page. Extracted text confirms partial notices for the first two and contract wording only for complete approved.
- First excluded-report page was rendered and visually inspected. The cover uncertainty notice, subtotal values, and excluded count are readable.
- Python AST parse and scoped `git diff --check`: passed.
- First test run: 11 passed / 4 failed. Three new assertions incorrectly expected 12.345 to round to 12.34; corrected to the unchanged helper's ROUND_HALF_UP result 12.35. One new PDF assertion crossed a legitimate line break; corrected by unwrapping extracted text. No production arithmetic was changed to satisfy these tests.

## Evidence

- `audit-uncertainty-pure-output.txt`, `audit-uncertainty-pure-result.json`, `audit-uncertainty-pure-junit.xml`
- `audit-uncertainty-pdf-validation.json`
- `audit-uncertainty-{excluded,page-partial,complete}-synthetic.pdf` and corresponding `.txt` extracts
- `audit-uncertainty-excluded-synthetic.png`

This focused check is not a full CI pass. HTTP/export DB integration is owned by the separate integration worker; no concurrent DB tests were run here. These files contain only synthetic examples.
