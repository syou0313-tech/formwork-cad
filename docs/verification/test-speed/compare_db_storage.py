"""Check the two storage runs and summarize per-test and per-stage times."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from measure_db_storage import DB_DATA, MOUNT_OPTIONS, groups


def load(path):
    return json.loads(path.read_text())


def phase_outcomes(observed):
    return {
        (report["nodeid"], report["when"]): (report["outcome"], report["wasxfail"])
        for report in observed["reports"]
    }


def summarize(directory, run, plan):
    phases = defaultdict(Counter)
    per_group = []
    for group in run["group_results"]:
        index = group["group"]
        observed = load(directory / f"group-{index}-pytest.json")
        totals = Counter()
        for report in observed["reports"]:
            phase = report["when"]
            seconds = report["seconds"]
            totals[phase] += seconds
            phases[report["nodeid"]][phase] += seconds
        per_group.append({
            "group": index,
            "count": len(plan["groups"][index - 1]["collected"]),
            "prepare_seconds": group["prepare_seconds"],
            "container_before_or_after_pytest_seconds": (
                group["test_container_seconds"] - group["pytest_seconds"]
            ),
            "pytest_seconds": group["pytest_seconds"],
            "pytest_phases_seconds": dict(totals),
            "post_container_seconds": (
                group["total_seconds"] - group["prepare_seconds"] - group["test_container_seconds"]
            ),
        })
    return {
        "total_seconds": run["total_seconds"],
        "prepare_seconds": run["prepare_seconds"],
        "groups": per_group,
        "slowest_tests": [
            {"nodeid": nodeid, "seconds": total, **phases[nodeid]}
            for total, nodeid in sorted(
                ((sum(times.values()), nodeid) for nodeid, times in phases.items()),
                reverse=True,
            )[:10]
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("volume", type=Path)
    parser.add_argument("tmpfs", type=Path)
    args = parser.parse_args()
    volume, tmpfs = args.volume, args.tmpfs
    base = load(volume / "result.json")
    candidate = load(tmpfs / "result.json")
    if base["label"] != "s14-volume" or candidate["label"] != "s14-tmpfs":
        raise ValueError("Expected a volume run followed by a tmpfs run")
    for group in candidate["group_results"]:
        mount = load(tmpfs / f"{group['prefix']}-db-mount.json")
        if mount != {DB_DATA: MOUNT_OPTIONS}:
            raise ValueError("Candidate database did not use the expected temporary storage")
    for run in (base, candidate):
        if (run["exit_code"] != 0 or not all(run[key] for key in (
            "comparison_matched", "cleaned", "public_containers_unchanged", "memory_complete",
            "backend_diff_empty", "repo_inputs_unchanged",
        ))):
            raise ValueError("Unsuccessful run; cannot calculate a validated comparison")
    for key in (
        "git_head", "image_ids", "source_tree_sha256", "repo_input_sha256",
        "plugin_sha256", "runner_sha256", "baseline_junit_sha256",
    ):
        if base[key] != candidate[key]:
            raise ValueError(f"Run inputs differ: {key}")
    plan = load(volume / "partition.json")
    if plan != load(tmpfs / "partition.json"):
        raise ValueError("Different partition or collection order")
    for group in plan["groups"]:
        name = f"group-{group['group']}-pytest.json"
        if phase_outcomes(load(volume / name)) != phase_outcomes(load(tmpfs / name)):
            raise ValueError(f"Test phase outcomes differ: {name}")
    before = groups.read_junit(volume / "junit.xml")
    after = groups.read_junit(tmpfs / "junit.xml")
    outcomes = {key: case["outcome"] for key, case in before.items()}
    if outcomes != {key: case["outcome"] for key, case in after.items()}:
        raise ValueError("Test names or outcomes differ")
    print(json.dumps({
        "counts": dict(Counter(outcomes.values())),
        "volume": summarize(volume, base, plan),
        "tmpfs": summarize(tmpfs, candidate, plan),
        "saved_seconds": base["total_seconds"] - candidate["total_seconds"],
        "saved_percent": 100 * (1 - candidate["total_seconds"] / base["total_seconds"]),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
