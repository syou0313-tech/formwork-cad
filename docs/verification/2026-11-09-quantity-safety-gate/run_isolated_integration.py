"""Run only the 13 safety-gate HTTP/DB cases in a pre-created unique test DB.

DATABASE_URL must target formwork_test_safety_gate_<unique>. This script never
creates or drops databases and disables stale-connection termination. Per-test
create_all/drop_all operates only inside the caller's dedicated database.
"""
from pathlib import Path
import json
import os
import sys
import time
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = Path(__file__).resolve().parent
url = make_url(os.environ["DATABASE_URL"])
assert url.database.startswith("formwork_test_safety_gate_")
assert url.database != "formwork_test_safety_gate"
assert url.host not in {"db", "localhost", "127.0.0.1"}
assert url.port == 5434
os.environ.update(PYTHONDONTWRITEBYTECODE="1", DEBUG="true", JWT_SECRET_KEY="isolated-safety-test-only",
                  GEMINI_API_KEY="", ANTHROPIC_API_KEY="", OPENAI_API_KEY="", AI_PROVIDER="gemini",
                  REDIS_URL="redis://127.0.0.1:1/0", CELERY_BROKER_URL="redis://127.0.0.1:1/0",
                  CELERY_RESULT_BACKEND="redis://127.0.0.1:1/0")
os.chdir(ROOT / "backend")
sys.path.insert(0, str(ROOT / "backend"))
import pytest

class IsolatedSafetyGuard:
    def pytest_collection_finish(self, session):
        assert len(session.items) == 13, f"Expected 13 isolated cases, got {len(session.items)}"
        found = False
        for module in list(sys.modules.values()):
            file = getattr(module, "__file__", None)
            if file and Path(file).resolve() == (ROOT / "backend/tests/conftest.py").resolve():
                assert make_url(module.TEST_DATABASE_URL) == url
                # Never terminate any pre-existing PostgreSQL connection. This
                # also avoids cross-OS PID interpretation in the existing helper.
                module._holder_process_is_dead = lambda app_name: False
                found = True
        assert found, "No validated repository conftest"
        print(f"ISOLATED_GUARD database={url.database}; 13 cases; connection termination disabled", flush=True)

args = [
    "tests/test_report_input_status_exports.py::test_unsaved_volume_blocks_actual_exports_without_writing",
    "tests/test_report_input_status_exports.py::test_unsaved_volume_generic_preview_is_partial_and_never_prints_zero",
    "tests/test_report_input_status_exports.py::test_project_list_matches_safe_detail_subtotal",
    "tests/test_calculation_scope_contract.py::test_hard_problem_cannot_be_waived_with_scope_reason[missing_volume-QUANTITY_UNAVAILABLE]",
    "tests/test_calculation_scope_contract.py::test_hard_problem_cannot_be_waived_with_scope_reason[missing_dimension-MISSING_REQUIRED_DIMENSIONS]",
    "tests/test_calculation_input_completion.py::test_held_null_volume_is_not_calculated_or_replaced",
    "-q", "-p", "no:cacheprovider", "--tb=short",
    "--junitxml=" + str(EVIDENCE / "isolated-integration-junit.xml"),
]
start = time.monotonic()
code = pytest.main(args, plugins=[IsolatedSafetyGuard()])
(EVIDENCE / "isolated-integration-result.json").write_text(json.dumps({
    "exit_code": int(code), "database": url.database, "host": url.host, "port": url.port,
    "seconds": round(time.monotonic() - start, 2), "selected_cases": 13,
    "scope": "Real PostgreSQL/PostGIS SQL and in-process HTTP ASGI; synthetic fixtures only",
    "connection_termination": "disabled", "database_deleted": False,
    "limitations": ["Not HTTP-to-Celery end-to-end", "Not complete backend regression", "No real project data"]
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
raise SystemExit(code)
