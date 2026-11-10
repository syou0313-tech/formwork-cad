"""Apply the explicitly requested CAD release after evidence and idle checks.

Never changes DB/Redis/ngrok services, credentials, members, or quantities.
Migrations are exclusively the application's Alembic entrypoint.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
RELEASE = Path("/home/syou/backups/formwork-cad/trial-live-20261110-0645")
DC = ["docker", "compose", "-f", str(ROOT / "docker-compose.dev.yml")]
ORG = "0d78d371-6941-430b-a444-4bf818a7e233"


def command(args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kwargs).stdout.strip()


def query(sql):
    return command(["docker", "exec", "formwork-db-dev", "psql", "-X", "-q", "-U", "postgres",
                    "-d", "formwork_dev", "-At", "-v", "ON_ERROR_STOP=1", "-c", sql])


def idle():
    code = '''import json
from src.celery_app import celery_app
from redis import Redis
inspect=celery_app.control.inspect(timeout=5)
result={}
for method in ['active','reserved','scheduled']:
 rows=getattr(inspect,method)()
 assert rows is not None and len(rows)==1, 'expected one responding worker'
 result[method]=sum(len(value) for value in rows.values())
client=Redis.from_url(celery_app.conf.broker_url)
result['queued']=sum(client.llen(key) for key in client.scan_iter(match='celery*') if client.type(key)==b'list')
print(json.dumps(result))
'''
    result = json.loads(command(["docker", "exec", "-i", "formwork-celery-dev", "python", "-"], input=code).splitlines()[-1])
    result["db_tasks"] = int(query("SELECT count(*) FROM background_tasks WHERE status::text IN ('PENDING','RUNNING')"))
    assert all(value == 0 for value in result.values()), "A task is active or queued"
    return result


def pause_old_consumer():
    # The old worker cannot consume jobs while the new API is starting. In
    # particular, it must not discard the newly introduced trial task as unknown.
    code = '''import json,time
from src.celery_app import celery_app
control=celery_app.control
queues=control.inspect(timeout=5).active_queues()
assert queues and len(queues)==1, 'expected one worker'
node=next(iter(queues))
assert [queue['name'] for queue in queues[node]]==['celery'], 'unexpected task queues'
reply=control.cancel_consumer('celery',destination=[node],reply=True,timeout=5)
assert reply and all('ok' in value for item in reply for value in item.values())
for _ in range(10):
 queues=control.inspect(destination=[node],timeout=5).active_queues()
 if queues is not None and queues.get(node)==[]:
  break
 time.sleep(1)
else:
 raise RuntimeError('task consumer did not pause')
print(json.dumps({'paused':True,'queue':'celery','worker_count':1}))
'''
    return json.loads(command(["docker", "exec", "-i", "formwork-celery-dev", "python", "-"], input=code).splitlines()[-1])


def fingerprints(container):
    code = '''import hashlib,json
from src.config import settings
print(json.dumps({name:hashlib.sha256(str(getattr(settings,name)).encode()).hexdigest()
 for name in ['JWT_SECRET_KEY','ANTHROPIC_API_KEY','ANTHROPIC_API_KEY_EXPIRES_AT']}))
'''
    return json.loads(command(["docker", "exec", "-i", container, "python", "-"], input=code).splitlines()[-1])


def service(name):
    raw = json.loads(command(["docker", "inspect", "--format", "{{json .}}", "formwork-" + name + "-dev"]))
    return {"id": raw["Id"], "image": raw["Image"], "started_at": raw["State"]["StartedAt"],
            "running": raw["State"]["Running"], "health": raw["State"].get("Health", {}).get("Status")}


def http(url):
    with urlopen(Request(url, headers={"ngrok-skip-browser-warning": "true"}), timeout=10) as response:
        return {"status": response.status, "body": json.loads(response.read())}


def evidence():
    validation = json.loads((OUT / "backend-final-validation.json").read_text())
    assert validation["exit_code"] == 0 and validation["product_source_unchanged"]
    assert validation["all_original_failures_rechecked"]
    for name, digest in validation["final_source_hashes"].items():
        assert hashlib.sha256((ROOT / "backend" / name).read_bytes()).hexdigest() == digest
    for name, digest in json.loads((OUT / "backend-source.json").read_text())["hashes"].items():
        assert hashlib.sha256((ROOT / "backend" / name).read_bytes()).hexdigest() == digest
    for name, digest in json.loads((OUT / "frontend-source-match.json").read_text())["source_hashes"].items():
        assert hashlib.sha256((ROOT / "frontend" / name).read_bytes()).hexdigest() == digest
    restored = json.loads((OUT / "restored-migration-result.json").read_text())
    assert restored["existing_tables_unchanged"] and restored["public_backup_matches_baseline"]
    assert restored["head"] == "20261110_local_trial_workflow"
    assert all(item["exit_code"] == 0 for item in restored["steps"])
    metadata = json.loads((OUT / "metadata-recheck.json").read_text())
    assert len(metadata["models"]) == 2 and all(item["status"] == 200 for item in metadata["models"])
    assert datetime.datetime.now(datetime.timezone.utc) < datetime.datetime.fromisoformat("2026-11-10T20:10:33.225137+00:00")
    assert (RELEASE / "rollback/compose.yml").exists()
    return {"full": validation["full_test_suites"], "focused": validation["focused_test_suites"],
            "full_command_exit_code": validation["full_command_exit_code"],
            "focused_command_exit_code": validation["focused_command_exit_code"],
            "last": validation["last_test_suites"], "last_command_exit_code": validation["last_command_exit_code"],
            "original_failures_rechecked": len(validation["resolutions"])}


def enable_trial():
    destination = ROOT / "backend/.env.anthropic"
    original = destination.read_bytes()
    previous = RELEASE / "previous.env.anthropic"
    assert not previous.exists(), "This release configuration was already changed"
    previous.write_bytes(original)
    previous.chmod(0o600)
    raw = original.decode("utf-8")
    for key, value in {"LOCAL_TRIAL_LIVE_ENABLED": "true", "LOCAL_TRIAL_ENV_ORGANIZATION_ID": ORG}.items():
        pattern = rf"(?m)^{key}=.*$"
        assert len(re.findall(pattern, raw)) <= 1
        raw = re.sub(pattern, key + "=" + value, raw) if re.search(pattern, raw) else raw.rstrip("\n") + "\n" + key + "=" + value + "\n"
    # Only these two nonsensitive flags may differ; key material is retained.
    strip = lambda value: re.sub(r"(?m)^LOCAL_TRIAL_(LIVE_ENABLED|ENV_ORGANIZATION_ID)=.*\n?", "", value).rstrip("\n")
    assert strip(raw) == strip(original.decode("utf-8"))
    fd, temporary = tempfile.mkstemp(prefix=".env.anthropic.trial-", dir=destination.parent)
    with os.fdopen(fd, "w") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(temporary, 0o600)
    os.replace(temporary, destination)


def main():
    assert sys.argv[1:] == ["--apply"], "Use --apply only for the user's authorized release"
    report = {"started_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "steps": [],
              "authorization": "User explicitly requested public deployment and paid real-AI execution in this conversation."}
    try:
        report["backend_tests"] = evidence()
        report["idle_before"] = idle()
        report["schema_before"] = query("SELECT version_num FROM alembic_version")
        assert report["schema_before"] == "20260831_staged_import_sessions"
        before = {name: service(name) for name in ("backend", "celery", "frontend", "db", "redis", "ngrok")}
        report["before"] = before
        old_secrets = {name: fingerprints("formwork-" + name + "-dev") for name in ("backend", "celery")}
        enable_trial()
        report["flags_enabled_for_organization"] = ORG
        for source, target in (("backend", "backend"), ("backend", "celery-worker"), ("frontend", "frontend")):
            command(["docker", "tag", "formwork-cad-" + source + ":trial-live-20261110", "formwork-cad-" + target + ":latest"])
        report["old_worker_consumer"] = pause_old_consumer()
        report["idle_after_consumer_pause"] = idle()
        for name in ("backend", "celery-worker", "frontend"):
            if name == "celery-worker":
                report["idle_before_worker_replacement"] = idle()
            process = subprocess.run(DC + ["up", "-d", "--no-deps", "--no-build", name], capture_output=True, text=True)
            (OUT / ("apply-" + name + ".log")).write_text(process.stdout + process.stderr)
            report["steps"].append({"service": name, "exit_code": process.returncode})
            assert process.returncode == 0, name + " recreation failed"
            if name == "backend":
                for _ in range(60):
                    if service("backend")["health"] == "healthy":
                        break
                    time.sleep(2)
                else:
                    raise RuntimeError("backend health did not recover")
                assert query("SELECT version_num FROM alembic_version") == "20261110_local_trial_workflow"
            elif name == "celery-worker":
                for _ in range(30):
                    try:
                        result = command(["docker", "exec", "formwork-celery-dev", "celery", "-A", "src.celery_app:celery_app", "inspect", "ping", "--timeout", "3"], timeout=10)
                        if "pong" in result:
                            break
                    except subprocess.SubprocessError:
                        pass
                    time.sleep(2)
                else:
                    raise RuntimeError("worker did not respond")
            else:
                for _ in range(30):
                    try:
                        with urlopen("http://127.0.0.1:3800/login", timeout=5) as response:
                            if response.status == 200:
                                break
                    except OSError:
                        pass
                    time.sleep(2)
                else:
                    raise RuntimeError("frontend login did not recover")
            print(json.dumps({"service": name, "ready": True}), flush=True)
        report["schema_after"] = query("SELECT version_num FROM alembic_version")
        report["credentials_unchanged"] = all(fingerprints("formwork-" + name + "-dev") == old_secrets[name] for name in old_secrets)
        report["after"] = {name: service(name) for name in before}
        expected_backend = json.loads((OUT / "backend-image.json").read_text())["image_id"]
        expected_frontend = json.loads((OUT / "frontend-image.json").read_text())["image_id"]
        report["running_images_match_verified_candidates"] = (
            all(report["after"][name]["image"] == expected_backend for name in ("backend", "celery"))
            and report["after"]["frontend"]["image"] == expected_frontend)
        flag_code = "import json; from src.config import settings; print(json.dumps({'enabled':settings.LOCAL_TRIAL_LIVE_ENABLED,'organization_id':settings.LOCAL_TRIAL_ENV_ORGANIZATION_ID}))"
        report["runtime_trial_flags"] = {name: json.loads(command(["docker", "exec", "formwork-" + name + "-dev", "python", "-c", flag_code]).splitlines()[-1])
                                         for name in ("backend", "celery")}
        assert report["running_images_match_verified_candidates"]
        assert all(item == {"enabled": True, "organization_id": ORG} for item in report["runtime_trial_flags"].values())
        report["db_redis_ngrok_unchanged"] = all(before[name] == report["after"][name] for name in ("db", "redis", "ngrok"))
        report["health"] = {"backend": http("http://127.0.0.1:8800/api/health"),
                            "frontend_proxy": http("http://127.0.0.1:3800/api/health"),
                            "public": http("https://regular-varsity-reverend.ngrok-free.dev/api/health")}
        assert report["credentials_unchanged"] and report["db_redis_ngrok_unchanged"]
        assert all(item["status"] == 200 for item in report["health"].values())
        report["exit_code"] = 0
    except Exception as error:
        report["exit_code"] = 1
        report["error_type"] = type(error).__name__
        if report.get("old_worker_consumer", {}).get("paused"):
            report["consumer_recovery"] = "Root must inspect application/worker state immediately; do not resume the old worker against a new API."
            if (service("backend")["id"] == report["before"]["backend"]["id"]
                    and service("celery")["id"] == report["before"]["celery"]["id"]):
                try:
                    command(["docker", "exec", "formwork-celery-dev", "celery", "-A", "src.celery_app:celery_app",
                             "control", "add_consumer", "celery", "--timeout", "5"], timeout=15)
                    report["consumer_recovery"] = "Old API and worker retained; consumer resume requested."
                except subprocess.SubprocessError:
                    report["consumer_recovery"] = "Old consumer resume failed; immediate manual recovery required."
        raise
    finally:
        report["finished_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (OUT / "deployment-result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("exit_code", "schema_before", "schema_after", "credentials_unchanged", "db_redis_ngrok_unchanged")}))


if __name__ == "__main__":
    main()
