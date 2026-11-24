"""G9: compose の口と保存先を合成データだけで予行する（公開側は inspect のみ）。

flock ~/.claude/autorun/heavy.lock python3 loopback_rehearsal.py <結果.json>
Python/PyYAML と手元の既存イメージを使用し、pull・実 ngrok・実アプリは起動しない。
"""
import argparse
import copy
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import tempfile
import time
from uuid import uuid4

import yaml

from loopback_network import IMAGE_COMMANDS, WAIT_NETWORK, seal_network
from production_rehearsal import require_lock


ROOT = Path(__file__).resolve().parents[3]
APPLICATION_PORTS = {"db": (5434, 5432), "redis": (6379, 6379),
                     "backend": (8800, 8000), "frontend": (3800, 3000)}
PROBE_IMAGE = "formwork-cad-backend:constraints-check-20261110"
PUBLIC_NAMES = [f"formwork-{name}-dev" for name in
                ("db", "redis", "backend", "celery", "frontend", "ngrok")]
HTTP_PROBE = """
from http.server import BaseHTTPRequestHandler, HTTPServer
import sys
class EmptyResponse(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(200)
        self.send_header('Content-Length', '0')
        self.end_headers()
    do_GET = do_HEAD
    def log_message(self, *args):
        pass
if __name__ == '__main__':
    HTTPServer(('0.0.0.0', int(sys.argv[1])), EmptyResponse).serve_forever()
"""


def run(args, **kwargs):
    result = subprocess.run(args, capture_output=True, text=True, timeout=120, **kwargs)
    if result.returncode:
        # Docker の例外文・環境・アプリログを報告へ混ぜない。
        raise RuntimeError(f"command failed ({args[0]}, exit {result.returncode})")
    return result.stdout.strip()


def selected_ports(document, include_ngrok=False):
    expected = {**APPLICATION_PORTS}
    if include_ngrok:
        expected["ngrok"] = (4041, 4040)
    exposed = {name for name, service in document["services"].items() if service.get("ports")}
    if exposed != set(APPLICATION_PORTS) | {"ngrok"}:
        raise ValueError("unexpected exposed service")
    for name, (published, target) in expected.items():
        if document["services"][name]["ports"] != [f"127.0.0.1:{published}:{target}"]:
            raise ValueError(f"loopback binding required: {name}")
    return expected


def fixture(document, project, ports, mapped, images, loopback):
    """口・DBの保存先・Redisの匿名保存先を原定義から残し、公開側の名前や設定を捨てる。"""
    if not re.fullmatch(r"fwguard9-[a-f0-9]{12}", project):
        raise ValueError("isolated project required")
    if len(set(mapped.values())) != len(ports) or any(p < 20000 for p in mapped.values()):
        raise ValueError("distinct high ports required")
    if document["services"]["db"].get("volumes") != [
            "formwork_postgres_data:/var/lib/postgresql/data"]:
        raise ValueError("database storage definition changed; review fixture")
    if document["services"]["redis"].get("volumes") or document["services"]["redis"].get("command"):
        raise ValueError("redis storage definition changed; review fixture")
    services = {}
    for name, (_, target) in ports.items():
        source = document["services"][name]
        # host の番号だけ別の口に置換。candidate は検査済みの原定義の bind を保持。
        binding = source["ports"][0].replace(f":{ports[name][0]}:", f":{mapped[name]}:")
        if not loopback:
            binding = binding.replace("127.0.0.1:", "0.0.0.0:", 1)
        command = IMAGE_COMMANDS.get(name, ["python", "-c", HTTP_PROBE, str(target)])
        spec = {
            "image": images[name], "ports": [binding], "restart": "no", "dns": ["127.0.0.1"],
            "entrypoint": ["sh", "-ec", WAIT_NETWORK, "guard9", *command],
            "command": [],
        }
        if name == "db":
            spec["environment"] = {"POSTGRES_USER": "postgres", "POSTGRES_PASSWORD": "postgres",
                                   "POSTGRES_DB": "formwork_guard9"}
            spec["volumes"] = copy.deepcopy(source["volumes"])
        services[name] = spec
    return {"name": project, "services": services, "volumes": {"formwork_postgres_data": {}},
            "networks": {"default": {"driver": "bridge", "enable_ipv6": False}}}


