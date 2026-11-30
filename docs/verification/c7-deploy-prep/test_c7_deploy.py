"""公開環境へ接続せず、事後確認の本体に合成した応答と記録を渡す。"""
import ast
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from http.client import HTTPException
from urllib.parse import urlsplit
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from migration_plan import fingerprint  # noqa: E402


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


    def test_only_the_named_migrations_pass(self):
        touched = {"backend/alembic/versions/x.py", "backend/alembic/versions/y.py", "backend/alembic/env.py"}
        self.assertEqual(self.blocked(touched, [], ["backend/alembic/versions/x.py"]),
                         ["backend/alembic/env.py", "backend/alembic/versions/y.py"])

    def test_nothing_but_version_files_can_be_named_as_migrations(self):
        for name in ("backend/alembic/env.py", "docker-compose.dev.yml", "backend/alembic/versions/../env.py",
                     "backend/alembic/versions/x.sql"):
            with self.assertRaises(AssertionError):
                self.blocked({name}, [], [name])


def functions(*names):
    tree = ast.parse(Path(__file__).with_name("c7_deploy.py").read_text())
    body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert len(body) == len(names)
    return compile(ast.Module(body=body, type_ignores=[]), "c7_deploy.py", "exec")


class MigrationGate(unittest.TestCase):
    """名指しした移行でも、足しただけのファイルで、同じ backend の中身の予行が合格していなければ通さない"""

    FILE = "backend/alembic/versions/x.py"

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.space = {"MIGRATIONS": [self.FILE], "SCHEMA": "old", "NEW_SCHEMA": "new", "PLAN_DIR": Path(self.folder.name),
                      "json": json, "fingerprint": fingerprint,
                      "PLAN": {"MIGRATIONS": [self.FILE], "SAME_SQL": [["a", "select 1", "select 1"]], "PROBE": "probe.py"}}
        (Path(self.folder.name) / "probe.py").write_text("probe")
        exec(functions("migration_problems"), self.space)
        self.record = {"passed": True, "migration": {
            "files": [self.FILE], "old_schema": "old", "new_schema": "new", "new_backend_tree": "tree", "old_commit": "base",
            "plan_fingerprint": fingerprint(self.space["PLAN"], self.folder.name)}}

    def problems(self, added=(FILE,), tree="tree", base="base"):
        (Path(self.folder.name) / "rehearsal-result.json").write_text(json.dumps(self.record))
        return self.space["migration_problems"](list(added), tree, base)

    def test_rehearsal_from_another_live_commit_is_rejected(self):
        self.assertEqual(len(self.problems(base="other")), 1)

    def test_plan_or_probe_changed_after_the_rehearsal_is_rejected(self):
        self.space["PLAN"]["SAME_SQL"] = []
        self.assertEqual(len(self.problems()), 1)
        self.space["PLAN"]["SAME_SQL"] = [["a", "select 1", "select 1"]]
        self.assertEqual(self.problems(), [])
        (Path(self.folder.name) / "probe.py").write_text("other")
        self.assertEqual(len(self.problems()), 1)

    def test_rehearsed_and_added_file_passes(self):
        self.assertEqual(self.problems(), [])

    def test_changed_existing_file_is_rejected(self):
        self.assertEqual(len(self.problems(added=())), 1)

    def test_other_backend_than_rehearsed_is_rejected(self):
        self.assertEqual(len(self.problems(tree="other")), 1)

    def test_failed_or_missing_or_other_rehearsal_is_rejected(self):
        self.record["passed"] = False
        self.assertEqual(len(self.problems()), 1)
        self.record.update(passed=True)
        self.record["migration"]["files"] = []
        self.assertEqual(len(self.problems()), 1)
        del self.record["migration"]
        self.assertEqual(len(self.problems()), 3)
        (Path(self.folder.name) / "rehearsal-result.json").unlink()
        self.assertEqual(len(self.space["migration_problems"]([self.FILE], "tree", "base")), 1)

    def test_no_migration_needs_no_rehearsal_record(self):
        self.space["MIGRATIONS"] = []
        self.assertEqual(self.space["migration_problems"]([], "tree", "base"), [])


