"""公開環境へ接続せず、事後確認の本体に合成した応答と記録を渡す。"""
import ast
import copy
import json
import subprocess
import unittest
from http.client import HTTPException
from urllib.parse import urlsplit
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


class BlockedFiles(unittest.TestCase):
    """scripts は plan が名指しした物だけ。移行・依存・起動の定義は、名指ししても通さない"""

    def setUp(self):
        tree = ast.parse(Path(__file__).with_name("c7_deploy.py").read_text())
        body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "blocked_files"]
        scope = {}
        exec(compile(ast.Module(body=body, type_ignores=[]), "c7_deploy.py", "exec"), scope)
        self.blocked = scope["blocked_files"]

    def test_only_the_named_scripts_pass(self):
        touched = {"scripts/db_backup.sh", "scripts/backup_mirror.py", "scripts/other.sh", "backend/src/main.py",
                   "backend/alembic/versions/x.py", "docker-compose.dev.yml"}
        self.assertEqual(self.blocked(touched, []), [
            "backend/alembic/versions/x.py", "docker-compose.dev.yml", "scripts/backup_mirror.py",
            "scripts/db_backup.sh", "scripts/other.sh"])
        self.assertEqual(self.blocked(touched, ["scripts/db_backup.sh", "scripts/backup_mirror.py"]), [
            "backend/alembic/versions/x.py", "docker-compose.dev.yml", "scripts/other.sh"])

    def test_nothing_but_scripts_can_be_named(self):
        with self.assertRaises(AssertionError):
            self.blocked({"docker-compose.dev.yml"}, ["docker-compose.dev.yml"])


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
            "celery": subprocess.CompletedProcess([], 0, "worker ready.\n停止した仕事の回収を始めます（30 秒ごと）\n", ""),
        }
        self.commands = []
        self.slept = []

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
        helper.PUBLIC_HEALTH = "https://example.invalid/api/health"
        self.header_probe = Mock(return_value={"ok": True})
        space = {
            "D": helper, "SERVICES": self.services, "SCHEMA": "schema",
            "BACKEND_IMAGE": "image", "NEW_FRONT_ID": "image", "TARGET": "target",
            "subprocess": SimpleNamespace(run=run), "time": SimpleNamespace(sleep=lambda seconds: self.slept.append(seconds)),
            "table_counts": lambda: {"projects": 1},
            "watch_all_projects": lambda: {"projects": 1, "errors": 0},
            "public_security_headers": self.header_probe,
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

    def test_task_recovery_must_have_started_and_never_failed(self):
        for body, waited in (("worker ready.\n", 45), ("worker ready.\n停止した仕事の回収を始めます\n停止した仕事の回収に失敗しました: OperationalError\n", 45)):
            with self.subTest(body=body):
                self.slept.clear()
                self.logs["celery"].stdout = body
                with self.assertRaisesRegex(AssertionError, "task_recovery_running"):
                    self.postcheck(self.report)
                self.assertEqual(self.slept, [waited])

    def test_worker_without_ready_line_is_still_rejected(self):
        self.logs["celery"].stdout = ""
        with self.assertRaisesRegex(AssertionError, "logs_clean_since_start"):
            self.postcheck(self.report)

    def test_public_headers_are_checked_for_frontend_and_api(self):
        self.postcheck(self.report)
        self.assertTrue(self.report["checks"]["public_security_headers"])
        self.assertEqual(self.header_probe.call_args_list, [
            unittest.mock.call("https://example.invalid/login", (200,)),
            unittest.mock.call("https://example.invalid/api/health", (200, 405)),
        ])

    def test_failed_header_check_rejects_postcheck(self):
        self.header_probe.side_effect = [{"ok": True}, {"ok": False}]
        with self.assertRaisesRegex(AssertionError, "public_security_headers"):
            self.postcheck(self.report)


class PublicSecurityHeadersTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse(Path(__file__).with_name("c7_deploy.py").read_text())
        body = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                and node.name == "public_security_headers"]
        self.connection = Mock()
        self.factory = Mock(return_value=self.connection)
        self.response = self.connection.getresponse.return_value
        self.response.status = 200
        self.headers = [
            ("Strict-Transport-Security", "max-age=31536000"),
            ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "strict-origin-when-cross-origin"),
            ("Set-Cookie", "must-never-be-reported"),
        ]
        self.response.getheaders.side_effect = lambda: self.headers
        space = {"HTTPSConnection": self.factory, "urlsplit": urlsplit, "HTTPException": HTTPException}
        exec(compile(ast.Module(body=body, type_ignores=[]), "c7_deploy", "exec"), space)
        self.probe = space["public_security_headers"]

    def test_head_request_and_allowlisted_report(self):
        result = self.probe("https://example.invalid/login", (200,))
        self.assertTrue(result["ok"])
        self.connection.request.assert_called_once_with(
            "HEAD", "/login", headers={"ngrok-skip-browser-warning": "true"})
        self.connection.close.assert_called_once()
        self.assertNotIn("must-never-be-reported", json.dumps(result))

    def test_missing_wrong_duplicate_and_powered_headers_fail(self):
        good = list(self.headers)
        for headers in (good[1:], good + [("X-Powered-By", "")],
                        good + [("X-Frame-Options", "SAMEORIGIN")],
                        [(key, "max-age=0" if key == "Strict-Transport-Security" else value)
                         for key, value in good]):
            with self.subTest(headers=headers):
                self.headers = headers
                self.assertFalse(self.probe("https://example.invalid/login", (200,))["ok"])

    def test_api_head_405_requires_get_allow_and_headers(self):
        self.response.status = 405
        self.assertFalse(self.probe("https://example.invalid/api/health", (200, 405))["ok"])
        self.headers.append(("Allow", "GET"))
        self.assertTrue(self.probe("https://example.invalid/api/health", (200, 405))["ok"])

    def test_redirect_or_network_failure_is_not_success(self):
        self.response.status = 302
        self.assertFalse(self.probe("https://example.invalid/login", (200,))["ok"])
        self.connection.request.side_effect = OSError("private network detail")
        result = self.probe("https://example.invalid/login", (200,))
        self.assertFalse(result["ok"])
        self.assertNotIn("private network detail", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
