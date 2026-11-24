"""同じ入力を流した DB 初期化方式の記録を照合する。試験の起動はしない。

python3 compare_results.py OLD_RESULT NEW_RESULT --output comparison.json --minimum-speedup 30
終了値: 0=一致して短縮条件も成立、1=不一致／不足／失敗、2=一致したが短縮不足。
短縮条件は runner の total（heavy.lock 待ちを含まない）で判定する。
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import sys


FINGERPRINTS = (
    "git_head", "source_tree_sha256", "snapshot_manifest_sha256", "runner_sha256",
    "conventions_doc_sha256", "pickup_doc_sha256", "repo_input_sha256", "image_ids", "synthetic_inputs",
)
VERSIONS = ("python", "pytest", "pytest_asyncio", "sqlalchemy", "asyncpg")
OUTCOMES = ("passed", "skipped", "xfailed", "xpassed", "failed", "errors")
RESET_OPERATIONS = ("extensions", "create_all", "drop_all", "truncate", "schema_check", "engine_create", "engine_dispose")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_object(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name}: JSON object required")
    return value


def seconds(value, positive=False):
    return (isinstance(value, (float, int)) and not isinstance(value, bool)
            and math.isfinite(value) and (value > 0 if positive else value >= 0))


def normal_arguments(arguments):
    """変えてよいのは証跡ファイルの置き場だけ。試験選択や pytest の旗は保持する。"""
    if not isinstance(arguments, list) or not all(isinstance(argument, str) for argument in arguments):
        raise ValueError("pytest_arguments must be a list of strings")
    normalized = []
    artifact_next = False
    for argument in arguments:
        if artifact_next:
            normalized.append("<artifact>")
            artifact_next = False
        elif argument.startswith("--junitxml="):
            normalized.append("--junitxml=<artifact>")
        else:
            normalized.append(argument)
            artifact_next = argument == "--junitxml"
    if artifact_next:
        raise ValueError("--junitxml is missing its path")
    return normalized


def inspect_run(path, label, issues):
    def require(condition, message):
        if not condition:
            issues.append(f"{label}: {message}")
        return bool(condition)

    result = read_object(path)
    evidence_path = Path(result["pytest_evidence"])
    if not evidence_path.is_absolute():
        evidence_path = path.parent / evidence_path
    evidence = read_object(evidence_path)
    for key in ("exit_code", "container_exit_code"):
        require(type(result.get(key)) is int and result[key] == 0, f"{key} must be zero")
    for key in ("cleaned", "evidence_complete", "snapshot_unchanged", "copy_inputs_unchanged", "source_unchanged_in_worktree", "public_containers_unchanged"):
        require(result.get(key) is True, f"{key} must be true")
    for key in ("error", "cleanup_errors"):
        require(not result.get(key), f"{key} reported a failure")
    require(result.get("git_dirty") == [], "comparison input is not a clean commit")
    require(result.get("reset_mode") in ("recreate", "truncate"), "unknown reset_mode")
    require(isinstance(result.get("test_user"), str) and bool(result["test_user"]), "container user missing")
    require(evidence.get("reset_mode") == result.get("reset_mode"), "runner/pytest reset modes disagree")
    require(type(evidence.get("exit_code")) is int and evidence["exit_code"] == 0, "pytest exit_code must be zero")
    require(evidence.get("collection_errors") == [], "pytest collection_errors must be empty")
    require(isinstance(evidence.get("schema_events"), list), "schema_events missing")
    if isinstance(evidence.get("schema_events"), list):
        for event in evidence["schema_events"]:
            require(isinstance(event, dict) and event.get("unexpected") is False, "unexpected/invalid schema change event")

    for key in FINGERPRINTS:
        value = result.get(key)
        if key == "synthetic_inputs":
            require(isinstance(value, dict), f"{key} missing")
        elif key in ("repo_input_sha256", "image_ids"):
            require(isinstance(value, dict) and bool(value) and all(isinstance(v, str) and v for v in value.values()), f"{key} missing/invalid")
        else:
            require(isinstance(value, str) and bool(value), f"{key} missing/invalid")
    require(isinstance(result.get("image_ids"), dict) and all(result["image_ids"].get(key) for key in ("backend", "db", "redis")), "all three image IDs are required")
    for key in ("targets", "pytest_arguments", "env_names"):
        require(isinstance(result.get(key), list) and bool(result[key])
                and all(isinstance(v, str) and v for v in result[key]), f"{key} missing/invalid")
    versions = evidence.get("versions")
    require(isinstance(versions, dict) and all(isinstance(versions.get(k), str) and versions[k] for k in VERSIONS), "runtime versions missing")
    require(result.get("pytest_versions") == versions, "runner/pytest versions disagree")

    collected = evidence.get("collected")
    if not require(isinstance(collected, list) and bool(collected) and all(isinstance(n, str) and n for n in collected), "collected must be a nonempty list of nodeids"):
        collected = []
    duplicates = [node for node, count in Counter(collected).items() if count > 1]
    require(not duplicates, f"duplicate collected nodeids: {duplicates[:5]}")
    collected_set = set(collected)
    require(type(result.get("collected_count")) is int and result["collected_count"] == len(collected), "runner/pytest collection counts disagree")
    reports = evidence.get("reports")
    if not require(isinstance(reports, list), "reports missing"):
        reports = []
    by_node = defaultdict(dict)
    signatures = []
    names = {key: [] for key in OUTCOMES}
    phase_seconds = Counter()
    for report in reports:
        if not require(isinstance(report, dict), "invalid phase report"):
            continue
        node, phase, outcome = (report.get(key) for key in ("nodeid", "when", "outcome"))
        if not require(isinstance(node, str) and node in collected_set and phase in ("setup", "call", "teardown")
                       and outcome in ("passed", "skipped", "failed"), "unknown node/phase/outcome in report"):
            continue
        require(phase not in by_node[node], f"duplicate phase: {node} / {phase}")
        by_node[node][phase] = report
        require(seconds(report.get("duration")), f"invalid phase duration: {node} / {phase}")
        if seconds(report.get("duration")):
            phase_seconds[phase] += report["duration"]
        signature = {key: report.get(key) for key in ("nodeid", "when", "outcome", "wasxfail", "skip_reason")}
        signatures.append(signature)
        expected_failure = report.get("wasxfail") is not None
        category = None
        if outcome == "failed":
            category = "failed" if phase == "call" else "errors"
        elif outcome == "skipped":
            category = "xfailed" if expected_failure else "skipped"
            require(expected_failure or report.get("skip_reason") is not None, f"skip reason missing: {node}")
        elif phase == "call":
            category = "xpassed" if expected_failure else "passed"
        if category:
            names[category].append(node)
    for node in collected:
        phases = by_node[node]
        require("setup" in phases and "teardown" in phases, f"unfinished test (setup/teardown): {node}")
        setup_passed = phases.get("setup", {}).get("outcome") == "passed"
        require(("call" in phases) == setup_passed, f"unfinished/extra call phase: {node}")
    require(not names["failed"] and not names["errors"], "phase reports contain failures/errors")

    modes = evidence.get("db_modes")
    if not require(isinstance(modes, dict), "db_modes missing"):
        modes = {}
    for node, mode in modes.items():
        require(node in collected_set and mode in ("recreate", "truncate"), f"invalid DB fixture record: {node}")
        if result.get("reset_mode") == "recreate":
            require(mode == "recreate", f"recreate run used another reset mode: {node}")
    metrics = evidence.get("db_metrics")
    if not require(isinstance(metrics, list), "db_metrics missing"):
        metrics = []
    operations = {}
    for metric in metrics:
        if not require(isinstance(metric, dict) and isinstance(metric.get("nodeid"), str)
                       and isinstance(metric.get("operation"), str) and metric["operation"]
                       and seconds(metric.get("seconds")), "invalid DB metric"):
            continue
        aggregate = operations.setdefault(metric["operation"], {"count": 0, "seconds": 0})
        aggregate["count"] += 1
        aggregate["seconds"] += metric["seconds"]
    require(not modes or bool(metrics), "DB fixtures have no timing evidence")

    timings = result.get("timings")
    if not require(isinstance(timings, dict), "runner timings missing"):
        timings = {}
    for key in ("prepare", "test_container", "cleanup", "total"):
        require(seconds(timings.get(key), positive=key == "total"), f"invalid runner timing: {key}")
    require(timings.get("heavy_lock_wait") is None or seconds(timings["heavy_lock_wait"]), "invalid heavy_lock_wait")
    require(seconds(evidence.get("seconds"), positive=True), "invalid pytest seconds")
    require(result.get("pytest_seconds") == evidence.get("seconds"), "runner/pytest seconds disagree")
    arguments = normal_arguments(result.get("pytest_arguments", []))
    return {
        "result_path": str(path), "result_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "pytest_evidence_path": str(evidence_path.resolve()), "pytest_evidence_sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
        "reset_mode": result.get("reset_mode"), "collected_count": len(collected),
        "collection_sha256": digest(collected), "phase_outcomes_sha256": digest(signatures),
        "counts": {key: len(value) for key, value in names.items()}, "names": names,
        "db_fixture_count": len(modes), "db_mode_counts": dict(Counter(modes.values())),
        "schema_events": evidence.get("schema_events"),
        "db_operations": operations, "db_reset_seconds": sum(operations.get(k, {}).get("seconds", 0) for k in RESET_OPERATIONS),
        "db_total_seconds": sum(value["seconds"] for value in operations.values()),
        "pytest_seconds": evidence.get("seconds"), "phase_seconds": dict(phase_seconds), "timings": timings,
        "identity": {key: result.get(key) for key in FINGERPRINTS},
        "configuration": {"targets": result.get("targets"), "pytest_arguments": arguments,
                          "env_names": result.get("env_names"), "test_user": result.get("test_user")},
        "versions": versions,
        "_collected": collected, "_signatures": signatures, "_db_modes": modes,
    }


def speedup(old, new):
    if not seconds(old, positive=True) or not seconds(new):
        return None
    return 100 * (old - new) / old


def compare(old_path, new_path, minimum_speedup=None):
    issues = []
    runs = {}
    for label, path in (("old", old_path), ("new", new_path)):
        try:
            runs[label] = inspect_run(Path(path).resolve(), label, issues)
        except (OSError, ValueError, KeyError, TypeError) as error:
            issues.append(f"{label}: cannot inspect complete evidence ({type(error).__name__}: {error})")
    checks = {}
    if len(runs) == 2:
        old, new = runs["old"], runs["new"]
        for name, left, right in (
            ("input_identity", old["identity"], new["identity"]),
            ("configuration_except_mode", old["configuration"], new["configuration"]),
            ("runtime_versions", old["versions"], new["versions"]),
            ("collection_order", old["_collected"], new["_collected"]),
            ("all_phase_outcomes_and_reasons", old["_signatures"], new["_signatures"]),
            ("outcome_counts_and_names", old["names"], new["names"]),
            ("db_fixture_nodes", sorted(old["_db_modes"]), sorted(new["_db_modes"])),
        ):
            checks[name] = left == right
            if not checks[name]:
                issues.append(f"old/new differ: {name}")
        if old["reset_mode"] == new["reset_mode"]:
            checks["repeated_db_modes"] = old["_db_modes"] == new["_db_modes"]
            if not checks["repeated_db_modes"]:
                issues.append("old/new differ: repeated_db_modes")
        total_speedup = speedup(old["timings"].get("total"), new["timings"].get("total"))
        time_comparison = {
            "runner_total": total_speedup,
            "pytest": speedup(old["pytest_seconds"], new["pytest_seconds"]),
            "db_reset": speedup(old["db_reset_seconds"], new["db_reset_seconds"]),
            "db_total": speedup(old["db_total_seconds"], new["db_total_seconds"]),
        }
    else:
        total_speedup, time_comparison = None, {}
    if minimum_speedup is not None and (not seconds(minimum_speedup) or minimum_speedup > 100):
        issues.append("minimum_speedup must be finite and between 0 and 100")
    equivalent = not issues
    gate_passed = equivalent and total_speedup is not None and (minimum_speedup is None or total_speedup >= minimum_speedup)
    for run in runs.values():
        for key in ("_collected", "_signatures", "_db_modes"):
            del run[key]
    return {
        "equivalent": equivalent, "gate_passed": gate_passed,
        "exit_code": 1 if not equivalent else 0 if gate_passed else 2,
        "speed_metric": "runner.timings.total (heavy.lock wait excluded)",
        "speedup_percent": total_speedup, "minimum_speedup": minimum_speedup,
        "speedups_percent": time_comparison, "checks": checks, "issues": issues, **runs,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--minimum-speedup", type=float)
    args = parser.parse_args(argv)
    proof = compare(args.old, args.new, args.minimum_speedup)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: proof[key] for key in ("equivalent", "gate_passed", "speedup_percent", "exit_code", "issues")}, ensure_ascii=False))
    return proof["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
