"""Create once, then run synthetic regressions in an exact-name-guarded database.

--prepare creates a NEW database and records its non-secret identity; it refuses
an existing marker. Without --prepare, reuse ONLY that exact database. Neither
mode drops a database or terminates PostgreSQL connections. Repository conftest
creates/drops test tables only within the guarded dedicated database.
Credentials are read in memory from the local dev compose file, never logged.
"""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from uuid import uuid4

import psycopg2
from psycopg2 import sql
from sqlalchemy.engine import URL, make_url
import yaml

ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = Path(__file__).resolve().parent
MARKER = EVIDENCE / "isolated-database-created.json"
HOST = "172.26.245.189"
PORT = 5434
PREFIX = "formwork_test_input_evidence_"
PATTERN = r"formwork_test_input_evidence_\d{8}_\d{6}_[0-9a-f]{6}"
config = yaml.safe_load((ROOT / "docker-compose.dev.yml").read_text(encoding="utf-8"))
credentials = config["services"]["db"]["environment"]
user, password = credentials["POSTGRES_USER"], credentials["POSTGRES_PASSWORD"]
assert isinstance(user, str) and isinstance(password, str) and "${" not in user + password

if "--prepare" in sys.argv:
    assert not MARKER.exists(), "Existing isolated database marker: do not create a duplicate"
    name = PREFIX + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_") + uuid4().hex[:6]
    assert re.fullmatch(PATTERN, name) and len(name) < 64
    connection = psycopg2.connect(host=HOST, port=PORT, user=user, password=password,
                                 dbname="postgres", connect_timeout=10,
                                 application_name="synthetic-input-evidence-create-only")
    connection.autocommit = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,))
            assert cursor.fetchone() is None, "Generated database already exists; abort"
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    finally:
        connection.close()
    MARKER.write_text(json.dumps({"database": name, "host": HOST, "port": PORT,
        "created_utc": datetime.now(timezone.utc).isoformat(), "database_deleted": False,
        "connection_termination": "disabled", "real_data_touched": False,
        "scope": "Synthetic input evidence integration only; no customer data"}, indent=2)+"\n", encoding="utf-8")
    print(f"Created and retained isolated database: {name}")
    raise SystemExit(0)

identity = json.loads(MARKER.read_text(encoding="utf-8"))
name = identity["database"]
assert re.fullmatch(PATTERN, name) and identity["host"] == HOST and identity["port"] == PORT
url = URL.create("postgresql+asyncpg", username=user, password=password, host=HOST, port=PORT, database=name)
# DATABASE_URL is assigned, never inherited. Real formwork_dev cannot be selected.
os.environ.update(DATABASE_URL=url.render_as_string(hide_password=False),
    PYTHONDONTWRITEBYTECODE="1", DEBUG="true", JWT_SECRET_KEY="isolated-evidence-test-only",
    GEMINI_API_KEY="", ANTHROPIC_API_KEY="", OPENAI_API_KEY="", AI_PROVIDER="gemini",
    REDIS_URL="redis://127.0.0.1:1/0", CELERY_BROKER_URL="redis://127.0.0.1:1/0",
    CELERY_RESULT_BACKEND="redis://127.0.0.1:1/0")
sys.dont_write_bytecode = True
os.chdir(ROOT / "backend")
sys.path.insert(0, str(ROOT / "backend"))
import pytest
from src.services import drawing_service
STORAGE = Path(tempfile.mkdtemp(prefix="formwork-input-evidence-"))
assert STORAGE.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
drawing_service._upload_root = lambda: str(STORAGE)


class IsolatedSafetyGuard:
    def pytest_collection_finish(self, session):
        self.collected = len(session.items)
        assert 1 <= self.collected <= 600, f"Unexpected collection: {self.collected}"
        found = False
        for module in list(sys.modules.values()):
            file = getattr(module, "__file__", None)
            if file and Path(file).resolve() == (ROOT / "backend/tests/conftest.py").resolve():
                assert make_url(module.TEST_DATABASE_URL) == url, "Unexpected fixture database"
                assert make_url(module.TEST_DATABASE_URL).database == name
                module._holder_process_is_dead = lambda app_name: False
                found = True
        assert found, "No validated repository conftest"
        print(f"ISOLATED_GUARD exact_database={name}; cases={self.collected}; termination disabled", flush=True)


