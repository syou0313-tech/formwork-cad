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

ARGS = SimpleNamespace(cell_m=0.1, merge_m=0.3, reach_m=0.6, end_m=0.3, gap_m=2.0, touch_m=0.3, short_m=1.0)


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



class SortBands(unittest.TestCase):
    """「構造に無い」帯の仕分け（LGS の記号の続き・設備の基礎・短い切れ端・RC の候補）"""

    def band(self, orient, c, a, b, near="unknown", words=(), thick=150.0):
        return {"orient": orient, "c": c, "a": a, "b": b, "near": near, "page": 1, "thickness_mm": thick,
                "words": list(words)}

    def test_lgs_label_words(self):
        for text in ("L5a", "L12", "垂れ壁L5a", "(L7b)"[1:-1]):
            self.assertTrue(A.LGS_LABEL.search(text), text)
        for text in ("XL1", "L5aa", "CL", "YA5", "1L"):
            self.assertFalse(A.LGS_LABEL.search(text), text)

    def test_same_line_beyond_a_door_is_lgs_chain(self):
        bands = [self.band("h", 5.0, 0.0, 3.0, near="lgs_label"),
                 self.band("h", 5.05, 4.2, 6.0),            # 戸の 1.2m 先・同じ線
                 self.band("h", 5.0, 7.5, 9.0),             # その先 1.5m（続きの続き）
                 self.band("h", 5.0, 11.5, 14.0)]           # 2.5m 離れる＝続きでない
        A.sort_bands(bands, align=0.3, gap=2.0, touch=0.3, short=1.0)
        self.assertEqual([b["sort"] for b in bands], ["lgs_label", "lgs_chain", "lgs_chain", "rc_candidate"])

    def test_parallel_line_is_not_chain(self):
        bands = [self.band("h", 5.0, 0.0, 3.0, near="lgs_label"), self.band("h", 5.6, 3.5, 6.0)]
        A.sort_bands(bands, align=0.3, gap=2.0, touch=0.3, short=1.0)
        self.assertEqual(bands[1]["sort"], "rc_candidate")

    def test_equipment_group_takes_the_word_and_height(self):
        bands = [self.band("h", 0.0, 0.0, 9.0, thick=600.0),
                 self.band("h", 3.0, 0.0, 9.0, thick=600.0),
                 self.band("v", 4.5, 0.0, 3.0, thick=600.0, words=["設備基礎", "設備基礎 600x600xH600"]),
                 self.band("v", 20.0, 0.0, 3.0)]           # 離れた帯は群に入らない
        A.sort_bands(bands, align=0.3, gap=2.0, touch=0.3, short=1.0)
        self.assertEqual([b["sort"] for b in bands], ["equipment"] * 3 + ["rc_candidate"])
        self.assertEqual({b.get("equip_h_mm") for b in bands[:3]}, {600.0})
        self.assertIsNone(bands[3].get("equip_h_mm"))

    def test_height_only_from_the_equipment_label(self):
        bands = [self.band("v", 0.0, 0.0, 3.0, words=["配管立上り", "2050xH800"]),     # 脇のパネルの高さは使わない
                 self.band("h", 0.0, 0.0, 3.0, words=["設備基礎 500x1100xH600", "H2000"])]
        A.sort_bands(bands, align=0.3, gap=2.0, touch=0.3, short=1.0)
        self.assertEqual({b["equip_h_mm"] for b in bands}, {600.0})

    def test_lgs_band_does_not_join_the_equipment_group(self):
        bands = [self.band("v", 0.0, 0.0, 3.0, words=["配管立上り"]),
                 self.band("h", 3.0, -2.0, 10.0, near="lgs_label"),   # 触れる LGS の帯
                 self.band("v", 9.0, 3.0, 6.0)]                       # LGS の帯の先で触れる
        A.sort_bands(bands, align=0.3, gap=2.0, touch=0.3, short=1.0)
        self.assertEqual(bands[0]["sort"], "equipment")
        self.assertEqual(bands[2]["sort"], "rc_candidate")

    def test_short_piece_alone(self):
        bands = [self.band("v", 0.0, 0.0, 0.6), self.band("v", 10.0, 0.0, 1.0)]
        A.sort_bands(bands, align=0.3, gap=2.0, touch=0.3, short=1.0)
        self.assertEqual([b["sort"] for b in bands], ["short", "rc_candidate"])

    def test_floor_table_sorted_lengths_and_areas(self):
        fit = A.page_fit(GRID, MODEL_X, MODEL_Y)
        # 1pt=0.02m。h の帯: Y1(20m) 上に 0〜10m（RC の候補）、Y2(10m) 上に 0〜4m（設備・H500）
        p = page([{"orient": "h", "box": [0.1, 0.099, 0.6, 0.101], "near": "unknown", "thickness_mm": 180.0, "words": []},
                  {"orient": "h", "box": [0.1, 0.599, 0.3, 0.601], "near": "unknown", "thickness_mm": 180.0,
                   "words": ["設備基礎 H500"]}], GRID)
        p["fit"] = fit
        t = A.floor_table("1F", [(5, p)], 4.0, [], [], ARGS)
        self.assertAlmostEqual(t["none_sorted_m"]["rc_candidate"], 10.0, places=1)
        self.assertAlmostEqual(t["none_sorted_m"]["equipment"], 4.0, places=1)
        self.assertAlmostEqual(t["none_sorted_area_m2"]["rc_candidate_upper"], 80.0, places=0)   # 10m × 4m × 2 面
        self.assertAlmostEqual(t["none_sorted_area_m2"]["equipment"], 4.0, places=0)             # 4m × 0.5m × 2 面
        self.assertEqual(t["none_sorted_area_m2"]["equipment_no_height_m"], 0.0)



