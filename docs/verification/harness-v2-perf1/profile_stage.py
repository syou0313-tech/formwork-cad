"""開発用の回答で一棟・一段を流し、関数別と工程別の時間を採る。"""

import cProfile
import json
import pstats
import resource
import runpy
import sys
from collections import defaultdict
from contextlib import ExitStack
from functools import wraps
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from src.services.harness_v2 import pipeline


def time_calls(owner, name, timings, path_argument):
    original = getattr(owner, name)

    @wraps(original)
    def measured(*args, **kwargs):
        label = f"{name}/{Path(args[0]).name}" if path_argument else name
        row = timings[label]
        peak_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        start = perf_counter()
        try:
            return original(*args, **kwargs)
        finally:
            row["seconds"] += perf_counter() - start
            row["calls"] += 1
            peak_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            row["high_water_increase_kib"] += peak_after - peak_before

    return patch.object(owner, name, measured)


def main():
    prefix, script, *args = sys.argv[1:]
    timings = defaultdict(lambda: {"seconds": 0.0, "calls": 0, "high_water_increase_kib": 0})
    profile = cProfile.Profile()
    sys.argv = [script, *args]
    with ExitStack() as stack:
        for owner, name, path_argument in (
            (pipeline, "read_json", True),
            (pipeline, "save_json", True),
            (pipeline, "_execute", False),
            (pipeline, "_raw_pages", False),
            (pipeline, "stage_versions", False),
            (pipeline.s0, "load_truth", True),
            (pipeline.s0, "default_word_reader", False),
            (pipeline.s0, "extract_pages", False),
        ):
            stack.enter_context(time_calls(owner, name, timings, path_argument))
        start = perf_counter()
        try:
            profile.runcall(runpy.run_path, script, run_name="__main__")
        finally:
            Path(f"{prefix}.spans.json").write_text(
                json.dumps({"seconds": perf_counter() - start, "spans": timings}, indent=2)
            )
            for order in ("cumulative", "time"):
                with open(f"{prefix}.{order}.txt", "w", encoding="utf-8") as report:
                    pstats.Stats(profile, stream=report).strip_dirs().sort_stats(order).print_stats(30)


if __name__ == "__main__":
    main()
