"""shelf.equipment_answers・equipment_payload（設備基礎の質問への人の答え）の試験。わざと作った答えのファイルだけで
確かめる（顧客の数字は使わない）。ホストの python3 で: python3 -I test_equipment_answers.py（この置き場で）"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shelf as S  # noqa: E402

FLOORS = {"3F": "floor-3", "RF": "floor-r"}
PAD = {"floor": "RF", "width_mm": 600, "depth_mm": 600, "height_mm": 600, "count": 12, "name": "設備基礎 600×600×H600",
       "where": "わざと作った答え"}


class EquipmentAnswersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.shelf, S.SHELF = S.SHELF, Path(self.tmp.name)
        self.addCleanup(setattr, S, "SHELF", self.shelf)

    def case(self, body, digest=None):
        path = Path(self.tmp.name) / "equipment.json"
        path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        digest = digest or hashlib.sha256(path.read_bytes()).hexdigest()
        return {"id": "made-up", "equipment_answers_file": {"path": "equipment.json", "sha256": digest}}

    def test_payload_is_in_metres_with_the_floor_ids(self):
        bar = {**PAD, "floor": "3F", "width_mm": 500, "depth_mm": 1300, "count": 2, "name": None}
        answers = S.equipment_answers(self.case({"equipment": [PAD, bar]}))
        self.assertEqual(S.equipment_payload(answers, FLOORS), [
            {"floor_id": "floor-r", "width_m": 0.6, "depth_m": 0.6, "height_m": 0.6, "count": 12,
             "name": "設備基礎 600×600×H600"},
            {"floor_id": "floor-3", "width_m": 0.5, "depth_m": 1.3, "height_m": 0.6, "count": 2}])

    def test_no_file_is_no_answer(self):
        self.assertEqual(S.equipment_answers({"id": "made-up"}), [])

    def test_a_changed_file_stops(self):
        with self.assertRaises(AssertionError):
            S.equipment_answers(self.case({"equipment": [PAD]}, digest="0" * 64))

    def test_a_floor_missing_in_the_project_stops(self):
        answers = S.equipment_answers(self.case({"equipment": [{**PAD, "floor": "PH"}]}))
        with self.assertRaises(AssertionError):
            S.equipment_payload(answers, FLOORS)

    def test_values_the_product_would_refuse_stop_before_sending(self):
        for wrong in ({"count": 0}, {"height_mm": 3500}, {"width_mm": 50}, {"count": 2.5}, {"depth_mm": None}):
            with self.subTest(wrong=wrong), self.assertRaises(AssertionError):
                S.equipment_answers(self.case({"equipment": [{**PAD, **wrong}]}))
        with self.assertRaises(AssertionError):   # 製品の 1 回の上限（合計 300 個）を超える
            S.equipment_answers(self.case({"equipment": [{**PAD, "count": 200}, {**PAD, "count": 101}]}))
        with self.assertRaises(AssertionError):   # 答えの行が無い
            S.equipment_answers(self.case({"equipment": []}))

    def test_the_answer_file_is_part_of_the_case_digest(self):
        meta = {"dumps": {"d": {"sha256": "x"}}}
        base = {"dump": "d", "project": "p"}
        with_file = {**base, "equipment_answers_file": {"sha256": "a"}}
        changed = {**base, "equipment_answers_file": {"sha256": "b"}}
        self.assertNotEqual(S.case_digest(meta, base), S.case_digest(meta, with_file))
        self.assertNotEqual(S.case_digest(meta, with_file), S.case_digest(meta, changed))


if __name__ == "__main__":
    unittest.main()
