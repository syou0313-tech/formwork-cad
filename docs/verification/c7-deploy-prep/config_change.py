"""Configuration-only Compose cutover. Reports contain names and checks only."""
import argparse
import copy
import fcntl
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts/secrets"))
from signing_key import KEY_FILE, read_key, verify as verify_signing_key

ENCRYPTION_FILE = Path("backend/.env.encryption.local")

REQUIRED = {"DATABASE_URL", "REDIS_URL", "JWT_SECRET_KEY", "CORS_ORIGINS"}
ORDER = ("db", "redis", "backend", "celery-worker", "frontend")
APP = ("backend", "celery-worker")
PORT_SERVICES = {"db", "redis", "backend", "frontend"}
TABLES = ("projects", "members", "floors", "drawings", "background_tasks")
HTTP = build_opener(ProxyHandler({}))


class Refused(RuntimeError):
    """A fixed diagnostic safe to print without command output."""


def require(condition, message):
    if not condition:
        raise Refused(message)


def run(args, *, timeout=45, stdout=subprocess.PIPE, stderr=subprocess.PIPE, input=None, stdin=None):
    result = subprocess.run(args, input=input, stdin=stdin, stdout=stdout, stderr=stderr, timeout=timeout)
    require(result.returncode == 0, "command failed: " + " ".join(args[:2]))
    return result.stdout


def atomic_write(path, data, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        pending = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), mode)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def transition(before, after, dotenv_names=None, *, signing_key=None, encryption_key=None):
    """Allow either the planned configuration cutover or an encryption-only change."""
    old, new = copy.deepcopy(before), copy.deepcopy(after)
    touched = set()
    dotenv_names = dotenv_names or {}
    names = {name: sorted(set(item.get("environment") or {}) | dotenv_names.get(name, set()))
             for name, item in old["services"].items()}
    for service in ORDER:
        previous = old["services"][service]
        candidate = new["services"][service]
        provided = dotenv_names.get(service, set())
        if service in APP:
            env = candidate["environment"]
            if encryption_key is None:
                missing = {name for name in REQUIRED if not (env.get(name) if name in env else name in provided)}
                require(not missing, service + " requires environment names: " + ", ".join(sorted(missing)))
                require(str(env.get("DEBUG")).lower() == "false", service + " requires DEBUG=false")
            if signing_key is not None or encryption_key is not None or env != previous["environment"]:
                touched.add(service)
            if signing_key is not None:
                require(env.get("JWT_SECRET_KEY") == signing_key, service + " signing key differs from local file")
            if encryption_key is not None:
                require(env.get("SECRET_ENCRYPTION_KEY") == encryption_key,
                        service + " encryption key differs from local file")
            for definition in (previous, candidate):
                if encryption_key is not None:
                    definition["environment"].pop("SECRET_ENCRYPTION_KEY", None)
                if signing_key is not None:
                    definition["environment"].pop("JWT_SECRET_KEY", None)
                if encryption_key is None:
                    definition["environment"].pop("DEBUG", None)
                    definition["environment"].pop("CORS_ORIGINS", None)
        if service in PORT_SERVICES and encryption_key is None:
            old_ports, new_ports = previous.pop("ports", []), candidate.pop("ports", [])
            require(len(old_ports) == len(new_ports) == 1, service + " requires one existing port")
            old_port, new_port = old_ports[0], new_ports[0]
            require(new_port.get("host_ip") == "127.0.0.1", service + " requires loopback")
            if old_port != new_port:
                touched.add(service)
            for port in (old_port, new_port):
                port.pop("host_ip", None)
            require(old_port == new_port, service + " port number or protocol changed")
    require(old == new, "definitions differ outside the permitted configuration changes")
    require(touched, "no configuration changes")
    return [name for name in ORDER if name in touched], names


def transaction(backup, apply, check, restore, check_restored, report):
    backup()
    start = time.monotonic()
    try:
        apply()
        report["checks"] = checks = check()
        report["passed"] = bool(checks) and all(checks.values())
        require(report["passed"], "postcheck failed")
    except (Exception, KeyboardInterrupt) as error:
        report["passed"] = False
        report["error"] = type(error).__name__
        if isinstance(error, Refused):
            report["reason"] = str(error)
        try:
            restore()
            report["rollback_checks"] = checks = check_restored()
            report["rollback_ok"] = bool(checks) and all(checks.values())
        except (Exception, KeyboardInterrupt) as rollback_error:
            report["rollback_ok"] = False
            report["rollback_error"] = type(rollback_error).__name__
            if isinstance(rollback_error, Refused):
                report["rollback_reason"] = str(rollback_error)
    finally:
        report["maintenance_seconds"] = round(time.monotonic() - start, 2)


