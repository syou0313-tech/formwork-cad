"""Run a shelf case from a previously verified post-review database dump."""

import argparse
import hashlib
import json
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("commit")
    parser.add_argument("template")
    parser.add_argument("case_id")
    parser.add_argument("dump", type=Path)
    parser.add_argument("sha256")
    args = parser.parse_args()

    sys.path.insert(0, str(args.checkout.resolve() / "docs/verification/answer-shelf"))
    import shelf

    if shelf.git("rev-parse", "HEAD") != args.commit:
        parser.error("checkout must be at the requested commit")
    with args.dump.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != args.sha256:
            parser.error("database dump digest differs from the recorded digest")

    metadata = shelf.load_cases()
    template = next(case for case in metadata["cases"] if case["id"] == args.template)
    case = {key: template[key] for key in ("project", "drawings", "handcalc", "bill")}
    case.update(id=args.case_id, dump=args.case_id, settings=None, optional=True)
    # The previous review already saved the answers and confirmation in the dump.
    # Keep the shelf's scope for independent hand calculation where defined.
    if "handcalc_skip_types" in template:
        case["handcalc_skip_types"] = template["handcalc_skip_types"]
    metadata["dumps"][args.case_id] = {"sha256": args.sha256}
    metadata["cases"].append(case)
    shelf.load_cases = lambda: metadata
    shelf.input_dump = lambda _metadata, _case: args.dump
    shelf.prepare_drawings(metadata, case)
    manifest_path = shelf.SHELF / "drawings" / args.case_id / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if any(digest is None for digest in manifest.values()):
        parser.error("a drawing in the saved review is missing from the shelf")
    return shelf.run([args.case_id], False, args.commit, "S10 saved review replay")


if __name__ == "__main__":
    sys.exit(main())
