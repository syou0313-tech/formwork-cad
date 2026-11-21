"""face_class_answers.py（区分の決まりの人の答え）の試験。わざと作った階と決まりだけで確かめる（顧客の数字は使わない）。
ホストの python3 で: python3 -I -m unittest test_face_class_answers（この置き場で）"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import face_class_answers as F  # noqa: E402

FLOORS = [{"id": "f-3", "name": "3F"}, {"id": "f-4", "name": "4F"}, {"id": "f-r", "name": "RF"}]
CLASSES = [{"code": "FLAT_DECK", "name": "フラットデッキ", "total": "separate"}]


class PayloadTest(unittest.TestCase):
    def test_floor_names_become_ids_and_order_is_kept(self):
        spec = {"classes": CLASSES, "rules": [
            {"id": "flat-3f", "face": "bottom", "class": "FLAT_DECK", "floor_names": ["3F"], "types": ["SLB"],
             "grid": {"x": ["X2", "X1"], "y": ["Y5", "Y7"]}},
            {"id": "flat-rf", "face": "bottom", "class": "FLAT_DECK", "floor_names": ["RF", "4F"]},
        ]}
        body = F.payload(spec, FLOORS, revision="abc")
        self.assertEqual(body["expected_revision"], "abc")
        self.assertEqual(body["classes"], CLASSES)
        self.assertEqual([r["id"] for r in body["rules"]], ["flat-3f", "flat-rf"])   # 上から順に効くので並びを変えない
        self.assertEqual(body["rules"][0]["floors"], ["f-3"])
        self.assertEqual(body["rules"][1]["floors"], ["f-r", "f-4"])
        self.assertNotIn("floor_names", body["rules"][0])
        self.assertEqual(body["rules"][0]["grid"], {"x": ["X2", "X1"], "y": ["Y5", "Y7"]})

    def test_rule_without_floors_stays_any_floor(self):
        body = F.payload({"rules": [{"id": "r", "face": "side", "class": "NORMAL"}]}, FLOORS)
        self.assertNotIn("floors", body["rules"][0])
        self.assertNotIn("expected_revision", body)

    def test_unknown_or_duplicated_floor_name_stops(self):
        with self.assertRaises(ValueError):
            F.payload({"rules": [{"id": "r", "face": "bottom", "class": "FLAT_DECK", "floor_names": ["PHRF"]}]}, FLOORS)
        twice = FLOORS + [{"id": "f-3b", "name": "3F"}]
        with self.assertRaises(ValueError):
            F.payload({"rules": [{"id": "r", "face": "bottom", "class": "FLAT_DECK", "floor_names": ["3F"]}]}, twice)

    def test_unknown_key_stops(self):
        with self.assertRaises(ValueError):
            F.payload({"rules": [{"id": "r", "face": "bottom", "class": "FLAT_DECK", "floors": ["f-3"]}]}, FLOORS)

    def test_effects_sums_undecided(self):
        saved = {"rule_effects": {"a": {"decides": 3, "undecided": 2}, "b": {"decides": 0, "undecided": 1}}}
        self.assertEqual(F.effects(saved), {"rules": {"a": {"decides": 3, "undecided": 2},
                                                      "b": {"decides": 0, "undecided": 1}}, "undecided": 3})
        self.assertEqual(F.effects({}), {"rules": {}, "undecided": 0})


if __name__ == "__main__":
    unittest.main()
