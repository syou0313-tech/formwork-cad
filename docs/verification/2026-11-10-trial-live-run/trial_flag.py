"""Enable or disable the paid local-trial flags on the public stack (user-approved live trial).

--enable  adds LOCAL_TRIAL_LIVE_ENABLED=true and LOCAL_TRIAL_ENV_ORGANIZATION_ID=<Default Org>
          to backend/.env.anthropic, then recreates the worker and the API one at a time.
--disable restores the pre-release environment file (no flag lines) and recreates both again.

Same rules as the recovery: only `up -d --no-deps --no-build <one service>`; DB, Redis, ngrok
and the frontend are not touched; credential values are compared as in-memory hashes and never
written; nothing is sent to an AI provider by this script.
"""
import argparse
import datetime
import importlib.util
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

OUT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("recover", OUT.parent / "2026-11-10-trial-live-recovery/recover.py")
recover = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recover)

ROOT, RELEASE, ORG = recover.ROOT, recover.RELEASE, recover.ORG
ENVIRONMENT = ROOT / "backend/.env.anthropic"
EVIDENCE_VALID_UNTIL = datetime.datetime.fromisoformat("2026-11-10T20:10:33.225137+00:00")
FLAGS = "LOCAL_TRIAL_LIVE_ENABLED=true\nLOCAL_TRIAL_ENV_ORGANIZATION_ID=" + ORG + "\n"


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def write_environment(content):
    descriptor, temporary = tempfile.mkstemp(prefix=".env.anthropic.trial-", dir=ENVIRONMENT.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, ENVIRONMENT)
    finally:
        if os.path.exists(temporary):  # never leave an untracked credential file behind
            os.unlink(temporary)
    assert ENVIRONMENT.read_bytes() == content and oct(ENVIRONMENT.stat().st_mode & 0o777) == "0o600"


def up(name, report):
    process = subprocess.run(recover.DC + ["up", "-d", "--no-deps", "--no-build", name],
                             capture_output=True, text=True, cwd=ROOT)
    with (OUT / ("flag-apply-" + name + ".log")).open("a") as log:
        log.write(f"--- {now().isoformat()}\n" + process.stdout + process.stderr)
    report["steps"].append({"service": name, "exit_code": process.returncode, "at_utc": now().isoformat()})
    if process.returncode != 0:
        raise RuntimeError(name + " recreation command failed")


def expected_flags(mode):
    return {"enabled": True, "organization_id": ORG} if mode == "enable" else {"enabled": False, "organization_id": ""}


def flags_of(container):
    item = recover.runtime_settings(container)
    return {"enabled": item["enabled"], "organization_id": item["organization_id"]}, item["ai_provider"]


def preflight(mode, ignore_activity=False):
    problems, facts = [], {}

    def expect(condition, message):
        if not condition:
            problems.append(message)

    expect(recover.only_live_containers(), "a container other than the six live ones carries the compose project label")
    facts["before"] = {name: recover.service(name) for name in recover.SERVICES}
    before = facts["before"]
    expect(all(before[name]["image"] == recover.FIXED_ID and before[name]["running"] and not before[name]["restarting"]
               for name in ("backend", "celery")), "API or worker is not running the verified image")
    expect(before["frontend"]["image"] == recover.FRONTEND_ID, "frontend is not the verified image")
    expect(before["backend"]["health"] == "healthy", "API is not healthy")
    expect(recover.source_hashes(recover.FIXED_SOURCE) == recover.source_hashes(ROOT / "backend"),
           "backend working tree differs from the verified copy (a restart would load unverified code)")
    expect(recover.query("SELECT version_num FROM alembic_version") == recover.HEAD, "unexpected migration head")
    expect(recover.env_differs_only_in_trial_flags(), "environment file differs beyond the two trial flags")
    for name, url in (("api", recover.LOCAL_API), ("proxy", recover.LOCAL_PROXY), ("public", recover.PUBLIC_HEALTH)):
        try:
            expect(recover.ok(url), name + " health is not 200")
        except (OSError, ValueError):
            problems.append(name + " health is unreachable")
    facts["celery"] = recover.celery_state()
    state, queue = facts["celery"], recover.queue_state()
    facts["queue"] = queue
    expect(state["nodes"] == 1 and state["pong"] and state["roundtrip_state"] == "SUCCESS", "worker does not answer")
    expect(state["active"] == state["reserved"] == state["scheduled"] == 0 and queue["queued"] == 0
           and queue["unacked"] == 0 and queue["db_tasks"] == 0, "a task is queued or running")
    facts["api_requests_last_10_minutes"] = recover.recent_api_requests(10)
    if not ignore_activity:
        expect(facts["api_requests_last_10_minutes"] == 0, "someone used the API in the last 10 minutes")
    facts["flags_before"], facts["ai_provider"] = flags_of("formwork-backend-dev")
    facts["trials_running"] = int(recover.query("SELECT count(*) FROM local_trial_preparations WHERE status='running'"))
    expect(facts["trials_running"] == 0, "a local trial is still running")
    if mode == "enable":
        facts["minutes_until_evidence_expiry"] = round((EVIDENCE_VALID_UNTIL - now()).total_seconds() / 60)
        expect(facts["minutes_until_evidence_expiry"] >= 45, "the trial policy evidence expires too soon")
    facts["problems"] = problems
    return facts


