"""arch_wall_overlap.py（意匠の壁の帯を構造の壁と重ねる）の試験。わざと作った頁・部材・答えだけで確かめる
（顧客の数字は使わない）。ホストの python3 で: python3 -I test_arch_wall_overlap.py（この置き場で）"""
from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import arch_wall_overlap as A  # noqa: E402

ARGS = SimpleNamespace(cell_m=0.1, merge_m=0.3, reach_m=0.6, end_m=0.3)


def wkb(points):
    body = struct.pack("<BI", 1, 3) + struct.pack("<II", 1, len(points))
    for x, y in points:
        body += struct.pack("<dd", x, y)
    return body.hex()


def page(bands, grid, size=(1000.0, 1000.0)):
    return {"result": {"bands": bands, "grid": grid, "size_pt": list(size)}}


# 頁: x の通り X1・X2 が 100pt・600pt、y の通り Y1・Y2 が 100pt・600pt。図の座標は X1=0・X2=10m・Y1=20m・Y2=10m
# （y は頁の下向きと図の上向きが逆＝傾きが負）。1pt＝0.02m。
GRID = {"x": {"X1": 100.0, "X2": 600.0}, "y": {"Y1": 100.0, "Y2": 600.0}}
MODEL_X = {"X1": 0.0, "X2": 10.0}
MODEL_Y = {"Y1": 20.0, "Y2": 10.0}


class FloorOfTitle(unittest.TestCase):
    def test_names(self):
        self.assertEqual(A.floor_of_title("1階平面詳細図(1)"), "1F")
        self.assertEqual(A.floor_of_title("12階平面図"), "12F")
        self.assertEqual(A.floor_of_title("R階平面詳細図(2)"), "RF")
        self.assertEqual(A.floor_of_title("屋根平面図"), "RF")
        self.assertIsNone(A.floor_of_title("外部仕上表"))
        self.assertIsNone(A.floor_of_title(None))


class Fit(unittest.TestCase):
    def test_flipped_axis_and_missing_names(self):
        fit = A.page_fit({"x": dict(GRID["x"], X9=900.0), "y": GRID["y"]}, MODEL_X, MODEL_Y)
        self.assertAlmostEqual(fit["x"]["slope"], 0.02)
        self.assertAlmostEqual(fit["y"]["slope"], -0.02)
        self.assertEqual(fit["x_missing"], ["X9"])          # 構造に無い記号は捨てずに残す
        self.assertEqual(fit["y_missing"], [])

    def test_one_label_gives_no_fit(self):
        self.assertIsNone(A.page_fit({"x": {"X1": 100.0}, "y": GRID["y"]}, MODEL_X, MODEL_Y)["x"])

    def test_band_segment_vertical_on_page_runs_along_model_y(self):
        fit = A.page_fit(GRID, MODEL_X, MODEL_Y)
        seg = A.band_segment({"orient": "v", "box": [0.099, 0.1, 0.101, 0.35]}, [1000.0, 1000.0], fit)
        self.assertEqual(seg["orient"], "v")
        self.assertAlmostEqual(seg["c"], 0.0, places=6)    # X1 の上
        self.assertAlmostEqual(seg["a"], 15.0)               # 頁の 350pt → 図の 15m
        self.assertAlmostEqual(seg["b"], 20.0)

    def test_no_fit_no_segment(self):
        self.assertIsNone(A.band_segment({"orient": "h", "box": [0, 0, 1, 1]}, [1, 1], {"x": None, "y": None}))


class Geometry(unittest.TestCase):
    def test_wkb_rectangle_to_segment(self):
        pts = A.wkb_polygon(wkb([(0, 0), (0.18, 0), (0.18, 6), (0, 6), (0, 0)]))
        seg = A.member_segment(pts)
        self.assertEqual(seg["orient"], "v")
        self.assertAlmostEqual(seg["c"], 0.09)
        self.assertAlmostEqual(seg["thick"], 0.18)
        self.assertEqual((seg["a"], seg["b"]), (0, 6))

    def test_bad_geometry_is_none(self):
        self.assertIsNone(A.wkb_polygon("\\N"))
        self.assertIsNone(A.wkb_polygon("zz"))
        self.assertIsNone(A.wkb_polygon(struct.pack("<BI", 1, 1).hex()))   # 点は外す


class Answers(unittest.TestCase):
    def test_line_and_bays_with_unmatched_kept(self):
        answer = {"walls": [{"line": "Y1", "bays": ["X1-X2", "X2-X9"], "kind": "腰壁"},
                            {"line": "X2", "bays": ["Y1-Y2"], "kind": "全高", "partial_mm": 3000, "confidence": "要確認"},
                            {"line": "Z5", "bays": ["X1-X2"]}]}
        segs, unmatched = A.answer_segments(answer, MODEL_X, MODEL_Y)
        self.assertEqual([(s["orient"], s["c"], s["a"], s["b"]) for s in segs], [("h", 20.0, 0.0, 10.0), ("v", 10.0, 10.0, 20.0)])
        self.assertTrue(segs[1]["partial"] and segs[1]["doubtful"])
        self.assertEqual([u["why"] for u in unmatched], ["bay", "line"])   # 捨てずに理由つきで残す

    def test_offset_line(self):
        segs, _ = A.answer_segments({"walls": [{"line": "X1+1500", "bays": ["Y1-Y2"]}]}, MODEL_X, MODEL_Y)
        self.assertAlmostEqual(segs[0]["c"], 1.5)


