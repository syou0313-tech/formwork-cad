"""golden_import_score.py の試験（図面を使わない・作り物の正解と取込のあとの状態）。python3 -I test_golden_import_score.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import golden_import_score as gi  # noqa: E402

PICKUP = {"寸法": ["P-W6"], "部材の符号": ["P-W1"], "部材の大きさ": ["P-C2"], "高さの記号": ["P-L1"], "通り芯": ["P-L2"],
          "そのほかの符号": []}
SIZE = {1: (1000.0, 500.0), 2: (1000.0, 500.0)}


def t(kind, value, x, y, text=None):
    return {"kind": kind, "value": value, "text": text or str(value), "bbox": [x, y, x + 6, y + 4]}


def golden(items, page=1, frame=(0, 0, 500, 500)):
    return {"id": f"G-{page}", "source": "s", "case": "c", "kind": "伏図", "page": page, "frame": list(frame),
            "status": "規則で付けた", "items": items}


def src(value_m, page=1, bbox=None, state="stated", kind="reading", text=None):
    return {"value_m": value_m, "page": page, "bbox": bbox, "state": state, "kind": kind, "text": text,
            "drawing_id": "d1"}


def case(sources=(), members=(), schedules=(), pages=(1,)):
    return {"sources": [{"id": f"m{i}", "sources": s} for i, s in enumerate(sources)],
            "trial": {"plan": [{"page": p} for p in pages], "members": {"1F": list(members)},
                      "schedules": {"schedules": list(schedules)}}}


def member(name, page, x=None, y=None, text=None, bbox=(0.1, 0.1, 0.2, 0.2)):
    label = {"x": x, "y": y, "text": text or name} if x is not None else None
    return {"name": name, "source_page": page, "source_bbox": list(bbox),
            "ai_extracted": {"plan_read": {"input_evidence": {"label": label} if label else {}}}}


class ImportScoreTest(unittest.TestCase):
    def run_one(self, figures, c):
        return gi.score({"pickup": PICKUP, "figures": figures}, {"s": c}, {"s": SIZE})

    def test_located_dimension_correct_provisional_and_wrong(self):
        # 寸法の文字の枠（頁の 0〜1）→ pt。言い切った 150 は合う、仮の 300 は近くの 200 と合わず仮で違った
        items = [t("寸法", 150, 100, 100), t("寸法", 200, 300, 100), t("寸法", 400, 450, 450)]
        c = case(sources=[{"width": src(0.15, bbox=[0.1, 0.2, 0.106, 0.208])},
                          {"depth": src(0.3, bbox=[0.3, 0.2, 0.306, 0.208], state="unknown", kind="box_only")}])
        r = self.run_one([golden(items)], c)["total"]
        self.assertEqual((r["correct"], r["provisional_correct"], r["provisional_wrong"]), (1, 0, 1))
        self.assertEqual(r["wrongly_asserted_upper"], 0)
        self.assertEqual(r["silently_dropped"], 2)    # 200（仮で違った）と 400（何も無い）

    def test_wrong_asserted_dimension_is_upper_bound(self):
        c = case(sources=[{"width": src(0.18, bbox=[0.1, 0.2, 0.106, 0.208])}])
        r = self.run_one([golden([t("寸法", 150, 100, 100)])], c)["total"]
        self.assertEqual((r["correct"], r["wrongly_asserted_upper"], r["silently_dropped"]), (0, 1, 1))

    def test_labels_count_only_where_the_import_read_the_label(self):
        items = [t("部材の符号", "C1", 100, 100), t("部材の符号", "G1", 300, 300), t("そのほかの符号", "b70", 400, 400)]
        c = case(members=[member("FP1 (C1)", 1, 0.103, 0.204, text="C1"),   # 符号を読んだ位置 → 合う
                          member("G1", 1, bbox=(0.29, 0.59, 0.31, 0.61)),  # 枠は正解の G1 の上だが符号は読んでいない → 数えない
                          member("b70", 1, 0.403, 0.804)])                  # 正解では型枠に使わない符号 → 誤りにしない
        r = self.run_one([golden(items)], c)["total"]
        self.assertEqual(r["correct"], 1)
        self.assertEqual(r["wrongly_asserted_upper"], 0)
        self.assertEqual(r["claims"].get("部材の符号:照合できない（正解では型枠に使わない符号）"), 1)
        self.assertEqual(r["silently_dropped"], 1)

    def test_wrong_label_near_another_label(self):
        c = case(members=[member("C2", 1, 0.103, 0.204)])
        r = self.run_one([golden([t("部材の符号", "C1", 100, 100)])], c)["total"]
        self.assertEqual((r["correct"], r["wrongly_asserted_upper"]), (0, 1))

    def test_page_only_values_are_not_correct_and_match_once(self):
        items = [t("部材の大きさ", [650, 1000], 100, 100), t("部材の大きさ", [650, 1000], 200, 100),
                 t("部材の符号", "C1", 100, 150), t("高さの記号", "3FL", 100, 200), t("寸法", 7200, 100, 250)]
        c = case(schedules=[{"id": "r1", "symbol": "C1", "width": 1.0, "depth": 0.65, "source_page": 1}],
                 sources=[{"level": src(None, text="大梁天端は、3FL-10とする", kind="level_text"),
                           "width": src(7.2, kind="grid_span", state="derived", text="X1-X2")},
                          {"width": src(7.2, kind="grid_span", state="derived", text="X1-X2")}])  # 同じ値は 1 つ
        r = self.run_one([golden(items)], c)["total"]
        self.assertEqual(r["correct"], 0)
        self.assertEqual(r["page_only_matches"], 4)     # 大きさ 1（行は 1 つ）・符号・高さの記号・寸法
        self.assertEqual(r["silently_dropped"], 1)      # 2 つ目の 650x1000

    def test_pages_not_imported_and_values_on_other_pages(self):
        c = case(sources=[{"width": src(0.15, page=2, bbox=[0.1, 0.2, 0.106, 0.208])}], pages=(2,))
        r = self.run_one([golden([t("寸法", 150, 100, 100)], page=1), golden([t("寸法", 150, 100, 100)], page=2)], c)
        total = r["total"]
        self.assertEqual((total["correct"], total["dropped_in_pages_not_imported"], total["dropped_in_imported_pages"]),
                         (1, 1, 0))

    def test_grids_and_scale_are_silent(self):
        items = [t("通り芯", "X1", 10, 10), t("縮尺", "1/100", 20, 20)]
        r = self.run_one([golden(items)], case())["total"]
        self.assertEqual((r["values"], r["silently_dropped"]), (1, 1))   # 縮尺は PICKUP の外・通り芯は残していない

    def test_two_drawings_in_one_case_stop(self):
        c = case(sources=[{"width": src(0.15)}, {"width": {**src(0.15), "drawing_id": "d2"}}])
        with self.assertRaises(SystemExit):
            self.run_one([golden([])], c)

    def test_name_tokens(self):
        self.assertEqual(gi.name_tokens("FP11 (C11)"), {"FP11", "C11"})
        self.assertEqual(gi.name_tokens("ｂ７０"), {"b70"})


if __name__ == "__main__":
    unittest.main()
