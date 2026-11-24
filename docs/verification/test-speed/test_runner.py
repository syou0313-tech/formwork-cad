"""実行道具の失敗を成功にしない検査。Docker を起動せず標準 Python だけで流す。"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
RUNNER = HERE.parent / "completion-condition-1/run_ci_backend.py"
spec = importlib.util.spec_from_file_location("ci_runner", RUNNER)
runner = importlib.util.module_from_spec(spec)
with patch("sys.argv", [str(RUNNER)]):
    spec.loader.exec_module(runner)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        (self.repo / "backend/tests").mkdir(parents=True)
        (self.repo / "backend/tests/test_sample.py").write_text("def test_sample(): pass\n")
        for name in (*runner.REPO_INPUTS, "docs/DRAWING_CONVENTIONS.md", "docs/PICKUP_LIST.md"):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture\n")
        (self.repo / "backend/.env").write_text("DO_NOT_COPY=secret\n")
        (self.repo / "backend/uploads").mkdir()
        (self.repo / "backend/uploads/private").write_text("do not copy")
        self.out = self.root / "proof"
        self.history = self.root / "history.tsv"
        self.failure = None
        self.argv = ["unit", "--output", str(self.out), "--history-output", str(self.history),
                     "tests/test_sample.py"]
        self.calls = []
        self.public_reads = 0

    def fake_command(self, command, **kwargs):
        self.calls.append(command)
        if command[:3] == ["docker", "image", "inspect"]:
            return "{}" if "Labels" in command[-1] else "sha256:" + command[3].split(":")[0].replace("/", "-")
        if command[0] == "git":
            if "status" in command:
                return ""
            if "--abbrev-ref" in command:
                return "codex/test-speed"
            return "a" * 40
        if command[:3] == ["docker", "network", "create"] and self.failure == "prepare":
            raise RuntimeError("simulated preparation failure")
        if command[:2] == ["docker", "ps"]:
            if '--filter' in command:
                self.public_reads += 1
                if self.failure == 'public_changed' and self.public_reads > 1:
                    return 'changed formwork-backend-dev image'
            return ""
        if command[:3] == ["docker", "network", "ls"]:
            return ""
        return ""

    def fake_process(self, command, **kwargs):
        self.calls.append(command)
        if command[:2] == ["docker", "run"] and "--entrypoint" in command:
            self.out.mkdir(parents=True, exist_ok=True)
            kwargs["stdout"].write("Running upgrade\n=== 1 passed in 0.10s ===\n")
            if self.failure != "junit":
                (self.out / "ci-unit-junit.xml").write_text(
                    '<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0">'
                    '<testcase classname="tests.test_sample" name="test_sample" time="0.1"/>'
                    '</testsuite></testsuites>')
            if self.failure != "telemetry":
                evidence = {
                    "exit_code": 0, "collected": ["tests/test_sample.py::test_sample"],
                    "reports": [{"nodeid": "tests/test_sample.py::test_sample", "when": when,
                                 "outcome": "passed", "duration": 0.01}
                                for when in ("setup", "call", "teardown")],
                    "seconds": 0.1, "versions": {"python": "3.11", "pytest": "8.3.5"},
                    "db_metrics": [], "db_modes": {}, "collection_errors": [], "schema_events": [],
                }
                if self.failure == "incomplete":
                    evidence["reports"] = evidence["reports"][:-1]
                if self.failure == "wrong_count":
                    evidence["collected"].append("tests/test_sample.py::test_missing")
                (self.out / "ci-unit-pytest.json").write_text(json.dumps(evidence))
            return subprocess.CompletedProcess(command, 1 if self.failure == "pytest" else 0)
        if command[:2] == ["docker", "rm"] and self.failure == "cleanup":
            return subprocess.CompletedProcess(command, 1, stdout="", stderr="denied")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    def execute(self):
        with patch.object(runner, "ROOT", self.repo), patch.object(runner, "run", self.fake_command), \
                patch.object(runner.subprocess, "run", self.fake_process), patch.object(runner.time, "sleep"), \
                patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(io.StringIO()):
            return runner.main(self.argv)

    def test_success_and_separate_history(self):
        self.assertEqual(self.execute(), 0)
        report = json.loads((self.out / "ci-unit-result.json").read_text())
        self.assertTrue(report["cleaned"])
        self.assertEqual(report["reset_mode"], "recreate")
        self.assertIn("total", report["timings"])
        self.assertTrue(self.history.is_file())
        self.assertFalse((self.repo / "docs/verification/test-history.tsv").exists())

    def test_pytest_failure_is_nonzero(self):
        self.failure = "pytest"
        self.assertNotEqual(self.execute(), 0)

    def test_test_container_uses_owner_for_removable_temporary_files(self):
        self.assertEqual(self.execute(), 0)
        commands = [c for c in self.calls if c[:2] == ['docker', 'run'] and '--entrypoint' in c]
        self.assertEqual(len(commands), 1)
        self.assertIn('--user', commands[0])
        self.assertEqual(commands[0][commands[0].index('--user') + 1], f'{os.getuid()}:{os.getgid()}')

    def test_preparation_failure_is_nonzero_and_reported(self):
        self.failure = "prepare"
        self.assertNotEqual(self.execute(), 0)
        self.assertIn("error", json.loads((self.out / "ci-unit-result.json").read_text()))

    def test_cleanup_failure_is_nonzero(self):
        self.failure = "cleanup"
        self.assertNotEqual(self.execute(), 0)

    def test_public_inventory_change_is_nonzero(self):
        self.failure = 'public_changed'
        self.assertNotEqual(self.execute(), 0)

    def test_missing_junit_is_nonzero(self):
        self.failure = "junit"
        self.assertNotEqual(self.execute(), 0)

    def test_missing_telemetry_is_nonzero(self):
        self.failure = "telemetry"
        self.assertNotEqual(self.execute(), 0)

    def test_incomplete_execution_is_nonzero(self):
        self.failure = "incomplete"
        self.assertNotEqual(self.execute(), 0)

    def test_collection_count_difference_is_nonzero(self):
        self.failure = "wrong_count"
        self.assertNotEqual(self.execute(), 0)

    def test_result_missing_is_nonzero(self):
        self.assertNotEqual(runner.check_result(self.root / "missing.json"), 0)

    def test_result_cleanup_failure_is_nonzero(self):
        path = self.root / "result.json"
        path.write_text(json.dumps({"exit_code": 0, "cleaned": False}))
        self.assertNotEqual(runner.check_result(path), 0)

    def test_result_missing_evidence_is_nonzero(self):
        path = self.root / "result.json"
        path.write_text(json.dumps({"exit_code": 0, "cleaned": True}))
        self.assertNotEqual(runner.check_result(path), 0)

    def test_environment_selects_mode_without_changing_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(runner.parse_args([]).reset_mode, "recreate")
        with patch.dict(os.environ, {"FW_TEST_DB_RESET_MODE": "truncate"}, clear=True):
            self.assertEqual(runner.parse_args([]).reset_mode, "truncate")
            self.assertEqual(runner.parse_args(["--reset-mode", "recreate"]).reset_mode, "recreate")

    def test_command_failure_does_not_print_command_values(self):
        error = subprocess.CalledProcessError(1, ["docker", "run", "-e", "PRIVATE_SECRET=value"])
        self.assertNotIn("PRIVATE_SECRET", runner.safe_error(error))
        self.assertNotIn("value", runner.safe_error(error))

    def test_probe_overlay_records_only_synthetic_inputs(self):
        probe = self.root / "probe.py"
        probe.write_text("def test_probe(): pass\n")
        conftest = self.root / "probe_conftest.py"
        conftest.write_text("# deliberately modified test infrastructure\n")
        snapshot = self.root / "snapshot"
        self.argv += ["--snapshot", str(snapshot), "--probe-source", str(probe),
                      "--probe-conftest", str(conftest)]
        self.assertEqual(self.execute(), 0)
        manifest = json.loads((snapshot / "snapshot.json").read_text())
        self.assertEqual(set(manifest["synthetic_inputs"]), {"tests/test_reset_probe.py", "tests/conftest.py"})
        self.assertEqual((snapshot / "backend/tests/conftest.py").read_text(), conftest.read_text())

    def test_snapshot_excludes_private_files_and_is_reused(self):
        snapshot = self.root / "snapshot"
        self.argv += ["--snapshot", str(snapshot)]
        self.assertEqual(self.execute(), 0)
        self.assertFalse((snapshot / "backend/.env").exists())
        self.assertFalse((snapshot / "backend/uploads/private").exists())
        old_source = (snapshot / "backend/tests/test_sample.py").read_text()
        (self.repo / "backend/tests/test_sample.py").write_text("changed\n")
        self.out = self.root / "proof-second"
        self.argv[self.argv.index("--output") + 1] = str(self.out)
        self.assertEqual(self.execute(), 0)
        self.assertEqual((snapshot / "backend/tests/test_sample.py").read_text(), old_source)

    def test_snapshot_tampering_is_nonzero(self):
        snapshot = self.root / "snapshot"
        self.argv += ["--snapshot", str(snapshot)]
        self.assertEqual(self.execute(), 0)
        (snapshot / "backend/tests/test_sample.py").write_text("tampered\n")
        self.out = self.root / "proof-second"
        self.argv[self.argv.index("--output") + 1] = str(self.out)
        self.assertNotEqual(self.execute(), 0)

    def test_existing_result_is_not_reused(self):
        self.assertEqual(self.execute(), 0)
        self.assertNotEqual(self.execute(), 0)

    def test_invalid_mode_is_refused(self):
        self.argv += ["--reset-mode", "invalid"]
        with self.assertRaises(SystemExit) as error:
            self.execute()
        self.assertNotEqual(error.exception.code, 0)


class RunAllTests(unittest.TestCase):
    def test_backend_failure_stops_before_frontend(self):
        self._check_stops("raise SystemExit(9)\n")

    def test_missing_backend_result_stops_before_frontend(self):
        self._check_stops("pass\n")

    def _check_stops(self, body):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            here = root / "c7-deploy-prep"
            here.mkdir()
            shutil.copy2(HERE.parent / "c7-deploy-prep/run_all.sh", here / "run_all.sh")
            backend = root / "completion-condition-1"
            backend.mkdir()
            (backend / "run_ci_backend.py").write_text(body)
            frontend = root / "2026-11-15-after-v19"
            frontend.mkdir()
            sentinel = root / "unexpected"
            (frontend / "run_frontend_checks.py").write_text(
                f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n")
            (here / "rehearsal.py").write_text("pass\n")
            process = subprocess.run(["bash", str(here / "run_all.sh"), "old", "new", str(root / "logs"), "unit"],
                                     capture_output=True, text=True)
            self.assertNotEqual(process.returncode, 0)
            self.assertFalse(sentinel.exists())


if __name__ == "__main__":
    unittest.main()
