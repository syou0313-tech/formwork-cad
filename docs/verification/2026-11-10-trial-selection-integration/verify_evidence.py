"""Check that saved verification refers to the current source, without rerunning it."""
from pathlib import Path
import hashlib
import json

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
checks = {}
browser = json.loads((OUT / 'browser/results.json').read_text())
checks['browser_source_matches'] = all(
    hashlib.sha256((ROOT / 'frontend/src' / name).read_bytes()).hexdigest() == digest
    for name, digest in browser['source_hashes'].items()
)
checks['browser_passed'] = browser['exit_code'] == 0 and all(item['passed'] for item in browser['checks'])
checks['browser_source_stable'] = browser['source_unchanged'] and browser['snapshot_matches']
ui = json.loads((OUT / 'ui-verification.json').read_text())
checks['ui_source_matches'] = all(
    hashlib.sha256((ROOT / 'frontend' / name).read_bytes()).hexdigest() == digest
    for name, digest in ui['source_hashes'].items()
)
checks['ui_all_checks_passed'] = {item['name'] for item in ui['checks']} == {
    'focused', 'typegen', 'typecheck', 'lint', 'tests', 'build'
} and all(item['exit_code'] == 0 for item in ui['checks'])
checks['ui_source_stable'] = ui['source_unchanged_during_checks'] and ui['snapshot_unchanged_during_checks']
backend = json.loads((OUT / 'backend/final-result.json').read_text())
checks['backend_source_matches'] = all(
    hashlib.sha256((ROOT / 'backend' / name).read_bytes()).hexdigest() == digest
    for name, digest in backend['before_sha256'].items()
)
checks['backend_passed'] = backend['exit_code'] == 0 and backend['frozen_unchanged'] and backend['source_matches_frozen']
result = dict(checks=checks, passed=all(checks.values()))
(OUT / 'evidence-check.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
raise SystemExit(not result['passed'])
