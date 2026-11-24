"""compare_sheets.py と、予行の判定（rehearsal.py の judge）の試験。わざと作った Excel だけで確かめる（顧客の帳票は使わない）。
openpyxl のある入れ物で（この置き場の親 docs/verification を /v に付ける）:
docker run --rm --pull never --network none --read-only --tmpfs /tmp -v "$PWD/..":/v:ro --entrypoint python \
  formwork-cad-backend:constraints-check-20261110 -B /v/c7-deploy-prep/test_compare_sheets.py
"""
import ast
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compare_sheets as C  # noqa: E402

ADDED = ["根拠の一覧", "控除の相手"]


def judge():
    """rehearsal.py は隔離環境の道具を読み込むので、判定の関数だけを取り出して動かす"""
    tree = ast.parse((HERE / "rehearsal.py").read_text())
    body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("quantities_unchanged", "judge")]
    space = {}
    exec(compile(ast.Module(body=body, type_ignores=[]), "rehearsal", "exec"), space)  # noqa: S102
    return space["judge"]


class Folders(unittest.TestCase):
    def run_pair(self, change=None, added=tuple(ADDED), expected=tuple(ADDED), drop=False):
        with tempfile.TemporaryDirectory() as root:
            for label in ("old", "new"):
                (Path(root) / label).mkdir()
                book = Workbook()
                book.active.title = "集計"
                book.active.append(["型枠", 12.34])
                book.create_sheet("部材").append(["C1", 5.0])
                if label == "new":
                    for name in added:
                        book.create_sheet(name).append([1.23])
                    if change:
                        change(book)
                if not (drop and label == "new"):
                    book.save(Path(root) / label / "a.xlsx")
            return C.compare_folders(Path(root) / "old", Path(root) / "new", list(expected))["passed"]

    def test_added_sheets_only(self):
        self.assertTrue(self.run_pair())

    def test_changed_cell(self):
        self.assertFalse(self.run_pair(lambda b: b["集計"].__setitem__("B1", 12.35)))

    def test_added_row(self):
        self.assertFalse(self.run_pair(lambda b: b["部材"].append(["C2", 1.0])))

    def test_removed_row(self):
        self.assertFalse(self.run_pair(lambda b: b["部材"].delete_rows(1)))

    def test_reordered(self):
        self.assertFalse(self.run_pair(lambda b: b.move_sheet("部材", -1)))

    def test_unexpected_sheet(self):
        self.assertFalse(self.run_pair(added=ADDED + ["予定に無い別紙"]))

    def test_expected_sheet_missing(self):
        self.assertFalse(self.run_pair(added=ADDED[:1]))

    def test_old_sheet_removed(self):
        self.assertFalse(self.run_pair(lambda b: b.remove(b["部材"])))

    def test_file_missing(self):
        self.assertFalse(self.run_pair(drop=True))

    def test_no_files(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertFalse(C.compare_folders(Path(root), Path(root), ADDED)["passed"])


class Judge(unittest.TestCase):
    def check(self, new_xlsx, sheets=None, pdf=None, rollback=None):
        same = {"removed": 0, "added": 0, "decimals_lost": 0, "decimals_gained": 0}
        steps = {"old": {}, "new": {"worker_ping_ok": True, "exports_vs_old": {"a.xlsx": new_xlsx, "a.pdf": pdf or same}},
                 "rollback": {"worker_ping_ok": True, "exports_vs_old": {"a.xlsx": rollback or same, "a.pdf": same}},
                 "new_again": {"worker_ping_ok": True, "round_trip": {"final_status": "COMPLETED"}}}
        if sheets:
            steps["new"]["sheets_vs_old"] = sheets
        result = {"alembic_restored": "x", "steps": steps}
        return judge()(result)["export_quantities_unchanged_by_deploy"]

    GAINED = {"removed": 0, "added": 3, "decimals_lost": 0, "decimals_gained": 3}
    PASSED = {"passed": True, "detail": {"a.xlsx": {"passed": True}}}

    def test_declared_sheets(self):
        self.assertTrue(self.check(self.GAINED, self.PASSED))

    def test_undeclared_sheets_still_fail(self):
        self.assertFalse(self.check(self.GAINED))

    def test_cell_difference_fails(self):
        self.assertFalse(self.check(self.GAINED, {"passed": False, "detail": {"a.xlsx": {"passed": False}}}))

    def test_file_not_compared_fails(self):
        self.assertFalse(self.check(self.GAINED, {"passed": True, "detail": {"b.xlsx": {"passed": True}}}))

    def test_pdf_still_strict(self):
        self.assertFalse(self.check(self.GAINED, self.PASSED, pdf=self.GAINED))

    def test_rollback_still_strict(self):
        self.assertFalse(self.check(self.GAINED, self.PASSED, rollback=self.GAINED))

    def test_missing_file_fails(self):
        self.assertFalse(self.check({"missing_in": "new"}, self.PASSED))


if __name__ == "__main__":
    unittest.main()