def public_snapshot():
    # 許された読み取りだけ。Config.Env/Cmd は読み出さない。
    template = ('{"id":{{json .Id}},"image":{{json .Image}},'
                '"started":{{json .State.StartedAt}},"ports":{{json .HostConfig.PortBindings}}}')
    return {name: json.loads(run(["docker", "inspect", name, "--format", template]))
            for name in PUBLIC_NAMES}


def host_address():
    routes = json.loads(run(["ip", "-j", "-4", "route", "show", "default"]))
    device = next(r["dev"] for r in routes if "dev" in r)
    addresses = json.loads(run(["ip", "-j", "-4", "address", "show", "dev", device, "scope", "global"]))
    address = next(a["local"] for item in addresses for a in item["addr_info"] if a["family"] == "inet")
    if ipaddress.ip_address(address).is_loopback:
        raise RuntimeError("a non-loopback host interface is required")
    return device, address


def responds(host, port, service):
    try:
        with socket.create_connection((host, port), timeout=1) as sock:
            if service == "db":
                sock.sendall(struct.pack("!II", 8, 80877103))  # PostgreSQL SSLRequest
                return sock.recv(1) in (b"S", b"N")
            if service == "redis":
                sock.sendall(b"*1\r\n$4\r\nPING\r\n")
                return sock.recv(64).startswith(b"+PONG\r\n")
            sock.sendall(b"HEAD / HTTP/1.0\r\nHost: localhost\r\n\r\n")
            return b"200" in sock.recv(64).split(b"\r\n", 1)[0]
    except OSError:
        return False


