"""golden_score.py の試験（図面を使わない・作り物の正解と製品の出力）。python3 -I test_golden_score.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import golden_score as gs  # noqa: E402

PICKUP = {"寸法": ["P-W6"], "通り芯": ["P-L2"], "部材の符号": ["P-W1"], "縮尺": ["P-L3"], "そのほかの符号": []}


def t(kind, value, x, y):
    return {"kind": kind, "value": value, "text": str(value), "bbox": [x, y, x + 6, y + 4]}


def golden(items, frame=(0, 0, 500, 500), status="規則で付けた"):
    return {"id": "G-T", "source": "s", "case": "c", "kind": "断面", "page": 1, "frame": list(frame),
            "status": status, "items": items}


def read(figures=(), candidates=(), questions=(), excluded=()):
    return {"run": {"cost_usd": "0"}, "reads": {"s": {"1": {"pages": {"1": {"figures": list(figures)}},
                                                          "candidates": list(candidates), "questions": list(questions),
                                                          "excluded": list(excluded)}}}}


FIG = {"kind": "section", "figure_bbox": [10, 10, 490, 490], "status": "read", "grids": ["X1", None],
       "mm_per_page_point": 50 * gs.PT_MM, "scale_confirmed": True}


def cand(box, thickness, height):
    return {"kind": "parapet", "state": "derived", "thickness_mm": thickness, "height_mm": height,
            "evidence": {"page": 1, "page_bbox": list(box)}}


class ScoreTest(unittest.TestCase):
    def run_one(self, items, **kw):
        return gs.score({"pickup": PICKUP, "figures": [golden(items)]}, read(**kw))

    def test_matching_dimension_is_correct_and_far_one_is_dropped(self):
        r = self.run_one([t("寸法", 150, 110, 95), t("寸法", 150, 400, 400)], figures=[FIG],
                         candidates=[cand((100, 100, 120, 160), 152, 900)])
        total = r["total"]
        self.assertEqual(total["correct"], 1)
        self.assertEqual(total["silently_dropped"], 1)
        self.assertEqual(total["dropped_in_read_figures"], 1)
        # 高さ 900 は近くの寸法 150 と合わない＝誤って言い切った（上限）
        self.assertEqual(total["claims"], {"寸法:合う": 1, "寸法:誤って言い切った": 1, "通り芯:照合できない": 1,
                                           "縮尺:照合できない": 1})

    def test_one_truth_value_is_matched_once(self):
        r = self.run_one([t("寸法", 150, 110, 95)], figures=[FIG],
                         candidates=[cand((100, 100, 120, 160), 150, 150)])
        self.assertEqual(r["total"]["correct"], 1)
        self.assertEqual(r["total"]["claims"]["寸法:誤って言い切った"], 1)

    def test_tolerance(self):
        self.assertTrue(gs.dim_matches(160, 150))
        self.assertFalse(gs.dim_matches(161, 150))
        self.assertTrue(gs.dim_matches(1133, 1100))
        self.assertFalse(gs.dim_matches(1134, 1100))

    def test_no_nearby_truth_is_unverifiable(self):
        r = self.run_one([t("寸法", 150, 400, 400)], figures=[FIG], candidates=[cand((100, 100, 120, 160), 150, 900)])
        self.assertEqual(r["total"]["claims"].get("寸法:照合できない"), 2)
        self.assertEqual(r["total"]["wrongly_asserted_upper"], 0)

    def test_grid_scale_and_out_of_scope(self):
        r = self.run_one([t("通り芯", "X1", 200, 480), t("通り芯", "X2", 300, 480), t("縮尺", "1/50", 50, 480),
                          t("そのほかの符号", "L2", 60, 60)], figures=[FIG])
        total = r["total"]
        self.assertEqual(total["values"], 3)          # そのほかの符号は数えない
        self.assertEqual(total["correct"], 2)         # X1 と 1/50
        self.assertEqual(total["silently_dropped"], 1)
        self.assertEqual(total["claims"], {"縮尺:合う": 1, "通り芯:合う": 1})

    def test_unconfirmed_scale_is_a_suggestion(self):
        fig = {**FIG, "scale_confirmed": False, "grids": []}
        r = self.run_one([t("縮尺", "1/50", 50, 480)], figures=[fig])
        self.assertEqual(r["total"]["suggestion_matches"], 1)
        self.assertEqual(r["total"]["claims"], {})

    def test_wrong_confirmed_scale_is_wrongly_asserted(self):
        fig = {**FIG, "mm_per_page_point": 30 * gs.PT_MM, "grids": []}
        r = self.run_one([t("縮尺", "1/50", 50, 480)], figures=[fig])
        self.assertEqual(r["total"]["wrongly_asserted_upper"], 1)
        self.assertEqual(r["total"]["silently_dropped"], 1)

    def test_questions_cover_by_kind(self):
        shape_q = {"reason": "missing_line_support", "suggested_thickness_mm": 200,
                   "evidence": {"page": 1, "page_bbox": [100, 100, 120, 160]}}
        r = self.run_one([t("寸法", 150, 110, 95), t("通り芯", "X9", 110, 170), t("寸法", 200, 125, 120)],
                         figures=[{**FIG, "grids": []}], questions=[shape_q])
        c = r["total"]
        self.assertEqual(c["suggestion_matches"], 1)  # 200 は推奨が合う
        self.assertEqual(c["to_people"], 2)           # 150 は形の質問が覆う
        self.assertEqual(c["silently_dropped"], 1)    # 通り芯は形の質問では覆わない

    def test_crop_question_covers_everything_in_crop(self):
        q = {"reason": "reader_failed", "evidence": {"page": 1, "page_bbox": [0, 0, 250, 500]}}
        r = self.run_one([t("通り芯", "X9", 110, 170), t("寸法", 150, 400, 400)], figures=[FIG], questions=[q])
        self.assertEqual(r["total"]["to_people"], 1)
        self.assertEqual(r["total"]["silently_dropped"], 1)

    def test_excluded_shape(self):
        ex = {"kind": "column", "evidence": {"page": 1, "page_bbox": [100, 100, 120, 160]}}
        r = self.run_one([t("部材の符号", "C1", 110, 90)], figures=[FIG], excluded=[ex])
        self.assertEqual(r["total"]["excluded_with_reason"], 1)

    def test_unread_page_and_unread_figure(self):
        r = gs.score({"pickup": PICKUP, "figures": [golden([t("寸法", 150, 110, 95)])]}, {"reads": {}})
        self.assertEqual(r["pages_not_read"], ["G-T"])
        self.assertEqual(r["total"]["dropped_in_unread_figures"], 1)

    def test_items_outside_frame_are_not_attributed(self):
        far = cand((600, 600, 620, 660), 150, 900)
        r = self.run_one([t("寸法", 150, 110, 95)], figures=[FIG], candidates=[far])
        self.assertEqual(r["total"]["correct"], 0)
        self.assertEqual(r["total"]["claims"], {"通り芯:照合できない": 1, "縮尺:照合できない": 1})

    def test_pending_figures_are_skipped(self):
        truth = {"pickup": PICKUP, "figures": [golden([t("寸法", 150, 1, 1)], status="確認待ち")]}
        self.assertEqual(gs.score(truth, {"reads": {}})["total"]["figures"], 0)

    def test_history_line_has_the_gate_shape(self):
        import datetime
        import json
        import tempfile
        result = {"score_version": 1, "total": {"correct_share": 0.0055, "silently_dropped": 1608,
                                                "wrongly_asserted_upper": 3, "values": 3269}}
        at = datetime.datetime(2026, 11, 29, 0, 0, tzinfo=datetime.timezone.utc)
        line = gs.history_line(result, "abc", "note", at)
        self.assertEqual(set(line), {"at_utc", "stamp", "commit", "mode", "note", "cases", "golden"})
        self.assertEqual((line["mode"], line["cases"], line["stamp"]), ("golden", [], "20261129T000000Z"))
        self.assertEqual(line["golden"], {"correct_ratio": 0.0055, "silent_drop": 1608, "false_assert": 3,
                                          "targets": 3269, "score_version": 1})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results" / "h.jsonl"
            gs.append_history(path, line)
            gs.append_history(path, line)
            rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(rows, [line, line])

    def test_wrong_suggestion_is_provisional_wrong_and_questions_count_as_silent(self):
        q = {"reason": "missing_line_support", "suggested_thickness_mm": 300,
             "evidence": {"page": 1, "page_bbox": [100, 100, 120, 160]}}
        r = self.run_one([t("寸法", 150, 110, 95)], figures=[{**FIG, "grids": []}], questions=[q])
        c = r["total"]
        self.assertEqual((c["provisional_correct"], c["provisional_wrong"]), (0, 1))
        self.assertEqual(c["wrongly_asserted_upper"], 0)          # 仮の値の違いは言い切りに数えない
        self.assertEqual(c["silent_with_no_value_to_people"], 1)  # 人に回して値を出さなかった

    def test_history_line_keeps_the_top_numbers_and_adds_both_paths(self):
        import datetime
        r = self.run_one([t("寸法", 150, 100, 100)], candidates=[cand([95, 95, 105, 105], 150, None)],
                         figures=[{**FIG, "grids": []}])
        imported = {"import_score_version": 1, "sources": ["s"],
                    "total": {"correct": 2, "correct_share": 0.5, "provisional_correct": 1, "provisional_wrong": 0,
                              "wrongly_asserted_upper": 1, "silently_dropped": 1, "page_only_matches": 0, "values": 4}}
        at = datetime.datetime(2026, 11, 29, 0, 0, tzinfo=datetime.timezone.utc)
        line = gs.history_line(r, "abc", None, at, imported, "def")
        g = line["golden"]
        self.assertEqual((g["correct_ratio"], g["silent_drop"], g["false_assert"], g["targets"]), (1.0, 0, 0, 1))
        self.assertEqual(g["harness"]["correct"], 1)
        self.assertEqual(g["import"], {"commit": "def", "correct": 2, "correct_ratio": 0.5, "provisional_correct": 1,
                                       "provisional_wrong": 0, "false_assert": 1, "silent_drop": 1, "page_only": 0,
                                       "targets": 4, "import_score_version": 1, "sources": ["s"]})
        # 版 2（板 T-G2）: 正解の規則の版を、図ごとの読みと取込の道の両方に書く
        r["truth_rules_version"] = 4
        line = gs.history_line(r, "abc", None, at, {**imported, "truth_rules_version": 4}, "def")
        self.assertEqual((line["golden"]["truth_rules_version"], line["golden"]["import"]["truth_rules_version"]), (4, 4))


if __name__ == "__main__":
    unittest.main()
