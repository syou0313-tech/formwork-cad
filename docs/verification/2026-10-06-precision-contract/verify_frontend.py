"""Verify and build the local UI; does not replace the running application."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NODE_DIR = "/home/syou/.nvm/versions/node/v22.22.2/bin"


def snapshot():
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT / "frontend/src").rglob("*")) if p.is_file()}


def main():
    before = snapshot()
    result = {"started_at_utc": datetime.now(timezone.utc).isoformat(), "checks": {}}
    env = dict(os.environ, PATH=NODE_DIR + ":" + os.environ["PATH"])
    commands = {
        "frontend-tests": ([NODE_DIR + "/node", "node_modules/vitest/vitest.mjs", "run"], ROOT / "frontend"),
        "frontend-lint": ([NODE_DIR + "/node", "node_modules/next/dist/bin/next", "lint"], ROOT / "frontend"),
        "frontend-build": (["docker", "compose", "-f", "docker-compose.dev.yml", "build", "frontend"], ROOT),
    }
    for name, (args, cwd) in commands.items():
        with (HERE / (name + ".log")).open("w") as log:
            run = subprocess.run(args, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=900)
        result["checks"][name] = run.returncode
        print(name, run.returncode, flush=True)
        if run.returncode:
            break
    result["source_unchanged"] = before == snapshot()
    result["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    (HERE / "frontend-source.json").write_text(json.dumps(before, indent=2))
    (HERE / "frontend-verification.json").write_text(json.dumps(result, indent=2))
    if len(result["checks"]) != 3 or any(result["checks"].values()) or not result["source_unchanged"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
