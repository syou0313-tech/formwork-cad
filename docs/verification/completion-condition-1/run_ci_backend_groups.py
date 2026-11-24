"""Optional file groups, each with an isolated DB, Redis, network and source copy.

Default: one group. Run under the shared heavy.lock; the parent holds it while
all groups finish. No changes to conftest, dependencies or the repository's
test-history.tsv. See ../test-speed/README.md.
"""
import argparse
import collections
import concurrent.futures
import copy
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET

from ci_backend_inputs import (
    DOC_INPUTS, INPUT_CHANGED_EXIT_CODE, REPO_INPUTS, InputChangedError,
    changed_inputs, freeze_inputs, input_hashes,
)

ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "docs/verification/test-speed/group_evidence.py"
INPUTS = DOC_INPUTS + REPO_INPUTS
IMAGES = {"backend": "formwork-cad-backend:constraints-check-20261110",
          "db": "postgis/postgis:17-3.5", "redis": "redis:7-alpine"}


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def run(command, **kwargs):
    return subprocess.run(command, check=True, capture_output=True, text=True,
                          timeout=kwargs.pop("timeout", 120), **kwargs).stdout.strip()


def safe_error(error):
    if isinstance(error, subprocess.CalledProcessError):
        return f"command failed: exit {error.returncode}"
    if isinstance(error, subprocess.TimeoutExpired):
        return f"command timeout: {error.timeout}s"
    return f"{type(error).__name__}: {error}"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_hash(folder):
    # Same definition as the existing CI runner, applied to its filtered copy.
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        digest.update(str(path.relative_to(folder)).encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def public_inventory():
    return sorted(run(["docker", "ps", "--no-trunc", "--filter", "name=^/formwork-.*-dev$",
                       "--format", "{{.ID}} {{.Names}} {{.Image}}"]).splitlines())


def read_junit(path):
    root = ET.parse(path).getroot()
    cases = {}
    for case in root.iter("testcase"):
        identity = case.attrib["classname"] + "::" + case.attrib["name"]
        if identity in cases:
            raise ValueError(f"duplicate JUnit identity: {identity}")
        if case.find("error") is not None:
            outcome = "error"
        elif case.find("failure") is not None:
            outcome = "failed"
        elif case.find("skipped") is not None:
            outcome = "xfailed" if case.find("skipped").get("type") == "pytest.xfail" else "skipped"
        else:
            outcome = "passed"
        seconds = float(case.get("time", "0"))
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("invalid JUnit time")
        cases[identity] = {"outcome": outcome, "seconds": seconds}
    suites = list(root.iter("testsuite"))
    if not cases or sum(int(s.get("tests", "0")) for s in suites) != len(cases):
        raise ValueError("empty or inconsistent JUnit test count")
    return cases


def partition(collected, baseline, count):
    files = collections.defaultdict(list)
    for item in collected:
        files[item["file"]].append(item)
    if len(files) < count:
        raise ValueError("fewer test files than groups")
    average = sum(v["seconds"] for v in baseline.values()) / len(baseline)
    weights = []
    for file, items in files.items():
        known = [baseline[x["identity"]]["seconds"] for x in items if x["identity"] in baseline]
        weights.append({"file": file, "count": len(items),
                        "seconds": sum(known) + (len(items) - len(known)) * average,
                        "source": "junit" if len(known) == len(items) else "count_estimate"})
    plans = [{"group": i + 1, "files": [], "estimated_seconds": 0, "weights": []} for i in range(count)]
    for weight in sorted(weights, key=lambda x: (-x["seconds"], x["file"])):
        plan = min(plans, key=lambda p: (p["estimated_seconds"], p["group"]))
        plan["files"].append(weight["file"])
        plan["weights"].append(weight)
        plan["estimated_seconds"] += weight["seconds"]
    for plan in plans:
        # Keep the original relative file order, and never split a file.
        assigned = set(plan["files"])
        plan["files"] = [file for file in files if file in assigned]
        plan["collected"] = [item for item in collected if item["file"] in assigned]
        plan["test_count"] = len(plan["collected"])
    return plans


def compare_evidence(baseline, collected, evidences, actual):
    errors = []
    expected = set(baseline)
    collected_names = [x["identity"] for x in collected]
    executed_names = []
    phase_outcomes = {}
    for evidence in evidences:
        if evidence.get("exit_code") != 0 or evidence.get("collection_errors"):
            errors.append("nonzero pytest exit or collection error")
        items = evidence["collected"]
        executed_names.extend(x["identity"] for x in items)
        reports = collections.defaultdict(list)
        for report in evidence["reports"]:
            reports[report["nodeid"]].append(report)
        if set(reports) != {x["nodeid"] for x in items}:
            errors.append("collected tests and phase report names differ")
        for item in items:
            phases = reports[item["nodeid"]]
            counts = collections.Counter(p["when"] for p in phases)
            if counts["setup"] != 1 or counts["teardown"] != 1 or counts["call"] > 1:
                errors.append("missing or duplicate test phases: " + item["nodeid"])
            if any(p["outcome"] == "failed" and p["when"] != "call" for p in phases):
                outcome = "error"
            elif any(p["outcome"] == "failed" for p in phases):
                outcome = "failed"
            elif any(p["outcome"] == "skipped" for p in phases):
                outcome = "xfailed" if any(p["wasxfail"] for p in phases) else "skipped"
            elif counts["call"] != 1:
                outcome = "not_run"
            else:
                outcome = "xpassed" if any(p["wasxfail"] for p in phases) else "passed"
            phase_outcomes[item["identity"]] = outcome
    for label, names in (("collection", collected_names), ("groups", executed_names), ("junit", list(actual))):
        if len(names) != len(set(names)):
            errors.append(label + ": duplicate identities")
        if set(names) != expected:
            errors.append(label + ": names differ")
    differences = [{"identity": name, "baseline": baseline[name]["outcome"],
                    "junit": actual.get(name, {}).get("outcome"), "phases": phase_outcomes.get(name)}
                   for name in sorted(expected)
                   if actual.get(name, {}).get("outcome") != baseline[name]["outcome"]
                   or phase_outcomes.get(name) != baseline[name]["outcome"]]
    return {"matched": not errors and not differences, "errors": errors,
            "baseline_count": len(baseline), "collected_count": len(collected_names),
            "groups_count": len(executed_names), "junit_count": len(actual),
            "missing": sorted(expected - set(executed_names)),
            "unexpected": sorted(set(executed_names) - expected), "outcome_differences": differences,
            "baseline_counts": dict(collections.Counter(v["outcome"] for v in baseline.values())),
            "actual_counts": dict(collections.Counter(v["outcome"] for v in actual.values())),
            "identities_sha256": hashlib.sha256(json.dumps(sorted(expected)).encode()).hexdigest()}


def wait_for_groups(work, plans):
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(plans)) as pool:
        futures = [pool.submit(work, plan) for plan in plans]
        for future in futures:
            try:
                results.append(future.result())
            except Exception as error:
                results.append({"exit_code": 1, "error": safe_error(error)})
    return results


