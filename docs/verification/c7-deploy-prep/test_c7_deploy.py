"""公開環境へ接続せず、事後確認の本体に合成した応答と記録を渡す。"""
import ast
import copy
import json
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


class Postcheck(unittest.TestCase):
    def setUp(self):
        # 同じ置き場の test_compare_sheets.py と同様に、外部操作を持つ
        # モジュールの初期化を避け、製品の判定関数そのものを実行する。
        tree = ast.parse(Path(__file__).with_name("c7_deploy.py").read_text())
        body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "postcheck"]
        self.services = ("backend", "celery", "frontend", "db", "redis", "ngrok")
        self.before = {
            name: {"id": name, "image": "image", "started_at": "2026-01-01T00:00:00.123456789Z",
                   "running": True, "restarting": False}
            for name in self.services
        }
        self.after = copy.deepcopy(self.before)
        self.after["backend"]["started_at"] = "2026-01-01T00:01:00.123456789Z"
        self.after["celery"]["started_at"] = "2026-01-01T00:01:01.123456789Z"
        self.worker = {"nodes": 1, "pong": True, "registered": ["test-task"],
                       "roundtrip_state": "SUCCESS", "result_keys_left": 0,
                       "active": 0, "reserved": 0, "scheduled": 0}
        self.logs = {
            "backend": subprocess.CompletedProcess([], 0, "Application startup complete.\n", ""),
            "celery": subprocess.CompletedProcess([], 0, "worker ready.\n", ""),
        }
        self.commands = []

        def run(command, **kwargs):
            self.commands.append((command, kwargs))
            return self.logs[command[-1].removeprefix("formwork-").removesuffix("-dev")]

        helper = Mock()
        helper.service.side_effect = self.after.__getitem__
        helper.query.return_value = "schema"
        helper.only_live_containers.return_value = True
        helper.fingerprints.return_value = {}
        helper.runtime_settings.return_value = {}
        helper.git.side_effect = lambda *args: "target" if args == ("rev-parse", "HEAD") else ""
        helper.http.return_value = {"status": 200}
        helper.login_ok.return_value = True
        helper.celery_state.return_value = self.worker
        helper.queue_state.return_value = {"queued": 0, "db_tasks": 0}
        space = {
            "D": helper, "SERVICES": self.services, "SCHEMA": "schema",
            "BACKEND_IMAGE": "image", "NEW_FRONT_ID": "image", "TARGET": "target",
            "subprocess": SimpleNamespace(run=run), "table_counts": lambda: {"projects": 1},
            "watch_all_projects": lambda: {"projects": 1, "errors": 0},
        }
        exec(compile(ast.Module(body=body, type_ignores=[]), "c7_deploy", "exec"), space)
        self.postcheck = space["postcheck"]
        self.report = {"preflight": {"before": self.before, "credential_hashes": {},
                                    "runtime_settings_before": {}, "celery_before": self.worker,
                                    "table_counts_before": {"projects": 1}}}

    def test_clean_startup_passes_and_uses_each_exact_start_time(self):
        self.postcheck(self.report)
        self.assertTrue(self.report["checks"]["api_sql_logging_disabled"])
        self.assertEqual(self.report["log_scan_since_start"]["backend"]["sqlalchemy_engine_lines"], 0)
        for name, (command, kwargs) in zip(("backend", "celery"), self.commands):
            self.assertEqual(command, ["docker", "logs", "--since", self.after[name]["started_at"], f"formwork-{name}-dev"])
            self.assertEqual(kwargs, {"capture_output": True, "text": True})

    def test_sql_lines_on_either_stream_fail_without_saving_bound_values(self):
        for stream in ("stdout", "stderr"):
            with self.subTest(stream=stream):
                body = ('INFO sqlalchemy.engine.Engine SELECT :probe\n'
                        '{"name": "sqlalchemy.engine.Engine", "message": "test-bound-value sqlalchemy.engine"}\n')
                setattr(self.logs["backend"], stream, body)
                with self.assertRaisesRegex(AssertionError, "api_sql_logging_disabled"):
                    self.postcheck(self.report)
                self.assertEqual(self.report["log_scan_since_start"]["backend"]["sqlalchemy_engine_lines"], 2)
                self.assertNotIn("test-bound-value", json.dumps(self.report))
                setattr(self.logs["backend"], stream, "")

    def test_failed_api_log_read_is_not_zero_sql_lines(self):
        self.logs["backend"] = subprocess.CompletedProcess([], 1, "", "test-log-read-failed")
        with self.assertRaisesRegex(AssertionError, "api_sql_logging_disabled"):
            self.postcheck(self.report)
        self.assertFalse(self.report["checks"]["logs_clean_since_start"])
        self.assertEqual(self.report["log_scan_since_start"]["backend"]["exit_code"], 1)
        self.assertNotIn("test-log-read-failed", json.dumps(self.report))

    def test_failed_worker_log_read_is_rejected_even_with_ready_line(self):
        self.logs["celery"].returncode = 1
        with self.assertRaisesRegex(AssertionError, "logs_clean_since_start"):
            self.postcheck(self.report)

    def test_traceback_is_still_rejected(self):
        self.logs["backend"].stderr = "Traceback (most recent call last)\n"
        with self.assertRaisesRegex(AssertionError, "logs_clean_since_start"):
            self.postcheck(self.report)

    def test_worker_without_ready_line_is_still_rejected(self):
        self.logs["celery"].stdout = ""
        with self.assertRaisesRegex(AssertionError, "logs_clean_since_start"):
            self.postcheck(self.report)


if __name__ == "__main__":
    unittest.main()
