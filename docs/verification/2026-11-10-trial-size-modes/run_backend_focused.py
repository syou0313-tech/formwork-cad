"""Run pure trial-size and existing local-contract tests; no DB or provider."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
PATTERNS = ("test_local_trial_contract*.py", "test_trial_size*.py")


def hashes():
    files = [
        ROOT / "backend/src/services/local_trial_contract.py",
        ROOT / "backend/src/services/disabled_ai_adapter.py",
        ROOT / "backend/src/services/trial_size_modes.py",
    ]
    for pattern in PATTERNS:
        files.extend(sorted((ROOT / "backend/tests").glob(pattern)))
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


before = hashes()
runs = []
for pattern in PATTERNS:
    command = [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", pattern, "-v"]
    result = subprocess.run(command, cwd=ROOT / "backend", capture_output=True, text=True,
                            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, timeout=120)
    runs.append({"command": command, "exit_code": result.returncode, "output": result.stdout + result.stderr})
after = hashes()
output = "\n\n".join("COMMAND: " + " ".join(r["command"]) + "\n" + r["output"] for r in runs)
(HERE / "backend-focused-output.txt").write_text(output, encoding="utf-8")
record = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "scope": "pure_offline_tests_only",
    "runs": [{k: v for k, v in r.items() if k != "output"} for r in runs],
    "source_unchanged": before == after,
    "sha256_before": before,
    "sha256_after": after,
    "provider_calls": 0,
    "real_contract_connected": False,
    "full_backend_suite": "not_run_by_this_runner",
}
(HERE / "backend-focused-result.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
print(output)
print("Source unchanged:", before == after)
raise SystemExit(any(r["exit_code"] for r in runs) or before != after)
