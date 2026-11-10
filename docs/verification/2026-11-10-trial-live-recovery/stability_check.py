"""Read-only stability probe after the recovery. /api/health does not see the worker, so this
records the worker itself (restart count, same container, ping from the API container)."""
import datetime
import json
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen

OUT = Path(__file__).resolve().parent
RESULT = json.loads((OUT / "recovery-result.json").read_text())
URLS = {"backend": "http://127.0.0.1:8800/api/health", "frontend_proxy": "http://127.0.0.1:3800/api/health",
        "public": "https://regular-varsity-reverend.ngrok-free.dev/api/health"}
PING = '''import json
from src.celery_app import celery_app
pong = celery_app.control.ping(timeout=5)
inspect = celery_app.control.inspect(timeout=5)
print(json.dumps({"nodes": len(pong), "pong": bool(pong) and all(v.get("ok") == "pong" for i in pong for v in i.values()),
                  "active": sum(len(v) for v in (inspect.active() or {}).values()),
                  "reserved": sum(len(v) for v in (inspect.reserved() or {}).values())}))
'''


def run(args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kwargs).stdout.strip()


def main():
    label = sys.argv[1]
    assert label.replace("-", "").isalnum()
    report = {"label": label, "at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "services": {}}
    for name in ("backend", "celery", "frontend", "db", "redis", "ngrok"):
        raw = json.loads(run(["docker", "inspect", "--format", "{{json .}}", f"formwork-{name}-dev"]))
        after = RESULT["after"][name]
        report["services"][name] = {"same_container": raw["Id"] == after["id"],
                                    "same_start": raw["State"]["StartedAt"] == after["started_at"],
                                    "running": raw["State"]["Running"], "restarting": raw["State"]["Restarting"],
                                    "restart_count": raw["RestartCount"],
                                    "health": raw["State"].get("Health", {}).get("Status")}
    report["health"] = {}
    for name, url in URLS.items():
        try:
            with urlopen(Request(url, headers={"ngrok-skip-browser-warning": "true"}), timeout=10) as response:
                report["health"][name] = response.status
        except OSError as error:
            report["health"][name] = type(error).__name__
    report["celery_from_api_container"] = json.loads(
        run(["docker", "exec", "-i", "formwork-backend-dev", "python", "-"], input=PING).splitlines()[-1])
    report["log_scan"] = {}
    for name in ("backend", "celery", "frontend"):
        logs = subprocess.run(["docker", "logs", f"formwork-{name}-dev"], capture_output=True, text=True)
        text = logs.stdout + logs.stderr
        report["log_scan"][name] = {"tracebacks": text.count("Traceback (most recent call last)"),
                                    "version_mismatch": text.count("VersionMismatch"),
                                    "error_lines": sum(1 for line in text.splitlines() if "ERROR" in line or '"level": "ERROR"' in line)}
    report["project_labelled_containers"] = len(run(["docker", "ps", "-a", "-q", "--filter",
                                                     "label=com.docker.compose.project=formwork-cad"]).split())
    report["stable"] = (all(item["same_container"] and item["same_start"] and item["running"] and not item["restarting"]
                            and item["restart_count"] == 0 for item in report["services"].values())
                        and all(value == 200 for value in report["health"].values())
                        and report["celery_from_api_container"]["pong"] and report["celery_from_api_container"]["nodes"] == 1
                        and all(item["tracebacks"] == 0 and item["version_mismatch"] == 0 for item in report["log_scan"].values()))
    (OUT / f"stability-{label}.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"label": label, "stable": report["stable"], "health": report["health"],
                      "celery": report["celery_from_api_container"], "log_scan": report["log_scan"],
                      "restart_counts": {name: item["restart_count"] for name, item in report["services"].items()},
                      "project_labelled_containers": report["project_labelled_containers"]}))
    raise SystemExit(0 if report["stable"] else 1)


if __name__ == "__main__":
    main()
