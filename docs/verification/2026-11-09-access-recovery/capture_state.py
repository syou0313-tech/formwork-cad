"""Collect access/WSL diagnostics without credentials or request bodies."""

import concurrent.futures
import datetime
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request


def http_check(item):
    name, url, browser = item
    headers = (
        {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/142.0.0.0 Safari/537.36"}
        if browser else {"ngrok-skip-browser-warning": "1"}
    )
    start = time.monotonic()
    try:
        request = urllib.request.Request(url, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=12)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            body = response.read(200000)
            result = {
                "name": name,
                "status": response.status,
                "seconds": round(time.monotonic() - start, 3),
                "ngrok_error": response.headers.get("ngrok-error-code"),
            }
            if name.endswith("health"):
                try:
                    value = json.loads(body)
                    result["health"] = {key: value.get(key) for key in ("status", "db")}
                except (ValueError, AttributeError):
                    result["health"] = None
            return result
    except Exception as error:
        return {"name": name, "error_type": type(error).__name__, "seconds": round(time.monotonic() - start, 3)}


def capture():
    result = {"captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}
    result["memory_kib"] = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        if key in {"MemTotal", "MemFree", "MemAvailable", "SwapTotal", "SwapFree"}:
            result["memory_kib"][key] = int(value.split()[0])
    result["buddyinfo"] = Path("/proc/buddyinfo").read_text().splitlines()
    result["vmstat"] = {}
    for line in Path("/proc/vmstat").read_text().splitlines():
        key, value = line.split()
        if key in {"compact_fail", "compact_success", "compact_stall", "oom_kill"}:
            result["vmstat"][key] = int(value)
    log = subprocess.run(["dmesg"], capture_output=True, text=True, check=True).stdout
    result["kernel_log_counts"] = {
        "order7_allocation_failures": len(re.findall(r"page allocation failure: order:7", log)),
        "vsock_long_waits": log.count("Waiting for abnormally long accept"),
    }
    names = [f"formwork-{name}-dev" for name in ("db", "redis", "backend", "celery", "frontend", "ngrok")]
    inspected = json.loads(subprocess.check_output(["docker", "inspect", *names], text=True))
    result["services"] = [
        {
            "name": item["Name"].lstrip("/"),
            "id": item["Id"],
            "image": item["Image"],
            "started_at": item["State"]["StartedAt"],
            "status": item["State"]["Status"],
            "restart_count": item["RestartCount"],
            "health": item["State"].get("Health", {}).get("Status"),
        }
        for item in inspected
    ]
    base = "https://regular-varsity-reverend.ngrok-free.dev"
    items = [
        ("local_health", "http://127.0.0.1:8800/api/health", False),
        ("local_proxy_health", "http://127.0.0.1:3800/api/health", False),
        ("local_login", "http://127.0.0.1:3800/login", False),
        ("public_health", base + "/api/health", False),
        ("public_login", base + "/login", False),
        ("public_browser_login", base + "/login", True),
    ]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        result["http"] = list(pool.map(http_check, items))
    return result


if __name__ == "__main__":
    output = Path(sys.argv[1])
    if output.exists():
        raise SystemExit("Refusing to replace existing evidence")
    data = capture()
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"output": str(output), "memory_kib": data["memory_kib"], "buddyinfo": data["buddyinfo"], "http": data["http"]}, ensure_ascii=False))
