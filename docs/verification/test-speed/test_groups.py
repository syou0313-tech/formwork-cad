"""The grouping runner must reject omissions and changed outcomes, not just count tests."""
import importlib.util
import contextlib
import io
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "groups", Path(__file__).parents[1] / "completion-condition-1/run_ci_backend_groups.py")
groups = importlib.util.module_from_spec(SPEC)
with patch.object(sys, "path", [str(Path(SPEC.origin).parent), *sys.path]):
    SPEC.loader.exec_module(groups)


def item(file, name):
    return {"nodeid": f"{file}::{name}", "file": file,
            "identity": file[:-3].replace("/", ".") + "::" + name}


def evidence(items, outcomes=None, code=0):
    reports = []
    for test in items:
        outcome = (outcomes or {}).get(test["identity"], "passed")
        for phase in ("setup", "call", "teardown"):
            reports.append({"nodeid": test["nodeid"], "when": phase,
                            "outcome": outcome if phase == "call" else "passed",
                            "wasxfail": False})
    return {"collected": items, "reports": reports, "exit_code": code,
            "collection_errors": []}


class GroupContract(unittest.TestCase):
    def setUp(self):
        self.items = [item("tests/test_a.py", "test_one"), item("tests/test_a.py", "test_two"),
                      item("tests/test_b.py", "test_other")]
        self.baseline = {x["identity"]: {"outcome": "passed", "seconds": 2.0} for x in self.items}

    def compare(self, shards=None, actual=None):
        return groups.compare_evidence(self.baseline, self.items,
                                       shards or [evidence(self.items)], actual or self.baseline)

    def test_default_is_one_and_three_is_supported(self):
        args = ["example", "--baseline-junit", "base.xml", "--output", "/tmp/result"]
        self.assertEqual(groups.parse_args(args).groups, 1)
        self.assertEqual(groups.parse_args(args + ["--groups", "3"]).groups, 3)

    def test_partial_file_target_is_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            groups.parse_args(["example", "--baseline-junit", "base.xml", "--output", "/tmp/result",
                               "--targets", "tests/test_example.py::test_one"])

    def test_partition_keeps_files_and_collection_order(self):
        plans = groups.partition(self.items, self.baseline, 2)
        self.assertEqual(sorted(f for p in plans for f in p["files"]),
                         ["tests/test_a.py", "tests/test_b.py"])
        self.assertEqual([p["estimated_seconds"] for p in plans], [4.0, 2.0])
        self.assertEqual(plans[0]["collected"], self.items[:2])

    def test_unknown_file_uses_collected_count(self):
        extra = [item("tests/test_new.py", "test_one"), item("tests/test_new.py", "test_two")]
        plans = groups.partition(self.items + extra, self.baseline, 2)
        weights = {f["file"]: f for p in plans for f in p["weights"]}
        self.assertEqual(weights["tests/test_new.py"]["seconds"], 4.0)
        self.assertEqual(weights["tests/test_new.py"]["source"], "count_estimate")

    def test_partition_is_deterministic_and_supports_three(self):
        items = self.items + [item("tests/test_c.py", "test_three")]
        self.assertEqual(groups.partition(items, self.baseline, 3), groups.partition(items, self.baseline, 3))
        self.assertEqual(len(groups.partition(items, self.baseline, 3)), 3)

    def test_success_requires_exact_names_and_outcomes(self):
        self.assertTrue(self.compare([evidence(self.items[:2]), evidence(self.items[2:])])["matched"])

    def test_same_count_with_different_name_fails(self):
        changed = [*self.items[:2], item("tests/test_b.py", "test_changed")]
        self.assertFalse(self.compare([evidence(changed)])["matched"])

    def test_missing_and_duplicate_fail(self):
        self.assertFalse(self.compare([evidence(self.items[:2])])["matched"])
        self.assertFalse(self.compare([evidence(self.items), evidence(self.items[:1])])["matched"])

    def test_skipped_and_xfail_names_must_match(self):
        for status in ("skipped", "xfailed", "failed", "error", "xpassed"):
            actual = {k: dict(v) for k, v in self.baseline.items()}
            actual[self.items[0]["identity"]]["outcome"] = status
            with self.subTest(status=status):
                self.assertFalse(self.compare(actual=actual)["matched"])

    def test_teardown_error_and_unexecuted_tests_fail(self):
        failed = evidence(self.items)
        failed["reports"][-1]["outcome"] = "failed"
        self.assertFalse(self.compare([failed])["matched"])
        failed = evidence(self.items)
        failed["reports"] = failed["reports"][:-3]
        self.assertFalse(self.compare([failed])["matched"])

    def test_nonzero_process_and_collection_error_fail(self):
        self.assertFalse(self.compare([evidence(self.items, code=2)])["matched"])
        failed = evidence(self.items)
        failed["collection_errors"] = ["tests/broken.py"]
        self.assertFalse(self.compare([failed])["matched"])

    def test_junit_distinguishes_skip_xfail_and_rejects_duplicates(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "junit.xml"
            path.write_text('<testsuites><testsuite tests="2" failures="0" errors="0" skipped="2">'
                            '<testcase classname="tests.a" name="test_a" time="1">'
                            '<skipped type="pytest.skip"/></testcase>'
                            '<testcase classname="tests.a" name="test_b" time="2">'
                            '<skipped type="pytest.xfail"/></testcase></testsuite></testsuites>')
            result = groups.read_junit(path)
            self.assertEqual([v["outcome"] for v in result.values()], ["skipped", "xfailed"])
            path.write_text(path.read_text().replace('name="test_b"', 'name="test_a"'))
            with self.assertRaises(ValueError):
                groups.read_junit(path)

    def test_missing_junit_fails(self):
        with self.assertRaises(OSError):
            groups.read_junit(Path("/nonexistent-group-junit.xml"))

    def test_waits_for_other_group_after_exception(self):
        finished = []

        def work(value):
            if value == 1:
                raise RuntimeError("synthetic failure")
            time.sleep(0.04)
            finished.append(value)
            return {"exit_code": 0}

        result = groups.wait_for_groups(work, [1, 2])
        self.assertEqual(finished, [2])
        self.assertEqual([r["exit_code"] for r in result], [1, 0])

    def test_memory_units(self):
        self.assertEqual(groups.memory_bytes("1.5GiB"), 1610612736)
        self.assertEqual(groups.memory_bytes("512KiB"), 524288)

    def test_memory_requires_multiple_samples_of_every_container(self):
        counts = {f"run-g{i}-{role}": 2 for i in (1, 2) for role in ("db", "redis", "test")}
        self.assertTrue(groups.memory_complete({"container_sample_counts": counts}, "run", 2))
        counts["run-g2-test"] = 1
        self.assertFalse(groups.memory_complete({"container_sample_counts": counts}, "run", 2))


if __name__ == "__main__":
    unittest.main()