def memory_bytes(value):
    match = re.fullmatch(r"([0-9.]+)\s*(B|kB|MB|GB|KiB|MiB|GiB)", value.strip())
    if not match:
        raise ValueError("unexpected docker memory unit")
    factors = {"B": 1, "kB": 1000, "MB": 10**6, "GB": 10**9,
               "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3}
    return int(float(match[1]) * factors[match[2]])


class MemorySampler:
    def __init__(self, prefix, output, interval):
        self.prefix, self.output, self.interval = prefix, output, interval
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.samples, self.errors = [], []

    def watch(self):
        while not self.stop.is_set():
            sample = {"utc": datetime.datetime.now(datetime.timezone.utc).isoformat()}
            try:
                info = {line.split(":")[0]: int(line.split()[1]) * 1024
                        for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith(("MemFree:", "MemAvailable:"))}
                sample.update(info)
                names = [n for n in run(["docker", "ps", "--format", "{{.Names}}"], timeout=15).splitlines()
                         if n.startswith(self.prefix + "-g")]
                memory = {}
                if names:
                    raw = run(["docker", "stats", "--no-stream", "--format", "{{json .}}", *names], timeout=20)
                    for line in raw.splitlines():
                        stat = json.loads(line)
                        memory[stat["Name"]] = memory_bytes(stat["MemUsage"].split("/")[0])
                sample["containers"] = memory
                self.samples.append(sample)
                with self.output.open("a") as handle:
                    handle.write(json.dumps(sample) + "\n")
            except Exception as error:
                self.errors.append(safe_error(error))
            self.stop.wait(self.interval)

    def finish(self):
        self.stop.set()
        self.thread.join(timeout=40)
        if self.thread.is_alive():
            raise RuntimeError("memory sampler did not stop")
        peaks = {}
        sample_counts = collections.Counter()
        group_peaks = {}
        for sample in self.samples:
            totals = collections.Counter()
            for name, value in sample["containers"].items():
                sample_counts[name] += 1
                peaks[name] = max(peaks.get(name, 0), value)
                totals[name.rsplit("-", 1)[0]] += value
            for group, value in totals.items():
                group_peaks[group] = max(group_peaks.get(group, 0), value)
        return {"samples": len(self.samples), "errors": self.errors, "interval_seconds": self.interval,
                "container_peak_bytes": peaks, "group_peak_bytes": group_peaks,
                "container_sample_counts": dict(sample_counts),
                "simultaneous_peak_bytes": max((sum(s["containers"].values()) for s in self.samples), default=0),
                "host_available_min_bytes": min((s["MemAvailable"] for s in self.samples), default=None),
                "host_free_min_bytes": min((s["MemFree"] for s in self.samples), default=None)}


def memory_complete(memory, prefix, count):
    return all(memory["container_sample_counts"].get(f"{prefix}-g{i}-{role}", 0) >= 2
               for i in range(1, count + 1) for role in ("db", "redis", "test"))


def container_command(name, network, source, output, observer, image, evidence, script, db=None, redis=None):
    command = ["docker", "run", "--rm", "--pull", "never", "--name", name, "--network", network,
               "--user", f"{os.getuid()}:{os.getgid()}", "--workdir", "/app",
               "--mount", f"type=bind,source={source / 'backend'},target=/app",
               "--mount", f"type=bind,source={source},target=/repo,readonly",
               "--mount", f"type=bind,source={source / 'docs'},target=/docs,readonly",
               "--mount", f"type=bind,source={output},target=/proof",
               "--mount", f"type=bind,source={observer},target=/observer,readonly"]
    env = [f"DATABASE_URL=postgresql+asyncpg://postgres:postgres@{db or 'unavailable'}:5432/formwork_ci",
           "JWT_SECRET_KEY=test-secret-key-for-ci-only", "DEBUG=true", "GEMINI_API_KEY=", "ANTHROPIC_API_KEY=",
           f"REDIS_URL=redis://{redis or 'unavailable'}:6379/0", "PYTHONPATH=/observer:/app",
           "PYTHONDONTWRITEBYTECODE=1", f"FW_GROUP_EVIDENCE=/proof/{evidence}"]
    for value in env:
        command.extend(["-e", value])
    return command + ["--entrypoint", "sh", image, "-c", script]


def cleanup(names, network=None):
    errors = []
    for name in names:
        result = subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, text=True, timeout=60)
        if result.returncode and "No such container" not in result.stderr:
            errors.append("container cleanup failed: " + name)
    if network:
        result = subprocess.run(["docker", "network", "rm", network], capture_output=True, text=True, timeout=60)
        if result.returncode and "not found" not in result.stderr:
            errors.append("network cleanup failed: " + network)
    return errors