def tcp_connects(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def published_bindings(ports):
    return {target: bindings for target, bindings in (ports or {}).items() if bindings}


SEED = """
import sqlalchemy as sa
import redis
engine = sa.create_engine('postgresql+psycopg2://postgres:postgres@db:5432/formwork_guard9')
metadata = sa.MetaData()
tables = [sa.Table(name, metadata, sa.Column('id', sa.Integer, primary_key=True))
          for name in ('port_probe_a', 'port_probe_b')]
metadata.create_all(engine)
with engine.begin() as connection:
    for table, count in zip(tables, (7, 3)):
        connection.execute(table.insert(), [{'id': i} for i in range(count)])
cache = redis.Redis(host='redis')
cache.set('port-probe:string', 'synthetic')
cache.rpush('port-probe:list', 'one', 'two')
cache.hset('port-probe:hash', mapping={'a': 'one', 'b': 'two'})
redis.Redis(host='redis', db=1).set('port-probe:other-db', 'synthetic')
assert cache.save()
"""

COUNTS = """
import hashlib, json
import sqlalchemy as sa
import redis
engine = sa.create_engine('postgresql+psycopg2://postgres:postgres@db:5432/formwork_guard9')
with engine.connect() as connection:
    database = {name: list(connection.execute(sa.text(
        'SELECT count(*), md5(string_agg(id::text, chr(44) ORDER BY id)) FROM ' + name)).one())
        for name in ('port_probe_a', 'port_probe_b')}
cache = {}
for db in (0, 1):
    client = redis.Redis(host='redis', db=db)
    keys = sorted(client.scan_iter())
    digest = hashlib.sha256()
    for key in keys:
        digest.update(key + b'\\0' + client.dump(key))
    cache[str(db)] = {'count': client.dbsize(), 'sha256': digest.hexdigest()}
print(json.dumps({'database': database, 'redis': cache}))
"""


def main(output, include_ngrok=False):
    require_lock()
    source = ROOT / "docker-compose.dev.yml"
    original = source.read_bytes()
    document = yaml.safe_load(original)
    ports = selected_ports(document, include_ngrok)
    device, address = host_address()
    # 既存の検証器と同じ、公開 compose ラベルの無い公式像と固定の検証像。
    images = {}
    for name in ports:
        tag = document["services"][name]["image"] if name in ("db", "redis") else PROBE_IMAGE
        config = json.loads(run(["docker", "image", "inspect", tag]))[0]
        if any(k.startswith("com.docker.compose.") for k in config["Config"].get("Labels", {}) or {}):
            raise RuntimeError("image with compose labels is forbidden")
        images[name] = config["Id"]
    project = "fwguard9-" + uuid4().hex[:12]
    report = {"project": project, "compose_sha256": hashlib.sha256(original).hexdigest(),
              "tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "images": images, "interface": device, "host_address": address,
              "services": list(ports), "http_services_are_stubs": True,
              "ngrok_url_recovery_verified": False, "network_seals": {},
              "stages": [], "exit_code": 1}
    before = report["public_before"] = public_snapshot()
    output.parent.mkdir(parents=True, exist_ok=True)
    handles = [socket.socket() for _ in ports]
    mapped = {}
    for name, handle in zip(ports, handles):
        handle.bind(("0.0.0.0", 0))
        mapped[name] = handle.getsockname()[1]
    report["isolated_ports"] = mapped
    redis_volumes = set()
    with tempfile.TemporaryDirectory(prefix=project + "-") as directory:
        path = Path(directory) / "compose.json"
        base = ["docker", "compose", "--env-file", "/dev/null", "-p", project, "-f", str(path)]

        def compose(*args):
            return run(base + list(args))

        def container(service):
            identifier = compose("ps", "-a", "-q", service)
            item = json.loads(run(["docker", "inspect", identifier]))[0]
            if item["Config"]["Labels"].get("com.docker.compose.project") != project:
                raise RuntimeError("container ownership mismatch")
            if service == "redis":
                for mount in item["Mounts"]:
                    if (mount["Type"] != "volume" or mount["Destination"] != "/data"
                            or not re.fullmatch(r"[a-f0-9]{64}", mount["Name"])):
                        raise RuntimeError("unexpected redis mount")
                    redis_volumes.add(mount["Name"])
            return item

        def start_services(stage):
            report["network_seals"][stage] = seals = {}
            for name in ports:
                compose("up", "-d", "--no-deps", "--no-build", "--pull", "never", name)
                item = container(name)
                seals[name] = seal_network(item, project, address, images["redis"],
                                           f"{project}-route-{name}", run)
                compose("exec", "-T", name, "touch", "/tmp/g9-network-ready")

        def counts():
            return json.loads(compose("exec", "-T", "backend", "python", "-c", COUNTS))

        def diagnostics():
            # 失敗しても設定と実効の口を区別して残す。環境・ログ本文は採らない。
            result = {}
            for name in ports:
                item = container(name)
                result[name] = {
                    "state": {key: item["State"][key] for key in ("Status", "Running", "ExitCode")},
                    "configured_ports": item["HostConfig"]["PortBindings"],
                    "effective_ports": item["NetworkSettings"]["Ports"],
                }
            return result

        def measure(loopback):
            result = {"containers": {}, "volumes": {}, "reachable": {}}
            for name in ports:
                item = container(name)
                result["containers"][name] = item["Id"]
                bindings = item["HostConfig"]["PortBindings"]
                expected = {f"{ports[name][1]}/tcp": [
                    {"HostIp": "127.0.0.1" if loopback else "0.0.0.0", "HostPort": str(mapped[name])}]}
                effective = published_bindings(item["NetworkSettings"]["Ports"])
                if bindings != expected or effective != expected:
                    raise RuntimeError(f"unexpected port binding: {name}")
                for mount in item["Mounts"]:
                    if mount["Type"] != "volume":
                        raise RuntimeError("unexpected host mount")
                    result["volumes"][name] = {"name": mount["Name"], "source": mount["Source"],
                                               "destination": mount["Destination"]}
                deadline = time.monotonic() + 45
                while not responds("127.0.0.1", mapped[name], name):
                    if time.monotonic() > deadline:
                        raise RuntimeError(f"loopback unavailable: {name}")
                    time.sleep(0.2)
                reachable = responds(address, mapped[name], name)
                # 閉じた後は、アプリ応答だけでなくTCP受付自体を3回確かめる。
                blocked = all(not tcp_connects(address, mapped[name]) for _ in range(3))
                if (loopback and (reachable or not blocked)) or (not loopback and not reachable):
                    raise RuntimeError(f"host interface check failed: {name}")
                result["reachable"][name] = {"loopback": True, "host_interface": reachable,
                                              "tcp_blocked": blocked}
            if set(result["volumes"]) != {"db", "redis"}:
                raise RuntimeError("database/redis volumes required")
            return result

        try:
            for handle in handles:
                handle.close()
            start = time.monotonic()
            path.write_text(json.dumps(fixture(document, project, ports, mapped, images, False)))
            compose("config", "--quiet")
            start_services("before")
            report["initial_diagnostics"] = diagnostics()
            first = measure(False)
            compose("exec", "-T", "backend", "python", "-c", SEED)
            first.update(stage="before", counts=counts(), seconds=round(time.monotonic() - start, 2))
            if ([entry[0] for entry in first["counts"]["database"].values()] != [7, 3]
                    or {db: entry["count"] for db, entry in first["counts"]["redis"].items()}
                    != {"0": 3, "1": 1}):
                raise RuntimeError("unexpected seed counts")
            report["stages"].append(first)
            for label, loopback in (("loopback", True), ("rollback", False)):
                start = time.monotonic()
                path.write_text(json.dumps(fixture(document, project, ports, mapped, images, loopback)))
                compose("config", "--quiet")
                start_services(label)
                current = measure(loopback)
                current.update(stage=label, counts=counts(), seconds=round(time.monotonic() - start, 2))
                report["stages"].append(current)
                if current["volumes"] != first["volumes"] or current["counts"] != first["counts"]:
                    raise RuntimeError("volume or data changed")
                previous = report["stages"][-2]
                if any(current["containers"][n] == previous["containers"][n] for n in ports):
                    raise RuntimeError("port change did not recreate every selected container")
            if source.read_bytes() != original:
                raise RuntimeError("source changed during rehearsal")
            report["exit_code"] = 0
        except Exception as error:
            report["error"] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
            try:
                report["failure_diagnostics"] = diagnostics()
                ready = subprocess.run(base + ["exec", "-T", "db", "pg_isready", "-U", "postgres"],
                                       capture_output=True, timeout=10)
                report["database_local_ready"] = ready.returncode == 0
            except Exception as diagnostic_error:
                report["diagnostic_error"] = type(diagnostic_error).__name__
        finally:
            for handle in handles:
                handle.close()
            try:
                if path.exists():
                    compose("down", "--volumes", "--timeout", "10")
                # Compose can retain the anonymous volume inherited by a recreated container.
                for name in redis_volumes:
                    if subprocess.run(["docker", "volume", "inspect", name],
                                      capture_output=True, timeout=10).returncode == 0:
                        run(["docker", "volume", "rm", name])
                leftover = {kind: run(["docker", kind, "ls", "-q", "--filter",
                                       f"label=com.docker.compose.project={project}"]).splitlines()
                            for kind in ("container", "network", "volume")}
                leftover["anonymous_volumes"] = [name for name in redis_volumes
                    if subprocess.run(["docker", "volume", "inspect", name],
                                      capture_output=True, timeout=10).returncode == 0]
                report["remaining"] = leftover
                if any(leftover.values()):
                    raise RuntimeError("isolated resources remain")
            except Exception as error:
                report["cleanup_error"] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
                report["exit_code"] = 1
            try:
                report["public_after"] = public_snapshot()
                if report["public_after"] != before:
                    raise RuntimeError("public containers changed during rehearsal")
            except Exception as error:
                report["public_check_error"] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
                report["exit_code"] = 1
            output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"exit_code": report["exit_code"], "stages": len(report["stages"]),
                      "services": len(ports), "result": str(output)}))
    return report["exit_code"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--include-ngrok", action="store_true", help="管理の口をHTTPの代役で確かめる。固定URLの試験ではない")
    args = parser.parse_args()
    raise SystemExit(main(args.output, args.include_ngrok))
