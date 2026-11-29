import importlib.util
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("shelf", Path(__file__).with_name("shelf.py"))
shelf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shelf)


class DatabaseJitTest(TestCase):
    def test_only_the_isolated_database_receives_the_option(self):
        db = ["docker", "run", "-d", "--name", shelf.E.N["db"], shelf.E.DB_IMAGE]
        other = [
            ["docker", "inspect", "formwork-db-dev"],
            ["docker", "run", "-d", "--name", "some-other-db", shelf.E.DB_IMAGE],
            ["docker", "run", "-d", "--name", shelf.E.N["redis"], shelf.E.REDIS_IMAGE],
        ]

        def up(commit):
            self.assertEqual(shelf.E.sh(db), "result")
            for command in other:
                shelf.E.sh(command)
            self.assertEqual(commit, "test-commit")

        with patch.object(shelf.E, "sh", return_value="result") as sh, patch.object(shelf.E, "up", up):
            shelf.start_engine("test-commit", db_jit_off=True)
            self.assertIs(shelf.E.sh, sh)
        self.assertEqual(sh.call_args_list[0].args[0], [*db, "postgres", "-c", "jit=off"])
        self.assertEqual([call.args[0] for call in sh.call_args_list[1:]], other)

    def test_memory_storage_changes_only_the_isolated_database_mount(self):
        db = ["docker", "run", "-d", "--name", shelf.E.N["db"], shelf.E.DB_IMAGE]
        other = ["docker", "run", "-d", "--name", "other-db", shelf.E.DB_IMAGE]
        with patch.object(shelf.E, "sh") as sh:
            def up(commit):
                shelf.E.sh(db)
                shelf.E.sh(other)

            with patch.object(shelf.E, "up", up):
                shelf.start_engine("commit", db_jit_off=False, db_tmpfs=True)
        self.assertEqual([call.args[0] for call in sh.call_args_list], [
            [*db[:-1], "--tmpfs", "/var/lib/postgresql/data:rw,size=2g", db[-1]], other,
        ])

    def test_restores_runner_after_failure(self):
        original = shelf.E.sh
        with patch.object(shelf.E, "up", side_effect=RuntimeError("startup failed")):
            with self.assertRaisesRegex(RuntimeError, "startup failed"):
                shelf.start_engine("test-commit", db_jit_off=True)
        self.assertIs(shelf.E.sh, original)

    def test_default_uses_existing_runner_directly(self):
        original = shelf.E.sh

        def up(commit):
            self.assertIs(shelf.E.sh, original)
            self.assertEqual(commit, "test-commit")

        with patch.object(shelf.E, "up", up):
            shelf.start_engine("test-commit", db_jit_off=False)


if __name__ == "__main__":
    main()
