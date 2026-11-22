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


if __name__ == "__main__":
    unittest.main()
