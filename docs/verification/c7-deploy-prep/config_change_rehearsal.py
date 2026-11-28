"""Run the config stage twice using synthetic data and an internal Compose network."""
import argparse
import copy
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from config_change import KEY_FILE, Stack, read_key, run
from production_rehearsal import fixture_values, require_lock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
IMAGES = {
    "db": "postgis/postgis:17-3.5",
    "redis": "redis:7-alpine",
    "backend": "formwork-cad-backend:latest",
    "frontend": "formwork-cad-frontend:latest",
}


def models(root):
    sockets = [socket.socket() for _ in range(4)]
    try:
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        ports = [sock.getsockname()[1] for sock in sockets]
    finally:
        for sock in sockets:
            sock.close()
    for image in IMAGES.values():
        labels = json.loads(run(["docker", "image", "inspect", image, "--format", "{{json .Config.Labels}}"])) or {}
        assert not any(label.startswith("com.docker.compose.") for label in labels)
    settings = fixture_values()
    env = {
        "DEBUG": "true",
        "JWT_SECRET_KEY": settings["JWT_SECRET_KEY"],
        "CORS_ORIGINS": "http://localhost:3800",
        "DATABASE_URL": "postgresql://postgres:postgres@db:5432/formwork_guard10",
        "REDIS_URL": "redis://redis:6379/0",
        "GEMINI_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "SENTRY_DSN": "",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    # Keep the synthetic credential outside both source definitions.
    (root / "synthetic.env").write_text("JWT_SECRET_KEY=" + env.pop("JWT_SECRET_KEY") + "\n")
    application = {
        "image": IMAGES["backend"], "environment": env, "env_file": ["./synthetic.env"],
        "volumes": ["./app:/app:ro", f"{HERE}:/guard:ro"],
    }
    services = {
        "db": {
            "image": IMAGES["db"],
            "environment": {"POSTGRES_PASSWORD": "postgres", "POSTGRES_DB": "formwork_guard10"},
            "volumes": ["data:/var/lib/postgresql/data"],
            "healthcheck": {"test": ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                            "interval": "1s", "retries": 30},
        },
        "redis": {"image": IMAGES["redis"]},
        "backend": {**application, "healthcheck": {
            "test": ["CMD", "curl", "-fsS", "http://127.0.0.1:8000/api/health"],
            "interval": "1s", "retries": 60,
        }},
        "celery-worker": {**application, "command": [
            "celery", "-A", "src.celery_app:celery_app", "worker", "--loglevel=info", "--concurrency=1",
        ]},
        "ngrok": {"image": IMAGES["redis"]},  # Observe unchanged identity without an external tunnel.
        "frontend": {"image": IMAGES["frontend"], "environment": {"BACKEND_URL": "http://backend:8000",
                                                                  "BACKEND_INTERNAL_URL": "http://backend:8000",
                                                                  "NEXT_TELEMETRY_DISABLED": "1"}},
    }
    for name, port, target in zip(IMAGES, ports, (5432, 6379, 8000, 3000)):
        services[name]["ports"] = [f"{port}:{target}"]
    previous = {"services": services, "volumes": {"data": {}}, "networks": {"default": {"internal": True}}}
    candidate = copy.deepcopy(previous)
    for name in IMAGES:
        candidate["services"][name]["ports"][0] = "127.0.0.1:" + services[name]["ports"][0]
    for name in ("backend", "celery-worker"):
        candidate["services"][name]["environment"].update(DEBUG="false", CORS_ORIGINS="https://g10.invalid")
    return previous, candidate


def scenario(force_failure, install_signing_key=False):
    project = "fwguard10-" + uuid4().hex[:12]
    with tempfile.TemporaryDirectory(prefix=project + "-") as directory:
        root = Path(directory)
        shutil.copytree(ROOT / "backend", root / "app",
                        ignore=shutil.ignore_patterns(".env*", "uploads", "__pycache__", ".pytest_cache"))
        (root / "app/uploads").mkdir()
        previous, candidate = models(root)
        key_command = [sys.executable, str(ROOT / "scripts/secrets/signing_key.py")]
        generation = []
        if install_signing_key:
            (root / KEY_FILE.parent).mkdir()
            for expected in (0, 1):
                result = subprocess.run(key_command + ["generate", "--root", str(root)], capture_output=True)
                assert result.returncode == expected
                generation.extend((result.stdout, result.stderr))
            key = read_key(root / KEY_FILE)
            for service in ("backend", "celery-worker"):
                candidate["services"][service]["env_file"] = [
                    *candidate["services"][service]["env_file"],
                    {"path": "./" + KEY_FILE.as_posix(), "required": True},
                ]
        old = root / "docker-compose.dev.yml"
        new = root / "candidate.json"
        old_raw = json.dumps(previous)
        old.write_text(old_raw)
        new.write_text(json.dumps(candidate))
        plan = root / "plan.json"
        plan.write_text(json.dumps({
            "project_directory": str(root), "project": project, "active": str(old), "candidate": str(new),
            "backup_directory": str(root), "estimated_stop_seconds": 90,
        }))
        stack = Stack(root, old, project)
        base = [sys.executable, str(HERE / "c7_deploy.py"), "--config-change", "--plan", str(plan), "--isolated"]
        if install_signing_key:
            base.append("--install-signing-key")
        volume_names = set()
        try:
            for names in (("db", "redis"), ("backend",), ("celery-worker", "frontend", "ngrok")):
                stack.compose(old, "up", "-d", "--no-deps", "--no-build", "--pull", "never",
                              "--wait", "--wait-timeout", "90", *names, timeout=120)
            stack.exec("backend", "python", "-c",
                       "import asyncio,sys; sys.path.insert(0,'/guard'); "
                       "from production_probe import seed; asyncio.run(seed())")
            assert stack.redis("SET", "g10-synthetic", "retained") == "OK"
            baseline = stack.database()
            assert baseline[0]["projects"] == 1
            planned = subprocess.run(base, check=True, capture_output=True, text=True)
            assert json.loads(planned.stdout)["recreate"] == ["db", "redis", "backend", "celery-worker", "frontend"]
            state = stack.state()
            volume_names.update(mount["Name"] for row in state.values() for mount in row["mounts"]
                                if mount["Type"] == "volume")
            print(json.dumps({"scenario": "baseline_ports", "bindings": {
                name: item["bindings"] for name, item in state.items()
            }}), flush=True)
            execution = subprocess.run(base + ["--execute"] + (["--fail-check"] if force_failure else []),
                                       capture_output=True, text=True)
            result = json.loads(execution.stdout)
            if install_signing_key:
                assert result["checks"]["signing_key_matches_local_file"]
                assert read_key(root / KEY_FILE) == key
                verify_result = subprocess.run(
                    key_command + ["verify", "--root", str(root), "--project", project], capture_output=True
                )
                assert verify_result.returncode == int(force_failure)
                runtime_logs = stack.compose(old, "logs", "--no-color", "backend", "celery-worker",
                                             stderr=subprocess.STDOUT)
                named_backup = Path(result["backup_directory"])
                outputs = [*generation, planned.stdout.encode(), planned.stderr.encode(),
                           execution.stdout.encode(), execution.stderr.encode(), runtime_logs,
                           verify_result.stdout, verify_result.stderr, old.read_bytes(), new.read_bytes(),
                           (named_backup / "compose.before").read_bytes(),
                           (named_backup / "environment-names.json").read_bytes()]
                # Keep the pattern and inspected output out of files and arguments.
                for output in outputs:
                    read_fd, write_fd = os.pipe()
                    with os.fdopen(read_fd, "rb") as pattern, os.fdopen(write_fd, "wb") as writer:
                        writer.write((key + "\n").encode())
                        writer.close()
                        leak = subprocess.run(
                            ["rg", "-a", "-F", "-q", "-f", f"/proc/self/fd/{pattern.fileno()}"],
                            input=output, pass_fds=(pattern.fileno(),), capture_output=True,
                        )
                    assert leak.returncode == 1
                print(json.dumps({"scenario": "signing_key", "generation_exit": [0, 1],
                                  "standalone_verify_exit": verify_result.returncode,
                                  "rg_exit": 1, "scanned_outputs": len(outputs)}), flush=True)
            print(json.dumps({"scenario": "rollback" if force_failure else "success", "exit": execution.returncode,
                              **{k: v for k, v in result.items() if k != "backup_directory"}}, ensure_ascii=False),
                  flush=True)
            assert execution.returncode == int(force_failure)
            backup = Path(result["backup_directory"])
            assert (backup / "compose.before").read_text() == old_raw
            saved_names = json.loads((backup / "environment-names.json").read_bytes())
            assert "JWT_SECRET_KEY" in saved_names["backend"] and "JWT_SECRET_KEY" in saved_names["celery-worker"]
            assert (backup / "database.dump").stat().st_size > 0
            assert stack.database() == baseline and stack.redis("GET", "g10-synthetic") == "retained"
            if force_failure:
                assert {name for name, ok in result["checks"].items() if not ok} == {"health_and_api_docs"}
                assert result["rollback_ok"]
                assert old.read_text() == old_raw
            else:
                assert result["passed"]
                assert old.read_bytes() == new.read_bytes()
                flow = stack.exec("backend", "python", "-c",
                                  "import json,sys; sys.path.insert(0,'/guard'); "
                                  "from production_probe import http_flow; print(json.dumps(http_flow()))")
                print(json.dumps({"scenario": "synthetic_login", **json.loads(flow.splitlines()[-1])}),
                      flush=True)
        finally:
            stack.compose(old, "down", "-v", timeout=120)
            for resource in (["docker", "ps", "-aq"], ["docker", "network", "ls", "-q"],
                             ["docker", "volume", "ls", "-q"]):
                assert not run([*resource, "--filter", f"label=com.docker.compose.project={project}"]).strip()
            present = set(run(["docker", "volume", "ls", "-q"]).decode().splitlines())
            for name in volume_names & present:
                run(["docker", "volume", "rm", name])
            present = set(run(["docker", "volume", "ls", "-q"]).decode().splitlines())
            assert not volume_names & present
            print(json.dumps({"scenario": "cleanup", "project": project, "owned_volumes_remaining": 0}),
                  flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-signing-key", choices=("apply", "rollback"))
    args = parser.parse_args()
    require_lock()
    if args.install_signing_key:
        scenario(args.install_signing_key == "rollback", install_signing_key=True)
    else:
        scenario(False)
        scenario(True)


if __name__ == "__main__":
    main()
