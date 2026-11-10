"""DB-isolated focused suite. Never connect to the running development database."""
from pathlib import Path
import ast
import json
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = Path(__file__).resolve().parent
names = ["test_audit_report_uncertainty.py", "test_member_evidence_review_core.py", "test_input_evidence_quantities.py", "test_page_coverage_gate.py", "test_quantity_safety_gate.py", "test_import_reading_adoption.py",
         "test_member_input_requirements.py", "test_import_pipeline_nullsafety.py"]
args = [str(ROOT / "backend/tests" / name) for name in names]
lineage = ROOT / "backend/tests/test_import_dimension_lineage.py"
for fn in ast.parse(lineage.read_text(encoding="utf-8")).body:
    if (isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith("test_")
            and not any(arg.arg in {"async_db_session", "test_organization", "test_user"} for arg in fn.args.args)):
        args.append(str(lineage) + "::" + fn.name)
args.append(str(ROOT / "backend/tests/test_calculation_input_completion.py")
            + "::test_response_schema_preserves_partial_input_contract")
# Import evidence includes DB and Poppler cases, run those in the SQL runner instead.
for fn in ast.parse((ROOT / "backend/tests/test_import_input_evidence.py").read_text(encoding="utf-8")).body:
    if (isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith("test_")
            and not any(arg.arg in {"async_db_session", "test_organization", "test_user"} for arg in fn.args.args)
            and fn.name not in {"test_pdf_embedded_text_is_positioned_and_optional",
                                "test_pdf_word_box_matches_the_rendered_page_rotation"}):
        args.append(str(ROOT / "backend/tests/test_import_input_evidence.py") + "::" + fn.name)
env = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
       "DATABASE_URL": "postgresql+asyncpg://postgres:postgres@127.0.0.1:1/formwork_test_safety_gate",
       "JWT_SECRET_KEY": "test-safety-gate-only", "DEBUG": "true",
       "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "AI_PROVIDER": "gemini"}
command = [sys.executable, "-B", "-m", "pytest", *args, "-q", "-p", "no:cacheprovider"]
completed = subprocess.run(command, cwd=ROOT / "backend", env=env, capture_output=True,
                           text=True, encoding="utf-8", timeout=300)
output = completed.stdout + completed.stderr
(EVIDENCE / "pure-tests-output.txt").write_text(output, encoding="utf-8")
(EVIDENCE / "pure-tests-result.json").write_text(json.dumps({
    "exit_code": completed.returncode, "database": "unreachable test-only endpoint, port 1",
    "test_targets": [str(Path(arg.split("::")[0]).relative_to(ROOT))
                     + ("::" + arg.split("::", 1)[1] if "::" in arg else "") for arg in args],
    "limitations": ["Synthetic rows do not exercise actual SQL or PostGIS", "HTTP/Celery/DB export acceptance not run"]
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(output)
raise SystemExit(completed.returncode)
