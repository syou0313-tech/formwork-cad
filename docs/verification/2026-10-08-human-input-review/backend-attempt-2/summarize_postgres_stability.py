"""Record only crash counters from this isolated verification window."""
import json
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
run = json.loads((HERE / "backend-full-result.json").read_text())
assert run.get("finished_at_utc"), "The full run must finish before counting its database logs"
container = "formwork-input-review-db"
logs = subprocess.run(["docker", "logs", "--since", run["started_at_utc"],
                       "--until", run["finished_at_utc"], container],
                      check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout.splitlines()
patterns = {
    "native_signal_termination_lines": r"terminated by signal|received (?:SIGSEGV|SIGABRT)",
    "panic_lines": r"\bPANIC\b",
    "segfault_lines": r"segmentation fault|segfault|SIGSEGV",
    "reinitializing_after_crash_lines": r"all server processes terminated; reinitializing",
}
counts = {name: sum(bool(re.search(pattern, line, re.I)) for line in logs)
          for name, pattern in patterns.items()}
result = {"container": container, "since_utc": run["started_at_utc"],
          "until_utc": run["finished_at_utc"], "examined_log_lines": len(logs),
          "counts": counts, "sql_or_environment_values_recorded": False,
          "unique_matching_lines": sum(any(re.search(p, line, re.I) for p in patterns.values()) for line in logs)}
(HERE / "backend-postgres-stability.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result, indent=2))