def apply(mode, report):
    recover.avoid_watchdog_window()
    hashes_before = recover.fingerprints("formwork-backend-dev")  # in memory only
    original = (RELEASE / "previous.env.anthropic").read_bytes()
    content = original.rstrip(b"\n") + b"\n" + FLAGS.encode() if mode == "enable" else original
    if ENVIRONMENT.read_bytes() != content:
        write_environment(content)
    assert recover.env_differs_only_in_trial_flags()
    keep = recover.identity(("frontend", "db", "redis", "ngrok"))

    started = time.monotonic()
    up("celery-worker", report)
    if not recover.wait(lambda: "pong" in recover.command(recover.PING, timeout=15)
                        and flags_of("formwork-celery-dev")[0] == expected_flags(mode), 120,
                        give_up=lambda: recover.crashed("celery")):
        raise RuntimeError("worker did not come back with the expected flags")
    time.sleep(15)
    if recover.crashed("celery"):
        raise RuntimeError("worker restarted after the change")
    report["worker_seconds"] = round(time.monotonic() - started, 1)

    started = time.monotonic()
    up("backend", report)
    ready = lambda: (recover.service("backend")["health"] == "healthy" and recover.ok(recover.LOCAL_API)
                     and recover.ok(recover.LOCAL_PROXY) and recover.ok(recover.PUBLIC_HEALTH)
                     and flags_of("formwork-backend-dev")[0] == expected_flags(mode))
    if not recover.wait(ready, 150, give_up=lambda: recover.crashed("backend")):
        raise RuntimeError("API did not come back healthy with the expected flags")
    report["backend_seconds"] = round(time.monotonic() - started, 1)

    after = {name: recover.service(name) for name in recover.SERVICES}
    checks = {}
    checks["untouched_services_unchanged"] = recover.identity(("frontend", "db", "redis", "ngrok")) == keep
    checks["api_and_worker_on_verified_image"] = all(after[name]["image"] == recover.FIXED_ID for name in ("backend", "celery"))
    checks["no_restart_loops"] = all(after[name]["running"] and not after[name]["restarting"]
                                     and after[name]["restart_count"] == 0 for name in ("backend", "celery"))
    checks["schema_unchanged"] = recover.query("SELECT version_num FROM alembic_version") == recover.HEAD
    checks["credentials_and_endpoints_unchanged"] = all(
        recover.fingerprints("formwork-" + name + "-dev") == hashes_before for name in ("backend", "celery"))
    flags = {name: flags_of("formwork-" + name + "-dev") for name in ("backend", "celery")}
    report["runtime_flags"] = {name: item[0] for name, item in flags.items()}
    checks["flags_as_requested"] = all(item[0] == expected_flags(mode) for item in flags.values())
    checks["ai_provider_unchanged"] = all(item[1] == report["preflight"]["ai_provider"] for item in flags.values())
    checks["env_differs_only_in_trial_flags"] = recover.env_differs_only_in_trial_flags()
    checks["only_live_containers"] = recover.only_live_containers()
    report["celery"] = recover.celery_state()
    state = report["celery"]
    checks["api_reaches_worker"] = (state["nodes"] == 1 and state["pong"] and state["queues"] == ["celery"]
                                    and state["registered"] == sorted(recover.TASKS)
                                    and state["roundtrip_state"] == "SUCCESS" and state["result_keys_left"] == 0)
    report["health"] = {name: recover.http(url)["status"] for name, url in
                        (("backend", recover.LOCAL_API), ("frontend_proxy", recover.LOCAL_PROXY), ("public", recover.PUBLIC_HEALTH))}
    checks["health_all_200"] = all(value == 200 for value in report["health"].values())
    report["checks"] = checks
    assert all(checks.values()), "check failed: " + ", ".join(name for name, passed in checks.items() if not passed)


def main():
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--enable", action="store_true")
    action.add_argument("--disable", action="store_true")
    parser.add_argument("--check", action="store_true", help="preflight only")
    parser.add_argument("--ignore-activity", action="store_true",
                        help="proceed although the API was used in the last 10 minutes (only when those requests are the operator's own)")
    arguments = parser.parse_args()
    mode = "enable" if arguments.enable else "disable"
    report = {"mode": mode, "check_only": arguments.check, "started_at_utc": now().isoformat(), "steps": [],
              "authorization": "User approved the single paid local trial (2026-11-10). The flags are enabled only for it."}
    target = OUT / f"trial-flag-{mode}-{'preflight' if arguments.check else 'result'}.json"
    try:
        report["preflight"] = preflight(mode, arguments.ignore_activity)
        print(json.dumps({"preflight_problems": report["preflight"]["problems"]}), flush=True)
        if not arguments.check:
            assert not report["preflight"]["problems"], "Preconditions are not met"
            apply(mode, report)
        report["exit_code"] = 0 if not report["preflight"]["problems"] else 2
    except Exception as error:
        report["exit_code"] = 1
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        report["finished_at_utc"] = now().isoformat()
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"exit_code": report["exit_code"], "checks": report.get("checks"),
                      "runtime_flags": report.get("runtime_flags")}), flush=True)
    raise SystemExit(report["exit_code"])


if __name__ == "__main__":
    main()
