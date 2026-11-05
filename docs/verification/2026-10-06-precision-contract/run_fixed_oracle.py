"""Run the unchanged 364-member oracle in its dedicated disposable database."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DATABASE = "formwork_test_quantity_oracle"
PROBE = "docs/verification/2026-10-04-product-readiness/probe_fixed_364.py"


def snapshot():
    paths = list((ROOT / "backend/src").rglob("*.py"))
    paths += [ROOT / PROBE,
              ROOT / "docs/verification/2026-10-04-product-readiness/probe_mlit_contacts.py",
              ROOT / "docs/verification/2026-08-26-jww-manual-validation/inject_and_validate.py",
              ROOT / "docs/verification/2026-08-26-jww-manual-validation/ground-truth.json"]
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(paths)}


def main():
    before = snapshot()
    record = {"started_at_utc": datetime.now(timezone.utc).isoformat(),
              "database": DATABASE, "network": "cad-precision-20261006",
              "source_file_count": len(before), "probe_modified": False,
              "actual_project_database_used": False}
    (HERE / "fixed-oracle-source-before.json").write_text(json.dumps(before, indent=2))
    with (HERE / "fixed-oracle-setup.log").open("w") as setup:
        subprocess.run(["docker", "exec", "cad-precision-db-20261006", "createdb",
                        "-U", "postgres", DATABASE], check=True, stdout=setup, stderr=setup)
        subprocess.run(["docker", "exec", "cad-precision-db-20261006", "psql",
                        "-U", "postgres", "-d", DATABASE, "-v", "ON_ERROR_STOP=1",
                        "-c", "CREATE EXTENSION postgis; CREATE EXTENSION postgis_sfcgal;"],
                       check=True, stdout=setup, stderr=setup)
    command = [
        "docker", "run", "--rm", "--name", "cad-precision-fixed-oracle-20261006",
        "--network", record["network"], "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m",
        "--tmpfs", "/app/uploads:rw,nosuid,nodev,size=64m", "--entrypoint", "python",
        "-w", "/tmp", "-e", "PYTHONPATH=/repo/backend", "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-e", "AI_PROVIDER=gemini", "-e", "GEMINI_API_KEY=", "-e", "ANTHROPIC_API_KEY=",
        "-e", f"DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/{DATABASE}",
        "-v", f"{ROOT}:/repo:ro", "formwork-cad-backend:latest", f"/repo/{PROBE}",
    ]
    (HERE / "fixed-oracle-run.json").write_text(json.dumps(record, indent=2))
    start = time.monotonic()
    with (HERE / "fixed-oracle-stdout.log").open("w") as stdout, \
            (HERE / "fixed-oracle-stderr.log").open("w") as stderr:
        result = subprocess.run(command, stdout=stdout, stderr=stderr, timeout=1800)
    after = snapshot()
    record.update(finished_at_utc=datetime.now(timezone.utc).isoformat(),
                  duration_seconds=round(time.monotonic() - start, 3),
                  shell_exit_code=result.returncode, source_unchanged=before == after,
                  changed_source_paths=sorted(k for k in before.keys() | after.keys()
                                              if before.get(k) != after.get(k)))
    (HERE / "fixed-oracle-source-after.json").write_text(json.dumps(after, indent=2))
    output = (HERE / "fixed-oracle-stdout.log").read_text()
    start_json = output.rfind("\n{") + 1
    try:
        oracle = json.loads(output[start_json:])
        (HERE / "fixed-oracle-result.json").write_text(json.dumps(oracle, ensure_ascii=False, indent=2))
        record["oracle_passed"] = oracle.get("passed") is True
        record["check_count"] = len(oracle.get("checks", {}))
    except (json.JSONDecodeError, TypeError):
        record["oracle_passed"] = False
        record["output_parse_error"] = True
    (HERE / "fixed-oracle-run.json").write_text(json.dumps(record, indent=2))
    print(json.dumps(record, indent=2))
    raise SystemExit(result.returncode or (0 if before == after and record["oracle_passed"] else 2))


if __name__ == "__main__":
    main()
