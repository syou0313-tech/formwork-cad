"""Run the config stage twice using synthetic data and an internal Compose network."""
import argparse
import copy
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from config_change import ENCRYPTION_FILE, KEY_FILE, Stack, read_key, run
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


def saved_settings_probe(stack, *, seed=False):
    code = """
import asyncio
from sqlalchemy import select
from src.core.crypto import decrypt_secret, encrypt_secret
from src.db.models import Organization, OrganizationSetting
from src.db.session import async_session_maker

async def check():
    values = {"model_one": "synthetic model", "model_two": "試験用の設定"}
    async with async_session_maker() as db:
        if SEED:
            org = (await db.scalars(select(Organization))).one()
            db.add_all(OrganizationSetting(organization_id=org.id, key=key,
                                           value_encrypted=encrypt_secret(value))
                       for key, value in values.items())
            await db.commit()
        rows = (await db.scalars(select(OrganizationSetting))).all()
        assert len(rows) == len(values)
        assert all(decrypt_secret(row.value_encrypted) == values[row.key] for row in rows)

asyncio.run(check())
"""
    for service in ("backend", "celery-worker"):
        stack.exec(service, "python", "-c", f"SEED = {seed and service == 'backend'}\n" + code)
    return 2


def login_probe(stack, cookies=None):
    code = """
import httpx, json, sys
with httpx.Client(base_url="http://127.0.0.1:8000", timeout=15) as client:
    previous = json.load(sys.stdin)
    if previous is None:
        login = client.post("/api/auth/login", json={"email": "guard@example.test", "password": "password123"})
        assert login.status_code == 200 and len(login.cookies) == 2
        assert client.get("/api/auth/me").status_code == 200
        assert client.post("/api/auth/refresh").status_code == 200
        assert len(client.cookies) == 2
        print(json.dumps(dict(client.cookies)))
    else:
        client.cookies.update(previous)
        print(json.dumps([client.get("/api/auth/me").status_code,
                          client.post("/api/auth/refresh").status_code]))
"""
    return json.loads(stack.exec("backend", "python", "-c", code, input=json.dumps(cookies).encode()))


