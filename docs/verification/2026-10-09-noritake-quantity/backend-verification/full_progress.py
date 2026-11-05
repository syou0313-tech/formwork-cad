"""Observe pytest outcomes without changing collection, execution, or expectations."""
from datetime import datetime, timezone
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
_completed = 0
_failed = 0


def pytest_runtest_logreport(report):
    global _completed, _failed
    if report.when == "call" or report.failed:
        _completed += report.when == "call"
        _failed += bool(report.failed)
        status = {"updated_at_utc": datetime.now(timezone.utc).isoformat(),
                  "completed_calls": _completed, "failure_reports": _failed,
                  "last_nodeid": report.nodeid, "phase": report.when,
                  "outcome": report.outcome}
        (HERE / "backend-full-progress.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
        if report.failed:
            event = {**status, "traceback": str(report.longrepr)}
            with (HERE / "backend-full-failures.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, ensure_ascii=False) + "\n")
