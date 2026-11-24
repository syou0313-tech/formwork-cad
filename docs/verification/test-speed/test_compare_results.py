"""比較の合格条件を、欠落・改変した記録でも確かめる（標準 Python のみ）。"""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("compare_results", HERE / "compare_results.py")
COMPARER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COMPARER)


def evidence(seconds):
    reports = []
    for name, status in (("passed", "passed"), ("skipped", "skipped"), ("expected", "xfailed")):
        node = f"tests/test_example.py::test_{name}"
        setup = {"nodeid": node, "when": "setup", "outcome": "passed", "duration": 0.1}
        call = {"nodeid": node, "when": "call", "outcome": "passed", "duration": 0.2}
        if status != "passed":
            call.update(outcome="skipped", skip_reason=["/app/tests/test_example.py", 10, "fixture unavailable"])
        if status == "xfailed":
            call["wasxfail"] = "known limitation"
        reports.extend((setup, call, {"nodeid": node, "when": "teardown", "outcome": "passed", "duration": 0.1}))
    return {
        "exit_code": 0, "seconds": seconds, "reset_mode": "recreate",
        "collected": [report["nodeid"] for report in reports if report["when"] == "setup"],
        "reports": reports,
        "versions": {"python": "3.11.10", "pytest": "8.3.5", "pytest_asyncio": "0.24.0", "sqlalchemy": "2.0.40", "asyncpg": "0.30.0"},
        "db_metrics": [{"nodeid": "tests/test_example.py::test_passed", "operation": "create_all", "seconds": 0.25}],
        "db_modes": {"tests/test_example.py::test_passed": "recreate"},
        "collection_errors": [], "schema_events": [],
    }


class CompareResultsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.old_evidence = evidence(90)
        self.new_evidence = evidence(60)
        self.new_evidence["reset_mode"] = "truncate"
        self.new_evidence["db_modes"] = {"tests/test_example.py::test_passed": "truncate"}
        self.new_evidence["db_metrics"][0]["operation"] = "truncate"
        self.old = self.report("old", "recreate", 100, self.old_evidence)
        self.new = self.report("new", "truncate", 70, self.new_evidence)

    def report(self, label, mode, total, telemetry):
        return {
            "exit_code": 0, "container_exit_code": 0, "cleaned": True,
            "evidence_complete": True, "pytest_evidence": f"{label}-pytest.json",
            "pytest_seconds": telemetry["seconds"], "pytest_versions": deepcopy(telemetry["versions"]),
            "collected_count": len(telemetry["collected"]), "reset_mode": mode,
            "targets": ["tests/test_example.py"], "git_head": "a" * 40, "git_branch": "test",
            "git_dirty": [], "image_ids": {key: "sha256:" + str(i) * 64 for i, key in enumerate(("backend", "db", "redis"))},
            "snapshot_manifest_sha256": "b" * 64, "source_tree_sha256": "c" * 64,
            "conventions_doc_sha256": "d" * 64, "pickup_doc_sha256": "e" * 64,
            "repo_input_sha256": {"docker-compose.prod.yml": "f" * 64},
            "synthetic_inputs": {}, "runner_sha256": "9" * 64,
            "pytest_arguments": ["tests/test_example.py", "-v", "--tb=short", "-x", f"--junitxml=/proof/{label}.xml", "--durations=50"],
            "env_names": ["DATABASE_URL", "FW_TEST_DB_RESET_MODE", "FW_TEST_DB_EVIDENCE"],
            "test_user": "1000:1000",
            "snapshot_unchanged": True, "copy_inputs_unchanged": True, "source_unchanged_in_worktree": True,
            "public_containers_unchanged": True,
            "timings": {"prepare": 5.0, "test_container": total - 6, "cleanup": 1.0, "total": total, "heavy_lock_wait": 999},
        }

    def write(self):
        for label, report, telemetry in (("old", self.old, self.old_evidence), ("new", self.new, self.new_evidence)):
            (self.folder / f"{label}-result.json").write_text(json.dumps(report))
            (self.folder / f"{label}-pytest.json").write_text(json.dumps(telemetry))

    def compare(self, minimum=30):
        self.write()
        return COMPARER.compare(self.folder / "old-result.json", self.folder / "new-result.json", minimum)

    def assert_rejected(self, result):
        self.assertEqual(result["exit_code"], 1, result)
        self.assertFalse(result["equivalent"], result)
        self.assertFalse(result["gate_passed"], result)
        self.assertTrue(result["issues"], result)

    def test_equal_results_at_exact_speed_boundary_pass(self):
        result = self.compare()
        self.assertEqual(result["exit_code"], 0, result)
        self.assertTrue(result["equivalent"])
        self.assertEqual(result["speedup_percent"], 30.0)
        self.assertTrue(result["gate_passed"])
        self.assertEqual(result["old"]["counts"], {"passed": 1, "skipped": 1, "xfailed": 1, "xpassed": 0, "failed": 0, "errors": 0})

    def test_slow_run_is_equivalent_but_does_not_pass_gate(self):
        self.new["timings"]["total"] = 70.0001
        result = self.compare()
        self.assertTrue(result["equivalent"], result)
        self.assertFalse(result["gate_passed"])
        self.assertEqual(result["exit_code"], 2)

    def test_changed_container_user_is_not_equivalent(self):
        self.new['test_user'] = '0:0'
        self.assert_rejected(self.compare())

    def test_heavy_lock_wait_is_not_part_of_speed_denominator(self):
        self.old["timings"]["heavy_lock_wait"] = 50000
        self.new["timings"]["heavy_lock_wait"] = 0
        self.assertEqual(self.compare()["speedup_percent"], 30.0)

    def test_new_repeat_can_be_compared_with_new_first_run(self):
        self.old["reset_mode"] = "truncate"
        self.old_evidence["reset_mode"] = "truncate"
        self.old_evidence["db_modes"] = deepcopy(self.new_evidence["db_modes"])
        self.assertEqual(self.compare()["exit_code"], 0)

    def test_speed_threshold_is_optional_for_repeat_consistency(self):
        self.new["timings"]["total"] = 120
        result = self.compare(minimum=None)
        self.assertEqual(result["exit_code"], 0, result)
        self.assertEqual(result["speedup_percent"], -20)

    def test_missing_artifacts_and_invalid_json_fail(self):
        self.write()
        path = self.folder / "new-pytest.json"
        path.unlink()
        self.assert_rejected(COMPARER.compare(self.folder / "old-result.json", self.folder / "new-result.json"))
        path.write_text("{broken")
        self.assert_rejected(COMPARER.compare(self.folder / "old-result.json", self.folder / "new-result.json"))
        (self.folder / "new-result.json").unlink()
        self.assert_rejected(COMPARER.compare(self.folder / "old-result.json", self.folder / "new-result.json"))

    def test_false_success_flags_are_rejected(self):
        original = deepcopy(self.new)
        for key, value in (("exit_code", 1), ("container_exit_code", 1), ("cleaned", False),
                           ("evidence_complete", False), ("snapshot_unchanged", False),
                           ("copy_inputs_unchanged", False), ("error", "prepare failed"),
                           ("cleanup_errors", ["network left"]), ("git_dirty", ["M tests/conftest.py"])):
            with self.subTest(key=key):
                self.new = deepcopy(original)
                self.new[key] = value
                self.assert_rejected(self.compare())

    def test_missing_required_fingerprints_fail_even_when_missing_in_both(self):
        for key in ("git_head", "image_ids", "runner_sha256", "source_tree_sha256", "snapshot_manifest_sha256",
                    "conventions_doc_sha256", "pickup_doc_sha256", "repo_input_sha256", "env_names", "targets", "pytest_arguments"):
            with self.subTest(key=key):
                saved_old, saved_new = self.old.pop(key), self.new.pop(key)
                self.assert_rejected(self.compare())
                self.old[key], self.new[key] = saved_old, saved_new

    def test_worktree_change_or_missing_verification_rejects_frozen_snapshot(self):
        self.new["source_unchanged_in_worktree"] = False
        self.assert_rejected(self.compare())
        del self.new["source_unchanged_in_worktree"]
        self.assert_rejected(self.compare())

    def test_changed_input_or_configuration_is_rejected(self):
        original = deepcopy(self.new)
        for key, value in (("git_head", "different"), ("source_tree_sha256", "different"),
                           ("snapshot_manifest_sha256", "different"), ("conventions_doc_sha256", "different"),
                           ("pickup_doc_sha256", "different"), ("runner_sha256", "different"),
                           ("repo_input_sha256", {"docker-compose.prod.yml": "different"}),
                           ("synthetic_inputs", {"probe.py": "extra"}), ("targets", ["tests/"]),
                           ("env_names", ["DATABASE_URL"]), ("image_ids", {"backend": "different", "db": "different", "redis": "different"})):
            with self.subTest(key=key):
                self.new = deepcopy(original)
                self.new[key] = value
                self.assert_rejected(self.compare())

    def test_changed_pytest_flag_is_not_ignored_as_artifact_path(self):
        self.new["pytest_arguments"].append("--runxfail")
        self.assert_rejected(self.compare())

    def test_malformed_arguments_are_a_reported_failure(self):
        self.new["pytest_arguments"].append(123)
        self.assert_rejected(self.compare())

    def test_versions_must_be_present_equal_and_consistent(self):
        original_report = deepcopy(self.new)
        original_evidence = deepcopy(self.new_evidence)
        for mutation in ("changed", "missing", "inconsistent"):
            with self.subTest(mutation=mutation):
                self.new = deepcopy(original_report)
                self.new_evidence = deepcopy(original_evidence)
                if mutation == "missing":
                    del self.new_evidence["versions"]["asyncpg"]
                else:
                    self.new_evidence["versions"]["pytest"] = "different"
                    if mutation == "changed":
                        self.new["pytest_versions"]["pytest"] = "different"
                self.assert_rejected(self.compare())

    def test_collection_order_changes_are_rejected(self):
        self.new_evidence["collected"].reverse()
        self.assert_rejected(self.compare())

    def test_duplicate_collection_and_reports_are_rejected(self):
        self.new_evidence["collected"].append(self.new_evidence["collected"][0])
        self.new["collected_count"] += 1
        self.assert_rejected(self.compare())
        self.new_evidence["collected"].pop()
        self.new["collected_count"] -= 1
        self.new_evidence["reports"].append(deepcopy(self.new_evidence["reports"][0]))
        self.assert_rejected(self.compare())

    def test_empty_collection_and_premature_end_are_rejected(self):
        self.new_evidence["reports"].pop()
        self.assert_rejected(self.compare())
        self.old_evidence["collected"] = self.new_evidence["collected"] = []
        self.old_evidence["reports"] = self.new_evidence["reports"] = []
        self.old["collected_count"] = self.new["collected_count"] = 0
        self.assert_rejected(self.compare())

    def test_missing_call_and_uncollected_case_are_rejected(self):
        removed = self.new_evidence["reports"].pop(1)
        self.assert_rejected(self.compare())
        self.new_evidence["reports"].insert(1, removed)
        self.new_evidence["reports"][0]["nodeid"] = "tests/test_extra.py::test_extra"
        self.assert_rejected(self.compare())

    def test_setup_skip_is_a_complete_case_without_call(self):
        for report, telemetry in ((self.old, self.old_evidence), (self.new, self.new_evidence)):
            telemetry["reports"][3].update(outcome="skipped", skip_reason=["test.py", 1, "optional"])
            del telemetry["reports"][4]
        self.assertEqual(self.compare()["exit_code"], 0)

    def test_skip_reason_difference_is_rejected(self):
        self.new_evidence["reports"][4]["skip_reason"][-1] = "new skipped condition"
        self.assert_rejected(self.compare())

    def test_xfail_reason_and_status_changes_are_rejected(self):
        self.new_evidence["reports"][7]["wasxfail"] = "weakened condition"
        self.assert_rejected(self.compare())
        del self.new_evidence["reports"][7]["wasxfail"]
        self.assert_rejected(self.compare())

    def test_reported_failure_is_rejected_even_if_process_says_zero(self):
        self.old_evidence["reports"][1]["outcome"] = "failed"
        self.new_evidence["reports"][1]["outcome"] = "failed"
        self.assert_rejected(self.compare())

    def test_pytest_failure_or_collection_error_is_rejected(self):
        self.new_evidence["exit_code"] = 1
        self.assert_rejected(self.compare())
        self.new_evidence["exit_code"] = 0
        self.new_evidence["collection_errors"] = ["import failed"]
        self.assert_rejected(self.compare())

    def test_unexpected_schema_change_rejects_a_reported_success(self):
        self.new_evidence["schema_events"] = [{"nodeid": self.new_evidence["collected"][0], "unexpected": True, "difference": "new index"}]
        self.assert_rejected(self.compare())

    def test_expected_schema_event_is_recorded_but_does_not_reject(self):
        self.new_evidence["schema_events"] = [{"nodeid": self.new_evidence["collected"][0], "unexpected": False, "difference": "registered migration"}]
        self.assertEqual(self.compare()["exit_code"], 0)

    def test_pytest_reset_mode_must_match_the_runner(self):
        self.new_evidence["reset_mode"] = "recreate"
        self.assert_rejected(self.compare())
        del self.new_evidence["reset_mode"]
        self.assert_rejected(self.compare())

    def test_missing_db_evidence_and_invalid_times_fail(self):
        original = deepcopy(self.new_evidence)
        for key, value in (("db_metrics", None), ("db_modes", None), ("schema_events", None), ("seconds", -1), ("seconds", float("nan"))):
            with self.subTest(key=key, value=value):
                self.new_evidence = deepcopy(original)
                self.new_evidence[key] = value
                self.assert_rejected(self.compare())

    def test_metric_operation_counts_and_seconds_are_kept(self):
        result = self.compare()
        self.assertEqual(result["old"]["db_operations"]["create_all"], {"count": 1, "seconds": 0.25})
        self.assertEqual(result["new"]["db_operations"]["truncate"], {"count": 1, "seconds": 0.25})

    def test_cli_writes_proof_and_propagates_gate_failure(self):
        self.new["timings"]["total"] = 71
        self.write()
        out = self.folder / "comparison.json"
        process = subprocess.run([sys.executable, str(HERE / "compare_results.py"), str(self.folder / "old-result.json"),
                                  str(self.folder / "new-result.json"), "--output", str(out), "--minimum-speedup", "30"],
                                 capture_output=True, text=True)
        self.assertEqual(process.returncode, 2, process.stderr)
        proof = json.loads(out.read_text())
        self.assertTrue(proof["equivalent"])
        self.assertFalse(proof["gate_passed"])


if __name__ == "__main__":
    unittest.main()