def status(url, headers=None, method=None):
    try:
        with HTTP.open(Request(url, headers=headers or {}, method=method), timeout=8) as response:
            return response.status, response.headers
    except HTTPError as error:
        return error.code, error.headers


class Stack:
    def __init__(self, root, active, project):
        self.active = active
        self.base = ["docker", "compose", "--project-directory", str(root), "-p", project]
        self.isolated = project.startswith("fwguard10-")

    def compose(self, path, *args, **kwargs):
        try:
            return run(self.base + ["-f", str(path), *args], **kwargs)
        except (Refused, subprocess.TimeoutExpired) as error:
            operation = args[0]
            services = [item for item in args[1:] if item in ORDER]
            raise Refused("Compose operation failed: " + " ".join([operation, *services])) from error

    def model(self, path, *options):
        return json.loads(self.compose(path, "config", "--format", "json", *options))

    def check_source_credentials(self, path):
        source = self.model(path, "--no-interpolate", "--no-env-resolution")
        for definition in source["services"].values():
            for name, value in (definition.get("environment") or {}).items():
                sensitive = re.search(r"(KEY|TOKEN|SECRET|PASSWORD)", name)
                require(not sensitive or not value or str(value).startswith("${")
                        or (name == "POSTGRES_PASSWORD" and value == "postgres"),
                        "use an external environment file for " + name)


    def check_key_source(self, active, candidate, key_path):
        before, after = [self.model(path, "--no-interpolate", "--no-env-resolution")["services"]
                         for path in (active, candidate)]
        entry = {"path": str(key_path), "required": True}
        for service in before:
            old = before[service].get("env_file", [])
            new = after[service].get("env_file", [])
            expected = old + [entry] if service in APP else old
            require(not any(item["path"] == str(key_path) for item in old) and new == expected,
                    service + " has an unexpected key file definition")

    def exec(self, service, *args, **kwargs):
        return self.compose(self.active, "exec", "-T", service, *args, **kwargs)

    def state(self):
        ids = self.compose(self.active, "ps", "-a", "-q").decode().split()
        require(ids, "project has no existing containers")
        template = ('{"service":{{json (index .Config.Labels "com.docker.compose.service")}},'
                    '"id":{{json .Id}},"image":{{json .Image}},"running":{{json .State.Running}},'
                    '"started":{{json .State.StartedAt}},"bindings":{{json .HostConfig.PortBindings}},'
                    '"published":{{json .NetworkSettings.Ports}},"mounts":{{json .Mounts}}}')
        rows = [json.loads(line) for line in run(["docker", "inspect", "--format", template, *ids]).splitlines()]
        require(len({r["service"] for r in rows}) == len(rows), "expected one container per service")
        for row in rows:
            row["mounts"].sort(key=lambda mount: mount["Destination"])
        return {r["service"]: r for r in rows}

    def sql(self, *args):
        return self.exec("db", "sh", "-ec", 'exec psql -U postgres -d "$POSTGRES_DB" -At -v ON_ERROR_STOP=1 "$@"', "psql", *args).decode().splitlines()

    def database(self):
        sql = " UNION ALL ".join(f"SELECT count(*) FROM {table}" for table in TABLES)
        counts = self.sql("-c", sql)
        require(len(counts) == len(TABLES), "database counts missing")
        return dict(zip(TABLES, map(int, counts))), self.sql("-c", "SELECT version_num FROM alembic_version")

    def redis(self, *args):
        return self.exec("redis", "redis-cli", "--raw", *args).decode().strip()

    def persistent_redis_counts(self):
        info = self.redis("INFO", "keyspace")
        require(info.startswith("# Keyspace"), "Redis keyspace query failed")
        return {
            database: int(keys) - int(expiring)
            for database, keys, expiring in re.findall(r"(?m)^(db[0-9]+):keys=(\d+),expires=(\d+),", info)
            if keys != expiring
        }

    def db_backup(self, folder):
        with (folder / "database.dump").open("xb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            self.exec("db", "sh", "-ec", 'exec pg_dump -Fc -U postgres -d "$POSTGRES_DB"', stdout=handle, timeout=600)
        dump = folder / "database.dump"
        require(dump.stat().st_size > 5, "database backup is empty")
        with dump.open("rb") as handle:
            toc = self.compose(self.active, "exec", "-T", "db", "pg_restore", "--list",
                               stdin=handle, timeout=600)
        require(b"TABLE DATA" in toc, "database backup has no table data")

    def restart(self, touched):
        for service in ORDER:
            if service in touched:
                self.compose(self.active, "up", "-d", "--no-deps", "--no-build", "--pull", "never",
                             "--force-recreate", "--wait", "--wait-timeout", "90", service, timeout=120)
            elif service in APP:
                self.compose(self.active, "start", service, timeout=90)
            if service == "backend":
                self.exec("backend", "python", "-c",
                          "import time,urllib.request\n"
                          "for _ in range(60):\n"
                          " try:\n"
                          "  urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=2).close(); break\n"
                          " except OSError: time.sleep(1)\n"
                          "else: raise SystemExit(1)", timeout=90)

    def fingerprints(self):
        code = """
import hashlib, json
from src.config import settings
fields = ('DATABASE_URL', 'REDIS_URL', 'JWT_SECRET_KEY', 'SECRET_ENCRYPTION_KEY',
          'ANTHROPIC_API_KEY', 'ANTHROPIC_API_KEY_EXPIRES_AT', 'GEMINI_API_KEY', 'AI_PROVIDER', 'SQL_ECHO')
print(json.dumps({name: hashlib.sha256(str(getattr(settings, name)).encode()).hexdigest() for name in fields}))
"""
        return [json.loads(self.exec(name, "python", "-c", code).splitlines()[-1]) for name in APP]

    def settings(self, service):
        code = ("import json; from src.config import settings, REQUIRED_PRODUCTION_SETTING_NAMES; "
                "print(json.dumps([settings.DEBUG, sorted(REQUIRED_PRODUCTION_SETTING_NAMES), "
                "all(bool(getattr(settings, k)) for k in REQUIRED_PRODUCTION_SETTING_NAMES)]))")
        return json.loads(self.exec(service, "python", "-c", code).splitlines()[-1])

    def api(self, model, path, headers=None, method=None, *, frontend=False):
        if self.isolated:
            code = """
import json, sys, urllib.request, urllib.error
origin, path, headers, method = json.loads(sys.argv[1])
req = urllib.request.Request(origin + path, headers=headers or {}, method=method)
try:
    with urllib.request.urlopen(req, timeout=8) as response:
        print(json.dumps([response.status, dict(response.headers)]))
except urllib.error.HTTPError as error:
    print(json.dumps([error.code, dict(error.headers)]))
"""
            origin = "http://frontend:3000" if frontend else "http://127.0.0.1:8000"
            number, fields = json.loads(self.exec("backend", "python", "-c", code,
                                                   json.dumps([origin, path, headers, method])))
            result = Message()
            for name, value in fields.items():
                result[name] = value
            return number, result
        port = model["services"]["backend"]["ports"][0]["published"]
        return status(f"http://127.0.0.1:{port}{path}", headers, method)


def port_matches(model, state, *, effective=False):
    for name in PORT_SERVICES:
        port = model["services"][name]["ports"][0]
        expected = port.get("host_ip", "0.0.0.0")
        bindings = state[name]["published" if effective else "bindings"]
        expected_port = str(port["published"])
        target = f'{port["target"]}/{port["protocol"]}'
        actual = (bindings or {}).get(target)
        if not actual or {key for key, value in bindings.items() if value} != {target}:
            return False
        if {item["HostIp"] or "0.0.0.0" for item in actual} not in (
            {expected}, {expected, "::"} if expected == "0.0.0.0" else {expected},
        ) or any(item["HostPort"] != expected_port for item in actual):
            return False
    return True


def status_map(stack, model):
    return {path: stack.api(model, path)[0] for path in ("/api/health", "/docs", "/openapi.json", "/redoc")}


def worker(stack, service="backend", *, roundtrip=True):
    code = """
import json, sys, time
from src.celery_app import celery_app
inspector = celery_app.control.inspect(timeout=2)
deadline = time.monotonic() + 25
while True:
    ping = inspector.ping() or {}
    if ping or time.monotonic() >= deadline:
        break
    time.sleep(1)
replies = [ping, *(getattr(inspector, name)() or {} for name in ('active', 'reserved', 'scheduled'))]
nodes = set(ping)
idle = len(nodes) == 1 and all(set(reply) == nodes and not any(reply.values()) for reply in replies[1:])
ok = False
if idle and sys.argv[1] == 'roundtrip':
    task = celery_app.send_task('celery.accumulate', args=['config-change'])
    try:
        ok = task.get(timeout=15) == ['config-change']
    finally:
        task.forget()
print(json.dumps([idle, ok]))
"""
    return json.loads(stack.exec(service, "python", "-c", code,
                                 "roundtrip" if roundtrip else "idle", timeout=65).splitlines()[-1])


def storage_signature(row):
    # Compose can spell a previously implicit mount mode as "rw" after recreation.
    mounts = [tuple(mount.get(key) for key in ("Type", "Name", "Source", "Destination", "RW", "Propagation"))
              for mount in row["mounts"]]
    return row["image"], mounts


def checks(stack, model, previous, touched, baseline, production, c7_base, *, signing_key=None, encryption_key=None):
    state = stack.state()
    ports = port_matches(model, state) and (stack.isolated or port_matches(model, state, effective=True))
    http = status_map(stack, model)
    idle, roundtrip = worker(stack)
    target_settings = [stack.settings(name) for name in APP]
    current = stack.fingerprints()
    expected = baseline["fingerprints"]
    changed_key = ("JWT_SECRET_KEY" if signing_key is not None else
                   "SECRET_ENCRYPTION_KEY" if encryption_key is not None else None)
    running_fingerprints = current
    if changed_key:
        current, expected = [
            [{name: value for name, value in row.items() if name != changed_key} for row in fingerprints]
            for fingerprints in (current, expected)
        ]
    output = {
        "ports": ports,
        "running": set(state) == set(previous) and all(row["running"] for row in state.values()),
        "images_and_mounts": all(storage_signature(state[name]) == storage_signature(row)
                                 for name, row in previous.items()),
        "unaffected_containers": all(state[name] == row for name, row in previous.items()
                                     if name not in set(touched) | set(APP)),
        "table_counts_and_schema": stack.database() == baseline["database"],
        "redis_ping_and_keys": stack.redis("PING") == "PONG" and stack.persistent_redis_counts() == baseline["redis"],
        "worker_idle": idle,
        "credentials_and_endpoints_unchanged": current == expected,
        "worker_roundtrip": roundtrip,
        "effective_debug_and_required_names": (
            all(row == [False, sorted(REQUIRED), True] for row in target_settings) if production
            else target_settings == baseline["settings"]),
        "health_and_api_docs": (http == {"/api/health": 200, "/docs": 404, "/openapi.json": 404, "/redoc": 404}
                                if production else http == baseline["http"]),
    }
    if signing_key is not None:
        output["signing_key_matches_local_file"] = verify_signing_key(
            [*stack.base, "-f", str(stack.active)], signing_key
        )
    if encryption_key is not None:
        expected_digest = digest(encryption_key.encode())
        output["encryption_key_matches_local_file"] = all(
            row["SECRET_ENCRYPTION_KEY"] == expected_digest for row in running_fingerprints
        )
    if production:
        output["secure_cookie_policy"] = stack.exec(
            "backend", "python", "-c",
            "from starlette.requests import Request; from src.api.auth import _cookie_secure; "
            "print(_cookie_secure(Request({'type':'http','scheme':'http','path':'/','headers':[]})))",
        ).splitlines()[-1] == b"True"
        for label, origin in (("cors_allowed", baseline["origin"]),
                              ("cors_unlisted_rejected", "https://unlisted-config-change.invalid")):
            code, headers = stack.api(model, "/api/auth/login", {
                "Origin": origin, "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            }, "OPTIONS")
            output[label] = ((code == 200 and headers.get("Access-Control-Allow-Origin") == origin
                              and headers.get("Access-Control-Allow-Credentials") == "true") if label == "cors_allowed"
                             else code == 400 and not headers.get("Access-Control-Allow-Origin"))
    if stack.isolated:
        output["frontend_proxy_and_login"] = all(
            stack.api(model, path, frontend=True)[0] == 200 for path in ("/api/health", "/login"))
    if c7_base:
        public_login = c7_base.PUBLIC_HEALTH.removesuffix("/api/health") + "/login"
        output["public_health_and_login"] = (c7_base.ok(c7_base.PUBLIC_HEALTH)
                                              and status(public_login, {"ngrok-skip-browser-warning": "true"})[0] == 200)
        output["frontend_proxy_and_login"] = c7_base.ok(c7_base.LOCAL_PROXY) and c7_base.login_ok()
    return output


def digest(data):
    return hashlib.sha256(data).hexdigest()


def shared_encryption_key(fingerprints):
    api, worker = (row["SECRET_ENCRYPTION_KEY"] for row in fingerprints)
    return api == worker and api != digest(b"")


def read_encryption_key(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
                and info.st_uid == os.getuid(), "encryption key file must be private")
        match = re.fullmatch(rb"SECRET_ENCRYPTION_KEY=([0-9a-f]{64})\n", handle.read(256))
    require(match is not None, "encryption key file must contain only the new encryption setting")
    return match[1].decode("ascii")


# Run with the old definition, including its application image and effective settings.
# The new key and expected fingerprints arrive only on stdin.
ROTATION_PROBE = """
import hashlib, json, os, sys
from urllib.parse import urlsplit
from src.config import settings
from src.core.key_rotation import main

new, old_digest, url_digest, database = json.load(sys.stdin)
old = settings.SECRET_ENCRYPTION_KEY or settings.JWT_SECRET_KEY
url = settings.DATABASE_URL
def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()
target = urlsplit(url)
if (digest(old) != old_digest or digest(url) != url_digest or
        target.hostname != 'db' or target.port != 5432 or target.path != '/' + database or
        target.query or target.fragment):
    raise SystemExit(2)
os.environ.update(ROTATION_OLD_KEY=old, ROTATION_NEW_KEY=new, ROTATION_DATABASE_URL=url)
raise SystemExit(main())
"""


class RotationCleanupFailed(RuntimeError):
    pass


def encryption_rotation(stack, definition, key, old_digest, url_digest, database, expected_count, *flags):
    name = "fw-key-rotation-" + uuid4().hex
    try:
        output = stack.compose(
            definition, "run", "--rm", "--no-deps", "-T", "--interactive", "--pull", "never",
            "--name", name, "--entrypoint", "python", "backend", "-c", ROTATION_PROBE,
            "--expected-count", str(expected_count), *flags,
            input=json.dumps([key, old_digest, url_digest, database]).encode(), timeout=150,
        )
    except (Exception, KeyboardInterrupt):
        # A terminated Compose client can leave its container running. Confirm removal
        # before the transaction may attempt the reverse operation.
        try:
            listed = run(["docker", "ps", "-aq", "--filter", f"name=^/{name}$"]).strip()
            if listed:
                run(["docker", "rm", "-f", name])
        except (Exception, KeyboardInterrupt):
            raise RotationCleanupFailed from None
        raise
    return json.loads(output)


def require_rotation_state(result, count, *, rotated):
    require(result["total"] == result["verified"] == count
            and result["source_count"] == (0 if rotated else count)
            and result["target_count"] == (count if rotated else 0),
            "saved setting rotation counts did not match the expected state")


def mounted_dotenv(model):
    """Pydantic also reads /app/.env from the application's source bind mount."""
    names, file_digests = {}, {}
    for service in APP:
        volumes = model["services"][service].get("volumes", [])
        for bind in volumes:
            if bind["type"] == "bind" and bind["target"] == "/app":
                file = Path(bind["source"]) / ".env"
                if file.is_file():
                    raw = file.read_bytes()
                    names[service] = set(re.findall(r"(?m)^\s*(?:export +)?([A-Za-z_][A-Za-z_0-9]*) *=",
                                                   raw.decode()))
                    file_digests[service] = digest(raw)
    return names, file_digests


def execute(args, c7_base, report):
    plan_path = args.plan.resolve(strict=True)
    plan = json.loads(plan_path.read_bytes())
    root = Path(plan["project_directory"]).resolve(strict=True)
    active = Path(plan["active"]).resolve(strict=True)
    candidate = Path(plan["candidate"]).resolve(strict=True)
    project = plan["project"]
    if args.isolated:
        require(re.fullmatch(r"fwguard10-[a-f0-9]{12}", project) and not root.is_relative_to(c7_base.ROOT),
                "isolated project and directory required")
    else:
        require(root == c7_base.ROOT and active == root / "docker-compose.dev.yml" and project == "formwork-cad",
                "unexpected public project or definition")
    require(active != candidate, "candidate and active definition must be distinct")
    require(active.is_file() and candidate.is_file(), "definitions must be regular files")
    stack = Stack(root, active, project)
    stack.check_source_credentials(active)
    stack.check_source_credentials(candidate)
    before_raw, after_raw = active.read_bytes(), candidate.read_bytes()
    signing_key = None
    if args.install_signing_key:
        key_path = root / KEY_FILE
        stack.check_key_source(active, candidate, key_path)
        try:
            signing_key = read_key(key_path)
        except (OSError, ValueError):
            raise Refused("signing key file is missing or invalid") from None
    encryption_key = None
    if args.rotate_encryption_key:
        encryption_path = root / ENCRYPTION_FILE
        stack.check_key_source(active, candidate, encryption_path)
        try:
            encryption_key = read_encryption_key(encryption_path)
        except OSError:
            raise Refused("encryption key file cannot be read") from None
    before, after = stack.model(active), stack.model(candidate)
    if args.isolated:
        require(all(network.get("internal") and not network.get("external")
                    and network.get("name", "").startswith(project + "_")
                    for network in before.get("networks", {}).values())
                and before.get("networks")
                and all(not volume.get("external") and volume.get("name", "").startswith(project + "_")
                        for volume in before.get("volumes", {}).values())
                and all(definition.get("network_mode") is None and not definition.get("container_name")
                        for definition in before["services"].values()),
                "isolated Compose requires internal networks and its own containers and volumes")
    dotenv_names, dotenv_digests = mounted_dotenv(before)
    touched, names = transition(before, after, dotenv_names, signing_key=signing_key,
                                encryption_key=encryption_key)
    report.update(recreate=touched, stop=list(APP),
                  estimated_stop_seconds=plan["estimated_stop_seconds"],
                  definition_sha256={"before": digest(before_raw), "after": digest(after_raw)},
                  required_environment_names=sorted(REQUIRED))
    require(type(plan["estimated_stop_seconds"]) in (int, float) and 0 < plan["estimated_stop_seconds"] < 3600,
            "measured maintenance estimate is required in plan")
    if encryption_key is not None:
        report["encryption_rotation"] = True
    if not args.execute:
        return 0
    if not args.isolated:
        evidence = json.loads(Path(plan["rehearsal_evidence"]).read_bytes())
        require(evidence["definition_sha256"] == report["definition_sha256"]
                and all(evidence[name] is True for name in ("restored_copy", "apply_verified", "rollback_verified")),
                "matching restored-copy rehearsal evidence is required")
        if encryption_key is not None:
            require(evidence.get("encryption_rotation_verified") is True,
                    "restored-copy evidence must verify encryption rotation and reversal")
        c7_base.avoid_watchdog_window()

    previous = stack.state()
    require(set(previous) == set(before["services"]) and all(row["running"] for row in previous.values()),
            "running services differ from the previous definition")
    require(port_matches(before, previous), "running port bindings differ from the previous definition")
    # Refuse changed image tags even when the definitions agree.
    for name in touched:
        image = before["services"][name].get("image", f"{project}-{name}")
        image_id = run(["docker", "image", "inspect", "--format", "{{.Id}}", image]).decode().strip()
        require(image_id == previous[name]["image"], "local image differs from the running image: " + name)
    if not args.isolated:
        require(all(previous[key]["id"] == run(
            ["docker", "inspect", "--format", "{{.Id}}", container]).decode().strip()
                    for key, container in (("backend", "formwork-backend-dev"), ("db", "formwork-db-dev"),
                                           ("redis", "formwork-redis-dev"), ("celery-worker", "formwork-celery-dev"))),
                "public container identity differs")
        require(c7_base.ok(c7_base.PUBLIC_HEALTH) and c7_base.ok(c7_base.LOCAL_PROXY) and c7_base.login_ok(),
                "public entrance is unhealthy before change")
    origin = after["services"]["backend"]["environment"].get("CORS_ORIGINS", "").split(",")[0].strip()
    if encryption_key is None:
        require(origin.startswith("https://"), "CORS_ORIGINS requires an HTTPS origin")
    if not args.isolated and encryption_key is None:
        public_url = urlsplit(c7_base.PUBLIC_HEALTH)
        require(origin == f"{public_url.scheme}://{public_url.netloc}", "first CORS origin must match public HTTPS")
    require(all(worker(stack)), "worker is busy or failed its roundtrip")
    baseline = {"database": stack.database(), "redis": stack.persistent_redis_counts(), "http": status_map(stack, before),
                "settings": [stack.settings(name) for name in APP], "origin": origin,
                "fingerprints": stack.fingerprints()}
    require(len(baseline["database"][1]) == 1 and baseline["http"]["/api/health"] == 200
            and stack.redis("PING") == "PONG", "baseline is unhealthy")

    def check_encryption_dependency():
        if signing_key is not None and not shared_encryption_key(baseline["fingerprints"]):
            require(stack.sql("-c", "SELECT count(*) FROM organization_settings") == ["0"],
                    "saved settings require a separate shared encryption key before signing key cutover")

    check_encryption_dependency()
    if signing_key is not None:
        signing_digest = digest(signing_key.encode())
        require(all(signing_digest not in (row["JWT_SECRET_KEY"], row["SECRET_ENCRYPTION_KEY"])
                    for row in baseline["fingerprints"]), "new signing key must differ from current keys")
    rotation_count = None
    rotation_started = False
    rotation_uncertain = False
    if encryption_key is not None:
        effective_old = [row["SECRET_ENCRYPTION_KEY"] if row["SECRET_ENCRYPTION_KEY"] != digest(b"")
                         else row["JWT_SECRET_KEY"] for row in baseline["fingerprints"]]
        database_urls = [row["DATABASE_URL"] for row in baseline["fingerprints"]]
        require(len(set(effective_old)) == len(set(database_urls)) == 1,
                "application services disagree on the previous encryption key or database")
        candidate_digest = digest(encryption_key.encode())
        require(candidate_digest != effective_old[0], "new encryption key must differ from the old key")
        require(all(row["JWT_SECRET_KEY"] != candidate_digest for row in baseline["fingerprints"]),
                "encryption key must differ from the signing key")
        rotation_count = int(stack.sql("-c", "SELECT count(*) FROM organization_settings")[0])
        report["encryption_expected_count"] = rotation_count
        database = stack.sql("-c", "SELECT current_database()")[0]
    report["baseline_counts"] = baseline["database"][0]
    mode = active.stat().st_mode & 0o777
    folder = Path(tempfile.mkdtemp(prefix="config-change-", dir=Path(plan["backup_directory"]).resolve(strict=True)))
    report["backup_directory"] = str(folder)
    public = None if args.isolated else c7_base
    replaced = False
    signing_may_have_started = False

    def rotate_saved_settings(*flags):
        nonlocal rotation_uncertain
        try:
            return encryption_rotation(stack, folder / "compose.before", encryption_key,
                                       effective_old[0], database_urls[0], database, rotation_count, *flags)
        except RotationCleanupFailed:
            rotation_uncertain = True
            raise

    def backup():
        # Copy source definition only. Compose's expanded configuration contains env_file values.
        atomic_write(folder / "compose.before", before_raw, 0o600)
        atomic_write(folder / "environment-names.json", json.dumps(names, indent=2).encode(), 0o600)
        stack.db_backup(folder)
        require(active.read_bytes() == before_raw and candidate.read_bytes() == after_raw
                and stack.model(active) == before and stack.model(candidate) == after
                and mounted_dotenv(before)[1] == dotenv_digests and stack.state() == previous,
                "inputs or containers changed while backing up")
        if public:
            logs = run(["docker", "logs", "--since", "10m", "formwork-backend-dev"],
                       stderr=subprocess.STDOUT)
            require(not re.search(rb'"(GET|POST|PUT|PATCH|DELETE) /api/(?!health)', logs), "recent API usage")
            require(time.strftime("%H%M") not in {f"115{n}" for n in range(6, 10)} | {f"120{n}" for n in range(5)},
                    "scheduled backup window")
            queue = public.queue_state()
            require(not any(queue[key] for key in ("queued", "unacked", "db_tasks")),
                    "public queue is not empty")

    def apply():
        nonlocal replaced, rotation_started, signing_may_have_started
        stack.compose(active, "stop", "backend", timeout=90)
        if public:
            queue = public.queue_state()
            require(not any(queue[key] for key in ("queued", "unacked", "db_tasks")), "work arrived during shutdown")
        require(worker(stack, "celery-worker", roundtrip=False)[0], "worker became busy during shutdown")
        stack.compose(active, "stop", "celery-worker", timeout=90)
        require(stack.database() == baseline["database"], "database changed since baseline")
        check_encryption_dependency()
        require(stack.model(active) == before and stack.model(candidate) == after
                and mounted_dotenv(before)[1] == dotenv_digests, "configuration inputs changed before cutover")
        if "redis" in touched:
            require(stack.redis("SAVE") == "OK", "Redis snapshot failed")
        if rotation_count is not None:
            require_rotation_state(rotate_saved_settings("--dry-run"), rotation_count, rotated=False)
            rotation_started = True
            result = rotate_saved_settings("--apply")
            require(result["changed"] == rotation_count, "forward encryption write count differed")
            checked = rotate_saved_settings("--dry-run")
            require_rotation_state(checked, rotation_count, rotated=True)
            require(read_encryption_key(encryption_path) == encryption_key and stack.model(candidate) == after,
                    "encryption candidate changed before restart")
            report["encryption_apply"] = {"changed": result["changed"], "verified": checked["verified"]}
        replaced = True
        atomic_write(active, after_raw, mode)
        signing_may_have_started = signing_key is not None
        stack.restart(touched)

    def verify():
        if signing_key is not None:
            require(read_key(key_path) == signing_key, "signing key file changed during cutover")
        if encryption_key is not None:
            require(read_encryption_key(encryption_path) == encryption_key, "encryption key file changed during cutover")
        require(stack.model(active) == after and mounted_dotenv(before)[1] == dotenv_digests,
                "configuration inputs changed during cutover")
        results = checks(stack, after, previous, touched, baseline, encryption_key is None, public,
                         signing_key=signing_key, encryption_key=encryption_key)
        if args.fail_check:
            results["health_and_api_docs"] = False
        return results

    def restore():
        if signing_may_have_started and public:
            stack.compose(active, "stop", *APP, timeout=90)
            raise Refused("signing cutover stopped for recovery without restoring the previous signing key")
        if replaced or rotation_started or rotation_uncertain:
            stack.compose(active, "stop", *APP, timeout=90)
            require(not rotation_uncertain, "rotation container cleanup could not be confirmed")
            if rotation_started:
                result = rotate_saved_settings("--rollback", "--apply")
                checked = rotate_saved_settings("--rollback", "--dry-run")
                require_rotation_state(checked, rotation_count, rotated=True)
                report["encryption_rollback"] = {"changed": result["changed"], "verified": checked["verified"]}
            atomic_write(active, (folder / "compose.before").read_bytes(), mode)
            require(stack.model(active) == before and mounted_dotenv(before)[1] == dotenv_digests,
                    "external configuration changed during maintenance")
            stack.restart(touched)
        else:
            stack.restart(())

    transaction(backup, apply, verify, restore,
                lambda: checks(stack, before, previous, touched, baseline, False, public), report)
    return 0 if report["passed"] else (1 if report.get("rollback_ok") else 3)


def main(argv, c7_base):
    parser = argparse.ArgumentParser(description="Plan or apply a configuration-only Compose change")
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--execute", action="store_true", help="perform the planned change")
    key_stage = parser.add_mutually_exclusive_group()
    key_stage.add_argument("--rotate-encryption-key", action="store_true", help="rotate saved settings before recreating services")
    key_stage.add_argument("--install-signing-key", action="store_true", help="verify the planned local signing key change")
    parser.add_argument("--isolated", action="store_true", help="use a fwguard10-* Compose project")
    parser.add_argument("--fail-check", action="store_true", help="force one postcheck failure in isolation")
    args = parser.parse_args(argv)
    if args.fail_check and not (args.execute and args.isolated):
        parser.error("--fail-check requires --execute --isolated")
    report = {}
    # Handle normal operator termination through the same rollback path as Ctrl-C.
    def terminate(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)
    try:
        lock_path = (args.plan.resolve().parent if args.isolated else
                     Path.home() / "backups/formwork-cad") / ".config-change.lock"
        if args.execute:
            with lock_path.open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                exit_code = execute(args, c7_base, report)
        else:
            exit_code = execute(args, c7_base, report)
    except (Exception, KeyboardInterrupt) as error:
        report["error"] = str(error) if isinstance(error, Refused) else type(error).__name__
        exit_code = 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code
