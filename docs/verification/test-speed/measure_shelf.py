"""Measure one full shelf run with its own private output and frozen history."""
import argparse
import functools
import importlib.util
import json
import time
from pathlib import Path


def time_calls(module, names, durations):
    for name in names:
        original = getattr(module, name)

        def timed(function):
            @functools.wraps(function)
            def invoke(*args, **kwargs):
                start = time.monotonic()
                try:
                    return function(*args, **kwargs)
                finally:
                    durations.setdefault(function.__name__, []).append(
                        round(time.monotonic() - start, 3)
                    )

            return invoke

        setattr(module, name, timed(original))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case")
    parser.add_argument("commit")
    parser.add_argument("output", type=Path)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--db-jit-off", action="store_true")
    options.add_argument("--parallel-checks", action="store_true")
    options.add_argument("--parallel-api-workers", action="store_true")
    options.add_argument("--db-tmpfs", action="store_true")
    options.add_argument("--save-prepared", action="store_true")
    options.add_argument("--prepared", type=Path)
    args = parser.parse_args()
    shelf_path = Path(__file__).resolve().parents[1] / "answer-shelf" / "shelf.py"
    spec = importlib.util.spec_from_file_location("shelf", shelf_path)
    shelf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shelf)
    args.output.mkdir(mode=0o700)
    # Inputs are read through links. Every writable directory is private to this run.
    source = shelf.SHELF
    shelf.SHELF = args.output
    for name in ("answers", "drawings", "dumps", "golden", "sorting"):
        (args.output / name).symlink_to(source / name, target_is_directory=True)
    shelf.HISTORY = args.output / "history.jsonl"
    shelf.HISTORY.write_bytes(shelf_path.with_name("results").joinpath("history.jsonl").read_bytes())
    shelf.SCRATCH_ROOT = args.output / "scratch"
    durations = {}
    time_calls(shelf, (
        "dependency_check", "apply_changes", "apply_watch_fixes", "apply_face_classes",
        "apply_wall_answers", "readiness", "read_words", "recalc", "volume_check",
        "save_snapshot", "handcalc", "compare_members", "compare_answer", "self_flagged",
        "question_counts", "evidence", "bracket_compare", "slab_hatch_compare",
        "floor_bays_compare", "run_case", "final_checks",
    ), durations)
    time_calls(shelf.E, ("up", "down"), durations)
    start = time.monotonic()
    status = None
    try:
        commit = shelf.git("rev-parse", f"{args.commit}^{{commit}}")
        shelf.dependency_check(commit)
        meta = shelf.load_cases()
        case = next(item for item in meta["cases"] if item["id"] == args.case)
        stamp = shelf.datetime.datetime.now(shelf.datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        prepared_output = args.output / "checkpoint" if args.save_prepared else None
        record = shelf.run_case(meta, case, False, commit, stamp, "計測",
                                db_jit_off=args.db_jit_off, parallel_checks=args.parallel_checks,
                                parallel_api_workers=args.parallel_api_workers, db_tmpfs=args.db_tmpfs,
                                save_preparation=prepared_output, prepared=args.prepared)
        if prepared_output:
            cleanup = record.get("cleanup") or {}
            ok = (record.get("preparation_manifest") and not record.get("error")
                  and not record.get("cleanup_error") and cleanup.get("public_unchanged")
                  and not cleanup.get("containers_left") and not cleanup.get("networks_left"))
            if ok:
                shelf.write_private(prepared_output / "before-recalc.json", record["preparation_manifest"])
            status = int(not ok)
        else:
            status = int(shelf.failed(record) or bool((record.get("ab_gap") or {}).get("increase")))
        print(f"run={stamp} exit={status}", flush=True)
        return status
    finally:
        (args.output / "timing.json").write_text(json.dumps({
            "seconds": round(time.monotonic() - start, 3),
            "exit": status,
            "parallel_checks": args.parallel_checks,
            "parallel_api_workers": args.parallel_api_workers,
            "calls": durations,
        }, indent=2) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