class Classify(unittest.TestCase):
    def band(self, orient, c, a, b, near="unknown", page=1):
        return {"orient": orient, "c": c, "a": a, "b": b, "near": near, "page": page, "thickness_mm": 180.0}

    def test_member_answer_none_split(self):
        bands = [self.band("h", 20.1, 0.0, 10.0),            # 部材の上
                 self.band("v", 10.15, 10.0, 15.0),          # 答えだけ
                 self.band("v", 5.0, 10.0, 12.0, near="lgs_label")]   # どこにも無い・LGS の記号の近く
        members = [{"orient": "h", "c": 20.0, "a": 0.0, "b": 10.0}]
        answers = [{"orient": "v", "c": 10.0, "a": 10.0, "b": 20.0}]
        cells = A.cells_of(bands, 0.1, 0.3)
        res = A.classify(cells, members, answers, 0.1, 0.6, 0.3)["lengths_m"]
        self.assertAlmostEqual(res["unknown:member"], 10.0, places=1)
        self.assertAlmostEqual(res["unknown:answer_only"], 5.0, places=1)
        self.assertAlmostEqual(res["lgs_label:none"], 2.0, places=1)
        self.assertEqual(res["unknown:none"], 0.0)

    def test_far_member_is_not_cover(self):
        cells = A.cells_of([self.band("h", 21.0, 0.0, 5.0)], 0.1, 0.3)
        res = A.classify(cells, [{"orient": "h", "c": 20.0, "a": 0.0, "b": 5.0}], [], 0.1, 0.6, 0.3)["lengths_m"]
        self.assertAlmostEqual(res["unknown:none"], 5.0, places=1)

    def test_other_orientation_is_not_cover(self):
        cells = A.cells_of([self.band("h", 5.0, 0.0, 5.0)], 0.1, 0.3)
        res = A.classify(cells, [{"orient": "v", "c": 5.0, "a": 0.0, "b": 10.0}], [], 0.1, 0.6, 0.3)["lengths_m"]
        self.assertAlmostEqual(res["unknown:none"], 5.0, places=1)

    def test_overlapping_pages_count_once_and_lgs_wins(self):
        bands = [self.band("h", 20.0, 0.0, 6.0, page=1), self.band("h", 20.1, 4.0, 10.0, near="lgs_label", page=2)]
        cells = A.cells_of(bands, 0.1, 0.3)
        self.assertAlmostEqual(len(cells) * 0.1, 10.0, places=1)       # 継ぎ目の 2m を 2 度数えない
        res = A.classify(cells, [], [], 0.1, 0.6, 0.3)["lengths_m"]
        self.assertAlmostEqual(res["lgs_label:none"], 6.0, places=1)    # 重なりは LGS の記号を先に取る
        self.assertAlmostEqual(res["unknown:none"], 4.0, places=1)

    def test_parallel_walls_apart_are_two(self):
        cells = A.cells_of([self.band("h", 20.0, 0.0, 5.0), self.band("h", 21.0, 0.0, 5.0)], 0.1, 0.3)
        self.assertAlmostEqual(len(cells) * 0.1, 10.0, places=1)

    def test_reverse_cover(self):
        cells = A.cells_of([self.band("h", 20.0, 0.0, 4.0)], 0.1, 0.3)
        rev = A.reverse_cover([{"orient": "h", "c": 20.1, "a": 0.0, "b": 10.0}], cells, 0.1, 0.6)
        self.assertEqual(rev["length_m"], 10.0)
        self.assertAlmostEqual(rev["covered_m"], 4.0, places=1)
        self.assertAlmostEqual(rev["share"], 0.4, places=2)

    def test_floor_table_area_upper_and_no_height(self):
        fit = A.page_fit(GRID, MODEL_X, MODEL_Y)
        p = page([{"orient": "h", "box": [0.1, 0.099, 0.6, 0.101], "near": "unknown", "thickness_mm": 180.0}], GRID)
        p["fit"] = fit
        t = A.floor_table("1F", [(5, p)], 4.0, [], [], ARGS)
        self.assertAlmostEqual(t["not_lgs_m"]["none"], 10.0, places=1)
        self.assertAlmostEqual(t["not_lgs_area_upper_m2"]["none"], 80.0, places=0)   # 10m × 4m × 2 面
        t = A.floor_table("RF", [(5, p)], None, [], [], ARGS)
        self.assertIsNone(t["not_lgs_area_upper_m2"]["none"])                      # 階高の無い階は面積を出さない


if __name__ == "__main__":
    unittest.main()
