"""evidence_coverage.py（値の出どころの独立の数え方）の試験。わざと作った部材と記録だけで確かめる（顧客の数字は使わない）。
ホストの python3 で: python3 test_evidence_coverage.py（この置き場で）"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import evidence_coverage as V  # noqa: E402


def beam(**over):
    member = {"id": "m", "type": "FGB", "name": "FG1", "width": 9.5, "depth": 0.4, "height": 0.75, "pos_z": -0.575,
              "props": {}, "bbox": [0, 0, 1, 1],
              "ai": {"derived": {"width": 9.5, "depth": 0.4, "height": 0.75, "pos_z": -0.575}, "level_source": "floor_top",
                     "plan_read": {"input_evidence": {"level": {"source_text": "梁天端は、1FL-200とする"}}},
                     "input_evidence": {"placement": {"direction": "X", "from_grid": "X1", "to_grid": "X2"}, "field_readings": [
                         {"field": "width", "canonical_value": 0.4, "source_text": "400", "bbox_2d": [0, 0, 1, 1]},
                         {"field": "depth", "canonical_value": 0.75, "source_text": "150+600", "bbox_2d": [0, 0, 1, 1]}]}}}
    return {**copy.deepcopy(member), **over}


def kinds(member, fixes=(), created=None, answers=None, history=()):
    return V.classify(member, list(fixes), created or {}, answers or {}, list(history))


class EvidenceCoverage(unittest.TestCase):
    def test_read_beam(self):
        got = kinds(beam())
        self.assertEqual(got, {"width": "grid_span", "depth": "reading", "height": "reading", "level": "level_text"})
        self.assertEqual(V.worst(got), "partial")

    def test_removing_evidence_falls_to_weak(self):
        member = beam()
        member["ai"]["input_evidence"]["field_readings"] = []
        self.assertEqual(kinds(member)["height"], "box_only")
        member = beam()
        member["ai"]["input_evidence"]["placement"]["to_grid"] = None
        self.assertEqual(kinds(member)["width"], "box_only")
        member = beam()
        member["ai"]["plan_read"] = None
        self.assertEqual(kinds(member)["level"], "none")
        self.assertEqual(V.worst(kinds(member)), "weak")
        self.assertEqual(kinds(beam(ai=None, bbox=None))["height"], "none")

    def test_weak_is_behind_default(self):
        member = beam()
        member["ai"]["plan_read"]["input_evidence"]["level"]["source_text"] = "既定: 梁の天端は、階の床の高さ"
        self.assertEqual(V.worst(kinds(member)), "default")
        member["ai"]["input_evidence"]["field_readings"] = []
        self.assertEqual(V.worst(kinds(member)), "weak")

    def test_same_value_of_another_item_is_not_proof(self):
        member = beam(type="FND", width=1.6, depth=0.8, height=0.45)
        member["ai"]["derived"].update(width=1.6, depth=0.8, height=0.45)
        member["ai"]["input_evidence"]["field_readings"] = [
            {"field": "width", "canonical_value": 0.8, "source_text": "800（片側）", "bbox_2d": [0, 0, 1, 1]}]
        self.assertEqual(kinds(member)["depth"], "box_only")

    def test_person_and_reason(self):
        change = [("UPDATE", {"height": 0.75, "z": -0.575}, {"height": 0.82, "z": -0.61})]
        member = beam(height=0.82, pos_z=-0.61, props={"input_review": {"note": "読取確認: FG1 ／ 縦横 800×1600mm は…（2026-11-24 見張りで直した）"}})
        self.assertEqual(kinds(member, history=change)["height"], "human_auto")
        member["props"]["input_review"]["note"] = "断面 B"
        self.assertEqual(kinds(member, history=change)["height"], "human_reason")
        self.assertEqual(kinds(member)["height"], "none")

    def test_fix_and_made(self):
        record = {"by": "u", "at": "t"}
        self.assertEqual(kinds(beam(height=0.9), fixes=[(record, {"after_height": 0.9})])["height"], "watch_fix")
        member = beam(ai=None, bbox=None, props={"watch_fill": {"fix": "f"}})
        shot = {k: member[k] for k in ("width", "depth", "height", "pos_z")}
        self.assertEqual(set(kinds(member, created={"m": (record, shot)}).values()), {"made_from_answer"})
        self.assertEqual(set(kinds(member, created={"m": ({}, shot)}).values()), {"made_unrecorded"})
        self.assertEqual(set(kinds(member).values()), {"made_unrecorded"})
        wall = beam(ai=None, bbox=None, type="WAL", props={"wall_answer": {"key": "k"}})
        self.assertEqual(set(kinds(wall, answers={"k": record}).values()), {"made_from_answer"})
        self.assertEqual(set(kinds(wall).values()), {"made_unrecorded"})

    def test_level_left_at_zero(self):
        """読めないまま 0 で置いた天端だけを数える（図面の 0・人の答え・0 でない置き方は数えない）"""
        member = beam(pos_z=0.0)
        member["ai"].update(level_source="unresolved")
        member["ai"]["derived"]["pos_z"] = 0.0
        self.assertTrue(V.left_at_zero(member, kinds(member)))
        # 読みの記録が何も無い部材（値だけで入れた部材）の 0 は「読めないまま」ではない（2026-11-28・W4 の (3)）
        self.assertFalse(V.left_at_zero(beam(pos_z=0.0, ai=None), kinds(beam(pos_z=0.0, ai=None))))
        self.assertFalse(V.left_at_zero(beam(pos_z=0.0, ai={}), kinds(beam(pos_z=0.0, ai={}))))
        self.assertFalse(V.left_at_zero(beam(), kinds(beam())))
        stated = beam(pos_z=0.0)
        stated["ai"]["derived"]["pos_z"] = 0.0
        self.assertFalse(V.left_at_zero(stated, kinds(stated)))
        moved = beam(pos_z=-0.5)
        moved["ai"].update(level_source="unresolved")
        self.assertFalse(V.left_at_zero(moved, kinds(moved)))
        answered = {**member, "props": {"input_review": {"level_reference": "top", "level_value_m": 0.375}}}
        self.assertFalse(V.left_at_zero(answered, {**kinds(answered), "level": "human_auto"}))

    def test_compare_and_summary(self):
        found = {"m": {**kinds(beam()), "group": "partial", "name": "FG1", "type": "FGB"}}
        product = [{"id": "m", "group": "partial", "sources": {f: {"kind": k} for f, k in kinds(beam()).items()}}]
        self.assertEqual(V.compare(found, product), [])
        product[0]["sources"]["height"]["kind"] = "box_only"
        self.assertEqual(len(V.compare(found, product)), 1)
        self.assertEqual(len(V.compare(found, [])), 1)
        self.assertEqual(V.summary(found, {"m": "1.25"})["partial"], {"members": 1, "area_m2": "1.25"})


if __name__ == "__main__":
    unittest.main()
