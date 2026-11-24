#!/usr/bin/env python3
"""2 組の全体試験（run_ci_backend_groups.py）の基準に、新しい試験のファイルの結果を足す（2026-11-25）。

道具は、基準の JUnit と名前が 1 つでも違えば止まる。試験のファイルを足した時・変えた時だけ、直近の緑の全体試験の JUnit に、
そのファイルだけを 1 組の道具（run_ci_backend.py）で流した緑の JUnit を差し替えで足した物を基準にする。
落ちた試験のある JUnit・ファイル単位でない差し替えは受け付けない。元のファイルに有った試験が減る時は --allow-removed に名前を書く。

使い方: python3 merge_baseline.py <全体試験の junit> <足す junit> <足すファイル（tests/test_x.py）...> --out <書き先>
"""
import argparse
import xml.etree.ElementTree as ET
from pathlib import Path


def cases(path):
    root = ET.parse(path).getroot()
    found = list(root.iter("testcase"))
    assert found and not [c for c in found if c.find("failure") is not None or c.find("error") is not None], f"緑でない: {path}"
    return found


def in_files(case, modules):
    name = case.get("classname") or ""
    return any(name == module or name.startswith(module + ".") for module in modules)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("full"); parser.add_argument("extra"); parser.add_argument("files", nargs="+")
    parser.add_argument("--out", required=True); parser.add_argument("--allow-removed", nargs="*", default=[])
    args = parser.parse_args()
    modules = [f[:-3].replace("/", ".") for f in args.files]
    key = lambda c: f"{c.get('classname')}::{c.get('name')}"  # noqa: E731
    old, new = cases(args.full), [c for c in cases(args.extra) if in_files(c, modules)]
    for module in modules:
        assert any(in_files(c, [module]) for c in new), f"足す junit に無い: {module}"
    removed = sorted({key(c) for c in old if in_files(c, modules)} - {key(c) for c in new})
    assert removed == sorted(args.allow_removed), f"減った試験: {removed}"
    kept = [c for c in old if not in_files(c, modules)]
    suite = ET.Element("testsuite", {"name": "pytest", "tests": str(len(kept) + len(new)), "failures": "0", "errors": "0",
                                     "skipped": str(sum(c.find("skipped") is not None for c in kept + new))})
    suite.extend(kept + new)
    root = ET.Element("testsuites")
    root.append(suite)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(args.out, encoding="utf-8", xml_declaration=True)
    print(len(kept) + len(new))


if __name__ == "__main__":
    main()
