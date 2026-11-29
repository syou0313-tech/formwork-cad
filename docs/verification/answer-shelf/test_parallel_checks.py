import importlib.util
from pathlib import Path
from threading import Barrier
from unittest import TestCase, main
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("shelf", Path(__file__).with_name("shelf.py"))
shelf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shelf)


class ParallelChecksTest(TestCase):
    def test_runs_both_checks_and_keeps_their_results(self):
        both_started = Barrier(2, timeout=5)

        def check(result):
            def run(*args):
                both_started.wait()
                return result

            return run

        with (patch.object(shelf, "evidence", side_effect=check("evidence")) as evidence,
              patch.object(shelf, "question_counts", side_effect=check("questions")) as questions):
            record = {}
            shelf.final_checks(record, "url", "token", "pid", [], parallel=True)
            self.assertEqual(record, {"evidence": "evidence", "questions": "questions"})
        evidence.assert_called_once_with("url", "token", "pid", [])
        questions.assert_called_once_with("url", "token", "pid")

    def test_starts_two_processes_only_for_the_isolated_api(self):
        api = ["docker", "run", "--name", shelf.E.N["api"], shelf.E.IMAGE,
               "uvicorn", "src.main:app", "--port", "8000"]
        worker = ["docker", "run", "--name", shelf.E.N["worker"], shelf.E.IMAGE,
                  "celery", "worker"]
        with patch.object(shelf.E, "sh") as sh:
            def up(commit):
                shelf.E.sh(api)
                shelf.E.sh(worker)

            with patch.object(shelf.E, "up", up):
                shelf.start_engine("commit", db_jit_off=False, parallel_api_workers=True)
        self.assertEqual([call.args[0] for call in sh.call_args_list], [
            [*api, "--workers", "2"], worker,
        ])

    def test_waits_for_the_other_check_before_propagating_an_error(self):
        def fail(*args):
            raise RuntimeError("evidence failure")

        with (patch.object(shelf, "evidence", side_effect=fail),
              patch.object(shelf, "question_counts") as questions):
            with self.assertRaisesRegex(RuntimeError, "evidence failure"):
                shelf.final_checks({}, "url", "token", "pid", [], parallel=True)
        questions.assert_called_once()


if __name__ == "__main__":
    main()