class MigrationRollback(unittest.TestCase):
    """移行の後の戻し: 移行のファイルを残して API を起こし、DB を下げ、ファイルを外してから処理担当を起こす"""

    FILE = "backend/alembic/versions/x.py"

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "backend/alembic/versions").mkdir(parents=True)
        self.schema, self.events, self.downgrade_exit, self.lost = "new", [], 0, []

        self.starts = {"backend": 0, "celery": 0}
        self.stop_fails = self.reset_fails = False
        service = {"backend": "backend", "celery-worker": "celery"}

        def act(verb, name):
            self.events.append((verb, name, (self.root / self.FILE).exists()))
            if verb == "start":
                self.starts[service[name]] += 1

        def dc(verb, name, report, step):
            if verb == "stop" and self.stop_fails:
                raise RuntimeError(step)
            act(verb, name)

        def run(command, **kwargs):
            if command[0] == "compose":
                act(command[1], command[2])
                return subprocess.CompletedProcess(command, 0, "", "")
            if command[0] == "git":
                return subprocess.CompletedProcess(command, 0, b"migration\n", b"")
            assert command == ["docker", "exec", "formwork-backend-dev", "timeout", "120", "alembic", "downgrade", "old"], command
            self.events.append(("downgrade", "backend", (self.root / self.FILE).exists()))
            if self.downgrade_exit == 0:
                self.schema = "old"
            return subprocess.CompletedProcess(command, self.downgrade_exit, "", "")

        def git(*args):
            if args[0] == "reset" and self.reset_fails:
                raise subprocess.CalledProcessError(128, args)
            self.events.append(("git",) + args)
            return "head"

        helper = Mock()
        helper.DC, helper.ROOT = ["compose"], str(self.root)
        helper.query.side_effect = lambda sql: self.schema
        helper.git.side_effect, helper.dc.side_effect = git, dc
        helper.service.side_effect = lambda name: {"started_at": self.starts[name]}
        helper.wait.side_effect = lambda predicate, seconds: True
        self.space = {"D": helper, "MIGRATIONS": [self.FILE], "SCHEMA": "old", "TARGET": "target", "BASE_COMMIT": "base",
                      "Path": Path, "subprocess": SimpleNamespace(run=run)}
        exec(functions("rollback_code"), self.space)
        self.rollback = self.space["rollback_code"]
        self.report = {}

    def test_schema_goes_down_before_the_worker_starts_and_files_are_removed(self):
        self.rollback(self.report)
        self.assertTrue(self.report["rollback_healthy"])
        self.assertEqual(self.events, [
            ("stop", "backend", False), ("stop", "celery-worker", False), ("git", "reset", "--keep", "base"),
            ("git", "rev-parse", "HEAD"), ("start", "backend", True), ("downgrade", "backend", True),
            ("start", "celery-worker", False)])
        self.assertFalse((self.root / self.FILE).exists())

    def test_not_migrated_yet_only_goes_back_to_the_code(self):
        self.schema = "old"
        self.rollback(self.report)
        self.assertTrue(self.report["rollback_healthy"])
        self.assertNotIn(("downgrade", "backend", True), self.events)
        self.assertNotIn(True, [event[2] for event in self.events if event[0] == "start"])

    def test_failed_downgrade_keeps_the_files_and_is_not_healthy(self):
        self.downgrade_exit = 1
        self.rollback(self.report)
        self.assertFalse(self.report["rollback_healthy"])
        self.assertTrue((self.root / self.FILE).exists())
        self.assertIn(self.FILE, self.report["manual_recovery"])

    def test_without_migrations_it_also_stops_before_going_back(self):
        self.space["MIGRATIONS"], self.schema = [], "old"
        self.rollback(self.report)
        self.assertTrue(self.report["rollback_healthy"])
        self.assertEqual([e[:2] for e in self.events if e[0] != "git"], [
            ("stop", "backend"), ("stop", "celery-worker"), ("start", "backend"), ("start", "celery-worker")])

    def test_failed_reset_starts_the_current_version_again(self):
        self.reset_fails = True
        self.rollback(self.report)
        self.assertFalse(self.report["rollback_healthy"])
        self.assertEqual([e[:2] for e in self.events if e[0] == "start"], [("start", "backend"), ("start", "celery-worker")])
        self.assertFalse((self.root / self.FILE).exists())

    def test_failed_stop_never_moves_the_code(self):
        self.stop_fails = True
        self.rollback(self.report)
        self.assertFalse(self.report["rollback_healthy"])
        self.assertNotIn(("git", "reset", "--keep", "base"), self.events)

    def test_containers_that_did_not_restart_are_not_healthy(self):
        self.space["D"].service.side_effect = lambda name: {"started_at": "same"}
        self.rollback(self.report)
        self.assertFalse(self.report["rollback_healthy"])


