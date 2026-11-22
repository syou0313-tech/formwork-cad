"""shelf.member_adds（人が足す部材の答え）の試験。わざと作った答えのファイルだけで確かめる（顧客の数字は使わない）。
ホストの python3 で: python3 -I test_member_adds.py（この置き場で）"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shelf as S  # noqa: E402

SLAB = {"type": "SLB", "name": "S15", "width": 3.0, "depth": 8.0, "height": 0.15, "pos_x": 1.5, "pos_y": 4.0,
        "properties": {"input_review": {"basis": "design", "level_datum": "floor", "level_value_m": -0.01,
                                        "level_reference": "top"}}}


class MemberAddsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.shelf, S.SHELF = S.SHELF, Path(self.tmp.name)
        self.addCleanup(setattr, S, "SHELF", self.shelf)

    def case(self, body):
        path = Path(self.tmp.name) / "answers.json"
        path.write_text(json.dumps(body), encoding="utf-8")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return {"id": "made-up", "member_changes_file": {"path": "answers.json", "sha256": digest}}

    def test_adds_are_read_with_the_changes_file(self):
        case = self.case({"changes": [], "adds": [{"floor": "3F", "member": SLAB}]})
        self.assertEqual(S.member_adds(case), [{"floor": "3F", "member": SLAB}])
        self.assertEqual(S.member_changes(case), [])

    def test_no_file_or_no_adds_is_nothing_to_add(self):
        self.assertEqual(S.member_adds({"id": "made-up"}), [])
        self.assertEqual(S.member_adds(self.case({"changes": []})), [])

    def test_changed_file_stops(self):
        case = self.case({"changes": [], "adds": [{"floor": "3F", "member": SLAB}]})
        case["member_changes_file"]["sha256"] = "0" * 64
        with self.assertRaises(AssertionError):
            S.member_adds(case)

    def test_missing_value_or_floor_stops_before_sending(self):
        for broken in ({"floor": "3F", "member": {k: v for k, v in SLAB.items() if k != "depth"}},
                       {"floor": "", "member": SLAB},
                       {"floor": "3F", "member": {**SLAB, "properties": {}}}):
            with self.assertRaises(AssertionError):
                S.member_adds(self.case({"changes": [], "adds": [broken]}))

    def test_answer_must_not_carry_its_own_confirmation(self):
        # 確認は道具が画面と同じ形（confirm_input）で付ける。答えのファイルに確認済みを書いて素通りさせない
        for extra in ({"confirm_input": True}, {"is_confirmed": True}):
            with self.assertRaises(AssertionError):
                S.member_adds(self.case({"changes": [], "adds": [{"floor": "3F", "member": {**SLAB, **extra}}]}))


if __name__ == "__main__":
    unittest.main()
