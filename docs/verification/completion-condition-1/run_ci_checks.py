"""Run existing isolated backend groups, optionally alongside frontend checks.

The caller must hold heavy.lock. Defaults keep frontend disabled. Everything is
recorded below a new output directory; no repository history or live services
are changed. Arguments after -- go to run_ci_backend_groups.py.
"""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

from ci_backend_inputs import INPUT_CHANGED_EXIT_CODE

ROOT = Path(__file__).resolve().parents[3]
BACKEND = Path(__file__).with_name("run_ci_backend_groups.py")
FRONTEND = ROOT / "docs/verification/2026-11-15-after-v19/run_frontend_checks.py"
HEALTH_URL = "http://localhost:8800/api/health"


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def probe_health():
    started = time.monotonic()
    result = {"utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "status": None}
    try:
        # Never send this local request through a proxy, or store its body.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(HEALTH_URL, timeout=5) as response:
            result["status"] = response.status
            response.read()
    except urllib.error.HTTPError as error:
        result["status"] = error.code
    except Exception as error:
        result["error"] = type(error).__name__
    result["seconds"] = time.monotonic() - started
    return result


def health_summary(samples):
    values = sorted(s["seconds"] * 1000 for s in samples)
    return {"samples": len(samples), "failed": sum(s["status"] != 200 or bool(s.get("error")) for s in samples),
            "median_ms": statistics.median(values) if values else None,
            "p95_ms": values[math.ceil(len(values) * .95) - 1] if values else None,
            "max_ms": max(values, default=None)}


class HealthSampler:
    def __init__(self, output, interval=60):
        self.output, self.interval = output, interval
        self.stop = threading.Event()
        self.samples, self.errors = [], []
        self.thread = threading.Thread(target=self.watch, daemon=True)

    def start(self):
        self.thread.start()

    def watch(self):
        due = time.monotonic()
        while not self.stop.is_set():
            try:
                sample = probe_health()
                with self.output.open("a") as handle:
                    handle.write(json.dumps(sample) + "\n")
                self.samples.append(sample)
            except Exception as error:
                self.errors.append(type(error).__name__)
            due += self.interval
            self.stop.wait(max(0, due - time.monotonic()))

    def finish(self):
        self.stop.set()
        self.thread.join(timeout=10)
        if self.thread.is_alive():
            raise RuntimeError("health observer did not stop")
        return {**health_summary(self.samples), "interval_seconds": self.interval, "errors": self.errors}


def validated_exit_code(process_code, result_path):
    if process_code == INPUT_CHANGED_EXIT_CODE:
        return INPUT_CHANGED_EXIT_CODE
    try:
        result = json.loads(result_path.read_text())
        if result["exit_code"] == INPUT_CHANGED_EXIT_CODE:
            return INPUT_CHANGED_EXIT_CODE
        return 0 if process_code == 0 and result["exit_code"] == 0 else 1
    except (OSError, ValueError, KeyError, TypeError):
        return 1


def execute_checks(backend, frontend, mode):
    def invoke(work):
        started = time.monotonic()
        try:
            result = work()
        except Exception as error:
            result = {"exit_code": 1, "error": type(error).__name__}
        return {**result, "seconds": time.monotonic() - started}

    if mode == "parallel":
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            jobs = {"backend": pool.submit(invoke, backend), "frontend": pool.submit(invoke, frontend)}
            return {name: job.result() for name, job in jobs.items()}
    result = {"backend": invoke(backend)}
    if mode == "sequential":
        result["frontend"] = invoke(frontend)
    return result


def checks_exit_code(results):
    if any(r["exit_code"] == INPUT_CHANGED_EXIT_CODE for r in results.values()):
        return INPUT_CHANGED_EXIT_CODE
    return int(any(r["exit_code"] != 0 for r in results.values()))


def parse_args(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--frontend-mode", choices=("none", "parallel", "sequential"), default="none")
    parser.add_argument("--sample-public-health", action="store_true",
                        help="five pre-check probes, then one local health GET per minute during checks")
    if "--" not in argv:
        parser.error("put backend arguments after --")
    split = argv.index("--")
    args, backend = parser.parse_args(argv[:split]), argv[split + 1:]
    if not backend or any(a == "--output" or a.startswith("--output=") for a in backend):
        parser.error("backend arguments required; its output is managed by this wrapper")
    return args, backend


def main(argv=None):
    args, backend_args = parse_args(argv)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = {"exit_code": 1, "frontend_mode": args.frontend_mode,
              "started_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "backend_runner_sha256": hashlib.sha256(BACKEND.read_bytes()).hexdigest(),
              "frontend_runner_sha256": hashlib.sha256(FRONTEND.read_bytes()).hexdigest()}
    health = None
    started = time.monotonic()
    try:
        if args.sample_public_health:
            baseline = []
            for i in range(5):
                baseline.append(probe_health())
                if i < 4:
                    time.sleep(1)
            save(output / "health-before.json", baseline)
            report["health_before"] = health_summary(baseline)
            if report["health_before"]["failed"]:
                raise RuntimeError("public health baseline failed; no heavy checks started")
            health = HealthSampler(output / "health-samples.jsonl")
            health.start()

        def run_check(name, command, env, result_path):
            with (output / f"{name}.log").open("w") as log:
                result = subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            record = {"command": command, "process_exit_code": result.returncode,
                      "exit_code": validated_exit_code(result.returncode, result_path)}
            print(json.dumps({"event": name + "_finished", **record}), flush=True)
            return record

        backend = lambda: run_check("backend", [sys.executable, str(BACKEND), *backend_args,
                                               "--output", str(output / "backend")], None,
                                    output / "backend/result.json")
        front_output = output / "frontend"
        frontend = lambda: run_check("frontend", [sys.executable, str(FRONTEND)],
                                     {**os.environ, "FW_FRONT_OUT": str(front_output),
                                      "FW_FRONT_TAG": "speed-check-" + uuid.uuid4().hex[:8] + "-"},
                                     front_output / "frontend-result.json")
        work_started = time.monotonic()
        report["checks"] = execute_checks(backend, frontend, args.frontend_mode)
        report["work_seconds"] = time.monotonic() - work_started
        report["exit_code"] = checks_exit_code(report["checks"])
    except Exception as error:
        report["error"] = type(error).__name__ + ": " + str(error)
        report["exit_code"] = 1
    finally:
        if health:
            try:
                report["health_during"] = health.finish()
                if (report["health_during"]["failed"] or report["health_during"]["errors"]
                        or not report["health_during"]["samples"]):
                    report["exit_code"] = 1
            except Exception as error:
                report["health_error"] = type(error).__name__
                report["exit_code"] = 1
        report["total_seconds"] = time.monotonic() - started
        report["finished_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        save(output / "checks-result.json", report)
        print(json.dumps(report, ensure_ascii=False), flush=True)
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