class DirtyFiles(unittest.TestCase):
    """先頭の変更の名前を削らない（前は strip で " M HANDOFF.md" が "ANDOFF.md" になり、重なりを見逃した）"""

    def test_first_name_is_kept_and_both_sides_of_a_rename_are_listed(self):
        raw = " M HANDOFF.md\0R  new.py\0old.py\0?? x y.txt\0"
        space = {"D": SimpleNamespace(ROOT="root"), "subprocess": SimpleNamespace(
            run=lambda *a, **k: subprocess.CompletedProcess(a, 0, raw, ""))}
        exec(functions("dirty_files"), space)
        self.assertEqual([name for _, name in space["dirty_files"]()], ["HANDOFF.md", "new.py", "old.py", "x y.txt"])


class LiveProductChanges(unittest.TestCase):
    """本体の製品のコードの未コミットの変更。tsc・Next の生成物は数えない（2026-11-30 第 213 回に tsconfig.tsbuildinfo で
    統合の後の確かめが止まり自動で戻った）。docs や追跡外の顧客の資料も数えない。生成物でない frontend・backend・scripts は数える"""

    def test_generated_files_and_docs_are_not_product_changes(self):
        raw = (" M frontend/tsconfig.tsbuildinfo\0 M frontend/next-env.d.ts\0?? docs/customer-materials/x.txt\0"
               " M HANDOFF.md\0 M backend/src/main.py\0?? frontend/src/new.ts\0 M scripts/db_backup.sh\0")
        space = {"D": SimpleNamespace(ROOT="root"), "subprocess": SimpleNamespace(
            run=lambda *a, **k: subprocess.CompletedProcess(a, 0, raw, ""))}
        exec(compile(ast.Module(body=[node for node in ast.parse(Path(__file__).with_name("c7_deploy.py").read_text()).body
                                      if isinstance(node, (ast.FunctionDef, ast.Assign)) and (
                                          getattr(node, "name", None) in ("dirty_files", "live_product_changes")
                                          or any(getattr(t, "id", None) == "GENERATED" for t in getattr(node, "targets", [])))],
                                type_ignores=[]), "c7_deploy.py", "exec"), space)
        self.assertEqual(space["live_product_changes"](),
                         ["backend/src/main.py", "frontend/src/new.ts", "scripts/db_backup.sh"])

    def test_only_generated_files_dirty_is_clean(self):
        raw = " M frontend/tsconfig.tsbuildinfo\0"
        space = {"D": SimpleNamespace(ROOT="root"), "subprocess": SimpleNamespace(
            run=lambda *a, **k: subprocess.CompletedProcess(a, 0, raw, ""))}
        exec(functions("dirty_files", "live_product_changes"), space)
        space["GENERATED"] = ("frontend/tsconfig.tsbuildinfo", "frontend/next-env.d.ts")
        self.assertEqual(space["live_product_changes"](), [])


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
            "D": helper, "SERVICES": self.services, "SCHEMA": "schema", "MIGRATIONS": [], "SAME_SQL": [], "POST_SQL": [],
            "expected_schema": lambda: "schema",
            "BACKEND_IMAGE": "image", "NEW_FRONT_ID": "image", "TARGET": "target",
            "subprocess": SimpleNamespace(run=run), "time": SimpleNamespace(sleep=lambda seconds: self.slept.append(seconds)),
            "table_counts": lambda: {"projects": 1},
            "watch_all_projects": lambda: {"projects": 1, "errors": 0},
            "public_security_headers": self.header_probe,
            "live_product_changes": lambda: [],
        }
        exec(compile(ast.Module(body=body, type_ignores=[]), "c7_deploy", "exec"), space)
        self.space = space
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

    def test_migrated_data_must_match_and_meet_the_expectation(self):
        self.space.update(MIGRATIONS=["backend/alembic/versions/x.py"], SAME_SQL=[["same", "select 1", "select 2"]],
                          POST_SQL=[["post", "select 3", "schema"]])
        self.report.update(same_sql_before={"same": "a"}, same_sql_after={"same": "a"})
        self.postcheck(self.report)
        self.report["same_sql_after"] = {"same": "b"}
        with self.assertRaisesRegex(AssertionError, "migrated_data_same"):
            self.postcheck(self.report)
        self.report["same_sql_before"] = self.report["same_sql_after"] = {}
        with self.assertRaisesRegex(AssertionError, "migrated_data_same"):
            self.postcheck(self.report)
        self.report.update(same_sql_before={"same": "a"}, same_sql_after={"same": "a"})
        self.space["POST_SQL"] = [["post", "select 3", "other"]]
        with self.assertRaisesRegex(AssertionError, "post_sql_as_planned"):
            self.postcheck(self.report)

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
