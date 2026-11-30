#!/usr/bin/env python3
"""Start a disposable stack, run selected specs, or clean up (see README.md)."""

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

FRONTEND = Path(__file__).resolve().parents[1]
ROOT = FRONTEND.parent
STACK = ROOT / "docs/verification/2026-11-11-quantity-options/isolated_stack.py"
API = "http://127.0.0.1:8838"
UI = "http://127.0.0.1:3838"


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in {"up", "test", "down"}:
        raise SystemExit("Usage: isolated-stack.py {up|test [playwright args]|down}")
    action = sys.argv[1]
    state_dir = Path(os.environ["FWQO_STATE_DIR"]).resolve(strict=True)
    if not state_dir.is_dir() or state_dir.stat().st_mode & 0o077:
        raise SystemExit("FWQO_STATE_DIR must be a private directory (0700)")

    os.environ["FWQO_STATE_DIR"] = str(state_dir)
    if action == "up":
        return subprocess.call([sys.executable, STACK, "up", "HEAD", "--port", "8838"], cwd=ROOT)
    state_file = state_dir / "state.json"
    if not state_file.exists() and action == "down":
        return 0
    state = json.loads(state_file.read_text())
    stack_id = state["stack_id"]
    if not (
        re.fullmatch(r"[0-9a-f]{8}", stack_id)
        and state["base"] == API
        and state["worktree"] == str(ROOT)
        and state["names"]["api"] == f"fwqo-stack-{stack_id}-api"
        and Path(state["work"]).parent == state_dir
    ):
        raise SystemExit("Expected the recorded loopback E2E stack")
    if action == "down":
        return subprocess.call([sys.executable, STACK, "down"], cwd=ROOT)

    port = subprocess.check_output(["docker", "port", state["names"]["api"], "8000/tcp"], text=True)
    if port.strip() != "127.0.0.1:8838":
        raise SystemExit("Expected the isolated API on loopback port 8838")

    credentials_file = state_dir / "credentials.json"
    if stat.S_IMODE(credentials_file.stat().st_mode) != 0o600:
        raise SystemExit("Expected private credentials from the isolated stack")
    credentials = json.loads(credentials_file.read_text())
    if not (
        credentials["base"] == API
        and credentials["stack_id"] == stack_id
        and state["only_api_published_on_loopback"]
    ):
        raise SystemExit("Expected the recorded loopback E2E stack")

    env = dict(os.environ, E2E_API_URL=API, PLAYWRIGHT_BASE_URL=UI,
               E2E_EMAIL=credentials["email"], E2E_PASSWORD=credentials["password"])
    os.chdir(FRONTEND)
    os.execvpe("npm", ["npm", "exec", "--offline", "--", "playwright", "test", *sys.argv[2:]], env)


if __name__ == "__main__":
    raise SystemExit(main())
