"""Exercise orchestration without containers, network access or product changes."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

SPEC = importlib.util.spec_from_file_location(
    "checks", Path(__file__).parents[1] / "completion-condition-1/run_ci_checks.py")
checks = importlib.util.module_from_spec(SPEC)
with patch.object(sys, "path", [str(Path(SPEC.origin).parent), *sys.path]):
    SPEC.loader.exec_module(checks)


class CheckContract(unittest.TestCase):
    def test_default_keeps_frontend_disabled(self):
        args, backend = checks.parse_args(["--output", "/tmp/new", "--", "label",
                                           "--baseline-junit", "base.xml"])
        self.assertEqual(args.frontend_mode, "none")
        self.assertFalse(args.sample_public_health)
        self.assertEqual(backend[0], "label")

    def test_parallel_really_overlaps_and_waits_after_failure(self):
        barrier = threading.Barrier(2)
        finished = []

        def backend():
            barrier.wait(timeout=2)
            time.sleep(0.04)
            finished.append("backend")
            return {"exit_code": 0}

        def frontend():
            barrier.wait(timeout=2)
            raise RuntimeError("synthetic frontend error")

        result = checks.execute_checks(backend, frontend, "parallel")
        self.assertEqual(finished, ["backend"])
        self.assertEqual(result["backend"]["exit_code"], 0)
        self.assertEqual(result["frontend"]["exit_code"], 1)
        self.assertEqual(checks.checks_exit_code(result), 1)

    def test_sequential_and_disabled_modes(self):
        events = []
        backend = lambda: events.append("backend") or {"exit_code": 0}
        frontend = lambda: events.append("frontend") or {"exit_code": 0}
        checks.execute_checks(backend, frontend, "none")
        self.assertEqual(events, ["backend"])
        events.clear()
        checks.execute_checks(backend, frontend, "sequential")
        self.assertEqual(events, ["backend", "frontend"])

    def test_process_and_report_must_both_succeed(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "result.json"
            report.write_text('{"exit_code": 1}')
            self.assertEqual(checks.validated_exit_code(0, report), 1)
            report.write_text('{"exit_code": 0}')
            self.assertEqual(checks.validated_exit_code(7, report), 1)
            self.assertEqual(checks.validated_exit_code(0, report), 0)
            report.unlink()
            self.assertEqual(checks.validated_exit_code(0, report), 1)

    def test_health_summary_keeps_failures_and_latency(self):
        samples = [{"status": 200, "seconds": 0.003},
                   {"status": 503, "seconds": 0.020},
                   {"status": None, "seconds": 5, "error": "timeout"}]
        summary = checks.health_summary(samples)
        self.assertEqual(summary["samples"], 3)
        self.assertEqual(summary["failed"], 2)
        self.assertEqual(summary["max_ms"], 5000)
        self.assertEqual(summary["median_ms"], 20)

    def test_health_200_with_incomplete_body_fails(self):
        response = MagicMock()
        response.status = 200
        response.read.side_effect = TimeoutError()
        response.__enter__.return_value = response
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(checks.urllib.request, "build_opener", return_value=opener):
            sample = checks.probe_health()
        self.assertEqual(sample["error"], "TimeoutError")
        self.assertEqual(checks.health_summary([sample])["failed"], 1)

    def test_observer_writes_each_sample_and_stops(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "health.jsonl"
            with patch.object(checks, "probe_health", return_value={"status": 200, "seconds": 0.001}):
                observer = checks.HealthSampler(path, interval=0.01)
                observer.start()
                try:
                    deadline = time.monotonic() + 2
                    while len(observer.samples) < 2 and time.monotonic() < deadline:
                        observer.stop.wait(0.005)
                finally:
                    result = observer.finish()
            rows = [json.loads(x) for x in path.read_text().splitlines()]
            self.assertGreaterEqual(len(rows), 2)
            self.assertEqual(result["samples"], len(rows))
            self.assertFalse(observer.thread.is_alive())

    def test_backend_output_cannot_override_isolated_destination(self):
        with self.assertRaises(SystemExit):
            checks.parse_args(["--output", "/tmp/new", "--", "label", "--output=/tmp/old"])


if __name__ == "__main__":
    unittest.main()
