"""Run related safety-gate regressions in a pre-created unique test DB.

DATABASE_URL must target formwork_test_page_gate_<unique>. This script never
creates or drops databases and disables stale-connection termination. Per-test
create_all/drop_all operates only inside the caller's dedicated database.
"""
from pathlib import Path
import json
import os
import sys
import time
import tempfile
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = Path(__file__).resolve().parent
url = make_url(os.environ["DATABASE_URL"])
assert url.database.startswith("formwork_test_page_gate_")
assert url.database != "formwork_test_page_gate"
assert url.host not in {"db", "localhost", "127.0.0.1"}
assert url.port == 5434
os.environ.update(PYTHONDONTWRITEBYTECODE="1", DEBUG="true", JWT_SECRET_KEY="isolated-safety-test-only",
                  GEMINI_API_KEY="", ANTHROPIC_API_KEY="", OPENAI_API_KEY="", AI_PROVIDER="gemini",
                  REDIS_URL="redis://127.0.0.1:1/0", CELERY_BROKER_URL="redis://127.0.0.1:1/0",
                  CELERY_RESULT_BACKEND="redis://127.0.0.1:1/0")
os.chdir(ROOT / "backend")
sys.path.insert(0, str(ROOT / "backend"))
import pytest

# File fixtures are isolated just like SQL fixtures. Never use product uploads.
STORAGE = Path(tempfile.mkdtemp(prefix="formwork-page-gate-"))
assert STORAGE.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
from src.services import drawing_service
drawing_service._upload_root = lambda: str(STORAGE)

class IsolatedSafetyGuard:
    def pytest_collection_finish(self, session):
        assert 10 <= len(session.items) <= 400, f"Unexpected related collection: {len(session.items)}"
        self.collected = len(session.items)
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
        print(f"ISOLATED_GUARD database={url.database}; {len(session.items)} related cases; connection termination disabled", flush=True)

args = [
    "tests/test_page_coverage_integration.py",
    "tests/test_human_input_review.py",
    "tests/test_org_scope.py::TestCrossOrgWriteMatrix",
    "tests/test_org_scope.py::TestCrossOrgReadMatrix",
    "tests/test_drawings.py",
    "tests/test_bottom_formwork.py",
    "tests/test_calculation_input_completion.py",
    "tests/test_calculation_scope_contract.py",
    "tests/test_projects.py",
    "tests/test_report_input_status_exports.py",
    "tests/test_import_dimension_lineage.py",
    "--deselect=tests/test_report_input_status_exports.py::test_generic_and_internal_bodies_show_partial_counts[pdf]",
    "--deselect=tests/test_report_input_status_exports.py::test_calculated_partition_scope_is_printed_in_actual_pdf",
    "-q", "-p", "no:cacheprovider", "--tb=short",
    "--junitxml=" + str(EVIDENCE / "related-integration-junit.xml"),
]

start = time.monotonic()
guard = IsolatedSafetyGuard()
code = pytest.main(args, plugins=[guard])
(EVIDENCE / "related-integration-result.json").write_text(json.dumps({
    "exit_code": int(code), "collected_cases": getattr(guard, "collected", None), "database": url.database, "host": url.host, "port": url.port,
    "seconds": round(time.monotonic() - start, 2), "suite": "page coverage plus seven related files; three legacy pdftotext cases deselected",
    "scope": "Real PostgreSQL/PostGIS SQL and in-process HTTP ASGI; synthetic fixtures only",
    "connection_termination": "disabled", "database_deleted": False,
    "synthetic_storage": str(STORAGE), "storage_deleted": False,
    "limitations": ["Not HTTP-to-Celery end-to-end", "Not complete backend regression", "No real project data"]
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
raise SystemExit(code)
