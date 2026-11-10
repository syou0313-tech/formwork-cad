"""Compare recorded test snapshots with the final working source, without secrets."""
import hashlib
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
checks = []
for name, key, base in (
    ("final-result.json", "before_sha256", ROOT / "backend"),
    ("render/final-result.json", "sha256", ROOT / "backend"),
    ("migration-result.json", "sha256", ROOT / "backend"),
    ("http-celery-result.json", "source_hashes", ROOT / "backend"),
    ("http-celery-4-regions-result.json", "source_hashes", ROOT / "backend"),
    ("ui-verification.json", "source_hashes", ROOT / "frontend"),
    ("browser/results.json", "source_hashes", ROOT / "frontend/src"),
    ("browser/http-results.json", "source_hashes", ROOT / "frontend/src"),
    ("browser/next-results.json", "source_hashes", ROOT / "frontend/src"),
):
    record = json.loads((OUT / name).read_text())
    mismatches = [relative for relative, expected in record[key].items()
                  if hashlib.sha256((base / relative).read_bytes()).hexdigest() != expected]
    checks.append(dict(record=name, files=len(record[key]), current_source_matches=not mismatches,
                       mismatches=mismatches))
result = {"checks": checks, "all_current": all(item["current_source_matches"] for item in checks)}
(OUT / "final-evidence-match.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result, indent=2))
raise SystemExit(not result["all_current"])
