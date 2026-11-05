"""Run the unchanged 364-member oracle in its dedicated disposable database."""
import hashlib
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
DATABASE = "formwork_test_quantity_oracle"
PROBE = "docs/verification/2026-10-04-product-readiness/probe_fixed_364.py"


def snapshot():
    from run_backend_full import snapshot as full_snapshot
    recorded = full_snapshot()
    paths = [ROOT / PROBE,
              ROOT / "docs/verification/2026-10-04-product-readiness/probe_mlit_contacts.py",
              ROOT / "docs/verification/2026-08-26-jww-manual-validation/inject_and_validate.py",
              ROOT / "docs/verification/2026-08-26-jww-manual-validation/ground-truth.json"]
    recorded.update({str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in sorted(paths)})
    return recorded


def main():
    global HERE
    parser=argparse.ArgumentParser()
    parser.add_argument('--output-dir')
    args=parser.parse_args()
    if args.output_dir:
        HERE=Path(args.output_dir).resolve()
        HERE.mkdir(parents=True,exist_ok=True)
    if (HERE / "fixed-oracle-run.json").exists():
        raise SystemExit("Existing oracle evidence must not be overwritten")
    internal = subprocess.check_output(["docker", "network", "inspect", "formwork-noritake-1009-internal",
                                       "--format", "{{.Internal}}"], text=True).strip()
    if internal != "true":
        raise SystemExit("Refusing non-internal oracle network")
    before = snapshot()
    image_id = subprocess.check_output(["docker", "image", "inspect", "formwork-cad-backend:latest", "--format", "{{.Id}}"], text=True).strip()
    record = {"started_at_utc": datetime.now(timezone.utc).isoformat(),
              "database": DATABASE, "network": "formwork-noritake-1009-internal",
              "source_file_count": len(before), "probe_modified": False,
              "actual_project_database_used": False, "image": image_id}
    (HERE / "fixed-oracle-source-before.json").write_text(json.dumps(before, indent=2))
    with (HERE / "fixed-oracle-setup.log").open("w") as setup:
        # Previous failed attempt remains intact. The unchanged probe creates a
        # fresh project/organization in this same dedicated synthetic database.
        subprocess.run(["docker", "exec", "formwork-noritake-1009-db", "psql",
                        "-U", "postgres", "-d", DATABASE, "-v", "ON_ERROR_STOP=1",
                        "-c", "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS postgis_sfcgal;"],
                       check=True, stdout=setup, stderr=setup)
    command = [
        "docker", "run", "--name", "formwork-noritake-1009-geometry-fixed-oracle",
        "--network", record["network"], "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m",
        "--tmpfs", "/app/uploads:rw,nosuid,nodev,size=64m", "--entrypoint", "python",
        "-w", "/tmp", "-e", "PYTHONPATH=/repo/backend", "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-e", "AI_PROVIDER=gemini", "-e", "GEMINI_API_KEY=", "-e", "ANTHROPIC_API_KEY=",
        "-e", "REDIS_URL=redis://127.0.0.1:1/15", "-e", f"DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/{DATABASE}",
        "-v", f"{ROOT}:/repo:ro", image_id, f"/repo/{PROBE}",
    ]
    (HERE / "fixed-oracle-run.json").write_text(json.dumps(record, indent=2))
    start = time.monotonic()
    try:
        with (HERE / "fixed-oracle-stdout.log").open("w") as stdout, \
                (HERE / "fixed-oracle-stderr.log").open("w") as stderr:
            result = subprocess.run(command, stdout=stdout, stderr=stderr, timeout=1800)
    finally:
        state = subprocess.run(["docker", "inspect", "formwork-noritake-1009-geometry-fixed-oracle", "--format", "{{json .State}}"], capture_output=True, text=True)
        record["container_state_before_cleanup"] = json.loads(state.stdout) if state.returncode == 0 else None
        cleanup = subprocess.run(["docker", "rm", "-f", "formwork-noritake-1009-geometry-fixed-oracle"], capture_output=True, text=True)
        record["own_container_removed"] = cleanup.returncode == 0
        (HERE / "fixed-oracle-run.json").write_text(json.dumps(record, indent=2))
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