def scenario(force_failure, install_signing_key=False, rotate_encryption_key=False):
    project = "fwguard10-" + uuid4().hex[:12]
    with tempfile.TemporaryDirectory(prefix=project + "-") as directory:
        root = Path(directory)
        shutil.copytree(ROOT / "backend", root / "app",
                        ignore=shutil.ignore_patterns(".env*", "uploads", "__pycache__", ".pytest_cache"))
        (root / "app/uploads").mkdir()
        previous, candidate = models(root)
        key_command = [sys.executable, str(ROOT / "scripts/secrets/signing_key.py")]
        generation = []
        if install_signing_key or rotate_encryption_key:
            (root / KEY_FILE.parent).mkdir()
        if rotate_encryption_key:
            # Use the application's legacy signing default as the previous encryption key.
            (root / "synthetic.env").write_text("")
            for name in IMAGES:
                previous["services"][name]["ports"] = candidate["services"][name]["ports"]
            with open(root / ENCRYPTION_FILE, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as handle:
                handle.write("SECRET_ENCRYPTION_KEY=" + secrets.token_hex(32) + "\n")
            for service in ("backend", "celery-worker"):
                candidate["services"][service]["environment"] = previous["services"][service]["environment"].copy()
                candidate["services"][service]["env_file"].append(
                    {"path": "./" + ENCRYPTION_FILE.as_posix(), "required": True})
        if install_signing_key and not force_failure:
            with (root / "synthetic.env").open("a") as handle:
                handle.write("SECRET_ENCRYPTION_KEY=" + secrets.token_hex(32) + "\n")
            for name in IMAGES:
                previous["services"][name]["ports"] = candidate["services"][name]["ports"]
        if install_signing_key:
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
        if rotate_encryption_key:
            base.append("--rotate-encryption-key")
        verify_encrypted_rows = rotate_encryption_key or (install_signing_key and not force_failure)
        volume_names = set()
        try:
            for names in (("db", "redis"), ("backend",), ("celery-worker", "frontend", "ngrok")):
                stack.compose(old, "up", "-d", "--no-deps", "--no-build", "--pull", "never",
                              "--wait", "--wait-timeout", "90", *names, timeout=120)
            stack.exec("backend", "python", "-c",
                       "import asyncio,sys; sys.path.insert(0,'/guard'); "
                       "from production_probe import seed; asyncio.run(seed())")
            assert stack.redis("SET", "g10-synthetic", "retained") == "OK"
            if verify_encrypted_rows:
                assert saved_settings_probe(stack, seed=True) == 2
            old_cookies = login_probe(stack) if install_signing_key and not force_failure else None
            baseline = stack.database()
            assert baseline[0]["projects"] == 1
            planned = subprocess.run(base, check=True, capture_output=True, text=True)
            expected_services = (["backend", "celery-worker"] if verify_encrypted_rows else
                                 ["db", "redis", "backend", "celery-worker", "frontend"])
            assert json.loads(planned.stdout)["recreate"] == expected_services
            state = stack.state()
            volume_names.update(mount["Name"] for row in state.values() for mount in row["mounts"]
                                if mount["Type"] == "volume")
            print(json.dumps({"scenario": "baseline_ports", "bindings": {
                name: item["bindings"] for name, item in state.items()
            }}), flush=True)
            execution = subprocess.run(base + ["--execute"] + (["--fail-check"] if force_failure else []),
                                       capture_output=True, text=True)
            result = json.loads(execution.stdout)
            assert execution.returncode == int(force_failure), {
                field: result[field] for field in ("error", "reason", "rollback_reason", "checks", "rollback_checks")
                if field in result
            }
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
            backup = Path(result["backup_directory"])
            assert (backup / "compose.before").read_text() == old_raw
            saved_names = json.loads((backup / "environment-names.json").read_bytes())
            for service in ("backend", "celery-worker"):
                assert ("JWT_SECRET_KEY" in saved_names[service]) == (not rotate_encryption_key)
            assert (backup / "database.dump").stat().st_size > 0
            assert stack.database() == baseline and stack.redis("GET", "g10-synthetic") == "retained"
            if verify_encrypted_rows:
                assert saved_settings_probe(stack) == 2
            if rotate_encryption_key:
                assert result["checks"]["encryption_key_matches_local_file"]
                assert result["encryption_expected_count"] == 2
                assert result["encryption_apply"] == {"changed": 2, "verified": 2}
                if force_failure:
                    assert result["encryption_rollback"] == {"changed": 2, "verified": 2}
                key_value = (root / ENCRYPTION_FILE).read_bytes().partition(b"=")[2].strip()
                runtime_logs = stack.compose(old, "logs", "--no-color", "backend", "celery-worker")
                outputs = (planned.stdout.encode(), planned.stderr.encode(), execution.stdout.encode(),
                           execution.stderr.encode(), runtime_logs, old.read_bytes(), new.read_bytes(),
                           (backup / "compose.before").read_bytes(), (backup / "environment-names.json").read_bytes(),
                           (backup / "database.dump").read_bytes())
                assert all(key_value not in output for output in outputs)
                print(json.dumps({"scenario": "encryption_key", "readable_rows_per_service": 2,
                                  "scanned_outputs": len(outputs)}), flush=True)
            if old_cookies:
                statuses = login_probe(stack, old_cookies)
                assert statuses == [401, 401]
                print(json.dumps({"scenario": "old_sessions", "access": statuses[0], "refresh": statuses[1],
                                  "readable_rows_per_service": 2}), flush=True)
            if force_failure:
                assert {name for name, ok in result["checks"].items() if not ok} == {"health_and_api_docs"}
                assert result["rollback_ok"]
                assert old.read_text() == old_raw
            else:
                assert result["passed"]
                assert old.read_bytes() == new.read_bytes()
            if not force_failure and not rotate_encryption_key:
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
    stage = parser.add_mutually_exclusive_group()
    stage.add_argument("--install-signing-key", choices=("apply", "rollback"))
    stage.add_argument("--rotate-encryption-key", choices=("apply", "rollback"))
    args = parser.parse_args()
    require_lock()
    if args.rotate_encryption_key:
        scenario(args.rotate_encryption_key == "rollback", rotate_encryption_key=True)
    elif args.install_signing_key:
        scenario(args.install_signing_key == "rollback", install_signing_key=True)
    else:
        scenario(False)
        scenario(True)


if __name__ == "__main__":
    main()
