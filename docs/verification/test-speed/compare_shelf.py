"""Compare shelf results without publishing private quantities or member identifiers."""
import argparse
import hashlib
import json
from pathlib import Path
import re

UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
METADATA = {
    ("started_at_utc",), ("finished_at_utc",), ("seconds",),
    ("cleanup", "finished_at_utc"), ("engine", "restore", "seconds"),
    ("engine", "db_jit"), ("engine", "db_tmpfs"), ("handcalc", "cached"), ("handcalc", "seconds"),
    ("recalc", "seconds"), ("words", "seconds"),
    ("snapshot", "file"), ("snapshot", "sha256"), ("snapshot", "created_at_utc"),
    ("prepared_input",),
    ("slab_hatch", "pages", "[]", "residual"),
    *(("evidence", "reports", f"{kind}_{suffix}")
      for kind in ("breakdown", "excel", "pdf") for suffix in ("seconds", "bytes")),
}
UNORDERED = {
    ("slab_hatch", "detail"), ("inner_faces", "detail", "*"),
    ("recalc", "wall_answers", "created_ids"), ("detail", "changed"),
    ("summary", "self_flagged", "detail", "[]", "fix_ids"),
}


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def normalize(record, shared_ids):
    keys = record["member_keys"]
    new_keys = {identifier: key for identifier, key in keys.items() if identifier not in shared_ids}
    if len(set(new_keys.values())) != len(new_keys):
        raise ValueError("Generated members have ambiguous keys")
    replacements = {
        identifier: "member-" + hashlib.sha256(key.encode()).hexdigest()
        for identifier, key in new_keys.items()
    }

    def rename(value):
        return UUID.sub(lambda match: replacements.get(match[0], match[0]), value)

    def visit(value, path=()):
        if isinstance(value, dict):
            return {rename(key): visit(item, (*path, "*" if path == ("inner_faces", "detail") else key))
                    for key, item in value.items() if (*path, key) not in METADATA}
        if isinstance(value, list):
            items = [visit(item, (*path, "[]")) for item in value]
            return sorted(items, key=encode) if path in UNORDERED else items
        return rename(value) if isinstance(value, str) else value

    return visit(record)


def compare(before, after):
    shared = before["member_keys"].keys() & after["member_keys"].keys()
    first, second = (normalize(record, shared) for record in (before, after))
    # The shelf retains up to ten examples in database encounter order, even
    # when the complete contact counts and areas are identical.
    first_examples, second_examples = (
        record.get("inner_faces", {}).pop("detail", {}) for record in (first, second)
    )
    differing = sorted(key for key in first.keys() | second.keys()
                       if key not in first or key not in second or encode(first[key]) != encode(second[key]))
    return {
        "differing_sections": differing,
        "sections": len(first.keys() | second.keys()),
        "members": [len(record["member_keys"]) for record in (before, after)],
        "unchanged_member_ids": len(shared),
        "contact_example_groups_differ": sum(
            first_examples.get(key) != second_examples.get(key)
            for key in first_examples.keys() | second_examples.keys()
        ),
        "slab_fit_residuals_equal": (
            [page.get("residual") for page in before.get("slab_hatch", {}).get("pages", [])]
            == [page.get("residual") for page in after.get("slab_hatch", {}).get("pages", [])]
        ),
        "result_sha256": [hashlib.sha256(encode(record).encode()).hexdigest() for record in (first, second)],
    }


def read_run(output):
    paths = list((output / "runs").glob("*/*.json"))
    if len(paths) != 1:
        raise ValueError("Expected exactly one result per measurement")
    return json.loads(paths[0].read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    timings = [json.loads((path / "timing.json").read_text()) for path in (args.baseline, args.candidate)]
    baseline, candidate = (read_run(path) for path in (args.baseline, args.candidate))
    result = compare(baseline, candidate)
    result["shelf_exit"] = [timing["exit"] for timing in timings]
    result["full_recalc_confirmed"] = [
        record["mode"] == "full" and record["recalc"]["full_recalc_confirmed"]
        for record in (baseline, candidate)
    ]
    result["candidate_db_jit"] = candidate["engine"].get("db_jit")
    result["candidate_parallel_checks"] = timings[1].get("parallel_checks", False)
    result["candidate_parallel_api_workers"] = timings[1].get("parallel_api_workers", False)
    result["candidate_db_tmpfs"] = candidate["engine"].get("db_tmpfs", False)
    result["candidate_prepared_input"] = bool(candidate.get("prepared_input"))
    seconds = [timing["seconds"] for timing in timings]
    result["seconds"] = seconds
    result["saved_seconds"] = round(seconds[0] - seconds[1], 3)
    print(json.dumps(result, indent=2))
    return int(bool(result["differing_sections"]) or result["shelf_exit"] != [0, 0]
               or not all(result["full_recalc_confirmed"])
               or not (result["candidate_db_jit"] == "off" or result["candidate_parallel_checks"]
                       or result["candidate_parallel_api_workers"] or result["candidate_db_tmpfs"]
                       or result["candidate_prepared_input"])
               or seconds[1] >= seconds[0])


if __name__ == "__main__":
    raise SystemExit(main())
