"""Run the full suite on the completion-only DB pair, recording the tested source."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NETWORK = "cad-completion-20261006"
PRIMARY = "formwork_completion_20261006"
FIXTURES = "formwork_test_completion_20261006"


def snapshot():
    paths = sorted((ROOT / "backend/src").rglob("*.py"))
    paths += sorted((ROOT / "backend/tests").rglob("*.py"))
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths}


def main():
    command = [
        "docker", "run", "--rm", "--name", "cad-completion-full-20261006",
        "--network", NETWORK, "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m",
        "--tmpfs", "/app/uploads:rw,nosuid,nodev,size=64m", "--entrypoint", "python",
        "-w", "/tmp", "-e", "PYTHONPATH=/repo/backend", "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-e", "AI_PROVIDER=gemini", "-e", "GEMINI_API_KEY=", "-e", "ANTHROPIC_API_KEY=",
        "-e", f"DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/{PRIMARY}",
        "-v", f"{ROOT}:/repo:ro", "formwork-cad-backend:latest",
    ]
    # Only the empty primary schema is prepared here. Pytest manages its own paired DB.
    preparation = '''import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from src.db.models import Base
async def main():
    e=create_async_engine("postgresql+asyncpg://postgres@auditdb:5432/formwork_completion_20261006")
    async with e.begin() as c:
        assert (await c.execute(text("SELECT current_database()"))).scalar_one() == "formwork_completion_20261006"
        await c.run_sync(Base.metadata.create_all)
        assert (await c.execute(text("SELECT count(*) FROM projects"))).scalar_one() == 0
    await e.dispose()
asyncio.run(main())
'''
    subprocess.run(command + ["-c", preparation], check=True, timeout=120)
    before = snapshot()
    record = {"started_at_utc": datetime.now(timezone.utc).isoformat(),
              "source_file_count": len(before), "primary_database": PRIMARY,
              "fixture_database": FIXTURES, "network": NETWORK,
              "actual_project_database_used": False}
    (HERE / "backend-full-source-before.json").write_text(json.dumps(before, indent=2))
    (HERE / "backend-full-run.json").write_text(json.dumps(record, indent=2))
    with (HERE / "backend-full.log").open("w") as log:
        result = subprocess.run(command + ["-m", "pytest", "/repo/backend/tests", "-q",
            "-o", "asyncio_mode=auto", "-p", "no:cacheprovider", "--tb=short",
            "--show-capture=no", "--durations=20"], stdout=log, stderr=subprocess.STDOUT,
            timeout=2400)
    after = snapshot()
    record.update(finished_at_utc=datetime.now(timezone.utc).isoformat(),
                  shell_exit_code=result.returncode,
                  source_unchanged=before == after,
                  changed_source_paths=sorted(k for k in before.keys() | after.keys()
                                              if before.get(k) != after.get(k)))
    (HERE / "backend-full-source-after.json").write_text(json.dumps(after, indent=2))
    (HERE / "backend-full-run.json").write_text(json.dumps(record, indent=2))
    print(json.dumps(record, indent=2))
    print("\n".join((HERE / "backend-full.log").read_text().splitlines()[-32:]))
    raise SystemExit(result.returncode or (0 if before == after else 2))


if __name__ == "__main__":
    main()