class EquipLabelBlocks(unittest.TestCase):
    """設備の注記の塊（「設備基礎」の語と、その下の行の仕様「600x600xH600」）"""

    def word(self, text, x0, y0, x1, y1):
        return {"text": text, "bbox_2d": [x0, y0, x1, y1]}

    def test_spec_line_below_joins_the_label(self):
        words = [self.word("設備基礎", 0.50, 0.500, 0.52, 0.506),
                 self.word("600x600xH600", 0.49, 0.507, 0.52, 0.513),     # 真下の行
                 self.word("H900", 0.60, 0.507, 0.61, 0.513),             # 横に離れた語は入れない
                 self.word("2,250", 0.50, 0.530, 0.51, 0.536)]            # 3 行より下は入れない
        blocks = A.equip_label_blocks(words)
        self.assertEqual(len(blocks), 1)
        text, centre = blocks[0]
        self.assertEqual(text, "設備基礎 600x600xH600")
        self.assertAlmostEqual(centre[0], 0.51, places=3)
        heights = [float(m.group(1)) for m in A.HEIGHT_WORD.finditer(text)]
        self.assertEqual(heights, [600.0])

    def test_label_split_over_two_lines(self):
        words = [self.word("配管", 0.50, 0.500, 0.51, 0.506), self.word("立上り", 0.50, 0.507, 0.515, 0.513),
                 self.word("配管", 0.70, 0.500, 0.71, 0.506)]                  # 「配管」だけの語は塊にしない
        blocks = A.equip_label_blocks(words)
        self.assertEqual([t for t, _ in blocks], ["配管 立上り"])

    def test_no_equipment_word_no_block(self):
        self.assertEqual(A.equip_label_blocks([self.word("L5a", 0.1, 0.1, 0.11, 0.105)]), [])



class RemovedMember(unittest.TestCase):
    """わざと抜く試験: 構造の部材の壁を 1 枚抜くと、その上の意匠の帯が RC の候補として面積の上限に出る"""

    def test_removed_wall_shows_up_as_rc_candidate(self):
        fit = A.page_fit(GRID, MODEL_X, MODEL_Y)
        bands = [{"orient": "h", "box": [0.1, 0.099, 0.6, 0.101], "near": "unknown", "thickness_mm": 180.0, "words": []},
                 {"orient": "v", "box": [0.299, 0.1, 0.301, 0.6], "near": "unknown", "thickness_mm": 180.0, "words": []}]
        members = [{"orient": "h", "c": 20.0, "a": 0.0, "b": 10.0}, {"orient": "v", "c": 4.0, "a": 10.0, "b": 20.0}]
        p = page(bands, GRID)
        p["fit"] = fit
        full = A.floor_table("1F", [(5, p)], 4.0, members, [], ARGS)
        self.assertEqual(full["none_sorted_m"]["rc_candidate"], 0.0)
        cut = A.floor_table("1F", [(5, p)], 4.0, members[:1], [], ARGS)       # v の壁（10m）を抜く
        self.assertAlmostEqual(cut["none_sorted_m"]["rc_candidate"], 10.0, delta=0.2)
        self.assertAlmostEqual(cut["none_sorted_area_m2"]["rc_candidate_upper"], 80.0, delta=2.0)


if __name__ == "__main__":
    unittest.main()
