"""wall_build_check.py の「床板の天端の凡例の直しを人が選んだとする」部分（--accept-slab-fixes・2026-11-23 第 79 回）の試験。
わざと作った記録と部材の行だけで確かめる（顧客の数字は使わない）。ホストの python3 で: python3 -I test_wall_build_check.py（この置き場で）"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import wall_build_check as W  # noqa: E402


def run(*items):
    return {"summary": {"self_flagged": {"detail": list(items)}}}


class SlabFixTargets(unittest.TestCase):
    def test_reads_value_from_key_tail(self):
        got = W.slab_fix_targets(run(
            {"key": "slab_legend:fix:d:39:2FL-10", "fix_ids": ["a", "b"]},
            {"key": "slab_legend:fix:d:39:2FL-500", "fix_ids": ["c"]},
            {"key": "slab_legend:fix:d:40:RFL+1,200", "fix_ids": ["e"]}))
        self.assertEqual(got, {"a": -0.01, "b": -0.01, "c": -0.5, "e": 1.2})

    def test_other_kinds_and_unreadable_values_are_left_out(self):
        got = W.slab_fix_targets(run(
            {"key": "slab_legend:datum:d:39", "fix_ids": ["a"]},
            {"key": "slab_legend:fix:d:39:白", "fix_ids": ["b"]},
            {"key": "beam_tops:fix:d:39:2FL-10", "fix_ids": ["c"]}))
        self.assertEqual(got, {})

    def test_no_summary(self):
        self.assertEqual(W.slab_fix_targets({}), {})


class AcceptSlabFixes(unittest.TestCase):
    def test_moves_center_so_top_is_target(self):
        rows = [{"id": "a", "height": "0.15", "pos_z": "-0.075", "is_deleted": "f"},
                {"id": "b", "height": "0.2", "pos_z": "-0.11", "is_deleted": "f"},
                {"id": "c", "height": "0.15", "pos_z": "-0.075", "is_deleted": "t"}]
        got = W.accept_slab_fixes(rows, {"a": -0.01, "b": -0.01, "c": -0.01, "z": -0.01})
        self.assertEqual(got, {"fixed": 1, "same": 1, "missing": 2})
        self.assertAlmostEqual(float(rows[0]["pos_z"]) + 0.15 / 2, -0.01)
        self.assertEqual(rows[1]["pos_z"], "-0.11")       # 既に凡例の値
        self.assertEqual(rows[2]["pos_z"], "-0.075")      # 消した部材は触らない


try:                                   # 製品の答えの検査（src）を通すので、製品の入れ物の中だけで流す
    import src.services.wall_answers  # noqa: F401
    HAS_PRODUCT = True
except Exception:                      # pragma: no cover - ホストの python3 には製品の依存が無い
    HAS_PRODUCT = False


@unittest.skipUnless(HAS_PRODUCT, "製品の入れ物の中で流す（PYTHONPATH=/app）")
class AnswersForPlan(unittest.TestCase):
    """人の答えの一部だけの壁の幅（partial_mm）を製品の答えの壁の長さ（length_mm）に渡す。写さない欄は数える（2026-11-23 第 82 回）"""

    def test_partial_width_becomes_the_length_and_unused_fields_are_counted(self):
        answer = {"walls": [
            {"line": "Y1", "bays": ["X2-X1"], "kind": "垂壁", "height_mm": 490, "partial_mm": 1850, "page": 44},
            {"line": "Y2", "bays": ["X2-X1"], "kind": "全高", "thickness": "W46", "openings": [1], "note": "文"},
            {"line": "Y3", "bays": ["X2-X1"], "kind": "腰壁", "partial_mm": 2600},
            {"line": "Y3", "bays": ["X2-X1"], "kind": "垂壁", "height_mm": 490, "partial_mm": 2000},
        ]}
        got, skipped = W.answers_for_plan(answer, "f2", 650.0)
        by_line = {v["line"]: v for v in got.values()}
        self.assertEqual(by_line["Y1"]["length_mm"], 1850.0)
        self.assertNotIn("range_from", by_line["Y1"])
        self.assertNotIn("length_mm", by_line["Y2"])
        self.assertNotIn("Y3", by_line)            # 腰壁と垂壁で幅が違う → 1 枚＋開口にできない（入れない・数える）
        self.assertEqual(skipped["partial_differs"], 1)
        self.assertEqual(skipped["part_walls"], 1)
        self.assertEqual((skipped["unused_field:thickness"], skipped["unused_field:openings"]), (1, 1))
        self.assertNotIn("unused_field:note", skipped)


class AnswerEndFromNote(unittest.TestCase):
    """人の答えの文の「◯◯ 側」（「◯◯ 側は」は反対の端の説明なので除く）から、一部だけの壁を測る端を読む（2026-11-23 第 85 回）。
    わざと作った文だけで確かめる（製品の依存は要らない）"""

    def test_one_named_end(self):
        self.assertEqual(W.answer_end("柱 sP1 より X3 側だけ・X4 側は床までの開き", "X4", "X3"), "X3")
        self.assertEqual(W.answer_end("Y6 側・Y5 側は床までの開き", "Y6", "Y5"), "Y6")
        self.assertEqual(W.answer_end("X10 側・右は ×", "X10", "X9"), "X10")

    def test_only_names_of_this_bay_count(self):
        note = "CB1 の下・X8 側と X5 側"
        self.assertEqual(W.answer_end(note, "X8", "X7"), "X8")
        self.assertEqual(W.answer_end(note, "X6", "X5"), "X5")
        self.assertIsNone(W.answer_end("X8 側", "X5", "X4"))

    def test_both_ends_or_none_is_unknown(self):
        self.assertIsNone(W.answer_end("X1 側と X2 側", "X1", "X2"))
        self.assertIsNone(W.answer_end("階段の脇", "X1", "X2"))
        self.assertIsNone(W.answer_end("", "X1", "X2"))
        self.assertIsNone(W.answer_end("Y2a 側", "Y2", "Y1"))      # 名前の一部だけが合う物は端にしない

    def test_offset_from_a_range_in_metres(self):
        self.assertEqual(W.answer_offset("CPG1 の下・Y4 から 約 3.4〜5.5m", "Y4", "Y3"), ("Y4", 3400.0))
        self.assertIsNone(W.answer_offset("Y4 から 約 3.4〜5.5m", "Y5", "Y6"))
        self.assertIsNone(W.answer_offset("Y4 側", "Y4", "Y3"))


@unittest.skipUnless(HAS_PRODUCT, "製品の入れ物の中で流す（PYTHONPATH=/app）")
class AnswersForPlanEnds(unittest.TestCase):
    """一部だけの壁の答えに、文の端（range_from）と空き（offset_mm）を写す（2026-11-23 第 85 回）"""

    def test_end_and_offset_are_carried(self):
        answer = {"walls": [
            {"line": "Y1", "bays": ["X2-X1"], "kind": "腰壁", "partial_mm": 2600, "note": "X2 側・X1 側は床までの窓"},
            {"line": "Y2", "bays": ["X8-X7", "X6-X5"], "kind": "垂壁", "height_mm": 490, "partial_mm": 2500,
             "note": "CB1 の下・X8 側と X5 側"},
            {"line": "X3", "bays": ["Y4-Y3"], "kind": "垂壁", "height_mm": 490, "partial_mm": 2170,
             "note": "CPG1 の下・Y4 から 約 3.4〜5.5m"},
            {"line": "Y4", "bays": ["X2-X1"], "kind": "垂壁", "height_mm": 490, "partial_mm": 1850},
            {"line": "Y5", "bays": ["X2-X1"], "kind": "全高", "note": "X2 側"},
        ]}
        got, skipped = W.answers_for_plan(answer, "f2", 650.0)
        by = {(v["line"], v["start"]): v for v in got.values()}
        self.assertEqual(by[("Y1", "X2")]["range_from"], "X2")
        self.assertEqual(by[("Y2", "X8")]["range_from"], "X8")
        self.assertEqual(by[("Y2", "X6")]["range_from"], "X5")
        self.assertEqual((by[("X3", "Y4")]["range_from"], by[("X3", "Y4")]["offset_mm"]), ("Y4", 3400.0))
        self.assertNotIn("range_from", by[("Y4", "X2")])
        self.assertNotIn("range_from", by[("Y5", "X2")])     # 一部だけでない壁には端を入れない（製品が断る）
        self.assertEqual(skipped["part_end_from_note"], 4)
        self.assertEqual(skipped["part_offset_from_note"], 1)

    def test_koshi_and_tare_ends_merge_or_are_left_out(self):
        answer = {"walls": [
            {"line": "Y1", "bays": ["X2-X1"], "kind": "腰壁", "partial_mm": 2600, "note": "X2 側"},
            {"line": "Y1", "bays": ["X2-X1"], "kind": "垂壁", "height_mm": 490, "partial_mm": 2600},
            {"line": "Y2", "bays": ["X2-X1"], "kind": "腰壁", "partial_mm": 2600, "note": "X2 側"},
            {"line": "Y2", "bays": ["X2-X1"], "kind": "垂壁", "height_mm": 490, "partial_mm": 2600, "note": "X1 側"},
        ]}
        got, skipped = W.answers_for_plan(answer, "f2", 650.0)
        by = {v["line"]: v for v in got.values()}
        self.assertEqual(by["Y1"]["range_from"], "X2")
        self.assertNotIn("range_from", by["Y2"])            # 腰壁と垂壁で端が違う → 端は入れない（数える）
        self.assertEqual(skipped["part_end_differs"], 1)


class CarryThickness(unittest.TestCase):
    """作り直した答えに、前の答えのファイルの人の厚さ（thickness_mm）を同じ区間の鍵で引き継ぐ（2026-11-23 第 85 回）"""

    def test_carries_by_key_and_counts(self):
        new = {"k1": {"line": "Y1"}, "k2": {"line": "Y2", "thickness_mm": 200.0}, "k3": {"line": "Y3"}}
        old = {"k1": {"thickness_mm": 180.0}, "k2": {"thickness_mm": 180.0}, "k9": {"thickness_mm": 180.0}}
        counts = W.carry_thickness(new, old)
        self.assertEqual(new["k1"]["thickness_mm"], 180.0)
        self.assertEqual(new["k2"]["thickness_mm"], 200.0)   # 新しい答えに厚さがあればそちら
        self.assertNotIn("thickness_mm", new["k3"])
        self.assertEqual(counts, {"carried": 1, "kept_new": 1, "old_key_missing": 1})


if __name__ == "__main__":
    unittest.main()