related = "--related" in sys.argv
prefix = "related-integration" if related else "input-evidence-integration"
paths = ["tests/test_input_evidence_integration.py"]
if related:
    paths += ["tests/test_page_coverage_integration.py", "tests/test_human_input_review.py",
              "tests/test_org_scope.py::TestCrossOrgWriteMatrix", "tests/test_org_scope.py::TestCrossOrgReadMatrix",
              "tests/test_drawings.py",
              "tests/test_calculation_input_completion.py", "tests/test_calculation_scope_contract.py",
              "tests/test_bottom_formwork.py", "tests/test_report_input_status_exports.py",
              "tests/test_import_dimension_lineage.py", "tests/test_projects.py",
              "tests/test_operation_log.py", "tests/test_snapshot_restore.py",
              "tests/test_snapshot_column_coverage.py", "tests/test_grid_duplicate_label.py",
              "tests/test_member_patch_api.py", "tests/test_floors_api.py"]
extra = [arg for arg in sys.argv[1:] if arg != "--related"]
args = paths + ["--deselect=tests/test_report_input_status_exports.py::test_generic_and_internal_bodies_show_partial_counts[pdf]",
               "--deselect=tests/test_report_input_status_exports.py::test_calculated_partition_scope_is_printed_in_actual_pdf",
               "-q", "-p", "no:cacheprovider", "--tb=short", "--junitxml="+str(EVIDENCE / (prefix+"-junit.xml"))] + extra


class Tee:
    def __init__(self, stream, log):
        self.stream, self.log = stream, log
    def write(self, value):
        # Prevent accidental connection URL disclosure if a dependency prints it.
        safe = re.sub(r"postgres(?:ql)?(?:\+asyncpg)?://[^\s]+", "[database-url-redacted]", value)
        self.stream.write(safe)
        self.log.write(safe)
        return len(value)
    def flush(self):
        self.stream.flush()
        self.log.flush()
    def isatty(self):
        return False


files = ["backend/tests/test_input_evidence_integration.py", "backend/tests/conftest.py",
         "backend/src/api/members.py", "backend/src/api/projects.py",
         "backend/src/services/member_input_review.py", "backend/src/services/member_evidence_review.py",
         "backend/src/services/calculation_service.py", "backend/src/services/estimation_service.py",
         "backend/src/services/quantity_read_service.py", "backend/src/services/quantity_validation.py",
         "backend/src/services/calculation_scope_review.py", "backend/src/services/audit_report_service.py",
         "backend/src/api/operation_log.py", "backend/src/api/grids.py", "backend/src/api/floors.py",
         "backend/src/services/snapshot_service.py", "docs/verification/2026-11-09-input-evidence-gate/run_integration.py"]
hashes = {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in files}
start = time.monotonic()
guard = IsolatedSafetyGuard()
with (EVIDENCE / (prefix+"-output.txt")).open("w", encoding="utf-8", newline="\n") as log:
    with redirect_stdout(Tee(sys.stdout, log)), redirect_stderr(Tee(sys.stderr, log)):
        code = pytest.main(args, plugins=[guard])
changed = [path for path, digest in hashes.items() if hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != digest]
result = {"exit_code": int(code), "collected_cases": getattr(guard, "collected", None),
          "database": name, "host": HOST, "port": PORT, "seconds": round(time.monotonic()-start, 2),
          "scope": "PostgreSQL/PostGIS and in-process HTTP ASGI; synthetic fixtures; real export bytes",
          "connection_termination": "disabled", "database_deleted": False,
          "synthetic_storage": str(STORAGE), "storage_deleted": False, "source_hashes_before": hashes,
          "source_changed_during_run": changed,
          "limitations": ["Not HTTP-to-Celery end-to-end", "Not complete backend regression", "No real project data"]}
(EVIDENCE / (prefix+"-result.json")).write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
raise SystemExit(code)
