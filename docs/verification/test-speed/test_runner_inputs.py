"""Freeze repository inputs and reject invalid evidence without starting Docker."""
import ast
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

RUNNERS = Path(__file__).parents[1] / "completion-condition-1"
ADDED = ("docker-compose.dev.yml", ".gitignore", "scripts/rotate_encryption_key.sh")
OPTIONAL = ADDED[-1]
REQUIRED = ("docker-compose.prod.yml", ".env.prod.example", "docs/production-deploy.md",
            "scripts/db_backup.sh", *ADDED[:2])
DOCS = ("docs/DRAWING_CONVENTIONS.md", "docs/PICKUP_LIST.md")


def load_runner(name):
    spec = importlib.util.spec_from_file_location(name, RUNNERS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "argv", [str(spec.origin)]), \
            patch.object(sys, "path", [str(RUNNERS), *sys.path]):
        spec.loader.exec_module(module)
    return module


backend = load_runner("run_ci_backend")
groups = load_runner("run_ci_backend_groups")
checks = load_runner("run_ci_checks")


def put(root, name, text="fixture\n"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def repository(root, optional):
    for name in (*REQUIRED, *DOCS, "backend/tests/test_probe.py"):
        put(root, name)
    if optional:
        put(root, OPTIONAL, "#!/bin/sh\nexit 0\n").chmod(0o755)
    (root / "docs/verification").mkdir(exist_ok=True)


class SingleRunnerContract(unittest.TestCase):
    def invoke(self, *, optional=True, mutate=None, test_code=0, malformed_junit=False):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "repo"
            output = Path(temporary) / "proof"
            repository(root, optional)
            frozen = {}
            commands = []

            def run(command):
                commands.append(command)
                if command[:3] == ["docker", "image", "inspect"]:
                    return "{}" if "Labels" in command[-1] else "sha256:fixture"
                if command[0] == "git":
                    return "" if "status" in command else "fixture"
                return ""

            def process(command, **kwargs):
                commands.append(command)
                if command[:2] == ["docker", "run"]:
                    snapshot = Path(next(x.split(",")[1].split("=", 1)[1]
                                         for x in command if "target=/repo," in x))
                    for name in (*REQUIRED, OPTIONAL):
                        path = snapshot / name
                        frozen[name] = path.read_bytes() if path.exists() else None
                    if mutate:
                        mutate(root, snapshot)
                    kwargs["stdout"].write("1 passed in 0.01s\n" if test_code == 0 else "1 failed in 0.01s\n")
                    if malformed_junit:
                        put(output, "ci-contract-junit.xml", "<broken")
                    return SimpleNamespace(returncode=test_code)
                return SimpleNamespace(returncode=0)

            stdout = io.StringIO()
            with patch.multiple(backend, ROOT=root, OUT=output, LABEL="contract", TARGETS=["tests/test_probe.py"]), \
                    patch.object(backend, "run", side_effect=run), \
                    patch.object(backend.subprocess, "run", side_effect=process), \
                    patch.object(backend.time, "sleep"), contextlib.redirect_stdout(stdout):
                code = backend.main()
            report = json.loads((output / "ci-contract-result.json").read_text())
            history = (root / "docs/verification/test-history.tsv").read_text()
            self.assertTrue(report["cleaned"])
            self.assertEqual(len([c for c in commands if c[:3] == ["docker", "rm", "-f"]]), 3)
            return code, report, frozen, history, stdout.getvalue()

    def test_both_runners_include_the_same_new_inputs(self):
        self.assertTrue(set(ADDED).issubset(backend.REPO_INPUTS))
        self.assertEqual(set(groups.INPUTS), set(DOCS) | set(backend.REPO_INPUTS))

    def test_present_inputs_are_frozen_and_hashed(self):
        code, report, frozen, _, _ = self.invoke()
        self.assertEqual(code, 0)
        for name in ADDED:
            self.assertIsNotNone(frozen[name])
            self.assertEqual(report["repo_input_sha256"][name], hashlib.sha256(frozen[name]).hexdigest())
        self.assertEqual(report["repo_inputs_missing"], [])

    def test_absent_optional_input_is_recorded_without_skipping_tests(self):
        code, report, frozen, _, stdout = self.invoke(optional=False)
        self.assertEqual(code, 0)
        self.assertIsNone(report["repo_input_sha256"][OPTIONAL])
        self.assertEqual(report["repo_inputs_missing"], [OPTIONAL])
        self.assertIsNone(frozen[OPTIONAL])
        self.assertEqual(report["targets"], ["tests/test_probe.py"])
        self.assertIn(OPTIONAL, stdout)

    def test_changes_and_deletions_fail_even_after_passing_tests(self):
        for name in (*REQUIRED, OPTIONAL):
            for location in (0, 1):
                for deletion in (False, True):
                    with self.subTest(name=name, location=location, deletion=deletion):
                        def mutate(*roots):
                            path = roots[location] / name
                            path.unlink() if deletion else path.write_text("changed\n")
                        code, report, _, history, stdout = self.invoke(mutate=mutate)
                        self.assertEqual(code, 86)
                        self.assertEqual(report["exit_code"], 86)
                        self.assertEqual(report["test_exit_code"], 0)
                        self.assertFalse(report["repo_inputs_unchanged"])
                        self.assertIn(name, report["error"])
                        self.assertIn("試験は通った", report["error"])
                        self.assertEqual(history.split("\t")[4], "86")
                        self.assertEqual(json.loads(stdout.splitlines()[-1])["exit_code"], 86)

    def test_absent_file_appearing_in_either_location_fails(self):
        for location in (0, 1):
            with self.subTest(location=location):
                code, report, _, _, _ = self.invoke(
                    optional=False, mutate=lambda *roots: put(roots[location], OPTIONAL))
                self.assertEqual(code, 86)
                self.assertIn(OPTIONAL, report["error"])

    def test_original_test_failure_is_returned(self):
        code, report, _, _, _ = self.invoke(test_code=2)
        self.assertEqual(code, 2)
        self.assertEqual(report["test_exit_code"], 2)
        self.assertTrue(report["repo_inputs_unchanged"])

    def test_other_post_test_errors_cannot_be_success(self):
        code, report, _, _, _ = self.invoke(malformed_junit=True)
        self.assertNotEqual(code, 0)
        self.assertNotEqual(report["exit_code"], 0)
        self.assertEqual(report["test_exit_code"], 0)

    def test_script_entrypoint_returns_main_exit_code(self):
        tree = ast.parse((RUNNERS / "run_ci_backend.py").read_text())
        entrypoint = ast.Module(body=[tree.body[-1]], type_ignores=[])
        with self.assertRaises(SystemExit) as stopped:
            exec(compile(entrypoint, "runner-entrypoint", "exec"),
                 {"__name__": "__main__", "main": lambda: 86, "sys": sys})
        self.assertEqual(stopped.exception.code, 86)


class GroupInputContract(unittest.TestCase):
    def invoke_group(self, *, optional=True, mutate=None):
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            snapshot = workspace / "input"
            output = workspace / "proof"
            output.mkdir()
            repository(snapshot, optional)
            plan = {"group": 1, "files": ["tests/test_probe.py"], "collected": []}

            def process(command, **kwargs):
                if command[:2] == ["docker", "run"]:
                    if mutate:
                        mutate(workspace / "group-1")
                    put(output, "group-1-pytest.json", json.dumps(
                        {"seconds": 0.01, "exit_code": 0, "collected": []}))
                return SimpleNamespace(returncode=0, stdout=b"PONG")

            with patch.object(groups, "run", return_value=""), \
                    patch.object(groups.subprocess, "run", side_effect=process), \
                    patch.object(groups.time, "sleep"), patch.object(groups, "cleanup", return_value=[]), \
                    contextlib.redirect_stdout(io.StringIO()):
                report = groups.run_group(plan, prefix="fixture", snapshot=snapshot, workspace=workspace,
                                          output=output, observer=workspace, images=groups.IMAGES)
            return report

    def test_group_input_changes_have_distinct_exit_code(self):
        for name in ADDED:
            with self.subTest(name=name):
                report = self.invoke_group(mutate=lambda root: put(root, name, "changed\n"))
                self.assertEqual(report["exit_code"], 86)
                self.assertEqual(report["container_exit_code"], 0)
                self.assertFalse(report["input_files_unchanged"])

    def test_group_cannot_create_previously_absent_input(self):
        report = self.invoke_group(optional=False, mutate=lambda root: put(root, OPTIONAL))
        self.assertEqual(report["exit_code"], 86)

    def test_group_absence_is_recorded(self):
        report = self.invoke_group(optional=False)
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(report["repo_inputs_missing"], [OPTIONAL])

    def test_required_inputs_still_fail_and_script_mode_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, snapshot = Path(temporary) / "repo", Path(temporary) / "snapshot"
            repository(root, True)
            groups.freeze_inputs(root, snapshot, groups.INPUTS)
            self.assertEqual((snapshot / OPTIONAL).stat().st_mode & 0o777, 0o755)
            (root / ".gitignore").unlink()
            with self.assertRaises(FileNotFoundError):
                groups.freeze_inputs(root, Path(temporary) / "other", groups.INPUTS)

    def test_parent_returns_86_for_group_or_worktree_input_changes(self):
        for changed_in_group in (True, False):
            with self.subTest(changed_in_group=changed_in_group), tempfile.TemporaryDirectory() as temporary:
                root, output = Path(temporary) / "repo", Path(temporary) / "proof"
                repository(root, False)
                items = [{"file": f"tests/test_{n}.py", "nodeid": f"tests/test_{n}.py::test_one",
                          "identity": f"tests.test_{n}::test_one"} for n in (1, 2)]

                def junit(selected):
                    return (f'<testsuites><testsuite tests="{len(selected)}">' + ''.join(
                        f'<testcase classname="{x["identity"].split("::")[0]}" name="test_one" time="1"/>'
                        for x in selected) + '</testsuite></testsuites>')

                baseline = put(Path(temporary), "baseline.xml", junit(items))

                def run(command, **kwargs):
                    if command[:3] == ["docker", "image", "inspect"]:
                        return "{}" if "Labels" in command[-1] else "sha256:fixture"
                    return ""

                def collect(*args, **kwargs):
                    put(output, "collection.json", json.dumps(
                        {"exit_code": 0, "collection_errors": [], "collected": items}))
                    return SimpleNamespace(returncode=0)

                def finish_groups(work, plans):
                    if changed_in_group:
                        return [{"exit_code": 86}, {"exit_code": 0}]
                    for plan in plans:
                        selected = plan["collected"]
                        reports = [{"nodeid": x["nodeid"], "when": phase, "outcome": "passed", "wasxfail": False}
                                   for x in selected for phase in ("setup", "call", "teardown")]
                        put(output, f'group-{plan["group"]}-junit.xml', junit(selected))
                        put(output, f'group-{plan["group"]}-pytest.json', json.dumps(
                            {"exit_code": 0, "collection_errors": [], "collected": selected, "reports": reports}))
                    put(root, OPTIONAL)  # Appeared in the worktree after its absence was frozen.
                    return [{"exit_code": 0}, {"exit_code": 0}]

                with patch.object(groups, "ROOT", root), patch.object(groups, "run", side_effect=run), \
                        patch.object(groups.subprocess, "run", side_effect=collect), \
                        patch.object(groups, "MemorySampler"), patch.object(groups, "memory_complete", return_value=True), \
                        patch.object(groups, "public_inventory", return_value=[]), \
                        patch.object(groups, "cleanup", return_value=[]), \
                        patch.object(groups, "wait_for_groups", side_effect=finish_groups), \
                        contextlib.redirect_stdout(io.StringIO()):
                    groups.MemorySampler.return_value.finish.return_value = {}
                    code = groups.main(["fixture", "--groups", "2", "--baseline-junit", str(baseline),
                                        "--output", str(output)])
                report = json.loads((output / "result.json").read_text())
                self.assertEqual(code, 86)
                self.assertEqual(report["exit_code"], 86)
                self.assertIsNone(report["repo_input_sha256"][OPTIONAL])
                self.assertEqual(report["repo_inputs_missing"], [OPTIONAL])
                self.assertTrue(report["cleaned"])


class CallerContract(unittest.TestCase):
    def test_wrapper_preserves_input_failure_from_process_or_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "result.json"
            for process_code, result_code in ((86, 86), (0, 86), (86, 0)):
                with self.subTest(process_code=process_code, result_code=result_code):
                    path.write_text(json.dumps({"exit_code": result_code}))
                    self.assertEqual(checks.validated_exit_code(process_code, path), 86)
            self.assertEqual(checks.checks_exit_code({"backend": {"exit_code": 86},
                                                     "frontend": {"exit_code": 0}}), 86)

    def test_wrapper_process_returns_group_input_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stub = put(root, "groups.py", "import json, pathlib, sys\n"
                       "output = pathlib.Path(sys.argv[sys.argv.index('--output') + 1])\n"
                       "output.mkdir()\n"
                       "(output / 'result.json').write_text(json.dumps({'exit_code': 86}))\n"
                       "sys.exit(86)\n")
            with patch.object(checks, "BACKEND", stub), contextlib.redirect_stdout(io.StringIO()):
                code = checks.main(["--output", str(root / "proof"), "--", "fixture"])
            report = json.loads((root / "proof/checks-result.json").read_text())
            self.assertEqual(code, 86)
            self.assertEqual(report["checks"]["backend"]["process_exit_code"], 86)
            self.assertEqual(report["exit_code"], 86)


if __name__ == "__main__":
    unittest.main()