def run_group(plan, *, prefix, snapshot, workspace, output, observer, images):
    start = time.monotonic()
    name = f"{prefix}-g{plan['group']}"
    network, db, redis, test = [name + suffix for suffix in ("-net", "-db", "-redis", "-test")]
    report = {"group": plan["group"], "prefix": name, "exit_code": 1, "cleaned": False}
    source = workspace / f"group-{plan['group']}"
    try:
        repo_hashes = input_hashes(snapshot, INPUTS)
        report["repo_inputs_missing"] = [name for name, digest in repo_hashes.items() if digest is None]
        original_hashes = {str(p.relative_to(snapshot)): sha(p) for p in snapshot.rglob("*") if p.is_file()}
        original_hashes.update(repo_hashes)
        shutil.copytree(snapshot, source)
        run(["docker", "network", "create", "--internal", network])
        run(["docker", "run", "-d", "--rm", "--pull", "never", "--name", db, "--network", network,
             "-e", "POSTGRES_DB=formwork_ci", "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=postgres", images["db"]])
        run(["docker", "run", "-d", "--rm", "--pull", "never", "--name", redis, "--network", network, images["redis"]])
        for _ in range(90):
            db_ready = subprocess.run(["docker", "exec", db, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"], capture_output=True, timeout=10).returncode == 0
            redis_ready = subprocess.run(["docker", "exec", redis, "redis-cli", "ping"], capture_output=True, timeout=10).stdout.strip() == b"PONG"
            if db_ready and redis_ready:
                break
            time.sleep(1)
        else:
            raise RuntimeError("isolated services not ready")
        # The Postgres entrypoint initially starts a temporary server; TCP readiness
        # plus this same grace period as the original runner avoids its restart.
        time.sleep(3)
        junit = f"group-{plan['group']}-junit.xml"
        evidence = f"group-{plan['group']}-pytest.json"
        pytest = ["pytest", *plan["files"], "-v", "--tb=short", "-x", "-p", "group_evidence", f"--junitxml=/proof/{junit}"]
        create_db = ("import psycopg2\n"
                     f"c=psycopg2.connect(host={db!r},user='postgres',password='postgres',dbname='formwork_ci')\n"
                     "c.autocommit=True\nwith c.cursor() as q: q.execute('CREATE DATABASE formwork_test_ci')\nc.close()\n")
        script = "set -e\nalembic upgrade head\npython - <<'PY'\n" + create_db + "PY\n" + shlex.join(pytest)
        command = container_command(test, network, source, output, observer, images["backend"], evidence, script, db, redis)
        report["prepare_seconds"] = time.monotonic() - start
        test_start = time.monotonic()
        with (output / f"group-{plan['group']}.log").open("w") as log:
            process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=7200)
        report.update(container_exit_code=process.returncode, test_container_seconds=time.monotonic() - test_start)
        recorded = json.loads((output / evidence).read_text())
        report["pytest_seconds"] = recorded["seconds"]
        if recorded["collected"] != plan["collected"]:
            raise ValueError("group collection or within-file order changed")
        if recorded["exit_code"] != process.returncode:
            raise ValueError("pytest and container exit codes differ")
        changed = changed_inputs(original_hashes, snapshot, source)
        report["input_files_unchanged"] = not changed
        if not report["input_files_unchanged"]:
            outcome = "試験は通ったが" if process.returncode == 0 else "試験の失敗に加え"
            raise InputChangedError(f"{outcome}、試験入力が実行中に変わった: {', '.join(changed)}")
        report["exit_code"] = process.returncode
    except Exception as error:
        report["error"] = safe_error(error)
        if isinstance(error, InputChangedError):
            report["exit_code"] = INPUT_CHANGED_EXIT_CODE
    finally:
        try:
            report["cleanup_errors"] = cleanup([test, db, redis], network)
            report["cleaned"] = not report["cleanup_errors"]
        except Exception as error:
            report["cleanup_errors"] = [safe_error(error)]
        if not report["cleaned"] and report["exit_code"] == 0:
            report["exit_code"] = 1
        report["total_seconds"] = time.monotonic() - start
        save(output / f"group-{plan['group']}-result.json", report)
        print(json.dumps({"event": "group_finished", **report}, ensure_ascii=False), flush=True)
    return report


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("label")
    parser.add_argument("--groups", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--baseline-junit", type=Path, required=True)
    parser.add_argument("--baseline-result", type=Path)
    parser.add_argument("--baseline-commit")
    parser.add_argument("--expected-count", type=int)
    parser.add_argument("--output", type=Path, required=True, help="new directory; never writes repository history")
    parser.add_argument("--targets", nargs="+", default=["tests/"])
    parser.add_argument("--sample-interval", type=float, default=30)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,40}", args.label):
        parser.error("label must contain 1-40 letters, numbers or hyphens")
    if args.sample_interval < 1 or not math.isfinite(args.sample_interval):
        parser.error("sample interval must be finite and at least one second")
    if any(not t.startswith("tests/") or ".." in Path(t).parts or "::" in t for t in args.targets):
        parser.error("targets must be whole files or directories within tests/")
    return args


def main(argv=None):
    args = parse_args(argv)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)  # Refuse old evidence, including interrupted runs.
    started = time.monotonic()
    prefix = f"fwgroups-{args.label}-{uuid.uuid4().hex[:8]}"
    report = {"label": args.label, "groups": args.groups, "prefix": prefix, "exit_code": 1,
              "started_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "runner_sha256": sha(Path(__file__)), "plugin_sha256": sha(PLUGIN), "cleaned": False}
    workspace = Path(tempfile.mkdtemp(prefix=prefix + "-"))
    sampler = MemorySampler(prefix, output / "memory-samples.jsonl", args.sample_interval)
    sampler.thread.start()
    try:
        report["public_containers_before"] = public_inventory()
        report["git_head"] = run(["git", "-C", str(ROOT), "rev-parse", "HEAD"])
        report["git_branch"] = run(["git", "-C", str(ROOT), "branch", "--show-current"])
        report["git_dirty"] = run(["git", "-C", str(ROOT), "status", "--short"]).splitlines()
        if args.baseline_commit:
            report["baseline_commit"] = run(["git", "-C", str(ROOT), "rev-parse", args.baseline_commit])
            run(["git", "-C", str(ROOT), "diff", "--exit-code", args.baseline_commit, "--", "backend"])
            report["backend_diff_empty"] = True
        shutil.copy2(args.baseline_junit, output / "baseline-junit.xml")
        baseline = read_junit(output / "baseline-junit.xml")
        report["baseline_junit_sha256"] = sha(output / "baseline-junit.xml")
        if args.expected_count is not None and len(baseline) != args.expected_count:
            raise ValueError("baseline count differs from expected count")
        if any(v["outcome"] in ("failed", "error") for v in baseline.values()):
            raise ValueError("baseline is not a passing suite")
        images = {}
        for role, tag in IMAGES.items():
            labels = json.loads(run(["docker", "image", "inspect", tag, "--format", "{{json .Config.Labels}}"])) or {}
            if "com.docker.compose.project" in labels:
                raise ValueError("image contains compose project labels: " + role)
            images[role] = run(["docker", "image", "inspect", tag, "--format", "{{.Id}}"])
        report["image_ids"] = images
        snapshot = workspace / "input"
        shutil.copytree(ROOT / "backend", snapshot / "backend",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", "uploads", ".env*"))
        (snapshot / "backend/uploads").mkdir()
        repo_hashes = freeze_inputs(ROOT, snapshot, INPUTS)
        report["source_tree_sha256"] = tree_hash(snapshot / "backend")
        report["repo_input_sha256"] = repo_hashes
        report["repo_inputs_missing"] = [name for name, digest in repo_hashes.items() if digest is None]
        if args.baseline_result:
            shutil.copy2(args.baseline_result, output / "baseline-result.json")
            previous = json.loads((output / "baseline-result.json").read_text())
            if (previous["exit_code"] != 0 or previous["image_id"] != images["backend"]
                    or previous["source_tree_sha256"] != report["source_tree_sha256"]
                    or previous["conventions_doc_sha256"] != report["repo_input_sha256"][INPUTS[0]]
                    or previous["pickup_doc_sha256"] != report["repo_input_sha256"][INPUTS[1]]
                    or any(name not in previous["repo_input_sha256"]
                           or previous["repo_input_sha256"][name] != repo_hashes[name] for name in REPO_INPUTS)):
                raise ValueError("baseline input or backend image differs")
            report["baseline_inputs_match"] = True
        observer = workspace / "observer"
        observer.mkdir()
        shutil.copy2(PLUGIN, observer / PLUGIN.name)
        collector_source = workspace / "collector"
        shutil.copytree(snapshot, collector_source)
        collect = ["pytest", *args.targets, "--collect-only", "-q", "-p", "group_evidence"]
        command = container_command(prefix + "-collect", "none", collector_source, output, observer,
                                    images["backend"], "collection.json", shlex.join(collect))
        with (output / "collection.log").open("w") as log:
            process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=180)
        collection = json.loads((output / "collection.json").read_text())
        if process.returncode or collection["exit_code"] or collection["collection_errors"]:
            raise ValueError("test collection failed")
        collected = collection["collected"]
        plans = partition(collected, baseline, args.groups)
        save(output / "partition.json", {"algorithm": "longest file first; keep collection order within groups",
             "baseline_junit_sha256": report["baseline_junit_sha256"], "groups": plans})
        names = [x["identity"] for x in collected]
        if len(names) != len(set(names)) or set(names) != set(baseline):
            save(output / "collection-difference.json", {"missing": sorted(set(baseline) - set(names)),
                 "unexpected": sorted(set(names) - set(baseline)), "duplicate_count": len(names) - len(set(names))})
            raise ValueError("collected names do not exactly match baseline")
        report["prepare_seconds"] = time.monotonic() - started
        save(output / "run-input.json", report)
        print(json.dumps({"event": "groups_started", "prefix": prefix, "groups": [
            {k: p[k] for k in ("group", "test_count", "estimated_seconds")} for p in plans]}), flush=True)
        results = wait_for_groups(lambda p: run_group(p, prefix=prefix, snapshot=snapshot, workspace=workspace,
                                  output=output, observer=observer, images=images), plans)
        report["group_results"] = results
        if any(r["exit_code"] == INPUT_CHANGED_EXIT_CODE for r in results):
            raise InputChangedError("組の試験入力が実行中に変わった。各組の結果を確認すること")
        merged = ET.Element("testsuites")
        evidences = []
        for plan in plans:
            root = ET.parse(output / f"group-{plan['group']}-junit.xml").getroot()
            for suite in root.iter("testsuite"):
                merged.append(copy.deepcopy(suite))
            evidences.append(json.loads((output / f"group-{plan['group']}-pytest.json").read_text()))
        ET.ElementTree(merged).write(output / "junit.xml", encoding="utf-8", xml_declaration=True)
        comparison = compare_evidence(baseline, collected, evidences, read_junit(output / "junit.xml"))
        save(output / "comparison.json", comparison)
        report["comparison_matched"] = comparison["matched"]
        if not comparison["matched"] or any(r["exit_code"] != 0 for r in results):
            raise ValueError("one or more groups failed, or baseline names/outcomes differ")
        if args.baseline_commit:
            run(["git", "-C", str(ROOT), "diff", "--exit-code", args.baseline_commit, "--", "backend"])
        changed = changed_inputs(repo_hashes, ROOT, snapshot)
        report["repo_inputs_unchanged"] = not changed
        if changed:
            raise InputChangedError(f"試験は通ったが、試験入力が実行中に変わった: {', '.join(changed)}")
        report["exit_code"] = 0
    except Exception as error:
        report["error"] = safe_error(error)
        if isinstance(error, InputChangedError):
            report["exit_code"] = INPUT_CHANGED_EXIT_CODE
    finally:
        errors = []
        try:
            errors.extend(cleanup([prefix + "-collect"]))
            # Retry only our own unique resources, including partial startup failures.
            for i in range(1, args.groups + 1):
                name = f"{prefix}-g{i}"
                errors.extend(cleanup([name + s for s in ("-test", "-db", "-redis")], name + "-net"))
            if any(n.startswith(prefix) for n in run(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines()):
                errors.append("isolated containers remain")
            if any(n.startswith(prefix) for n in run(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines()):
                errors.append("isolated networks remain")
            shutil.rmtree(workspace)
        except Exception as error:
            errors.append(safe_error(error))
        report["cleanup_errors"] = errors
        report["cleaned"] = not errors
        try:
            report["memory"] = sampler.finish()
            report["memory_complete"] = memory_complete(report["memory"], prefix, args.groups)
            if not report["memory_complete"]:
                raise ValueError("fewer than two memory samples for one or more group containers")
            report["public_containers_after"] = public_inventory()
            report["public_containers_unchanged"] = report["public_containers_after"] == report["public_containers_before"]
            if not report["public_containers_unchanged"]:
                raise ValueError("public container inventory changed")
        except Exception as error:
            report["error"] = report.get("error") or safe_error(error)
        if (errors or report.get("error")) and report["exit_code"] == 0:
            report["exit_code"] = 1
        report["total_seconds"] = time.monotonic() - started
        report["finished_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        save(output / "result.json", report)
        with (output / "history.tsv").open("a") as handle:
            handle.write("\t".join(map(str, (report["finished_at_utc"], args.label, report.get("git_head"),
                                          report["exit_code"], report["total_seconds"]))) + "\n")
        print(json.dumps({k: report.get(k) for k in ("exit_code", "total_seconds", "comparison_matched", "cleaned", "error")}), flush=True)
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
